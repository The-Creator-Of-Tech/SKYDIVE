"""Explicitly selected, compatible classic Windows Paint/Calculator guidance.

Selection enumerates only non-sensitive fixed-title metadata; no screenshots
are taken until capture(). No input, filesystem, monitor/desktop capture, or
process termination is provided. Modern packaged apps and other windows fail
closed. This is an optional limited guidance target, not general screen access.
"""
from dataclasses import dataclass
import ctypes as C
from ctypes import wintypes as W
import ntpath
import os
import queue
import secrets
import sys
import threading

from . import win32 as native
from .session import Rejected

# Fixed English classic UI identities. Do not infer a compatible UI from a
# substring or a familiar-looking title. No saved Paint document is listed.
_ALLOWED = {
    "MSPaintApp": ("Classic Paint", "Untitled - Paint", "mspaint.exe"),
    "CalcFrame": ("Classic Calculator", "Calculator", "calc.exe"),
}
_MAX_CAPTURE_SECONDS = 3.0
_CAPTURE_SLOT = threading.Lock()  # one outstanding PrintWindow call globally


@dataclass(frozen=True, slots=True)
class GuidanceWindow:
    """Immutable metadata for the user's selection; never an image or text readout."""
    hwnd: int
    pid: int
    creation_time: int
    application: str
    title: str
    window_class: str
    executable: str

    @property
    def label(self):
        return f"{self.application} (PID {self.pid})"


def _allowed_identity(window_class, title, executable, system_directory):
    spec = _ALLOWED.get(window_class)
    if spec is None:
        return False
    _, expected_title, filename = spec
    if title != expected_title or not ntpath.isabs(system_directory):
        return False
    expected = ntpath.normcase(ntpath.normpath(ntpath.join(system_directory, filename)))
    actual = ntpath.normcase(ntpath.normpath(executable))
    return actual == expected


if sys.platform == "win32":
    _advapi = C.WinDLL("advapi32", use_last_error=True)
    _dwm = C.WinDLL("dwmapi", use_last_error=True)
    _ENUM = C.WINFUNCTYPE(W.BOOL, native.HWND, native.LPARAM)
    _EnumWindows = native.bind(native.u, "EnumWindows", W.BOOL, _ENUM, native.LPARAM)
    _GetWindow = native.bind(native.u, "GetWindow", native.HWND, native.HWND, W.UINT)
    _GetWindowText = native.bind(native.u, "GetWindowTextW", C.c_int, native.HWND, W.LPWSTR, C.c_int)
    _IsEnabled = native.bind(native.u, "IsWindowEnabled", W.BOOL, native.HWND)
    _IsHung = native.bind(native.u, "IsHungAppWindow", W.BOOL, native.HWND)
    _DwmAttribute = native.bind(_dwm, "DwmGetWindowAttribute", W.LONG,
                                 native.HWND, W.DWORD, C.c_void_p, W.DWORD)
    _GetSystemDirectory = native.bind(native.k, "GetSystemDirectoryW", W.UINT, W.LPWSTR, W.UINT)
    _OpenProcess = native.bind(native.k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    _CloseHandle = native.bind(native.k, "CloseHandle", W.BOOL, W.HANDLE)
    _GetCurrentProcess = native.bind(native.k, "GetCurrentProcess", W.HANDLE)
    _QueryImage = native.bind(native.k, "QueryFullProcessImageNameW", W.BOOL,
                              W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))
    _GetTimes = native.bind(native.k, "GetProcessTimes", W.BOOL, W.HANDLE,
                            C.POINTER(W.FILETIME), C.POINTER(W.FILETIME),
                            C.POINTER(W.FILETIME), C.POINTER(W.FILETIME))
    _WaitForSingleObject = native.bind(native.k, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
    _ProcessSession = native.bind(native.k, "ProcessIdToSessionId", W.BOOL, W.DWORD, C.POINTER(W.DWORD))
    _OpenProcessToken = native.bind(_advapi, "OpenProcessToken", W.BOOL,
                                    W.HANDLE, W.DWORD, C.POINTER(W.HANDLE))
    _GetTokenInformation = native.bind(_advapi, "GetTokenInformation", W.BOOL,
                                       W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD))
    _IsValidSid = native.bind(_advapi, "IsValidSid", W.BOOL, C.c_void_p)
    _EqualSid = native.bind(_advapi, "EqualSid", W.BOOL, C.c_void_p, C.c_void_p)
    _GetSidCount = native.bind(_advapi, "GetSidSubAuthorityCount", C.POINTER(C.c_ubyte), C.c_void_p)
    _GetSidAuthority = native.bind(_advapi, "GetSidSubAuthority", C.POINTER(W.DWORD), C.c_void_p, W.DWORD)

    class _SidAndAttributes(C.Structure):
        _fields_ = [("sid", C.c_void_p), ("attributes", W.DWORD)]


def _system_directory():
    directory = C.create_unicode_buffer(32768)
    length = _GetSystemDirectory(directory, len(directory))
    if not length or length >= len(directory):
        raise Rejected("Windows system executable location could not be verified.")
    return directory.value


def _system_application_path(window_class):
    spec = _ALLOWED.get(window_class)
    if spec is None:
        raise Rejected("Unsupported application identity.")
    return ntpath.join(_system_directory(), spec[2])


def _class(hwnd):
    value = C.create_unicode_buffer(128)
    if not native.GetClassName(hwnd, value, len(value)):
        return None
    return value.value


def _owner_pid(hwnd):
    pid = W.DWORD()
    if not native.GetPid(hwnd, C.byref(pid)):
        return None
    return pid.value


def _visible_roots():
    handles = []

    @_ENUM
    def collect(hwnd, _):
        if native.IsWindowVisible(hwnd):
            pid = _owner_pid(hwnd)
            if pid:
                handles.append((hwnd, pid))
        return True

    if not _EnumWindows(collect, 0):
        raise Rejected("Could not enumerate compatible visible window metadata.")
    return handles


def _token(process):
    token = W.HANDLE()
    if not _OpenProcessToken(process, 0x0008, C.byref(token)):  # TOKEN_QUERY
        raise Rejected("Application token identity is not available.")
    return token


def _token_data(token, info_class):
    # Only TokenUser, TokenElevation, TokenIntegrityLevel within this module.
    needed = W.DWORD()
    _GetTokenInformation(token, info_class, None, 0, C.byref(needed))
    if not 1 <= needed.value <= 4096:
        raise Rejected("Application token metadata could not be bounded.")
    buf = C.create_string_buffer(needed.value)
    if not _GetTokenInformation(token, info_class, buf, len(buf), C.byref(needed)):
        raise Rejected("Application token metadata is not available.")
    return buf


def _sid(buf):
    if len(buf) < C.sizeof(_SidAndAttributes):
        raise Rejected("Application token SID could not be verified.")
    result = C.cast(buf, C.POINTER(_SidAndAttributes)).contents.sid
    # GetTokenInformation returns a pointer into its supplied buffer. Verify
    # the minimum SID structure is inside this bounded OS-owned result.
    base = C.addressof(buf)
    if not result or not base <= result <= base + len(buf) - 8:
        raise Rejected("Application token SID was invalid.")
    subcount = C.c_ubyte.from_address(result + 1).value
    if result + 8 + 4 * subcount > base + len(buf) or not _IsValidSid(result):
        raise Rejected("Application token SID was invalid.")
    return result


def _check_token(process):
    candidate = own = None
    try:
        candidate = _token(process)
        own = _token(_GetCurrentProcess())
        elevation = _token_data(candidate, 20)  # TokenElevation
        if len(elevation) != C.sizeof(W.DWORD) or C.cast(elevation, C.POINTER(W.DWORD)).contents.value:
            raise Rejected("Elevated applications are not supported.")
        integrity = _token_data(candidate, 25)  # TokenIntegrityLevel
        sid = _sid(integrity)
        count = _GetSidCount(sid)
        if not count or not count.contents.value:
            raise Rejected("Application integrity could not be verified.")
        level = _GetSidAuthority(sid, count.contents.value - 1)
        if not level or level.contents.value > 0x2000:  # medium maximum
            raise Rejected("Higher-integrity applications are not supported.")
        user_data = _token_data(candidate, 1)  # TokenUser
        own_data = _token_data(own, 1)
        if not _EqualSid(_sid(user_data), _sid(own_data)):
            raise Rejected("Applications belonging to another user are not supported.")
    finally:
        if candidate:
            _CloseHandle(candidate)
        if own:
            _CloseHandle(own)


def _process_metadata(pid, expected_executable):
    current_session, candidate_session = W.DWORD(), W.DWORD()
    if (not _ProcessSession(os.getpid(), C.byref(current_session))
            or not _ProcessSession(pid, C.byref(candidate_session))
            or current_session.value != candidate_session.value):
        raise Rejected("Application is not in the current desktop session.")
    handle = _OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    if not handle:
        raise Rejected("Application process identity could not be queried.")
    try:
        if _WaitForSingleObject(handle, 0) != 0x00000102:  # WAIT_TIMEOUT: still alive
            raise Rejected("Application process is no longer available.")
        path = C.create_unicode_buffer(32768)
        length = W.DWORD(len(path))
        if not _QueryImage(handle, 0, path, C.byref(length)) or not 1 <= length.value < len(path):
            raise Rejected("Application executable identity could not be verified.")
        if ntpath.normcase(ntpath.normpath(path.value)) != ntpath.normcase(ntpath.normpath(expected_executable)):
            raise Rejected("Executable is not the expected Windows system application.")
        created, exited, kernel, user = (W.FILETIME() for _ in range(4))
        if not _GetTimes(handle, C.byref(created), C.byref(exited), C.byref(kernel), C.byref(user)):
            raise Rejected("Application process creation identity is unavailable.")
        creation = (created.dwHighDateTime << 32) | created.dwLowDateTime
        if not creation:
            raise Rejected("Application process creation identity is unavailable.")
        _check_token(handle)
        return creation, expected_executable
    finally:
        _CloseHandle(handle)


def _describe(hwnd, pid, roots):
    if not native.IsWindow(hwnd) or _owner_pid(hwnd) != pid:
        raise Rejected("Window identity changed.")
    window_class = _class(hwnd)
    spec = _ALLOWED.get(window_class)
    if spec is None:
        raise Rejected("Unknown or modern packaged application.")
    if (not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd) or not _IsEnabled(hwnd)
            or _IsHung(hwnd) or _GetWindow(hwnd, 4)  # GW_OWNER: must be an unowned root
            or [w for w, p in roots if p == pid] != [hwnd]):
        raise Rejected("Hidden, minimized, unresponsive, disabled or ambiguous window.")
    cloaked = W.DWORD()
    if (_DwmAttribute(hwnd, 14, C.byref(cloaked), C.sizeof(cloaked)) != 0 or cloaked.value):
        raise Rejected("Window visibility could not be verified.")
    application, expected_title, _ = spec
    expected_executable = _system_application_path(window_class)
    creation, executable = _process_metadata(pid, expected_executable)
    # Titles are inspected only after exact class, system executable and token
    # checks. Never return a title that could contain a user filename.
    title = C.create_unicode_buffer(128)
    length = _GetWindowText(hwnd, title, len(title))
    if (not length or length >= len(title) - 1 or title.value != expected_title
            or not _allowed_identity(window_class, title.value, executable, _system_directory())):
        raise Rejected("Only the fixed non-document classic application title is supported.")
    if (_owner_pid(hwnd) != pid or _class(hwnd) != window_class
            or not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd) or not _IsEnabled(hwnd)):
        raise Rejected("Window identity or visibility changed.")
    return GuidanceWindow(hwnd, pid, creation, application, expected_title, window_class, executable)


def list_guidance_windows():
    """List compatible selection metadata only. No capture or external input."""
    if sys.platform != "win32":
        return []
    roots = _visible_roots()
    candidates = []
    for hwnd, pid in roots:
        if _class(hwnd) not in _ALLOWED:
            continue
        try:
            candidates.append(_describe(hwnd, pid, roots))
        except Rejected:
            continue
    # Treat multiple matching windows of the same application as ambiguous,
    # even if we could internally differentiate their HWNDs/PIDs.
    return [candidate for candidate in candidates
            if sum(other.application == candidate.application for other in candidates) == 1]


class ReadOnlyWindowTarget:
    """One explicitly selected compatible app. No action can modify it."""
    control_names = ()

    def __init__(self, descriptor):
        native.ensure_windows()
        if type(descriptor) is not GuidanceWindow or descriptor not in list_guidance_windows():
            raise Rejected("Choose a current compatible window from the guidance list.")
        self.descriptor = descriptor
        self.nonce = secrets.token_hex(16)
        self._closed = False
        self._window()  # Metadata revalidation; not a screenshot.

    def _window(self):
        if self._closed or self.descriptor not in list_guidance_windows():
            raise Rejected("Selected guidance window changed; select it again.")
        return self.descriptor.hwnd

    def _control(self, _):
        raise Rejected("Guidance-only windows have no actionable controls.")

    def state(self):
        # Capture helper hashes identity/geometry, not any window text. The
        # pixels are returned exclusively by the explicit capture() below.
        hwnd = self._window()
        rect = W.RECT()
        if not native.GetClientRect(hwnd, C.byref(rect)):
            raise Rejected("Window geometry could not be verified.")
        return {"identity": self.descriptor, "client": (rect.right, rect.bottom)}

    def capture(self):
        if self._closed:
            raise Rejected("Selected guidance window is detached.")
        if not _CAPTURE_SLOT.acquire(blocking=False):
            raise Rejected("Another guidance capture is still completing.")
        result = queue.Queue(maxsize=1)

        def worker():
            try:
                before = self.state()
                # Invoke the existing verified native CLIENTONLY PrintWindow
                # renderer without inheriting any of its mutation methods.
                frame = native.WorkspaceTarget.capture(self)
                if (self.state() != before or frame.target != self.nonce
                        or frame.controls or frame.regions
                        or (frame.width, frame.height) != before["client"]):
                    raise Rejected("Guidance window changed during capture.")
                result.put_nowait(frame)
            except Exception:
                # Fail closed and don't report arbitrary native exception data.
                result.put_nowait(None)
            finally:
                _CAPTURE_SLOT.release()

        # PrintWindow is synchronous and may stall in the target app. A bounded
        # caller wait prevents UI hangs. If its OS call has not returned, only
        # one worker may remain outstanding; detach rather than deliver late.
        try:
            threading.Thread(target=worker, daemon=True).start()
        except BaseException:
            _CAPTURE_SLOT.release()
            raise
        try:
            frame = result.get(timeout=_MAX_CAPTURE_SECONDS)
        except queue.Empty:
            self.close()
            raise Rejected("Guidance capture timed out; select again after the app responds.") from None
        if frame is None or self._closed:
            raise Rejected("Compatible window capture could not be verified. No image was delivered.")
        if self._window() != self.descriptor.hwnd:
            raise Rejected("Guidance window changed before delivery.")
        return frame

    def execute(self, action, observed_frame):
        raise Rejected("Guidance-only windows never accept computer actions.")

    def import_note_by_user(self, text):
        raise Rejected("Guidance-only windows never accept document imports.")

    def close(self):
        self._closed = True  # Detach only. Never close/terminate an external app.
