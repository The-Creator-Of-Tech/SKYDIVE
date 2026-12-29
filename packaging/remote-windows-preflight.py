"""Metadata-only, disposable GitHub-hosted Windows preflight.

No app launch, native input, user creation, privilege change, screenshots,
audio recording, provider access, credentials or personal file enumeration.
A green probe means evidence collected, NOT a product functional test pass.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import ntpath
import os
from pathlib import Path
import platform
import queue
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

OUT = Path("remote-preflight-evidence.json")
BLOCKED = "BLOCKED: not verified"


def architecture(native):
    values = {0x0000: "native", 0x014C: "x86", 0x8664: "x64", 0xAA64: "arm64"}
    result = {"python_bits": C.sizeof(C.c_void_p) * 8,
              "process_machine": BLOCKED, "native_machine": BLOCKED}
    try:
        proc, host = W.WORD(), W.WORD()
        wow = native.bind(native.k, "IsWow64Process2", W.BOOL, W.HANDLE,
                          C.POINTER(W.WORD), C.POINTER(W.WORD))
        current = native.bind(native.k, "GetCurrentProcess", W.HANDLE)
        if wow(current(), C.byref(proc), C.byref(host)):
            result["process_machine"] = values.get(proc.value, "other")
            result["native_machine"] = values.get(host.value, "other")
            if proc.value == 0:
                result["process_machine"] = result["native_machine"]
    except Exception:
        pass
    return result


def token_and_desktop(native, checks, adapter):
    result = {"default_input_desktop": BLOCKED, "foreground_window_present": BLOCKED,
              "current_session_nonzero": BLOCKED, "active_console_session_matches": BLOCKED,
              "token_elevated": BLOCKED, "token_integrity": BLOCKED,
              "current_token_admin": BLOCKED, "product_token_guard": BLOCKED}
    try:
        adapter._default_desktop()
        result["default_input_desktop"] = True
    except Exception:
        result["default_input_desktop"] = False
    try:
        result["foreground_window_present"] = bool(adapter._Foreground())
    except Exception:
        pass
    try:
        session = W.DWORD()
        session_get = checks._ProcessSession
        active_console = native.bind(native.k, "WTSGetActiveConsoleSessionId", W.DWORD)
        if session_get(os.getpid(), C.byref(session)):
            result["current_session_nonzero"] = session.value != 0
            result["active_console_session_matches"] = active_console() == session.value
    except Exception:
        pass
    token = None
    try:
        token = checks._token(checks._GetCurrentProcess())
        data = checks._token_data(token, 20)  # TokenElevation
        if len(data) == C.sizeof(W.DWORD):
            result["token_elevated"] = bool(C.cast(data, C.POINTER(W.DWORD)).contents.value)
        integrity = checks._token_data(token, 25)  # TokenIntegrityLevel
        sid = checks._sid(integrity)
        count = checks._GetSidCount(sid).contents.value
        if count:
            level = checks._GetSidAuthority(sid, count - 1).contents.value
            result["token_integrity"] = (
                "low-or-below" if level < 0x2000 else "medium" if level == 0x2000 else "above-medium")
    except Exception:
        pass
    finally:
        if token:
            checks._CloseHandle(token)
    try:
        shell = C.WinDLL("shell32", use_last_error=True)
        is_admin = native.bind(shell, "IsUserAnAdmin", W.BOOL)
        result["current_token_admin"] = bool(is_admin())
    except Exception:
        pass
    try:
        checks._check_token(checks._GetCurrentProcess())
        result["product_token_guard"] = "verified-compatible"
    except Exception:
        result["product_token_guard"] = "BLOCKED: unchanged product guard rejected current token"
    return result


def notepad_package(checks):
    result = {"system_launcher_present": BLOCKED,
              "modern_package_registered_current_user": BLOCKED}
    try:
        directory = checks._system_directory()
        result["system_launcher_present"] = os.path.isfile(ntpath.join(directory, "notepad.exe"))
        powershell = ntpath.join(directory, "WindowsPowerShell", "v1.0", "powershell.exe")
        # Exact current-user package only. Never enumerate package files or
        # return names, versions, locations, identities, or command output.
        command = ("$ErrorActionPreference = 'Stop'; "
                   "$p = @(Get-AppxPackage -Name Microsoft.WindowsNotepad | "
                   "Where-Object { $_.PackageFamilyName -eq 'Microsoft.WindowsNotepad_8wekyb3d8bbwe' }); "
                   "if ($p.Count -eq 1) { 'registered' } elseif ($p.Count -eq 0) { 'absent' } else { 'ambiguous' }")
        completed = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
            executable=powershell, shell=False, capture_output=True, text=True, timeout=12)
        status = completed.stdout.strip()
        if completed.returncode == 0 and status in {"registered", "absent", "ambiguous"}:
            result["modern_package_registered_current_user"] = status
        else:
            result["modern_package_registered_current_user"] = "BLOCKED: package query unavailable"
    except Exception:
        pass
    return result


def audio_capabilities():
    result = {"binding": "BLOCKED: sounddevice not importable",
              "input_endpoints": BLOCKED, "output_endpoints": BLOCKED,
              "default_pcm16_mono_16000_input": BLOCKED,
              "default_pcm16_mono_24000_output": BLOCKED,
              "native_stream_test": "NOT_RUN: metadata only; no recording or playback"}
    try:
        import sounddevice as sd
        result["binding"] = "imported"
    except Exception:
        return result
    try:
        devices = list(sd.query_devices())
        result["input_endpoints"] = sum(item["max_input_channels"] > 0 for item in devices)
        result["output_endpoints"] = sum(item["max_output_channels"] > 0 for item in devices)
    except Exception:
        return result
    for method, rate, name in ((sd.check_input_settings,16000,"default_pcm16_mono_16000_input"),
                               (sd.check_output_settings,24000,"default_pcm16_mono_24000_output")):
        try:
            method(channels=1, dtype="int16", samplerate=rate)
            result[name] = "settings-supported"
        except Exception:
            result[name] = "BLOCKED: default endpoint or sample format unavailable"
    return result


def report():
    result = {"test_kind": "capability-preflight (metadata only)",
              "environment": "BLOCKED: not an explicit GitHub-hosted Windows runner",
              "actual_native_app_test": "NOT_RUN",
              "gemini_live_provider": "BLOCKED: no authorized credential test",
              "platform": sys.platform, "python_version": platform.python_version()}
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("RUNNER_OS") != "Windows"):
        return result
    result["environment"] = "GitHub-hosted disposable Windows runner"
    version = sys.getwindowsversion()
    result["windows"] = {"major": version.major, "minor": version.minor,
                         "build": version.build, "product_type": version.product_type}
    try:
        from skydive_assist import win32 as native
        from skydive_assist import read_only_window as checks
        from skydive_assist import desktop_native as adapter
    except Exception:
        result["native_probe"] = "BLOCKED: product Win32 bindings unavailable on this runner"
    else:
        result["architecture"] = architecture(native)
        result["desktop"] = token_and_desktop(native, checks, adapter)
        result["notepad"] = notepad_package(checks)
        try:
            result["chrome_fixed_path_present"] = any(os.path.isfile(path) for path in adapter._chrome_paths())
        except Exception:
            result["chrome_fixed_path_present"] = BLOCKED
        result["native_action_candidate"] = ("prerequisites-only; not functional proof"
            if result["desktop"]["default_input_desktop"] is True
            and result["desktop"]["foreground_window_present"] is True
            and result["desktop"]["current_session_nonzero"] is True
            and result["desktop"]["token_elevated"] is False
            and result["desktop"]["token_integrity"] == "medium"
            and result["desktop"]["current_token_admin"] is False
            and result["desktop"]["product_token_guard"] == "verified-compatible"
            else "BLOCKED: normal-integrity interactive prerequisites not verified")
    # Preserve all completed OS evidence even if a PortAudio driver blocks.
    result["audio"] = "BLOCKED: audio metadata probe not completed"
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    outcome = queue.Queue(maxsize=1)
    def audio_worker():
        try:
            outcome.put_nowait(audio_capabilities())
        except Exception:
            pass
    threading.Thread(target=audio_worker, name="preflight-audio-metadata", daemon=True).start()
    try:
        result["audio"] = outcome.get(timeout=10)
    except queue.Empty:
        result["audio"] = "BLOCKED: audio metadata probe timed out"
    return result


if __name__ == "__main__":
    evidence = report()
    encoded = json.dumps(evidence, indent=2, sort_keys=True)
    OUT.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
