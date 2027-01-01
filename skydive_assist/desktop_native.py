"""Native selected Windows Chrome and modern Notepad task adapters.

No unchecked desktop automation. Each operation is a bounded semantic action
on the exact reviewed foreground application, using UI Automation and guarded
Win32 input. Chrome only supports a user-authorized public Google search from
an isolated one-tab about:blank window. Notepad supports a single fresh blank
editor, literal text, and its actual native Save As dialog to the approved new
local .txt path. All captures target the selected application's client surface.
If an installed app, UIA provider or graphics capture is incompatible, reject.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import io
import ntpath
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import tempfile
import sys
import threading
import time
from urllib.parse import urlencode

from . import win32 as native
from .input_provenance import tagged_key_input, tagged_mouse_input
from . import read_only_window as checks
from .desktop_broker import (DesktopIdentity, DesktopFrame, DesktopAffordance, DesktopAction,
                             _valid_public_search_url, _normalize_newlines)
from .document_workflow import _selected_path, _parent_snapshot, _verify_saved_bytes
from .notes import validate_note
from .session import Rejected

_NOTEPAD_FAMILY = "Microsoft.WindowsNotepad_8wekyb3d8bbwe"
_NOTEPAD_AUMID = _NOTEPAD_FAMILY + "!App"
_CHROME_CLASS = "Chrome_WidgetWin_1"
_NOTEPAD_CLASSES = {"Notepad", "WinUIDesktopWin32WindowClass"}
# Modern English Notepad reports the unmodified status in its tab UIA name.
# Exact names only; never accept arbitrary titles or an unsaved/modified status.
_FRESH_NOTEPAD_TAB_NAMES = frozenset({"Untitled", "Untitled - Notepad", "New Tab", "Untitled. Unmodified."})
_NATIVE_SLOT = threading.Lock()
_MAX_OPERATION = 30.0
_ISOLATED_CHROME = {}  # only direct, explicitly launched synthetic-profile Popen handles
_TRUSTED_CHROME = {}
_ISOLATED_EDGE = {}  # separate engine/PID/profile identity; never fallback to a personal instance
_TRUSTED_EDGE = {}


@dataclass(frozen=True)
class DesktopWindow:
    application: str
    hwnd: int
    pid: int
    creation_time: int
    executable: str
    window_class: str
    package: str = ""
    browser_engine: str = ""

    def __post_init__(self):
        if self.application == "chrome" and self.browser_engine == "":
            object.__setattr__(self, "browser_engine", "chrome")

    @property
    def label(self):
        name = ("Microsoft Edge" if self.browser_engine == "edge" else "Google Chrome") if self.application == "chrome" else "Microsoft Notepad"
        return f"{name} (PID {self.pid})"


@dataclass(frozen=True)
class _Observation:
    geometry: tuple[int, int, int, int]
    tab_id: tuple[int, ...]
    edit_id: tuple[int, ...]
    edit_bounds: tuple[int, int, int, int]
    text: str = ""
    url: str = ""
    settled: bool = False
    document_bounds: tuple[int, int, int, int] | None = None
    save_bounds: tuple[int, int, int, int] | None = None
    save_id: tuple[int, ...] | None = None

    @property
    def digest(self):
        return sha256(repr(self).encode("utf-8")).hexdigest()


def _search_url(query):
    if not isinstance(query, str) or not 1 <= len(query) <= 256 or not query.isprintable() or not query.strip():
        raise Rejected("Use a bounded explicitly approved public search query.")
    return "https://www.google.com/search?" + urlencode({"q": query})


def _notepad_text(value):
    if not isinstance(value, str):
        raise Rejected("Notepad text readback was unavailable.")
    return validate_note(_normalize_newlines(value))


def _new_path(value):
    path = _selected_path(value)
    try:
        path.lstat()
    except FileNotFoundError:
        return path, _parent_snapshot(path)
    except OSError:
        raise Rejected("The requested output's absence could not be verified.") from None
    raise Rejected("Save As requires a new file; the selected path already exists.")


def _verify_actual_save(path, text, parents):
    """Verify native Notepad output; never create, modify or export it here."""
    canonical = _normalize_newlines(text)
    candidates = (canonical.encode("utf-8"), canonical.replace("\n", "\r\n").encode("utf-8"))
    try:
        size = path.lstat().st_size
    except OSError:
        raise Rejected("The native Save As output is not available for verification.") from None
    expected = next((item for item in candidates if len(item) == size), None)
    if expected is None:
        raise Rejected("Native Notepad saved unexpected bytes or encoding; output was not verified.")
    digest, _ = _verify_saved_bytes(path, expected, parents)
    return digest


if sys.platform == "win32":
    _PackageFamily = native.bind(native.k, "GetPackageFamilyName", W.LONG, W.HANDLE, C.POINTER(W.UINT), W.LPWSTR)
    _PackageFull = native.bind(native.k, "GetPackageFullName", W.LONG, W.HANDLE, C.POINTER(W.UINT), W.LPWSTR)
    _AppId = native.bind(native.k, "GetApplicationUserModelId", W.LONG, W.HANDLE, C.POINTER(W.UINT), W.LPWSTR)
    _PackagePath = native.bind(native.k, "GetPackagePathByFullName", W.LONG, W.LPCWSTR, C.POINTER(W.UINT), W.LPWSTR)
    _Foreground = native.bind(native.u, "GetForegroundWindow", native.HWND)
    _Ancestor = native.bind(native.u, "GetAncestor", native.HWND, native.HWND, W.UINT)
    _ClientToScreen = native.bind(native.u, "ClientToScreen", W.BOOL, native.HWND, C.POINTER(W.POINT))
    _WindowFromPoint = native.bind(native.u, "WindowFromPoint", native.HWND, W.POINT)
    _GetCursorPos = native.bind(native.u, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
    _SystemMetrics = native.bind(native.u, "GetSystemMetrics", C.c_int, C.c_int)
    _KeyState = native.bind(native.u, "GetAsyncKeyState", W.SHORT, C.c_int)
    _OpenInputDesktop = native.bind(native.u, "OpenInputDesktop", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    _CloseDesktop = native.bind(native.u, "CloseDesktop", W.BOOL, W.HANDLE)
    _UserObjectInfo = native.bind(native.u, "GetUserObjectInformationW", W.BOOL, W.HANDLE, C.c_int,
                                  C.c_void_p, W.DWORD, C.POINTER(W.DWORD))

    class _GUIThreadInfo(C.Structure):
        _fields_ = [("cbSize", W.DWORD), ("flags", W.DWORD),
                    ("hwndActive", native.HWND), ("hwndFocus", native.HWND),
                    ("hwndCapture", native.HWND), ("hwndMenuOwner", native.HWND),
                    ("hwndMoveSize", native.HWND), ("hwndCaret", native.HWND),
                    ("rcCaret", W.RECT)]

    _GetGUIThreadInfo = native.bind(native.u, "GetGUIThreadInfo", W.BOOL, W.DWORD,
                                    C.POINTER(_GUIThreadInfo))
    _GetDlgCtrlID = native.bind(native.u, "GetDlgCtrlID", C.c_int, native.HWND)
    _GetWindowLong = native.bind(native.u, "GetWindowLongW", W.LONG, native.HWND, C.c_int)

    class _Mouse(C.Structure):
        _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD),
                    ("time", W.DWORD), ("extra", C.c_size_t)]

    class _Keyboard(C.Structure):
        _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                    ("time", W.DWORD), ("extra", C.c_size_t)]

    class _Hardware(C.Structure):
        _fields_ = [("message", W.DWORD), ("param_l", W.WORD), ("param_h", W.WORD)]

    class _InputUnion(C.Union):
        _fields_ = [("mouse", _Mouse), ("keyboard", _Keyboard), ("hardware", _Hardware)]

    class _Input(C.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("kind", W.DWORD), ("u", _InputUnion)]

    _SendInput = native.bind(native.u, "SendInput", W.UINT, W.UINT, C.POINTER(_Input), C.c_int)

    class _GUID(C.Structure):
        _fields_ = [("data1", W.DWORD), ("data2", W.WORD), ("data3", W.WORD), ("data4", C.c_ubyte * 8)]

    class _TrustFile(C.Structure):
        _fields_ = [("size", W.DWORD), ("path", W.LPCWSTR), ("handle", W.HANDLE), ("subject", C.c_void_p)]

    class _TrustData(C.Structure):
        _fields_ = [("size", W.DWORD), ("policy", C.c_void_p), ("sip", C.c_void_p),
                    ("ui", W.DWORD), ("revocation", W.DWORD), ("choice", W.DWORD),
                    ("file", C.POINTER(_TrustFile)), ("action", W.DWORD), ("state", W.HANDLE),
                    ("url", W.LPCWSTR), ("flags", W.DWORD), ("context", W.DWORD), ("signature", C.c_void_p)]

    class _ProviderCert(C.Structure):
        _fields_ = [("size", W.DWORD), ("cert", C.c_void_p)]  # first signer-chain entry only

    class _ProviderSigner(C.Structure):
        _fields_ = [("size", W.DWORD), ("time", W.FILETIME), ("count", W.DWORD),
                    ("chain", C.POINTER(_ProviderCert))]  # leading documented fields only

    _trust = C.WinDLL("wintrust", use_last_error=True)
    _crypt = C.WinDLL("crypt32", use_last_error=True)
    _WinVerifyTrust = native.bind(_trust, "WinVerifyTrust", W.LONG, W.HWND,
                                  C.POINTER(_GUID), C.POINTER(_TrustData))
    _TrustProvider = native.bind(_trust, "WTHelperProvDataFromStateData", C.c_void_p, W.HANDLE)
    _TrustSigner = native.bind(_trust, "WTHelperGetProvSignerFromChain", C.POINTER(_ProviderSigner),
                                C.c_void_p, W.DWORD, W.BOOL, W.DWORD)
    _CertName = native.bind(_crypt, "CertGetNameStringW", W.DWORD, C.c_void_p, W.DWORD,
                             W.DWORD, C.c_void_p, W.LPWSTR, W.DWORD)


def _verify_browser_signature(path, *, name, allowed_signers, cache):
    """Windows Authenticode verification plus actual exact signer, no prompts."""
    try:
        info = os.stat(path)
        key = (ntpath.normcase(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    except OSError:
        raise Rejected(name+" executable file identity could not be established.") from None
    if key in cache:
        return
    action = _GUID(0x00AAC56B, 0xCD44, 0x11D0, (C.c_ubyte * 8)(0x8C, 0xC2, 0, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
    file = _TrustFile(C.sizeof(_TrustFile), path, None, None)
    data = _TrustData()
    data.size = C.sizeof(data)
    data.ui, data.choice, data.action = 2, 1, 1  # WTD_UI_NONE, FILE, VERIFY
    data.file = C.pointer(file)
    data.flags = 0x1000  # cache-only URL retrieval, no network trust requests
    try:
        if _WinVerifyTrust(None, C.byref(action), C.byref(data)) != 0 or not data.state:
            raise Rejected(name+" executable signature could not be verified.")
        provider = _TrustProvider(data.state)
        signer = _TrustSigner(provider, 0, False, 0) if provider else None
        if not signer or not signer.contents.count or not signer.contents.chain:
            raise Rejected(name+" executable signer could not be verified.")
        cert = signer.contents.chain[0].cert
        signer_name = C.create_unicode_buffer(256)
        length = _CertName(cert, 4, 0, None, signer_name, len(signer_name)) if cert else 0
        if not 1 < length <= len(signer_name) or signer_name.value not in allowed_signers:
            raise Rejected(name+" executable does not have the expected publisher signer.")
        cache.clear()  # one bounded cached verified file identity per engine
        cache[key] = True
    finally:
        if data.state:
            data.action = 2  # CLOSE trust provider state
            _WinVerifyTrust(None, C.byref(action), C.byref(data))


def _verify_google_signature(path):
    return _verify_browser_signature(path,name="Chrome",allowed_signers={"Google LLC","Google Inc"},cache=_TRUSTED_CHROME)


def _verify_microsoft_signature(path):
    return _verify_browser_signature(path,name="Edge",allowed_signers={"Microsoft Corporation"},cache=_TRUSTED_EDGE)


def _chrome_paths():
    roots = (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             os.environ.get("ProgramW6432"), os.environ.get("LOCALAPPDATA"))
    return {ntpath.normcase(ntpath.normpath(ntpath.join(root, "Google", "Chrome", "Application", "chrome.exe")))
            for root in roots if root and ntpath.isabs(root)}


def _edge_paths():
    # Stable installed Edge only. Never WebView2, Beta/Dev, PATH discovery,
    # registry command strings, downloads or a caller-provided executable.
    roots=(os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)"),os.environ.get("ProgramW6432"),os.environ.get("LOCALAPPDATA"))
    return {ntpath.normcase(ntpath.normpath(ntpath.join(root,"Microsoft","Edge","Application","msedge.exe")))
            for root in roots if root and ntpath.isabs(root)}


def _check_edge_policy():
    """Edge policy can override --user-data-dir. Do not launch managed Edge.

    Inspect only policy-key counts, not user profile contents or policy values.
    Both Windows registry views must be accessible/absent. This deliberately
    refuses configured policy rather than guessing effective isolation.
    """
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive,r"SOFTWARE\Policies\Microsoft\Edge",0,winreg.KEY_READ|view) as key:
                    subkeys,values,_=winreg.QueryInfoKey(key)
                    if subkeys or values:
                        raise Rejected("EDGE-PROFILE-POLICY: Managed Edge policy may override isolation. No browser launched.")
            except FileNotFoundError:
                continue
            except OSError:
                raise Rejected("EDGE-PROFILE-POLICY: Edge policy state could not be verified. No browser launched.") from None


def _edge_profile_key(profile):
    """Identity of the exact newly created local directory; no profile read."""
    import stat
    info=os.lstat(profile)
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise Rejected("EDGE-PROFILE: Exact isolated directory is not an ordinary non-reparse directory.")
    return info.st_dev,info.st_ino


def _edge_profile_materialized(profile,key):
    """Require proof of fresh profile artifacts inside our pinned directory.

    Only inspect metadata of the generated temporary directory; never read
    preference contents, cookies, records or an existing user profile.
    """
    import stat
    try:
        if _edge_profile_key(profile)!=key:return False
        default=os.lstat(os.path.join(profile,"Default"))
        if not stat.S_ISDIR(default.st_mode) or getattr(default,"st_file_attributes",0)&0x400:return False
        for relative in ("Local State",os.path.join("Default","Preferences")):
            info=os.lstat(os.path.join(profile,relative))
            if not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400 or info.st_size<=0:return False
        return _edge_profile_key(profile)==key
    except (OSError,Rejected):return False


def _edge_blank_title(title):
    # Only exact ordinary blank startup labels; never a restored page title.
    brand=("Microsoft Edge","Microsoft\u200b Edge")
    return any(title in {name,"about:blank - "+name,"Untitled - "+name,
                         "about:blank - Personal - "+name,"about:blank - Profile 1 - "+name} for name in brand)


def _process_path(pid):
    handle = checks._OpenProcess(0x1000, False, pid)
    if not handle:
        raise Rejected("Selected application process could not be inspected.")
    try:
        buf, length = C.create_unicode_buffer(32768), W.DWORD(32768)
        if not checks._QueryImage(handle, 0, buf, C.byref(length)) or not 1 <= length.value < len(buf):
            raise Rejected("Application executable path could not be inspected.")
        return buf.value
    finally:
        checks._CloseHandle(handle)


def _package_string(function, first, size=512):
    buf, length = C.create_unicode_buffer(size), W.UINT(size)
    if function(first, C.byref(length), buf) != 0 or not 1 <= length.value <= size:
        raise Rejected("Modern Notepad package identity could not be verified.")
    return buf.value


def _notepad_package(pid, executable):
    handle = checks._OpenProcess(0x1000, False, pid)
    if not handle:
        raise Rejected("Modern Notepad package process could not be inspected.")
    try:
        if (_package_string(_PackageFamily, handle).casefold() != _NOTEPAD_FAMILY.casefold()
                or _package_string(_AppId, handle).casefold() != _NOTEPAD_AUMID.casefold()):
            raise Rejected("Only Microsoft packaged Notepad is supported.")
        package = _package_string(_PackageFull, handle)
        root = _package_string(_PackagePath, package, 32768)
        # The package has shipped both direct and Notepad/ nested executable
        # layouts. Exact OS package identity and executable name are required.
        expected = {ntpath.normcase(ntpath.normpath(ntpath.join(root, relative)))
                    for relative in ("Notepad.exe", r"Notepad\Notepad.exe")}
        if (not ntpath.isabs(root) or ntpath.normcase(ntpath.normpath(executable)) not in expected):
            raise Rejected("Notepad executable does not match its verified package.")
        return package
    finally:
        checks._CloseHandle(handle)


def _default_desktop():
    desktop = _OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS only
    if not desktop:
        raise Rejected("Secure or inaccessible input desktop is not supported.")
    try:
        name, needed = C.create_unicode_buffer(128), W.DWORD()
        if (not _UserObjectInfo(desktop, 2, name, C.sizeof(name), C.byref(needed))
                or name.value != "Default"):
            raise Rejected("Only the ordinary user input desktop is supported.")
    finally:
        _CloseDesktop(desktop)


def _title(hwnd):
    name = C.create_unicode_buffer(512)
    length = checks._GetWindowText(hwnd, name, len(name))
    if not length or length >= len(name) - 1:
        raise Rejected("Selected application title could not be established.")
    return name.value


def _window_ordinary(hwnd):
    if (not native.IsWindow(hwnd) or not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd)
            or not checks._IsEnabled(hwnd) or checks._IsHung(hwnd) or checks._GetWindow(hwnd, 4)
            or _Ancestor(hwnd, 2) != hwnd):
        raise Rejected("Select an ordinary visible, responsive, unowned application window.")
    cloaked = W.DWORD()
    if checks._DwmAttribute(hwnd, 14, C.byref(cloaked), C.sizeof(cloaked)) != 0 or cloaked.value:
        raise Rejected("Selected application visibility could not be verified.")


def _describe(hwnd, app=None, initial=True):
    _window_ordinary(hwnd)
    cls, pid = checks._class(hwnd), checks._owner_pid(hwnd)
    if not pid or cls not in ({_CHROME_CLASS} | _NOTEPAD_CLASSES):
        raise Rejected("Unknown or unsupported desktop application.")
    package = "";browser_engine=""
    if cls == _CHROME_CLASS:
        # Reject unrelated Chromium windows before inspecting executable or
        # title metadata. An Edge launch can never inherit a Chrome grant.
        chrome_owned=_ISOLATED_CHROME.get(pid);edge_owned=_ISOLATED_EDGE.get(pid)
        if (chrome_owned is None)==(edge_owned is None):
            raise Rejected("Launch a fresh isolated browser from the assistant before selecting it.")
        browser_engine="edge" if edge_owned is not None else "chrome"
        owned=edge_owned if browser_engine=="edge" else chrome_owned
        if owned[0].poll() is not None:
            raise Rejected("Exact isolated browser process is no longer running.")
        executable = _process_path(pid)
        paths=_edge_paths() if browser_engine=="edge" else _chrome_paths()
        if ntpath.normcase(ntpath.normpath(executable)) not in paths:
            raise Rejected("Window does not belong to its selected installed browser engine.")
        # A manually opened about:blank window can expose an existing profile
        # or account toolbar. Only a direct browser we explicitly launched
        # with a new isolated profile is eligible for this provider task.
        if browser_engine=="edge":
            _check_edge_policy()
            if not _edge_profile_materialized(owned[2],owned[3]):
                raise Rejected("EDGE-PROFILE: Exact fresh isolated Edge profile has not materialized; no page captured.")
            _verify_microsoft_signature(executable)
        else:_verify_google_signature(executable)
        kind = "chrome"
    else:
        executable = _process_path(pid)
        package = _notepad_package(pid, executable)
        kind = "notepad"
    if app is not None and kind != app:
        raise Rejected("Application identity changed.")
    creation, verified = checks._process_metadata(pid, executable)
    if kind == "chrome" and creation < owned[1]:
        raise Rejected("Browser did not belong to the fresh isolated launch.")
    if initial:
        title = _title(hwnd)
        if kind == "chrome" and browser_engine=="edge" and not _edge_blank_title(title):
            raise Rejected("Start with a dedicated single-tab about:blank Edge window.")
        if kind == "chrome" and browser_engine=="chrome" and title not in {"about:blank - Google Chrome", "Untitled - Google Chrome", "Google Chrome"}:
            raise Rejected("Start with a dedicated single-tab about:blank Chrome window.")
        if kind == "notepad" and title not in {"Untitled - Notepad", "Notepad"}:
            raise Rejected("Start with a new untitled blank Notepad window.")
    return DesktopWindow(kind, hwnd, pid, creation, verified, cls, package,browser_engine)


def list_desktop_windows():
    """Metadata-only list; never capture or read existing app document text."""
    if sys.platform != "win32":
        return ()
    result = []
    for hwnd, _ in checks._visible_roots():
        if checks._class(hwnd) not in ({_CHROME_CLASS} | _NOTEPAD_CLASSES):
            continue
        try:
            result.append(_describe(hwnd))
        except Rejected:
            continue
    return tuple(result)


def _owned_chrome_candidates(pid):
    """Return only exact directly launched PID's eligible descriptors and fixed diagnostics.

    Never log window titles, contents, executable paths, or unrelated process metadata.
    Rejection reasons originate only in static identity/window validation messages.
    """
    candidates, reasons = [], set()
    roots = [hwnd for hwnd, owner_pid in checks._visible_roots() if owner_pid == pid]
    if not roots:
        return (), ("No visible root window belongs to the fresh Chrome process.",)
    for hwnd in roots:
        if checks._class(hwnd) != _CHROME_CLASS:
            reasons.add("Fresh Chrome process has a visible unsupported window class.")
            continue
        try:
            candidates.append(_describe(hwnd, app="chrome"))
        except Rejected as exc:
            reasons.add(str(exc))
    if len(candidates) > 1:
        reasons.add("Multiple eligible Chrome windows belong to the fresh process.")
    return tuple(candidates), tuple(sorted(reasons))


def _owned_edge_candidates(pid):
    """Exact isolated direct Edge PID and one ordinary root only."""
    roots=[hwnd for hwnd,owner_pid in checks._visible_roots() if owner_pid==pid]
    if len(roots)!=1:
        return (), ("Fresh Edge process does not own exactly one visible root window.",)
    hwnd=roots[0]
    if checks._class(hwnd)!=_CHROME_CLASS:
        return (), ("Fresh Edge root has an unsupported window class.",)
    try:
        candidate=_describe(hwnd,app="chrome")
        if candidate.browser_engine!="edge":raise Rejected("Fresh Edge browser engine identity changed.")
        return (candidate,),()
    except Rejected as exc:return (),(str(exc),)


def native_operation_pending():
    """A timed-out native worker may still be unwinding; do not restart it."""
    return _NATIVE_SLOT.locked()


def _root_snapshot():
    """Bounded HWND/PID metadata only, including invisible pre-existing roots."""
    roots = []
    @checks._ENUM
    def collect(hwnd, _):
        if len(roots) >= 4096:
            return False
        pid = checks._owner_pid(hwnd)
        if pid:
            roots.append((hwnd, pid))
        return True
    if not checks._EnumWindows(collect, 0):
        raise Rejected("Prior window identities could not be safely inventoried.")
    return frozenset(roots)


def _new_notepad_candidate(before, started, reasons=None):
    """Never inspect a prior HWND's title, UIA tree or text."""
    previous_handles = {hwnd for hwnd, _ in before}
    candidates = []
    for hwnd, pid in checks._visible_roots():
        if hwnd in previous_handles or checks._class(hwnd) not in _NOTEPAD_CLASSES:
            continue
        try:
            item = _describe(hwnd, app="notepad")
        except Rejected as exc:
            if reasons is not None:
                reasons.add(str(exc))
            continue
        if item.pid == pid and item.creation_time >= started:
            candidates.append(item)
        elif reasons is not None:
            reasons.add("New Notepad window did not belong to a newly created verified process.")
    if len(candidates) > 1:
        raise Rejected("Multiple new Notepad windows appeared. Manually select a fresh blank window.")
    return candidates[0] if candidates else None


def _prove_new_notepad_blank(descriptor, cancel):
    """Prove emptiness by lengths/endpoints, never retrieve prior text or screenshot."""
    def work(uia, module, cancelled):
        def check():
            if cancelled():
                raise Rejected("Notepad launch stopped; any opened window remains detached.")
            _default_desktop()
            if (_Foreground() != descriptor.hwnd
                    or _describe(descriptor.hwnd, app="notepad") != descriptor):
                raise Rejected("New Notepad identity or foreground changed; select manually.")
        check()
        hwnd, pid = descriptor.hwnd, descriptor.pid
        geometry = _geometry(hwnd)
        root = _root(uia, hwnd, pid)
        # Count all tab controls before looking for editor metadata.
        tabs = _elements(uia, root, 30003, 50019, 16)
        if (len(tabs) != 1 or tabs[0].CurrentProcessId != pid
                or tabs[0].CurrentIsOffscreen or tabs[0].CurrentName not in _FRESH_NOTEPAD_TAB_NAMES):
            raise Rejected("Notepad restored tabs or is not a fresh untitled window; open a new blank window manually.")
        _element_safe(tabs[0], pid)
        tab_id = _runtime(tabs[0])
        editor, _, handle = _notepad_editor_candidates(uia, root, geometry, pid, hwnd)
        check()
        with _native_stage("NP-LAUNCH-BLANK", "Notepad blank document verification failed."):
            if handle is not None and _verified_editor_handle(editor, pid, hwnd) == handle:
                # Native metadata length only, not actual content.
                blank = native.send(handle, 0x000E) == 0
            else:
                document = _text_pattern(editor, module).DocumentRange
                blank = document.CompareEndpoints(0, document, 1) == 0
        check()
        tabs = _elements(uia, _root(uia, hwnd, pid), 30003, 50019, 16)
        if (not blank or len(tabs) != 1 or _runtime(tabs[0]) != tab_id
                or tabs[0].CurrentName not in _FRESH_NOTEPAD_TAB_NAMES):
            raise Rejected("New blank document could not be proved without reading restored contents; open a fresh window manually.")
        check()
        return descriptor
    return _run_uia(work, cancel)


def _launch_notepad(cancel, require_launch):
    """Explicit launch via fixed Windows system launcher, never arbitrary shell."""
    before = _root_snapshot()
    executable = ntpath.join(checks._system_directory(), "notepad.exe")
    if not os.path.isfile(executable):
        raise Rejected("Windows Notepad system launcher is unavailable; open Notepad manually.")
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP",
                                      "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES",
                                      "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
                                      "ALLUSERSPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN"}}
    require_launch()
    _default_desktop()
    started = time.time_ns() // 100 + 116444736000000000
    require_launch()
    try:
        # Modern launcher can exit after activating its packaged app. Do not
        # assume its PID is the editor PID, or terminate any launched app.
        subprocess.Popen([executable], executable=executable, shell=False,
                         cwd=ntpath.dirname(executable), env=environment,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise Rejected("Notepad could not be launched. Open a fresh window manually.") from None
    deadline = time.monotonic() + 12
    reasons = set()
    while time.monotonic() < deadline:
        require_launch()
        descriptor = _new_notepad_candidate(before, started, reasons)
        if descriptor is not None:
            require_launch()
            if _Foreground() != descriptor.hwnd:
                raise Rejected("New Notepad did not become foreground; inspect and select it manually.")
            verified = _prove_new_notepad_blank(descriptor, cancel)
            require_launch()
            # A second restored window can appear while verifying the first.
            # Do not attach unless the inventory is still uniquely this window.
            if _new_notepad_candidate(before, started, reasons) != verified:
                raise Rejected("New Notepad window inventory changed; select a fresh blank window manually.")
            require_launch()
            return verified
        time.sleep(.12)
    detail = " ".join(sorted(reasons)[:4]) or "No new compatible Notepad root window was found."
    raise Rejected("NP-LAUNCH: " + detail + " Open a new blank window manually; no existing document was read or edited.")


def launch_fresh_app(app, cancel=None):
    """Explicit UI action only; known fresh Chrome/Edge or verified blank Notepad.

    No model-selected executable/flags or prior document content are accepted.
    Notepad may restore tabs; unsupported/ambiguous launches require manual
    new-window selection. A launched app remains open. Chrome's temporary
    profile is never deleted while it may be in use.
    """
    def require_launch():
        if cancel is not None and cancel.is_set():
            raise Rejected("Application launch stopped; any already opened window remains detached.")

    require_launch()
    native.ensure_windows()
    if app not in {"chrome", "edge", "notepad"}:
        raise Rejected("Only explicit isolated Chrome/Edge or fresh blank Notepad launch is supported.")
    _default_desktop()
    if app == "notepad":
        return _launch_notepad(cancel, require_launch)
    engine=app;brand="Edge" if engine=="edge" else "Chrome"
    # Direct Popen inherits the caller's token. We never lower privileges
    # or manipulate security boundaries to force native eligibility.
    # Reject an ineligible elevated caller before starting an isolated
    # browser/profile rather than leaving an unusable child after timeout.
    # Child token/session/path are still independently checked afterwards.
    try:
        checks._check_token(checks._GetCurrentProcess())
    except Rejected:
        raise Rejected(brand.upper()+"-LAUNCH-TOKEN: Start the assistant as the ordinary Windows user. "
                       "Direct isolated "+brand+" launch cannot inherit an elevated or unsupported token.") from None
    require_launch()
    if engine=="edge":_check_edge_policy()
    candidates = [candidate for candidate in sorted(_edge_paths() if engine=="edge" else _chrome_paths()) if os.path.isfile(candidate)]
    if not candidates:
        raise Rejected("An ordinary installed "+("Microsoft Edge" if engine=="edge" else "Google Chrome")+" executable was not found.")
    executable = candidates[0]
    (_verify_microsoft_signature if engine=="edge" else _verify_google_signature)(executable)
    require_launch()
    profile = tempfile.mkdtemp(prefix="aero-isolated-"+engine+"-")
    profile = str(Path(profile).resolve(strict=True))
    profile_key=None
    if engine=="edge":
        if not re.fullmatch(r"[A-Za-z]:",ntpath.splitdrive(profile)[0]) or not ntpath.isabs(profile):
            raise Rejected("EDGE-PROFILE: Temporary profile is not on an ordinary local Windows drive.")
        profile_key=_edge_profile_key(profile)
        try:
            if any(Path(profile).iterdir()):raise Rejected("EDGE-PROFILE: New isolated profile directory is not empty.")
        except OSError:raise Rejected("EDGE-PROFILE: New isolated profile directory could not be verified.") from None
    started = time.time_ns() // 100 + 116444736000000000  # Windows FILETIME ticks
    # No account synchronization or extension from the user's real profile.
    # Deliberately retain this temporary directory if a handoff is uncertain;
    # never delete a profile that a live external process might be using.
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP",
                                      "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES",
                                      "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
                                      "ALLUSERSPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN"}}
    require_launch()
    if engine=="edge":_check_edge_policy()
    try:
        proc = subprocess.Popen([executable, "--user-data-dir="+profile, "--no-first-run",
                                 "--no-default-browser-check", "--disable-sync", "--disable-extensions",
                                 "--disable-background-networking", "about:blank"], executable=executable,
                                shell=False, cwd=ntpath.dirname(executable), env=environment,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise Rejected("Could not start the isolated "+brand+" browser.") from None
    isolated=_ISOLATED_EDGE if engine=="edge" else _ISOLATED_CHROME
    isolated[proc.pid]=(proc,started,profile,profile_key) if engine=="edge" else (proc,started,profile)
    deadline = time.monotonic() + 12
    diagnostics = ()
    while time.monotonic() < deadline:
        require_launch()
        if proc.poll() is not None:
            isolated.pop(proc.pid, None)
            raise Rejected(brand+" used a launcher handoff; a fresh isolated instance could not be proven.")
        candidates, diagnostics = (_owned_edge_candidates if engine=="edge" else _owned_chrome_candidates)(proc.pid)
        if len(candidates) == 1:
            require_launch()
            return candidates[0]
        time.sleep(0.12)
    require_launch()
    # The direct Popen handle is still live. Verify token/session/executable
    # even if the process opened no visible root; this distinguishes hosted
    # elevation/session blockers from ordinary unsupported Chrome UI.
    try:
        checks._process_metadata(proc.pid, executable)
    except Rejected as exc:
        diagnostics = tuple(sorted(set(diagnostics + (str(exc),))))
    detail = " ".join(diagnostics[:5]) or "No unique eligible root window was found."
    raise Rejected("Isolated "+brand+" did not expose a verified blank window. "
                   + detail + " Inspect or close it manually.")


def _uia_module():
    try:
        from comtypes.gen import UIAutomationClient as module
    except ImportError:
        from comtypes.client import GetModule
        module = GetModule(ntpath.join(checks._system_directory(), "UIAutomationCore.dll"))
    return module


def _uia_point(module, x, y):
    """Construct the exact by-value POINT declared by generated IUIAutomation.

    comtypes may reuse ctypes.wintypes or declare a local POINT. Use the
    actual generated interface signature, not an assumed module alias.
    Validate the documented Windows ABI before any COM hit-test dispatch.
    """
    with _native_stage("DESKTOP-UIA-POINT-ABI", "UI Automation POINT signature is incompatible."):
        specs = [spec for spec in module.IUIAutomation._methods_
                 if spec.name == "ElementFromPoint"]
        if len(specs) != 1 or len(specs[0].argtypes) != 2:
            raise Rejected("UI Automation POINT signature is unavailable.")
        typ = specs[0].argtypes[0]
        if not issubclass(typ, C.Structure) or C.sizeof(typ) != 8:
            raise Rejected("UI Automation POINT must be an eight-byte structure.")
        fields = typ._fields_
        if (len(fields) != 2 or any(len(field) != 2 for field in fields)
                or [field[0] for field in fields] != ["x", "y"]
                or typ.x.offset != 0 or typ.y.offset != 4
                or any(C.sizeof(field[1]) != 4 or type(field[1](-1).value) is not int
                       or field[1](-1).value != -1 for field in fields)):
            raise Rejected("UI Automation POINT layout is not signed Windows LONG x/y.")
        if any(type(value) is not int or not -2**31 <= value < 2**31 for value in (x,y)):
            raise Rejected("UI Automation POINT coordinate is outside the native range.")
        return typ(x,y)


def _uia_element_from_point(uia, module, x, y):
    point = _uia_point(module, x, y)
    with _native_stage("DESKTOP-UIA-POINT-HIT", "UI Automation point hit test failed."):
        return uia.ElementFromPoint(point)


def _run_uia(operation, external_cancel=None, on_timeout=None):
    try:
        import comtypes
        from comtypes.client import CreateObject
    except ImportError:
        raise Rejected("Windows UI Automation dependency is not installed.") from None
    if not _NATIVE_SLOT.acquire(blocking=False):
        raise Rejected("Another native desktop operation is still completing.")
    local_cancel, result = threading.Event(), queue.Queue(maxsize=1)

    def cancelled():
        return local_cancel.is_set() or (external_cancel is not None and external_cancel.is_set())

    def worker():
        initialized, uia = False, None
        outcome = (False, "Native application operation did not complete.")
        try:
            comtypes.CoInitializeEx(0)
            initialized = True
            module = _uia_module()
            uia = CreateObject(module.CUIAutomation, interface=module.IUIAutomation)
            outcome = (True, operation(uia, module, cancelled))
        except Rejected as exc:
            outcome = (False, str(exc))
        except Exception:
            outcome = (False, "Windows UI Automation or native application verification failed. Inspect the selected app before retrying.")
        finally:
            try:
                uia = None
                if initialized:
                    comtypes.CoUninitialize()
            finally:
                _NATIVE_SLOT.release()
                result.put_nowait(outcome)

    try:
        threading.Thread(target=worker, daemon=True).start()
    except BaseException:
        _NATIVE_SLOT.release()
        raise
    deadline = time.monotonic() + _MAX_OPERATION
    while True:
        if cancelled() or time.monotonic() >= deadline:
            local_cancel.set()
            if on_timeout:
                on_timeout()
            raise Rejected("Native action cancelled or timed out; detached. Already-issued input may have occurred; inspect the app.")
        try:
            ok, value = result.get(timeout=0.05)
            break
        except queue.Empty:
            pass
    if not ok:
        raise Rejected(value)
    return value


def _runtime(element):
    value = tuple(element.GetRuntimeId())
    if not 1 <= len(value) <= 32 or any(type(item) is not int for item in value):
        raise Rejected("UI Automation runtime identity is not valid.")
    return value


def _elements(uia, root, property_id, value, limit=64):
    condition = uia.CreatePropertyCondition(property_id, value)
    items = root.FindAll(4, condition)  # only descendants of selected app/dialog
    if not 0 <= items.Length <= limit:
        raise Rejected("UI Automation controls are ambiguous or outside the supported bound.")
    return [items.GetElement(i) for i in range(items.Length)]


def _visible_elements(uia, root, control_type, pid, limit=64):
    return [item for item in _elements(uia, root, 30003, control_type, limit)
            if item.CurrentProcessId == pid and not item.CurrentIsOffscreen]


def _element_safe(element, pid):
    if (element.CurrentProcessId != pid or element.CurrentIsOffscreen or not element.CurrentIsEnabled
            or element.CurrentIsPassword):
        raise Rejected("Selected UI Automation control is not an enabled non-password control in the app.")


def _value(element, module):
    pattern = element.GetCurrentPattern(10002).QueryInterface(module.IUIAutomationValuePattern)
    if pattern.CurrentIsReadOnly:
        raise Rejected("Selected text field is read-only.")
    return pattern


def _text_pattern(element, module):
    return element.GetCurrentPattern(10014).QueryInterface(module.IUIAutomationTextPattern)


@contextmanager
def _native_stage(code, message):
    """Fixed diagnostic stage; never disclose unknown COM/provider payloads."""
    try:
        yield
    except Rejected as exc:
        # Internal Rejected reasons are deliberately fixed, sanitized text.
        if str(exc).startswith(("NP-", "DESKTOP-")):
            raise
        raise Rejected(code + ": " + str(exc)) from None
    except Exception:
        raise Rejected(code + ": " + message) from None


def _verified_editor_handle(element, pid, root_hwnd):
    """Exact native child identity; never accept an unrelated HWND."""
    handle = element.CurrentNativeWindowHandle
    if (handle and native.IsWindow(handle) and checks._owner_pid(handle) == pid
            and _Ancestor(handle, 2) == root_hwnd
            and (checks._class(handle) or "").casefold() in
                {"edit", "richeditd2dpt", "richedit50w", "richedit20w"}):
        return handle
    return None


def _save_filename_handle(field, pid, modal):
    """Only the verified native common-dialog filename Edit (control 1001)."""
    _element_safe(field, pid)
    handle = field.CurrentNativeWindowHandle
    if (field.CurrentAutomationId != "1001" or not handle or not native.IsWindow(handle)
            or checks._owner_pid(handle) != pid or _Ancestor(handle, 2) != modal
            or (checks._class(handle) or "").casefold() != "edit"
            or _GetDlgCtrlID(handle) != 1001 or not native.IsWindowVisible(handle)
            or not checks._IsEnabled(handle)):
        raise Rejected("NP-SAVE-FILE: Native filename Edit identity is unavailable.")
    return handle


def _save_filename_text(handle):
    """Independent, bounded Win32 control readback; never trust a UIA echo."""
    length = native.send(handle, 0x000E)  # WM_GETTEXTLENGTH
    if not 0 <= length <= 512:
        raise Rejected("NP-SAVE-FILE: Native filename length is unavailable or unsupported.")
    buf = C.create_unicode_buffer(length + 1)
    copied = native.send(handle, 0x000D, length + 1, C.cast(buf, C.c_void_p).value)
    value = buf.value
    if copied != length or len(value.encode("utf-16-le")) // 2 != length:
        raise Rejected("NP-SAVE-FILE: Native filename readback was incomplete.")
    return value


def _save_filename_selection(handle):
    # EM_GETSEL returns start/end in UTF-16 units packed in the low 32 bits.
    # No pointer into the foreign process and no mutation.
    value = native.send(handle, 0x00B0)
    if not 0 <= value < 0xFFFFFFFF:
        raise Rejected("NP-SAVE-FILE: Native filename selection is unavailable.")
    return value & 0xffff, (value >> 16) & 0xffff


def _save_native_focus(modal, pid):
    info = _GUIThreadInfo()
    info.cbSize = C.sizeof(info)
    if not _GetGUIThreadInfo(0, C.byref(info)) or info.hwndActive != modal:
        raise Rejected("NP-SAVE-FILE: Native Save As foreground focus is unavailable.")
    focus = info.hwndFocus
    if (not focus or focus == modal or not native.IsWindow(focus) or checks._owner_pid(focus) != pid
            or _Ancestor(focus, 2) != modal or not native.IsWindowVisible(focus)
            or not checks._IsEnabled(focus) or _Foreground() != modal):
        raise Rejected("NP-SAVE-FILE: Focus is not an enabled control of the selected Save As modal.")
    return focus


def _editor_readback(element, module, pid, root_hwnd):
    """Read only the unique selected document, not arbitrary UIA controls.

    Exact verified native Edit/RichEdit is a legitimate independent readback
    even if this Windows UIA provider lacks TextPattern. If both interfaces
    respond, require agreement (allowing only corroborated terminal newline).
    """
    with _native_stage("NP-EDITOR-READ", "Notepad text readback failed."):
        handle = _verified_editor_handle(element, pid, root_hwnd)
        observed = None
        try:
            raw = _text_pattern(element, module).DocumentRange.GetText(8002)
        except Exception:
            if handle is None:
                raise Rejected("Selected editor has no usable TextPattern or verified native Edit handle.") from None
        else:
            if not isinstance(raw, str):
                raise Rejected("Notepad TextPattern returned invalid data.")
            observed = _normalize_newlines(raw)
        direct = None
        if handle is not None:
            direct = _notepad_text(native.WorkspaceTarget._text(handle))
        elif element.GetCurrentPropertyValue(30043):
            direct = _notepad_text(_value(element, module).CurrentValue)
        if direct is not None:
            if observed is not None and observed not in {direct, direct + "\n"}:
                raise Rejected("Notepad native and UI Automation text readback disagree.")
            return direct
        if observed is None:
            raise Rejected("Notepad document text could not be verified.")
        return _notepad_text(observed)


def _notepad_editor_candidates(uia, root, geometry, pid, hwnd):
    """Find metadata-only candidates, without reading contents of ambiguity.

    Multiple distinct runtime identities remain ambiguous, even when one
    is a native control. Do not read text from several potential editors.
    """
    candidates = {}
    visible = unsafe = geometry_rejected = 0
    with _native_stage("NP-EDITOR-ENUM", "Notepad editor enumeration failed."):
        for kind in (50004, 50030):
            for item in _visible_elements(uia, root, kind, pid, 32):
                visible += 1
                try:
                    _element_safe(item, pid)
                    runtime = _runtime(item)
                except Exception:
                    unsafe += 1
                    continue
                try:
                    rect = _bounds(item, geometry)
                    l, t, r, b = rect
                    if r-l < 120 or b-t < 60 or (r-l)*(b-t) < geometry[2]*geometry[3]//5:
                        geometry_rejected += 1
                        continue
                    handle = _verified_editor_handle(item, pid, hwnd)
                    candidates[runtime] = (item, rect, handle)
                except Exception:
                    geometry_rejected += 1
                    continue
    if len(candidates) != 1:
        if not candidates:
            raise Rejected("NP-EDITOR-FIND: No verified large editor control was found "
                           f"(visible candidates {visible}, unsafe {unsafe}, geometry rejected {geometry_rejected}).")
        raise Rejected("NP-EDITOR-AMBIGUOUS: Multiple editor candidates; no document text was read.")
    return next(iter(candidates.values()))


def _geometry(hwnd):
    rect, point = W.RECT(), W.POINT(0, 0)
    if not native.GetClientRect(hwnd, C.byref(rect)) or not _ClientToScreen(hwnd, C.byref(point)):
        raise Rejected("Selected application client geometry could not be verified.")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if not 1 <= width <= 3840 or not 1 <= height <= 2160 or width * height > 8_400_000:
        raise Rejected("Selected application dimensions exceed the supported capture bound.")
    return point.x, point.y, width, height


def _bounds(element, geometry):
    rect = element.CurrentBoundingRectangle
    x, y, width, height = geometry
    out = (int(rect.left) - x, int(rect.top) - y, int(rect.right) - x, int(rect.bottom) - y)
    l, t, r, b = out
    if not 0 <= l < r <= width or not 0 <= t < b <= height:
        raise Rejected("UI Automation element bounds are outside the selected application client.")
    return out


def _root(uia, hwnd, pid):
    root = uia.ElementFromHandle(hwnd)
    if root.CurrentProcessId != pid or root.CurrentNativeWindowHandle != hwnd:
        raise Rejected("UI Automation root is not the selected native window.")
    for item in _elements(uia, root, 30019, True, 16):  # IsPassword
        if not item.CurrentIsOffscreen:
            raise Rejected("A visible password control is present; desktop task stopped.")
    return root


def _capture_png(hwnd, geometry, required_ink_regions, *, chromium_full_content=False):
    """App-only PrintWindow; never BitBlt an arbitrary desktop rectangle."""
    from PIL import Image
    _, _, width, height = geometry
    hdc = native.GetDC(hwnd)
    mem = bitmap = old = None
    if not hdc:
        raise Rejected("Selected application client surface is unavailable.")
    try:
        mem = native.CreateCompatibleDC(hdc)
        bitmap = native.CreateCompatibleBitmap(hdc, width, height)
        if not mem or not bitmap:
            raise Rejected("Unable to allocate selected application image.")
        old = native.SelectObject(mem, bitmap)
        # Chromium DirectComposition windows may render blank with
        # PW_CLIENTONLY alone. Its own Windows snapshot implementation uses
        # PW_CLIENTONLY | PW_RENDERFULLCONTENT on current Windows. Only the
        # independently verified isolated Chromium adapters opt in; the
        # client geometry, ink tests and surrounding identity checks remain.
        flags = 3 if chromium_full_content is True else 1
        if not old or not native.PrintWindow(hwnd, mem, flags):
            raise Rejected("App-only PrintWindow capture is unsupported for this application.")
        native.SelectObject(mem, old)
        old = None
        info = native.BIH(C.sizeof(native.BIH), width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
        buffer = C.create_string_buffer(width * height * 4)
        if native.GetDIBits(hdc, bitmap, 0, height, buffer, C.byref(info), 0) != height:
            raise Rejected("Selected application capture could not be read.")
        image = Image.frombytes("RGB", (width, height), buffer.raw, "raw", "BGRX")
        if all(lo == hi for lo, hi in image.getextrema()):
            raise Rejected("Application-only capture is blank; no screenshot was delivered.")
        # Blank editing canvas is acceptable only for the initial empty
        # editor. Once actual text or search results are read back, require
        # corresponding nonblank pixels in those visible regions too.
        if any(all(lo == hi for lo, hi in image.crop(region).getextrema()) for region in required_ink_regions):
            raise Rejected("Application-only image has blank expected content; no screenshot was delivered.")
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        if len(stream.getvalue()) > 4_000_000:
            raise Rejected("App-only capture exceeds the bounded image transfer size.")
        return stream.getvalue()
    finally:
        if old and mem:
            native.SelectObject(mem, old)
        if bitmap:
            native.DeleteObject(bitmap)
        if mem:
            native.DeleteDC(mem)
        native.ReleaseDC(hwnd, hdc)


def _mask_edge_browser_regions(png,geometry,regions):
    """Preserve only the verified omnibox and approved public document pixels.

    Browser chrome can include account avatars or other identity information,
    even when a fresh isolated profile has been launched. Keep frame geometry
    unchanged for native affordance coordinates, but never retain those pixels.
    """
    from PIL import Image
    try:
        _,_,width,height=geometry
        with Image.open(io.BytesIO(png)) as original:
            if original.size!=(width,height) or original.format!="PNG":raise ValueError
            if not regions:raise ValueError
            masked=Image.new("RGB",(width,height),(0,0,0))
            for rect in regions:
                if (len(rect)!=4 or any(type(v) is not int for v in rect)
                        or not (0<=rect[0]<rect[2]<=width and 0<=rect[1]<rect[3]<=height)):raise ValueError
                masked.paste(original.crop(rect).convert("RGB"),rect[:2])
            output=io.BytesIO();masked.save(output,"PNG")
            if len(output.getvalue())>4_000_000:raise ValueError
            return output.getvalue()
    except Exception:raise Rejected("EDGE-CAPTURE: Public browser region redaction failed; no frame delivered.") from None


def _modifiers_released():
    if any(_KeyState(key) & 0x8000 for key in (0x01, 0x02, 0x04, 0x10, 0x11, 0x12, 0x5B, 0x5C)):
        raise Rejected("Release mouse buttons and modifier keys before the scoped action.")


def _keyboard(vk=0, scan=0, flags=0):
    return tagged_key_input(_Input, _Keyboard, vk, scan, flags)


def _absolute_point(x, y, desktop):
    """Use pixel centers within the current virtual desktop, including negative origins."""
    left, top, width, height = desktop
    if not (0 < width <= 65536 and 0 < height <= 65536 and
            left <= x < left + width and top <= y < top + height):
        raise Rejected("Selected point is outside the supported virtual desktop.")
    return ((2 * (x-left) + 1)*65536//(2*width),
            (2 * (y-top) + 1)*65536//(2*height))


def _mouse(flags, dx=0, dy=0):
    return tagged_mouse_input(_Input, _Mouse, flags, dx, dy)


class DesktopTarget:
    """One explicit external application. Close only detaches."""

    def __init__(self, descriptor):
        native.ensure_windows()
        if type(descriptor) is not DesktopWindow or descriptor not in list_desktop_windows():
            raise Rejected("Choose a current supported blank Chrome or Notepad window.")
        self.descriptor = descriptor
        self.identity = DesktopIdentity(descriptor.application, descriptor.hwnd, descriptor.pid,
                                        descriptor.creation_time, descriptor.executable, secrets.token_hex(16),descriptor.browser_engine)
        self._closed = False
        self._last_frame = None
        self._tab_id = None
        self._initial = True
        self._expected_text = ""
        self._expected_query = None
        self._saved_path = ""
        self._saved_sha256 = ""
        self._saved_parents = None
        self._held = []  # only a partially inserted input sequence may populate this
        self._input_lock = threading.RLock()

    def _window(self):
        if self._closed:
            raise Rejected("Selected desktop target is detached.")
        _default_desktop()
        current = _describe(self.identity.hwnd, self.identity.app, initial=False)
        if current != self.descriptor:
            raise Rejected("Selected app process, executable or window identity changed.")
        if any(hwnd != current.hwnd and (checks._GetWindow(hwnd, 4) == current.hwnd or _Ancestor(hwnd, 3) == current.hwnd)
               for hwnd, _ in checks._visible_roots()):
            raise Rejected("Unexpected app menu/dialog is open; inspect it manually.")
        return current.hwnd

    def _require_running(self, cancelled):
        if self._closed or cancelled():
            raise Rejected("Desktop action stopped.")

    def _require_foreground(self):
        if _Foreground() != self.identity.hwnd:
            raise Rejected("Selected application lost foreground focus; task stopped.")
        return self._window()

    def _tab(self, uia, root):
        if self.identity.app == "notepad":
            with _native_stage("NP-TAB", "Notepad tab identity could not be read."):
                tabs = _elements(uia, root, 30003, 50019, 16)
                if len(tabs) != 1:
                    raise Rejected("Use exactly one fresh Notepad tab; restored or hidden other tabs are excluded.")
                _element_safe(tabs[0], self.identity.pid)
        elif self.identity.browser_engine=="edge":
            # The Edge launch must not expose another (including hidden) tab.
            tabs=_elements(uia,root,30003,50019,16)
        else:
            tabs = _visible_elements(uia, root, 50019, self.identity.pid, 16)
        if len(tabs) != 1:
            raise Rejected("Use exactly one fresh tab in the selected application.")
        tab = tabs[0]
        _element_safe(tab, self.identity.pid)
        identity = _runtime(tab)
        if self._tab_id is not None and identity != self._tab_id:
            raise Rejected("The selected application tab identity changed.")
        return tab, identity

    def _browser_address_fields(self,uia,root):
        fields=[item for item in _visible_elements(uia,root,50004,self.identity.pid)
                if item.CurrentName=="Address and search bar"]
        if self.identity.browser_engine!="edge":return fields
        # Do not let a web document mimic the Edge address bar. The actual
        # selected omnibox must be under a visible native toolbar, outside
        # every document, in the exact selected root's known parent chain.
        result=[]
        for item in fields:
            try:
                walker=uia.RawViewWalker;current=item;seen=set();toolbar=False
                root_id=_runtime(root)
                for _ in range(32):
                    current=walker.GetParentElement(current)
                    if not current or current.CurrentProcessId!=self.identity.pid:break
                    ident=_runtime(current)
                    if ident in seen:break
                    seen.add(ident)
                    kind=current.CurrentControlType
                    if kind==50030:break
                    if kind==50021 and not current.CurrentIsOffscreen and current.CurrentIsEnabled:toolbar=True
                    if ident==root_id:
                        if toolbar:result.append(item)
                        break
            except Exception:continue
        return result

    def _chrome_state(self, uia, module, root, geometry, tab_id, *, allow_navigation=False):
        fields = self._browser_address_fields(uia,root)
        if len(fields) != 1:
            raise Rejected("Chrome address and search bar is unavailable or ambiguous.")
        edit = fields[0]
        _element_safe(edit, self.identity.pid)
        value = _value(edit, module)
        url = value.CurrentValue
        if not isinstance(url, str) or len(url) > 8192:
            raise Rejected("Chrome address could not be verified.")
        if self._expected_query is None and not allow_navigation and url != "about:blank":
            raise Rejected("Begin only from an isolated one-tab about:blank Chrome window.")
        settled = self._expected_query is not None and _valid_public_search_url(url, self._expected_query)
        if self._expected_query is not None and not settled and not allow_navigation:
            raise Rejected("Chrome did not remain on the approved public search URL.")
        document = None
        if settled:
            # Browser content is untrusted. Require an actual accessible
            # rendered search document, and never invoke any page control.
            docs = [item for item in _elements(uia, root, 30003, 50030, 16)
                    if not item.CurrentIsOffscreen and item.CurrentName.endswith(" - Google Search")]
            if len(docs) != 1:
                settled = False
            else:
                if self.identity.browser_engine=="edge":
                    from .public_browser import _accessible_value
                    if _accessible_value(docs[0],module,lambda value:type(value) is str and value==url)!=url:
                        raise Rejected("Edge loaded document URL did not match the approved address; no frame delivered.")
                document = _bounds(docs[0], geometry)
        return _Observation(geometry, tab_id, _runtime(edit), _bounds(edit, geometry),
                            url=url, settled=settled, document_bounds=document), edit

    def _notepad_state(self, uia, module, root, geometry, tab_id, *, allow_changed=False):
        edit, rect, _ = _notepad_editor_candidates(uia, root, geometry, self.identity.pid, self.identity.hwnd)
        text = _editor_readback(edit, module, self.identity.pid, self.identity.hwnd)
        # Do not expose manually changed or restored document content to the
        # caller. An unexpected value invalidates the selected task.
        if not allow_changed and text != self._expected_text:
            raise Rejected("NP-EDITOR-STATE: Notepad is not the fresh blank or last approved document; no capture was delivered.")
        file_menu = []
        for kind in (50011, 50000):  # MenuItem or Button, live UIA accessibility
            file_menu.extend(item for item in _visible_elements(uia, root, kind, self.identity.pid, 64)
                             if item.CurrentName == "File")
        menus = {_runtime(item): item for item in file_menu}
        if len(menus) != 1:
            raise Rejected("NP-FILE-MENU: A unique visible Notepad File menu was not found.")
        menu_id, menu = next(iter(menus.items()))
        _element_safe(menu, self.identity.pid)
        return _Observation(geometry, tab_id, _runtime(edit), rect, text=text,
                            save_bounds=_bounds(menu, geometry), save_id=menu_id), edit

    def _observe(self, uia, module, *, allow_changed=False, allow_navigation=False):
        hwnd = self._require_foreground()
        geometry = _geometry(hwnd)
        root = _root(uia, hwnd, self.identity.pid)
        tab, tab_id = self._tab(uia, root)
        if self.identity.app == "chrome":
            observation, edit = self._chrome_state(uia, module, root, geometry, tab_id,
                                                   allow_navigation=allow_navigation)
        else:
            if self._initial and tab.CurrentName not in _FRESH_NOTEPAD_TAB_NAMES:
                raise Rejected("NP-TAB: Notepad must be a fresh untitled single-tab editor.")
            observation, edit = self._notepad_state(uia, module, root, geometry, tab_id,
                                                    allow_changed=allow_changed)
        if self._require_foreground() != hwnd or _geometry(hwnd) != geometry:
            raise Rejected("Selected application identity or geometry changed during observation.")
        return observation, edit, tab

    def capture(self):
        self._last_frame = None

        def work(uia, module, cancelled):
            before, _, _ = self._observe(uia, module)
            self._require_running(cancelled)
            ink = []
            if self.identity.app == "chrome":
                ink.append(before.edit_bounds)
                if before.settled and before.document_bounds:
                    ink.append(before.document_bounds)
            elif before.text:
                ink.append(before.edit_bounds)
            self._require_foreground()
            with _native_stage("DESKTOP-CAPTURE", "Selected application PNG capture failed."):
                png = _capture_png(self.identity.hwnd, before.geometry, tuple(ink),
                                   chromium_full_content=self.identity.browser_engine in ("chrome", "edge"))
                if self.identity.browser_engine=="edge":
                    png=_mask_edge_browser_regions(png,before.geometry,tuple(ink))
            after, _, _ = self._observe(uia, module)
            if before != after:
                raise Rejected("Selected application state changed during capture.")
            self._require_running(cancelled)
            self._tab_id = after.tab_id
            if self.identity.app == "chrome":
                affordances = [DesktopAffordance("chrome_address", after.edit_bounds, after.url)]
                if after.settled and after.document_bounds:
                    affordances.append(DesktopAffordance("chrome_results", after.document_bounds))
            else:
                affordances = [DesktopAffordance("notepad_edit", after.edit_bounds, after.text),
                               DesktopAffordance("notepad_save", after.save_bounds, "File menu (Save As)")]
                if self._saved_path:
                    if _verify_actual_save(Path(self._saved_path), after.text, self._saved_parents) != self._saved_sha256:
                        raise Rejected("Previously verified native output changed.")
            self._require_foreground()
            return DesktopFrame(self.identity, secrets.token_hex(16), time.monotonic(), after.digest, png,
                                after.geometry[2], after.geometry[3], tuple(affordances), after.settled or bool(self._saved_path),
                                after.text, after.url, self._saved_path, self._saved_sha256)

        frame = _run_uia(work, on_timeout=self.close)
        if self._closed:
            raise Rejected("Desktop target was detached.")
        self._require_foreground()
        self._last_frame = frame
        return frame

    def _focused(self, uia, edit, expected_hwnd, expected_pid):
        if _Foreground() != expected_hwnd:
            raise Rejected("Selected application lost foreground focus.")
        focus = uia.GetFocusedElement()
        _element_safe(focus, expected_pid)
        if _runtime(focus) != _runtime(edit) or not focus.CurrentHasKeyboardFocus:
            raise Rejected("The exact selected non-password editor does not have keyboard focus.")

    def _hit_target(self, uia, module, edit, region, geometry, expected_hwnd, expected_pid):
        l, t, r, b = region
        x, y = geometry[0] + (l+r)//2, geometry[1] + (t+b)//2
        point = W.POINT(x, y)
        hwnd = _WindowFromPoint(point)
        if not hwnd or _Ancestor(hwnd, 2) != expected_hwnd or _Foreground() != expected_hwnd:
            raise Rejected("Selected control is covered or belongs to a different foreground window.")
        hit = _uia_element_from_point(uia, module, x, y)
        for _ in range(12):
            if not hit or hit.CurrentProcessId != expected_pid or hit.CurrentIsPassword:
                raise Rejected("Selected control hit test crossed the approved non-password app.")
            if _runtime(hit) == _runtime(edit):
                return x, y
            hit = uia.RawViewWalker.GetParentElement(hit)
        raise Rejected("Selected point does not hit the verified application control.")

    def _send(self, events, cancelled, guard):
        """Insert one bounded sequence only after exact scope/focus checks.

        SendInput is a global stream; there is no atomic HWND targeting. Do
        not claim race-free behavior. Perform fresh guard and cancellation
        checks immediately before every short sequence, and never use general
        modifiers, text shortcuts, or coordinates from a model.
        """
        with self._input_lock:
            self._require_running(cancelled)
            guard()
            self._require_running(cancelled)
            array = (_Input * len(events))(*events)
            inserted = _SendInput(len(events), array, C.sizeof(_Input))
            if inserted != len(events):
                # Paired sequences are complete on success. On a partial
                # insertion, release only the down events inserted by us.
                held = []
                for event in events[:inserted]:
                    if event.kind == 1:
                        key = (event.keyboard.vk, event.keyboard.scan, event.keyboard.flags & 4)
                        if event.keyboard.flags & 2:
                            held = [item for item in held if item[0] != key]
                        else:
                            held.append((key, _keyboard(key[0], key[1], key[2] | 2)))
                    elif event.mouse.flags == 2:
                        held.append((("mouse",), _mouse(4)))
                    elif event.mouse.flags == 4:
                        held = [item for item in held if item[0] != ("mouse",)]
                self._held = [item[1] for item in reversed(held)]
                self.release_inputs()
                raise Rejected("Windows inserted only part of the scoped input; inspect the application.")

    def _focus_editor(self, uia, module, edit, observation, cancelled):
        hwnd, pid = self.identity.hwnd, self.identity.pid
        try:
            self._focused(uia, edit, hwnd, pid)
            return
        except Rejected:
            pass
        self._require_running(cancelled)
        _modifiers_released()
        x, y = self._hit_target(uia, module, edit, observation.edit_bounds, observation.geometry, hwnd, pid)
        def virtual_desktop():
            return tuple(_SystemMetrics(metric) for metric in (76, 77, 78, 79))

        desktop = virtual_desktop()
        dx, dy = _absolute_point(x, y, desktop)

        def move_guard():
            self._require_foreground()
            if _geometry(hwnd) != observation.geometry or virtual_desktop() != desktop:
                raise Rejected("Selected control or virtual desktop geometry changed before movement.")
            if self._hit_target(uia, module, edit, observation.edit_bounds, observation.geometry, hwnd, pid) != (x, y):
                raise Rejected("Selected control hit target changed before movement.")
            _modifiers_released()

        # Injected absolute virtual-desktop motion, distinguishable from
        # other input by Windows low-level injected flag + local provenance tag.
        self._send([_mouse(0x0001 | 0x4000 | 0x8000, dx, dy)], cancelled, move_guard)

        def guard():
            self._require_foreground()
            if _geometry(hwnd) != observation.geometry:
                raise Rejected("Selected control geometry changed before click.")
            if self._hit_target(uia, module, edit, observation.edit_bounds, observation.geometry, hwnd, pid) != (x,y):
                raise Rejected("Selected control hit target changed before click.")
            point = W.POINT()
            if not _GetCursorPos(C.byref(point)) or (point.x, point.y) != (x,y):
                raise Rejected("User moved the pointer; click cancelled.")
            _modifiers_released()
        self._send([_mouse(2), _mouse(4)], cancelled, guard)
        self._focused(uia, edit, hwnd, pid)

    def _guard_edit(self, uia, edit, observation):
        self._window()
        if _geometry(self.identity.hwnd) != observation.geometry:
            raise Rejected("Selected editor geometry changed.")
        self._focused(uia, edit, self.identity.hwnd, self.identity.pid)
        _modifiers_released()

    def _search(self, uia, module, observation, edit, query, cancelled):
        if observation.url != "about:blank" or self._expected_query is not None:
            raise Rejected("Search requires the originally approved fresh about:blank tab.")
        url = _search_url(query)
        self._focus_editor(uia, module, edit, observation, cancelled)
        self._require_running(cancelled)
        self._guard_edit(uia, edit, observation)
        value = _value(edit, module)
        if value.CurrentValue != "about:blank":
            raise Rejected("Chrome address changed before typing.")
        value.SetValue(url)  # exact literal approved Google URL typed via actual omnibox
        if value.CurrentValue != url:
            raise Rejected("Chrome did not read back the exact approved address.")

        def guard():
            self._guard_edit(uia, edit, observation)
            if _value(edit, module).CurrentValue != url:
                raise Rejected("Chrome omnibox changed before submitting search.")
        self._send([_keyboard(0x0D), _keyboard(0x0D, flags=2)], cancelled, guard)
        self._expected_query = query
        limit = time.monotonic() + 12
        while time.monotonic() < limit:
            self._require_running(cancelled)
            if _Foreground() != self.identity.hwnd:
                raise Rejected("Chrome lost foreground after search; inspect it manually.")
            fresh, _, _ = self._observe(uia, module, allow_navigation=True)
            if fresh.settled and _valid_public_search_url(fresh.url, query):
                self._initial = False
                return
            # No further input, redirects to another origin aren't followed.
            if fresh.url not in {"", "about:blank", url} and not _valid_public_search_url(fresh.url, query):
                raise Rejected("Chrome reached an unexpected page or consent/login surface; no further action.")
            time.sleep(0.2)
        raise Rejected("Chrome loaded results were not verified; inspect the browser manually.")

    def _replace_text(self, uia, module, observation, edit, text, cancelled):
        approved = _notepad_text(text)
        if not approved or observation.text or self._expected_text or self._saved_path:
            raise Rejected("Literal draft entry is limited to the fresh blank Notepad editor.")
        self._focus_editor(uia, module, edit, observation, cancelled)
        self._guard_edit(uia, edit, observation)
        # After the first approved edit a modern Notepad tab title may change
        # from Untitled to the first line. The already-bound tab runtime ID and
        # exact document readback, not its mutable title, remain the identity.
        self._initial = False
        # Prefer exact control-local ValuePattern if this version supports it.
        if edit.GetCurrentPropertyValue(30043):  # IsValuePatternAvailable
            self._require_running(cancelled)
            self._guard_edit(uia, edit, observation)
            value = _value(edit, module)
            if _editor_readback(edit, module, self.identity.pid, self.identity.hwnd) != "":
                raise Rejected("Notepad is no longer blank; no replacement sent.")
            self._require_running(cancelled)
            self._require_foreground()
            value.SetValue(approved)
        else:
            # Multi-line Notepad commonly exposes read-only TextPattern. Type
            # literal Unicode in small checked batches to the exact focused
            # blank editor, never clipboard, shell, arbitrary key shortcuts.
            prefix = ""
            for offset in range(0, len(approved), 16):
                chunk = approved[offset:offset+16]
                events = []
                for character in chunk:
                    if character == "\n":
                        events.extend((_keyboard(0x0D), _keyboard(0x0D, flags=2)))
                    else:
                        encoded = character.encode("utf-16-le")
                        for index in range(0, len(encoded), 2):
                            scan = int.from_bytes(encoded[index:index+2], "little")
                            events.extend((_keyboard(scan=scan, flags=4), _keyboard(scan=scan, flags=6)))

                def guard():
                    self._guard_edit(uia, edit, observation)
                    if _editor_readback(edit, module, self.identity.pid, self.identity.hwnd) != prefix:
                        raise Rejected("Notepad text changed during typing; no further input sent.")
                self._send(events, cancelled, guard)
                prefix += chunk
                # Verify the actual native editor after each short sequence.
                deadline = time.monotonic() + 0.8
                while time.monotonic() < deadline:
                    self._require_running(cancelled)
                    self._guard_edit(uia, edit, observation)
                    if _editor_readback(edit, module, self.identity.pid, self.identity.hwnd) == prefix:
                        break
                    time.sleep(0.03)
                else:
                    raise Rejected("Notepad did not verify the typed prefix; no further input sent.")
        fresh, _, _ = self._observe(uia, module, allow_changed=True)
        if fresh.text != approved:
            raise Rejected("Actual Notepad text did not equal the approved literal draft.")
        self._expected_text, self._initial = approved, False

    @staticmethod
    def _save_owned_popup(window, hwnd):
        # GA_ROOTOWNER can differ during a modern common-dialog transition.
        # Direct GW_OWNER is authoritative for eligibility; the ancestor check
        # is retained to detect unexpected nested popups, not to accept them.
        return window != hwnd and (checks._GetWindow(window, 4) == hwnd
                                   or _Ancestor(window, 3) == hwnd)

    def _save_dialog(self, uia, hwnd, *, pending=False, filename_input=False):
        _default_desktop()
        pid = self.identity.pid
        if (hwnd != self.identity.hwnd or not native.IsWindow(hwnd)
                or checks._owner_pid(hwnd) != pid
                or checks._class(hwnd) != self.descriptor.window_class
                or not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd)
                or checks._IsHung(hwnd)):
            raise Rejected("NP-SAVE-DIALOG: Selected Notepad parent identity changed.")
        roots = checks._visible_roots()
        dialogs = [(window, owner_pid) for window, owner_pid in roots
                   if self._save_owned_popup(window, hwnd)]
        foreground = _Foreground()

        def expected(window):
            # No title or UIA access on an unrelated foreground window.
            return (bool(window) and window != hwnd and native.IsWindow(window)
                    and checks._owner_pid(window) == pid
                    and checks._GetWindow(window, 4) == hwnd
                    and _Ancestor(window, 2) == window
                    and checks._class(window) == "#32770"
                    and _title(window) in {"Save As", "Save as"})

        if not dialogs and pending and (foreground == hwnd or expected(foreground)):
            # The expected modal may become foreground just before EnumWindows
            # reports it. Wait without any UIA reads or input, never for an
            # unrelated foreground application.
            return None
        # Direct modal ownership is also evidence of an unexpected nested
        # window even if Windows reports a different GA_ROOTOWNER. Never let
        # that transition remove a descendant from the strict popup check.
        modal_candidates = [pair for pair in dialogs if expected(pair[0])]
        if len(modal_candidates) == 1:
            candidate = modal_candidates[0][0]
            dialogs.extend(pair for pair in roots if pair not in dialogs and pair[0] != candidate
                           and checks._GetWindow(pair[0], 4) == candidate)
        if len(dialogs) != 1:
            # Actual Windows common-dialog filename autocomplete can create
            # one nonforeground owned top-level auxiliary window on Ctrl+A.
            # Accept only the observed exact shape during filename input;
            # never interact with the dropdown or admit it at Save invocation.
            candidates = modal_candidates if filename_input is True and not pending else []
            if len(dialogs) != 2 or len(candidates) != 1:
                raise Rejected("Native Save As dialog is missing or there is an unexpected popup.")
            modal, owner_pid = candidates[0]
            popup, popup_pid = next(pair for pair in dialogs if pair[0] != modal)
            if (owner_pid != pid or popup_pid != pid or foreground != modal
                    or not native.IsWindow(popup) or not native.IsWindowVisible(popup)
                    or native.IsIconic(popup) or checks._IsHung(popup)
                    or checks._owner_pid(popup) != pid or checks._GetWindow(popup, 4) != modal
                    or _Ancestor(popup, 2) != popup or _Ancestor(popup, 3) != hwnd
                    or checks._class(popup) != "Auto-Suggest Dropdown"
                    or _GetWindowLong(popup, -20) != 0x8C):
                raise Rejected("Native Save As dialog has an unexpected popup; no filename input.")
            focus = _save_native_focus(modal, pid)
            if (checks._class(focus) or "").casefold() != "edit" or _GetDlgCtrlID(focus) != 1001:
                raise Rejected("NP-SAVE-FILE: Filename autocomplete appeared outside the verified filename Edit.")
        else:
            modal, owner_pid = dialogs[0]
        if owner_pid != pid or not expected(modal):
            raise Rejected("NP-SAVE-DIALOG: Unexpected or unverified Notepad Save As modal; no save action.")
        if pending and foreground == hwnd:
            # The uniquely identified expected modal has not taken focus yet.
            return None
        if (foreground != modal or not native.IsWindowVisible(modal)
                or not checks._IsEnabled(modal) or native.IsIconic(modal)
                or checks._IsHung(modal) or checks._IsEnabled(hwnd)):
            raise Rejected("NP-SAVE-DIALOG: Unexpected or unverified Notepad Save As modal; no save action.")
        creation, executable = checks._process_metadata(pid, self.descriptor.executable)
        if (creation != self.descriptor.creation_time or executable != self.descriptor.executable
                or _notepad_package(pid, executable) != self.descriptor.package):
            raise Rejected("NP-SAVE-DIALOG: Selected Notepad process identity changed.")
        root = _root(uia, modal, pid)
        if (_Foreground() != modal or checks._GetWindow(modal, 4) != hwnd
                or checks._owner_pid(modal) != pid or checks._IsEnabled(hwnd)):
            raise Rejected("NP-SAVE-DIALOG: Notepad modal identity changed during verification.")
        return modal, root

    def _save_controls(self, uia, modal, field_id=None, button_id=None, *, filename_input=False):
        current_modal, root = self._save_dialog(uia, self.identity.hwnd, filename_input=filename_input)
        if current_modal != modal:
            raise Rejected("NP-SAVE-FILE: Native Save As dialog identity changed.")
        fields = [item for item in _visible_elements(uia, root, 50004, self.identity.pid)
                  if item.CurrentName in {"File name", "File name:"}]
        buttons = [item for item in _visible_elements(uia, root, 50000, self.identity.pid)
                   if item.CurrentName == "Save"]
        if len(fields) != 1 or len(buttons) != 1:
            raise Rejected("NP-SAVE-FIELDS: Native Save As filename or Save button is unavailable or ambiguous.")
        field, button = fields[0], buttons[0]
        _element_safe(button, self.identity.pid)
        if (button.CurrentAutomationId != "1"
                or field_id is not None and _runtime(field) != field_id
                or button_id is not None and _runtime(button) != button_id):
            raise Rejected("NP-SAVE-FILE: Native Save As controls changed.")
        return field, button, _save_filename_handle(field, self.identity.pid, modal)

    def _commit_save_filename(self, uia, modal, field_id, button_id, handle, approved, cancelled):
        if not approved or len(approved.encode("utf-16-le")) // 2 > 512 or not approved.isprintable():
            raise Rejected("NP-SAVE-FILE: Approved filename is outside the supported local path bound.")

        def state():
            self._require_running(cancelled)
            field, _, current = self._save_controls(uia, modal, field_id, button_id, filename_input=True)
            if current != handle or _save_native_focus(modal, self.identity.pid) != handle:
                raise Rejected("NP-SAVE-FILE: Exact native filename edit lost keyboard focus.")
            self._focused(uia, field, modal, self.identity.pid)
            _modifiers_released()
            return _save_filename_text(handle), _save_filename_selection(handle)

        initial, _ = state()
        initial_length = len(initial.encode("utf-16-le")) // 2
        def select_guard():
            if state()[0] != initial:
                raise Rejected("NP-SAVE-FILE: Filename changed before selection.")
        self._send([_keyboard(0x11), _keyboard(0x41), _keyboard(0x41, flags=2), _keyboard(0x11, flags=2)],
                   cancelled, select_guard)
        expected = (initial, (0, initial_length))
        deadline = time.monotonic() + .8
        while time.monotonic() < deadline:
            if state() == expected:
                break
            time.sleep(.03)
        else:
            raise Rejected("NP-SAVE-FILE: Full native filename selection was not verified.")

        prefix = ""
        for offset in range(0, len(approved), 16):
            chunk = approved[offset:offset+16]
            events = []
            encoded = chunk.encode("utf-16-le")
            for index in range(0, len(encoded), 2):
                scan = int.from_bytes(encoded[index:index+2], "little")
                events.extend((_keyboard(scan=scan, flags=4), _keyboard(scan=scan, flags=6)))
            def type_guard():
                if state() != expected:
                    raise Rejected("NP-SAVE-FILE: Filename or selection changed; no further input sent.")
            self._send(events, cancelled, type_guard)
            prefix += chunk
            units = len(prefix.encode("utf-16-le")) // 2
            expected = (prefix, (units, units))
            deadline = time.monotonic() + .8
            while time.monotonic() < deadline:
                if state() == expected:
                    break
                time.sleep(.03)
            else:
                raise Rejected("NP-SAVE-FILE: Physical filename entry was not independently verified.")

        # Move focus out of the edit with one physical Tab so the common
        # dialog commits the typed edit. Never submit with Enter or retry Save.
        self._send([_keyboard(0x09), _keyboard(0x09, flags=2)], cancelled, type_guard)
        deadline = time.monotonic() + .8
        while time.monotonic() < deadline:
            self._require_running(cancelled)
            _, _, current = self._save_controls(uia, modal, field_id, button_id)
            if current != handle or _save_filename_text(handle) != approved:
                raise Rejected("NP-SAVE-FILE: Native filename changed when leaving the edit.")
            focus = _save_native_focus(modal, self.identity.pid)
            if focus != handle:
                return focus
            time.sleep(.03)
        raise Rejected("NP-SAVE-FILE: Native filename focus commit was not verified.")

    def _require_committed_filename(self, uia, modal, field_id, button_id, handle, focus, approved):
        field, button, current = self._save_controls(uia, modal, field_id, button_id)
        if (current != handle or focus == handle or _save_native_focus(modal, self.identity.pid) != focus
                or _save_filename_text(handle) != approved):
            raise Rejected("NP-SAVE-FILE: Actual committed filename/scope did not match the approved path.")
        _modifiers_released()
        return field, button

    def _save_as(self, uia, module, observation, edit, path_text, cancelled):
        if not self._expected_text or observation.text != self._expected_text or self._saved_path:
            raise Rejected("Save As requires the actual approved unsaved Notepad draft.")
        path, parents = _new_path(path_text)
        self._focus_editor(uia, module, edit, observation, cancelled)
        # Actual Notepad Save As keyboard shortcut, no arbitrary model chord.
        self._send([_keyboard(0x11), _keyboard(0x10), _keyboard(0x53), _keyboard(0x53, flags=2),
                    _keyboard(0x10, flags=2), _keyboard(0x11, flags=2)], cancelled,
                   lambda: self._guard_edit(uia, edit, observation))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self._require_running(cancelled)
            ready = self._save_dialog(uia, self.identity.hwnd, pending=True)
            if ready is not None:
                modal, dialog = ready
                break
            time.sleep(0.05)
        else:
            raise Rejected("Notepad did not open its verified native Save As dialog.")
        filename, button, handle = self._save_controls(uia, modal)
        field_id, button_id = _runtime(filename), _runtime(button)
        committed_focus = self._commit_save_filename(uia, modal, field_id, button_id, handle, str(path), cancelled)
        self._require_running(cancelled)
        _, button = self._require_committed_filename(uia, modal, field_id, button_id, handle, committed_focus, str(path))
        pattern = button.GetCurrentPattern(10000).QueryInterface(module.IUIAutomationInvokePattern)
        # Repeat absence, parent, committed native filename and focus checks
        # immediately before the single real Save button invocation.
        if _new_path(str(path))[1] != parents:
            raise Rejected("Selected output parent changed before native save.")
        self._require_running(cancelled)
        self._require_committed_filename(uia, modal, field_id, button_id, handle, committed_focus, str(path))
        if (_Foreground() != modal or _save_native_focus(modal, self.identity.pid) != committed_focus
                or _save_filename_text(handle) != str(path) or _new_path(str(path))[1] != parents):
            raise Rejected("NP-SAVE-FILE: Native Save As scope, actual filename or output changed; no Save invocation.")
        self._require_running(cancelled)
        pattern.Invoke()  # exact real Save button; never approve an overwrite dialog
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self._require_running(cancelled)
            foreground = _Foreground()
            if foreground == self.identity.hwnd and not native.IsWindow(modal):
                break
            if foreground not in (self.identity.hwnd, modal):
                raise Rejected("Notepad lost its verified Save As foreground; action stopped.")
            if any(w not in (self.identity.hwnd, modal) and self._save_owned_popup(w, self.identity.hwnd)
                   for w, _ in checks._visible_roots()):
                raise Rejected("Unexpected/overwrite dialog after Save; inspect manually. No confirmation sent.")
            time.sleep(0.05)
        else:
            raise Rejected("Native Save As completion was not verified; inspect Notepad and the file.")
        fresh, _, tab = self._observe(uia, module)
        # Modern Notepad appends its clean-state accessibility suffix.
        # This label is never sufficient: independent exact file readback below
        # must also prove the approved output before reporting success.
        saved_names = {path.name, path.stem, path.name + ". Unmodified.", path.stem + ". Unmodified."}
        if fresh.text != self._expected_text or tab.CurrentName not in saved_names:
            raise Rejected("Notepad did not confirm the expected saved document and text.")
        digest = _verify_actual_save(path, self._expected_text, parents)
        self._saved_path, self._saved_sha256, self._saved_parents = str(path), digest, parents

    def execute(self, action, observed_frame, cancel):
        if type(action) is not DesktopAction or not isinstance(cancel, threading.Event):
            raise Rejected("A reviewed desktop action and cancellation token are required.")
        if action.kind in {"guide", "done"}:
            return  # no native side effects, broker owns overlays/completion
        allowed = {("chrome", "search", "chrome_address"), ("notepad", "replace_text", "notepad_edit"),
                   ("notepad", "save_as", "notepad_save")}
        if (self.identity.app, action.kind, action.target) not in allowed or action.point is not None:
            raise Rejected("Unsupported native action; arbitrary clicks/coordinates/keys are not accepted.")
        if (self._closed or type(observed_frame) is not DesktopFrame or observed_frame is not self._last_frame
                or observed_frame.identity != self.identity or cancel.is_set()):
            raise Rejected("A fresh approved observation of the selected desktop target is required.")
        self._last_frame = None

        def work(uia, module, cancelled):
            self._require_running(cancelled)
            self._require_foreground()
            fresh, edit, _ = self._observe(uia, module)
            if fresh.digest != observed_frame.state_digest:
                raise Rejected("Selected application changed after review; capture it again.")
            self._require_running(cancelled)
            if action.kind == "search":
                self._search(uia, module, fresh, edit, action.text, cancelled)
            elif action.kind == "replace_text":
                with _native_stage("NP-TYPE", "Native Notepad typing failed; inspect the document."):
                    self._replace_text(uia, module, fresh, edit, action.text, cancelled)
            else:
                with _native_stage("NP-SAVE", "Native Save As failed; inspect the document and output."):
                    self._save_as(uia, module, fresh, edit, action.text, cancelled)
        return _run_uia(work, cancel, on_timeout=self.close)

    def release_inputs(self):
        # On timeout/cancel don't block the UI waiting for an in-flight COM
        # guard. The owning input worker handles partial insertion itself; its
        # exact release sequence is the only input this method can send.
        if not self._input_lock.acquire(blocking=False):
            return
        try:
            if self._held:
                array = (_Input * len(self._held))(*self._held)
                released = _SendInput(len(self._held), array, C.sizeof(_Input))
                self._held = self._held[released:]  # retain only outstanding own releases
        finally:
            self._input_lock.release()

    def close(self):
        self._closed = True
        self._last_frame = None
        self.release_inputs()  # no external app close or termination
