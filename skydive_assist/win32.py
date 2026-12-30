"""Win32 bindings for an isolated, app-owned native workspace; no global input."""
import sys
import ctypes as C
from ctypes import wintypes as W
import io
import os
import json
import queue
import threading
from pathlib import Path
import subprocess
import secrets
import time
from hashlib import sha256
from .session import Action, Frame, Rejected, MAX_NOTE

def bind(dll, name, result, *args):
    # Indexed DLL lookup returns an independent typed function wrapper.
    # Attribute lookup caches one wrapper, so binding a second module's
    # equivalent but distinct ctypes structure silently changes existing
    # callers' ABI declarations.
    f = dll[name]
    f.restype = result
    f.argtypes = args
    return f


if sys.platform == "win32":
    u = C.WinDLL("user32", use_last_error=True)
    g = C.WinDLL("gdi32", use_last_error=True)
    k = C.WinDLL("kernel32", use_last_error=True)
    LRESULT = C.c_ssize_t
    HWND = W.HWND
    HDC = W.HDC
    HANDLE = W.HANDLE
    WPARAM = C.c_size_t
    LPARAM = C.c_ssize_t
    WNDPROC = C.WINFUNCTYPE(LRESULT, HWND, W.UINT, WPARAM, LPARAM)

    FindWindow = bind(u, "FindWindowW", HWND, W.LPCWSTR, W.LPCWSTR)
    IsWindow = bind(u, "IsWindow", W.BOOL, HWND)
    IsWindowVisible = bind(u, "IsWindowVisible", W.BOOL, HWND)
    IsIconic = bind(u, "IsIconic", W.BOOL, HWND)
    GetForegroundWindow = bind(u, "GetForegroundWindow", HWND)
    GetAncestor = bind(u, "GetAncestor", HWND, HWND, W.UINT)
    GetPid = bind(u, "GetWindowThreadProcessId", W.DWORD, HWND, C.POINTER(W.DWORD))
    GetClientRect = bind(u, "GetClientRect", W.BOOL, HWND, C.POINTER(W.RECT))
    GetDlgItem = bind(u, "GetDlgItem", HWND, HWND, C.c_int)
    GetParent = bind(u, "GetParent", HWND, HWND)
    GetClassName = bind(u, "GetClassNameW", C.c_int, HWND, W.LPWSTR, C.c_int)
    GetWindowRect = bind(u, "GetWindowRect", W.BOOL, HWND, C.POINTER(W.RECT))
    ScreenToClient = bind(u, "ScreenToClient", W.BOOL, HWND, C.POINTER(W.POINT))
    GetDC = bind(u, "GetDC", HDC, HWND)
    ReleaseDC = bind(u, "ReleaseDC", C.c_int, HWND, HDC)
    PrintWindow = bind(u, "PrintWindow", W.BOOL, HWND, HDC, W.UINT)
    CreateCompatibleDC = bind(g, "CreateCompatibleDC", HDC, HDC)
    CreateCompatibleBitmap = bind(g, "CreateCompatibleBitmap", HANDLE, HDC, C.c_int, C.c_int)
    SelectObject = bind(g, "SelectObject", HANDLE, HDC, HANDLE)
    DeleteObject = bind(g, "DeleteObject", W.BOOL, HANDLE)
    DeleteDC = bind(g, "DeleteDC", W.BOOL, HDC)
    SendTimeout = bind(u, "SendMessageTimeoutW", LRESULT, HWND, W.UINT, WPARAM,
                       LPARAM, W.UINT, W.UINT, C.POINTER(C.c_size_t))

    class BIH(C.Structure):
        _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG),
                    ("planes", W.WORD), ("bit_count", W.WORD),
                    ("compression", W.DWORD), ("size_image", W.DWORD),
                    ("x_pels", W.LONG), ("y_pels", W.LONG), ("clr_used", W.DWORD),
                    ("clr_important", W.DWORD)]
    GetDIBits = bind(g, "GetDIBits", C.c_int, HDC, HANDLE, W.UINT, W.UINT,
                     C.c_void_p, C.POINTER(BIH), W.UINT)

CONTROL_IDS = {"note": 100, "count": 101, "reset": 102}
WINDOW_CLASS = "IndependentPracticeWorkspaceWindow"
_NATIVE_CAPTURE_SLOT = threading.Lock()  # all native captures, until the actual call returns

def _workspace_environment():
    """The native child needs only normal Windows session variables, not credentials."""
    allowed={"SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","USERPROFILE",
             "APPDATA","LOCALAPPDATA","PROGRAMDATA","ALLUSERSPROFILE","HOMEDRIVE",
             "HOMEPATH","USERNAME","USERDOMAIN","COMPUTERNAME","PATH","PATHEXT",
             "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432","SESSIONNAME"}
    return {key:value for key,value in os.environ.items() if key.upper() in allowed}

def ensure_windows():
    if sys.platform != "win32":
        raise Rejected("Native workspace requires Windows. No simulated desktop actions.")

def set_dpi_awareness():
    if sys.platform == "win32":
        try:
            bind(u, "SetProcessDpiAwarenessContext", W.BOOL, HANDLE)(HANDLE(-4))
        except (AttributeError, OSError):
            pass

def owner(hwnd):
    pid = W.DWORD()
    if not GetPid(hwnd, C.byref(pid)):
        raise Rejected("Window identity no longer valid.")
    return pid.value

def send(hwnd, message, wparam=0, lparam=0):
    result = C.c_size_t()
    if not SendTimeout(hwnd, message, wparam, lparam, 0x0002, 800, C.byref(result)):
        raise Rejected("Workspace did not respond to the selected action.")
    return result.value

class WorkspaceTarget:
    """Only an exact child process that this instance launched is addressable."""
    control_names = tuple(CONTROL_IDS)
    def __init__(self):
        ensure_windows()
        self.nonce = secrets.token_hex(16)
        self.title = "Practice Workspace · " + self.nonce
        # The workspace never needs provider credentials.
        environment=_workspace_environment()
        # Windows virtual-environment redirectors may spawn a different real
        # interpreter PID. The dependency-free Win32 workspace uses the actual
        # base Python executable, preserving direct parent/owner identity.
        if getattr(sys,"frozen",False):
            # The onedir build includes a separate actual native workspace
            # executable. It has its own Python runtime, not the user's Python.
            install_root=Path(sys.executable).resolve().parent
            executable=(install_root/"workspace"/"AeroWorkspace.exe").resolve()
            if executable.parent!=install_root/"workspace" or not executable.is_relative_to(install_root):
                raise Rejected("Packaged workspace escaped its expected location.")
            command=[str(executable),self.nonce]
            workdir=str(executable.parent)
            launch_flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
            # Separate PyInstaller bootloader/runtime instance; never reuse the
            # main GUI's DLL search/extraction state.
            environment["PYINSTALLER_RESET_ENVIRONMENT"]="1"
        else:
            executable=Path(getattr(sys,"_base_executable",sys.executable)).resolve()
            command=[str(executable),"-E","-s","-m","skydive_assist.fixture",self.nonce]
            workdir=str(Path(__file__).resolve().parent.parent)
            launch_flags=0
        if not executable.is_file() or executable.suffix.lower()!=".exe":
            raise Rejected("Cannot identify the expected native workspace executable.")
        self.proc = subprocess.Popen(command,stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE,env=environment,
                                     cwd=workdir,creationflags=launch_flags)
        self.hwnd = None
        readiness=queue.Queue(maxsize=1)
        def read_ready():
            try:
                line=self.proc.stdout.readline(512)
                readiness.put_nowait(json.loads(line.decode("ascii")))
            except (OSError,ValueError,UnicodeError):
                readiness.put_nowait(None)
        threading.Thread(target=read_ready,daemon=True).start()
        try:
            deadline = time.monotonic() + 8
            ready = None
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise Rejected("Native workspace exited during startup.")
                try:
                    ready=readiness.get(timeout=0.05)
                    break
                except queue.Empty:
                    continue
            if not isinstance(ready,dict) or ready.get("nonce")!=self.nonce:
                raise Rejected("Native workspace did not acknowledge the selected instance.")
            if ready.get("pid")!=self.proc.pid:
                raise Rejected("Native workspace launcher PID did not match its window process.")
            hwnd=ready.get("hwnd")
            if (type(hwnd) is not int or hwnd<=0 or not IsWindow(hwnd)
                    or owner(hwnd)!=self.proc.pid
                    or FindWindow(WINDOW_CLASS,self.title)!=hwnd):
                raise Rejected("Native workspace window identity could not be verified.")
            self.hwnd=hwnd
        except BaseException:
            self.close()
            raise

    def _window(self):
        if self.proc.poll() is not None or not self.hwnd or not IsWindow(self.hwnd):
            raise Rejected("Selected workspace was closed.")
        if owner(self.hwnd) != self.proc.pid or FindWindow(WINDOW_CLASS, self.title) != self.hwnd:
            raise Rejected("Selected window identity changed.")
        if not IsWindowVisible(self.hwnd) or IsIconic(self.hwnd):
            raise Rejected("Restore the selected workspace first.")
        return self.hwnd

    def _control(self, name):
        if name not in CONTROL_IDS:
            raise Rejected("Unknown control.")
        hwnd = self._window()
        control = GetDlgItem(hwnd, CONTROL_IDS[name])
        cls = C.create_unicode_buffer(80)
        expected = "Edit" if name == "note" else "Button"
        if (not control or not IsWindow(control) or GetParent(control) != hwnd
                or owner(control) != self.proc.pid or not GetClassName(control, cls, 80)
                or cls.value != expected or not IsWindowVisible(control)):
            raise Rejected("Workspace control identity changed.")
        return control

    def capture(self):
        """Reject overlapping native captures, including an abandoned Live callback."""
        if not _NATIVE_CAPTURE_SLOT.acquire(blocking=False):
            raise Rejected("Another native capture is still completing.")
        try:
            return WorkspaceTarget._capture_client(self)
        finally:
            _NATIVE_CAPTURE_SLOT.release()

    def _capture_client(self):
        """Capture only the app client surface through GDI; never desktop pixels."""
        from PIL import Image
        hwnd = self._window()
        state_before = self.state()
        rect = W.RECT()
        if not GetClientRect(hwnd, C.byref(rect)):
            raise Rejected("Unable to inspect workspace dimensions.")
        width, height = rect.right, rect.bottom
        if not 1 <= width <= 1600 or not 1 <= height <= 1000:
            raise Rejected("Workspace dimensions are outside supported bounds.")
        hdc = GetDC(hwnd)
        mem = bmp = old = None
        if not hdc:
            raise Rejected("Unable to access workspace surface.")
        try:
            mem = CreateCompatibleDC(hdc)
            bmp = CreateCompatibleBitmap(hdc, width, height)
            if not mem or not bmp:
                raise Rejected("Unable to allocate workspace image.")
            old = SelectObject(mem, bmp)
            if not old or not PrintWindow(hwnd, mem, 1):  # PW_CLIENTONLY
                raise Rejected("Selected workspace capture failed.")
            SelectObject(mem, old)
            old = None
            info = BIH(C.sizeof(BIH), width, -height, 1, 32, 0,
                       width * height * 4, 0, 0, 0, 0)
            data = C.create_string_buffer(width * height * 4)
            if GetDIBits(hdc, bmp, 0, height, data, C.byref(info), 0) != height:
                raise Rejected("Unable to read the selected workspace image.")
            image = Image.frombytes("RGB", (width, height), data.raw, "raw", "BGRX")
            if all(lo == hi for lo, hi in image.getextrema()):
                raise Rejected("Empty workspace image; no fabricated capture.")
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            regions = []
            for name in self.control_names:
                region = W.RECT()
                if not GetWindowRect(self._control(name), C.byref(region)):
                    raise Rejected("Cannot verify control bounds.")
                tl, br = W.POINT(region.left, region.top), W.POINT(region.right, region.bottom)
                if not ScreenToClient(hwnd, C.byref(tl)) or not ScreenToClient(hwnd, C.byref(br)):
                    raise Rejected("Cannot convert workspace bounds.")
                if not 0 <= tl.x < br.x <= width or not 0 <= tl.y < br.y <= height:
                    raise Rejected("Control is outside workspace bounds.")
                regions.append((name, (tl.x, tl.y, br.x, br.y)))
            state_after = self.state()
            if state_after != state_before:
                raise Rejected("Workspace content changed during capture; try again.")
            return Frame(self.nonce, stream.getvalue(), width, height,
                         tuple(self.control_names), tuple(regions),
                         sha256(repr(state_after).encode("utf-8")).hexdigest())
        finally:
            if old and mem:
                SelectObject(mem, old)
            if bmp:
                DeleteObject(bmp)
            if mem:
                DeleteDC(mem)
            ReleaseDC(hwnd, hdc)

    def live_source(self, approved_frame, controller_hwnd):
        """One fixed app-only source; capture only while target or console has focus."""
        if type(self) is not WorkspaceTarget:
            raise Rejected("Live screen updates are limited to the app-owned workspace.")
        target_hwnd = self._window()
        root = GetAncestor(controller_hwnd, 2)
        if not root or not IsWindow(root) or owner(root) != os.getpid():
            raise Rejected("Controller window identity could not be verified.")
        if approved_frame.target != self.nonce:
            raise Rejected("Live screen source is not the approved app instance.")

        def check_focus():
            if self._window()!=target_hwnd or not IsWindow(root) or owner(root)!=os.getpid():
                raise Rejected("Approved Live window identity changed.")
            focused=GetForegroundWindow()
            focused_root=GetAncestor(focused,2) if focused else None
            if focused_root not in {target_hwnd,root}:
                raise Rejected("Focus left the approved workspace/controller. Live screen stopped.")

        def source():
            check_focus()
            frame=self.capture()
            check_focus()
            if (frame.target!=approved_frame.target or frame.width!=approved_frame.width
                    or frame.height!=approved_frame.height or frame.controls!=approved_frame.controls
                    or frame.regions!=approved_frame.regions):
                raise Rejected("Live screen scope or layout changed.")
            return frame.png
        return source

    @staticmethod
    def _text(control):
        length = send(control, 0x000E)  # WM_GETTEXTLENGTH
        if length > MAX_NOTE * 3:
            raise Rejected("Unexpected native control content.")
        buf = C.create_unicode_buffer(length + 1)
        send(control, 0x000D, length + 1, C.cast(buf, C.c_void_p).value)
        return buf.value

    def state(self):
        hwnd = self._window()
        label = GetDlgItem(hwnd, 103)
        cls = C.create_unicode_buffer(80)
        if (not label or GetParent(label) != hwnd or owner(label) != self.proc.pid
                or not GetClassName(label, cls, 80) or cls.value != "Static"):
            raise Rejected("Counter display identity changed.")
        count = self._text(label)
        if not count.startswith("Count: ") or not count[7:].isdigit():
            raise Rejected("Unexpected counter state.")
        return {"note": self._text(self._control("note")).replace("\r\n", "\n"), "count": int(count[7:])}

    def execute(self, action: Action, observed_frame: Frame):
        action.validate()
        # Second fresh frame at the OS boundary; the caller cannot supply arbitrary HWNDs.
        fresh = self.capture()
        if fresh.target != observed_frame.target or fresh.approval_digest != observed_frame.approval_digest:
            raise Rejected("Workspace changed just before execution.")
        control = self._control(action.control)
        if action.kind == "click":
            before = self.state()["count"]
            send(control, 0x00F5)  # BM_CLICK to selected native button
            expected = before + 1 if action.control == "count" else 0
            if self.state()["count"] != expected:
                raise Rejected("Native button result could not be verified.")
        elif action.kind == "type":
            buffer = C.create_unicode_buffer(action.text.replace("\n", "\r\n"))
            # Replace only the selected edit control; never global keyboard injection.
            if not send(control, 0x000C, 0, C.cast(buffer, C.c_void_p).value):  # WM_SETTEXT
                raise Rejected("Workspace rejected the note.")
            if self.state()["note"] != action.text:
                raise Rejected("Native note result could not be verified.")
        else:
            raise Rejected("Unsupported action.")

    def import_note_by_user(self, text):
        # Called only after manual Open Text dialog and explicit user confirmation.
        from .notes import validate_note
        text = validate_note(text)
        control = self._control("note")
        buffer = C.create_unicode_buffer(text.replace("\n", "\r\n"))
        if not send(control, 0x000C, 0, C.cast(buffer, C.c_void_p).value):
            raise Rejected("Workspace rejected the imported note.")
        if self.state()["note"] != text:
            raise Rejected("Imported note could not be verified.")

    def close(self):
        # Only close the owned ephemeral process; never target an external application.
        if self.proc.poll() is None:
            if self.hwnd:
                try:
                    if IsWindow(self.hwnd) and owner(self.hwnd) == self.proc.pid:
                        send(self.hwnd, 0x0010)
                except Rejected:
                    pass
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=3)
        if self.proc.stdout is not None:
            self.proc.stdout.close()

