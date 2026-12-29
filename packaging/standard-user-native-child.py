"""Exact public source integration tests under a verified synthetic user.

Do not run from a user's machine. The disposable parent must have used the
supported local standard-user credential launch. No privileges/ACL changes,
provider calls, screen sharing, microphone or arbitrary native actions.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import ntpath
import os
from pathlib import Path
import subprocess
import sys
import unittest

OUT = Path("evidence/child-evidence.json")
ALLOWED_OUTPUT = False
RESULT = {"status": "BLOCKED", "synthetic_identity_verified": False,
          "standard_medium_token_verified": False,
          "active_console_default_desktop": False, "foreground_present": False,
          "own_profile_verified": False, "modern_notepad_package_registered": False,
          "tests": {"chrome_search": "NOT_RUN", "chrome_marker": "NOT_RUN",
                    "notepad_native_save": "NOT_RUN"}}


def save():
    OUT.write_text(json.dumps(RESULT, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def verify_identity_profile(native, checks, adapter, root):
    """Verify exact synthetic SID, normal token and actual user's OS profile."""
    expected = os.environ.get("AERO_SYNTHETIC_EXPECTED_SID", "")
    name = os.environ.get("AERO_SYNTHETIC_USER_NAME", "")
    if not expected.startswith("S-1-5-21-") or not name.startswith("AeroCI"):
        return False
    token = checks._token(checks._GetCurrentProcess())
    pointer = C.c_void_p()
    try:
        convert = native.bind(checks._advapi, "ConvertStringSidToSidW", W.BOOL, W.LPCWSTR,
                              C.POINTER(C.c_void_p))
        local_free = native.bind(native.k, "LocalFree", W.HLOCAL, W.HLOCAL)
        if not convert(expected, C.byref(pointer)):
            return False
        user = checks._token_data(token, 1)
        if not checks._EqualSid(checks._sid(user), pointer):
            return False
        RESULT["synthetic_identity_verified"] = True
        checks._check_token(checks._GetCurrentProcess())  # unmodified product guard
        elevation = checks._token_data(token, 20)
        integrity = checks._token_data(token, 25)
        sid = checks._sid(integrity)
        count = checks._GetSidCount(sid).contents.value
        level = checks._GetSidAuthority(sid, count - 1).contents.value
        shell = C.WinDLL("shell32", use_last_error=True)
        is_admin = native.bind(shell, "IsUserAnAdmin", W.BOOL)
        if (len(elevation) != C.sizeof(W.DWORD)
                or C.cast(elevation, C.POINTER(W.DWORD)).contents.value
                or level != 0x2000 or is_admin()):
            return False
        RESULT["standard_medium_token_verified"] = True
        session = W.DWORD()
        get_active = native.bind(native.k, "WTSGetActiveConsoleSessionId", W.DWORD)
        if not checks._ProcessSession(os.getpid(), C.byref(session)) or session.value == 0 or get_active() != session.value:
            return False
        adapter._default_desktop()
        RESULT["active_console_default_desktop"] = True
        RESULT["foreground_present"] = bool(adapter._Foreground())
        if not RESULT["foreground_present"]:
            return False
        # Start-Process may inherit runner profile environment. Never run an
        # app with the administrator's profile. Obtain current token's own
        # profile via documented Win32 API, then scope only this process.
        userenv = C.WinDLL("userenv", use_last_error=True)
        profile_dir = native.bind(userenv, "GetUserProfileDirectoryW", W.BOOL, W.HANDLE,
                                  W.LPWSTR, C.POINTER(W.DWORD))
        buf, length = C.create_unicode_buffer(32768), W.DWORD(32768)
        if not profile_dir(token, buf, C.byref(length)) or not 1 <= length.value <= len(buf):
            return False
        profile = Path(buf.value)
        local = profile / "AppData" / "Local"
        roaming = profile / "AppData" / "Roaming"
        if not profile.is_absolute() or not profile.name.lower().startswith(name.lower()):
            return False
        if not all(path.is_dir() for path in (profile, local, roaming)):
            return False
        temp = root / "temp"
        temp.mkdir(exist_ok=True)
        drive, homepath = ntpath.splitdrive(str(profile))
        os.environ.update(USERPROFILE=str(profile), LOCALAPPDATA=str(local), APPDATA=str(roaming),
                          USERNAME=name, HOMEDRIVE=drive, HOMEPATH=homepath,
                          TEMP=str(temp), TMP=str(temp), HOME=str(profile))
        for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(key, None)
        RESULT["own_profile_verified"] = True
        return True
    finally:
        if pointer:
            local_free(pointer)
        checks._CloseHandle(token)


def modern_notepad_registered(checks):
    ps = ntpath.join(checks._system_directory(), "WindowsPowerShell", "v1.0", "powershell.exe")
    fixed = ("$ErrorActionPreference = 'Stop'; "
             "$p = @(Get-AppxPackage -Name Microsoft.WindowsNotepad | Where-Object "
             "{ $_.PackageFamilyName -eq 'Microsoft.WindowsNotepad_8wekyb3d8bbwe' }); "
             "if ($p.Count -eq 1) { 'registered' }")
    try:
        p = subprocess.run([ps, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", fixed],
                           executable=ps, shell=False, capture_output=True, text=True, timeout=12)
        return p.returncode == 0 and p.stdout.strip() == "registered"
    except Exception:
        return False


def run_test(full_id):
    """Fixed unittest IDs; don't print tracebacks, document or provider text."""
    loaded = unittest.defaultTestLoader.loadTestsFromName(full_id)
    if loaded.countTestCases() != 1:
        return "BLOCKED"
    result = unittest.TestResult()
    loaded.run(result)
    if result.errors:
        return "ERROR"
    if result.failures or result.unexpectedSuccesses:
        return "FAIL"
    if result.skipped:
        return "SKIP"
    if result.testsRun == 1 and result.wasSuccessful():
        return "PASS"
    return "BLOCKED"


def manifest_matches(root):
    """Fixed parent-created manifest, protected by read-only root ACL."""
    try:
        path = root / "parent-manifest.json"
        if path.is_symlink() or not path.is_file() or not 1 <= path.stat().st_size <= 2048:
            return False
        raw = path.read_bytes()
        if len(raw) > 2048:
            return False
        manifest = json.loads(raw.decode("utf-8-sig"))
        return manifest == {
            "repository": "The-Creator-Of-Tech/SKYDIVE",
            "branch": "refs/heads/windows-standard-user-native-preflight-20261229",
            "source_commit": "e0c972e5c87ead94a52354160d9cde88f41da03a",
            "expected_sid": os.environ.get("AERO_SYNTHETIC_EXPECTED_SID", ""),
            "synthetic_name": os.environ.get("AERO_SYNTHETIC_USER_NAME", ""),
        }
    except Exception:
        return False


def main():
    global ALLOWED_OUTPUT
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("RUNNER_OS") != "Windows" or os.environ.get("RUNNER_ARCH") != "X64"
            or os.environ.get("GITHUB_REPOSITORY") != "The-Creator-Of-Tech/SKYDIVE"
            or os.environ.get("GITHUB_REF") != "refs/heads/windows-standard-user-native-preflight-20261229"):
        return
    root = Path(os.environ.get("AERO_SYNTHETIC_ROOT", ""))
    if not root.is_absolute() or root != Path.cwd() or not root.name.startswith("AeroStandardCI-"):
        return
    if not manifest_matches(root):
        return
    ALLOWED_OUTPUT = True
    save()
    # Load only exact copied public source and dedicated dependencies.
    sys.path.insert(0, str(root))
    sys.path.insert(1, str(root / "deps"))
    from skydive_assist import win32 as native
    from skydive_assist import read_only_window as checks
    from skydive_assist import desktop_native as adapter
    if not verify_identity_profile(native, checks, adapter, root):
        return
    RESULT["status"] = "PREREQUISITES_VERIFIED"
    RESULT["modern_notepad_package_registered"] = modern_notepad_registered(checks)
    save()
    os.environ["AERO_TEST_DESKTOP_NATIVE"] = "1"
    tests = (
        ("chrome_search", "tests.test_desktop_native.NativeDesktopTests.test_real_chrome_public_search"),
        ("chrome_marker", "tests.test_desktop_guide.NativeGuideTest.test_actual_chrome_marker_styles_position_focus_and_cancel"),
        ("notepad_native_save", "tests.test_desktop_native.NativeDesktopTests.test_real_notepad_literal_draft_and_native_save_as"),
    )
    for key, test_id in tests:
        # Verify fresh input desktop and unchanged standard token before every
        # test; the native test itself checks exact selected foreground.
        try:
            checks._check_token(checks._GetCurrentProcess())
            adapter._default_desktop()
            if not adapter._Foreground():
                raise RuntimeError
        except Exception:
            RESULT["tests"][key] = "BLOCKED"
            break
        if key == "notepad_native_save" and not RESULT["modern_notepad_package_registered"]:
            RESULT["tests"][key] = "SKIP"
        elif key.startswith("chrome_") and not any(os.path.isfile(path) for path in adapter._chrome_paths()):
            RESULT["tests"][key] = "SKIP"
        else:
            RESULT["tests"][key] = run_test(test_id)
        save()
    RESULT["status"] = "TESTS_COMPLETE"


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Fixed blocked result, never raw tracebacks/paths/content.
        pass
    finally:
        if ALLOWED_OUTPUT:
            save()
