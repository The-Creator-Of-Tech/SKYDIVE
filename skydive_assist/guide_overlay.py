"""A small, real, read-only desktop guide marker on the verified practice app.

Native Windows popup; no screen capture or input injection. Caller confirms
one point against a fresh approved frame and closes/hides this object on
Pause, Stop, replacement or session invalidation. The native window's own
message loop independently enforces identity, focus, geometry and expiry.
"""
from dataclasses import dataclass
import ctypes as C
from ctypes import wintypes as W
import math
import os
import secrets
import sys
import threading
import time

from . import win32 as native
from . import native_popup as popup
from .session import Rejected

TTL_SECONDS = 4.5
POLL_SECONDS = 0.04
RADIUS = 18
MAX_LABEL = 60
MAX_LABEL_WIDTH = 218
LABEL_HEIGHT = 22
TRANSPARENT_KEY = 0x00FF00FF
WS_EX_TOPMOST = 0x00000008
EX_STYLES = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000 | WS_EX_TOPMOST
# WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040
_OVERLAY_SLOT = threading.Lock()


@dataclass(frozen=True)
class Placement:
    bounds: tuple[int, int, int, int]
    center: tuple[int, int]
    label: tuple[int, int, int, int] | None


def _valid_point(point):
    return (isinstance(point, tuple) and len(point) == 2
            and all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1
                    for v in point))


def _placement(client, point, text):
    """Map normalized image coordinates to exact screen pixels; no mouse APIs."""
    if not _valid_point(point):
        raise Rejected("Guide point must be two finite normalized coordinates.")
    if not isinstance(text, str) or len(text) > MAX_LABEL or any(not c.isprintable() for c in text):
        raise Rejected("Guide label must be short printable text.")
    left, top, right, bottom = client
    width, height = right - left, bottom - top
    if not 16 <= width <= 1600 or not 16 <= height <= 1000:
        raise Rejected("Guide target dimensions are outside supported bounds.")
    x = left + round(point[0] * (width - 1))
    y = top + round(point[1] * (height - 1))
    ring = (max(left, x - RADIUS - 3), max(top, y - RADIUS - 3),
            min(right, x + RADIUS + 4), min(bottom, y + RADIUS + 4))
    label = None
    if text and width >= 100:
        label_width = min(width, MAX_LABEL_WIDTH)
        lx = max(left, min(right - label_width, x - label_width // 2))
        if ring[3] + LABEL_HEIGHT + 2 <= bottom:
            ly = ring[3] + 2
        elif ring[1] - LABEL_HEIGHT - 2 >= top:
            ly = ring[1] - LABEL_HEIGHT - 2
        else:
            ly = None
        if ly is not None:
            label = (lx, ly, lx + label_width, ly + LABEL_HEIGHT)
    bounds = ring if label is None else (
        min(ring[0], label[0]), min(ring[1], label[1]),
        max(ring[2], label[2]), max(ring[3], label[3]))
    return Placement(bounds, (x, y), label)


def _intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


if sys.platform == "win32":
    class _WNDCLASS(C.Structure):
        _fields_ = [("style", W.UINT), ("wndproc", native.WNDPROC),
                    ("extra_class", C.c_int), ("extra_window", C.c_int),
                    ("instance", native.HANDLE), ("icon", native.HANDLE),
                    ("cursor", native.HANDLE), ("brush", native.HANDLE),
                    ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]

    class _PAINTSTRUCT(C.Structure):
        _fields_ = [("hdc", native.HDC), ("erase", W.BOOL), ("paint", W.RECT),
                    ("restore", W.BOOL), ("incremental", W.BOOL), ("reserved", W.BYTE * 32)]

    class _MSG(C.Structure):
        _fields_ = [("hwnd", native.HWND), ("message", W.UINT),
                    ("wparam", native.WPARAM), ("lparam", native.LPARAM),
                    ("time", W.DWORD), ("point", W.POINT), ("private", W.DWORD)]

    _ClientToScreen = native.bind(native.u, "ClientToScreen", W.BOOL,
                                  native.HWND, C.POINTER(W.POINT))
    _GetWindow = native.bind(native.u, "GetWindow", native.HWND, native.HWND, W.UINT)
    _GetWindowLong = native.bind(native.u, "GetWindowLongW", W.LONG, native.HWND, C.c_int)
    _GetModuleHandle = native.bind(native.k, "GetModuleHandleW", native.HANDLE, W.LPCWSTR)
    _RegisterClass = native.bind(native.u, "RegisterClassW", W.WORD, C.POINTER(_WNDCLASS))
    _UnregisterClass = native.bind(native.u, "UnregisterClassW", W.BOOL,
                                   W.LPCWSTR, native.HANDLE)
    _CreateWindow = native.bind(native.u, "CreateWindowExW", native.HWND, W.DWORD,
                                W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                                C.c_int, C.c_int, native.HWND, native.HANDLE,
                                native.HANDLE, C.c_void_p)
    _DestroyWindow = native.bind(native.u, "DestroyWindow", W.BOOL, native.HWND)
    _DefProc = native.bind(native.u, "DefWindowProcW", native.LRESULT,
                           native.HWND, W.UINT, native.WPARAM, native.LPARAM)
    _Layered = native.bind(native.u, "SetLayeredWindowAttributes", W.BOOL,
                           native.HWND, W.DWORD, W.BYTE, W.DWORD)
    _SetWindowPos = native.bind(native.u, "SetWindowPos", W.BOOL,
                               native.HWND, native.HWND, C.c_int, C.c_int,
                               C.c_int, C.c_int, W.UINT)
    _ShowWindow = native.bind(native.u, "ShowWindow", W.BOOL, native.HWND, C.c_int)
    _InvalidateRect = native.bind(native.u, "InvalidateRect", W.BOOL, native.HWND,
                                  C.POINTER(W.RECT), W.BOOL)
    _UpdateWindow = native.bind(native.u, "UpdateWindow", W.BOOL, native.HWND)
    _PeekMessage = native.bind(native.u, "PeekMessageW", W.BOOL,
                               C.POINTER(_MSG), native.HWND, W.UINT, W.UINT, W.UINT)
    _DispatchMessage = native.bind(native.u, "DispatchMessageW", native.LRESULT,
                                   C.POINTER(_MSG))
    _BeginPaint = native.bind(native.u, "BeginPaint", native.HDC,
                             native.HWND, C.POINTER(_PAINTSTRUCT))
    _EndPaint = native.bind(native.u, "EndPaint", W.BOOL,
                           native.HWND, C.POINTER(_PAINTSTRUCT))
    _FillRect = native.bind(native.u, "FillRect", C.c_int, native.HDC,
                            C.POINTER(W.RECT), native.HANDLE)
    _CreateSolidBrush = native.bind(native.g, "CreateSolidBrush", native.HANDLE, W.DWORD)
    _CreatePen = native.bind(native.g, "CreatePen", native.HANDLE,
                            C.c_int, C.c_int, W.DWORD)
    _GetStockObject = native.bind(native.g, "GetStockObject", native.HANDLE, C.c_int)
    _Ellipse = native.bind(native.g, "Ellipse", W.BOOL,
                           native.HDC, C.c_int, C.c_int, C.c_int, C.c_int)
    _SetBkMode = native.bind(native.g, "SetBkMode", C.c_int, native.HDC, C.c_int)
    _SetTextColor = native.bind(native.g, "SetTextColor", W.DWORD, native.HDC, W.DWORD)
    _DrawText = native.bind(native.u, "DrawTextW", C.c_int,
                            native.HDC, W.LPCWSTR, C.c_int, C.POINTER(W.RECT), W.UINT)


def _rect(hwnd):
    rect = W.RECT()
    if not native.GetWindowRect(hwnd, C.byref(rect)):
        raise Rejected("Guide window bounds could not be verified.")
    return (rect.left, rect.top, rect.right, rect.bottom)


def _client_bounds(hwnd):
    rect = W.RECT()
    if not native.GetClientRect(hwnd, C.byref(rect)) or rect.left or rect.top:
        raise Rejected("Guide client bounds could not be verified.")
    a, b = W.POINT(0, 0), W.POINT(rect.right, rect.bottom)
    if (not _ClientToScreen(hwnd, C.byref(a)) or not _ClientToScreen(hwnd, C.byref(b))
            or b.x - a.x != rect.right or b.y - a.y != rect.bottom):
        raise Rejected("Guide client mapping could not be verified.")
    return (a.x, a.y, b.x, b.y)


def _snapshot(target, controller):
    """Metadata only: never read text, capture pixels, or send target messages."""
    if type(target) is not native.WorkspaceTarget:
        raise Rejected("Desktop guides are limited to the selected practice workspace.")
    hwnd = target._window()
    if (not native.IsWindow(controller) or native.owner(controller) != os.getpid()
            or native.GetAncestor(controller, 2) != controller):
        raise Rejected("Guide controller identity changed.")
    focused = native.GetForegroundWindow()
    focused_root = native.GetAncestor(focused, 2) if focused else None
    if focused_root not in {hwnd, controller}:
        raise Rejected("Keep focus on the selected workspace or its console.")
    bounds = _client_bounds(hwnd)
    controls = tuple((name, control, _rect(control)) for name in target.control_names
                     for control in (target._control(name),))
    if target._window() != hwnd:
        raise Rejected("Selected workspace identity changed.")
    return hwnd, target.proc.pid, target.nonce, bounds, controls


def _clear_z_order(target_hwnd, bounds, popup=None):
    # Conservative check of only bounds of windows above the selected target.
    # Never inspect any other window's title, text, identity, or pixels.
    seen = set()
    previous = _GetWindow(target_hwnd, 3)  # GW_HWNDPREV
    while previous:
        if previous in seen or len(seen) >= 256:
            raise Rejected("Guide visibility could not be verified.")
        seen.add(previous)
        if previous != popup and native.IsWindowVisible(previous):
            if _intersects(bounds, _rect(previous)):
                raise Rejected("The guide point is covered; place the windows side by side.")
        previous = _GetWindow(previous, 3)


def _paint(hwnd, placement, text):
    ps = _PAINTSTRUCT()
    hdc = _BeginPaint(hwnd, C.byref(ps))
    if not hdc:
        raise Rejected("Guide marker could not be painted.")
    left, top, right, bottom = placement.bounds
    cx, cy = placement.center[0] - left, placement.center[1] - top
    brushes = []
    try:
        transparent = _CreateSolidBrush(TRANSPARENT_KEY)
        if not transparent:
            raise Rejected("Guide marker could not be painted.")
        brushes.append(transparent)
        full = W.RECT(0, 0, right - left, bottom - top)
        if not _FillRect(hdc, C.byref(full), transparent):
            raise Rejected("Guide marker could not be painted.")
        hollow = _GetStockObject(5)  # NULL_BRUSH
        if not hollow:
            raise Rejected("Guide marker could not be painted.")
        oldbrush = native.SelectObject(hdc, hollow)
        try:
            for thickness, color in ((5, 0x002A2216), (3, 0x0000D9FF)):
                pen = _CreatePen(0, thickness, color)
                if not pen:
                    raise Rejected("Guide marker could not be painted.")
                oldpen = native.SelectObject(hdc, pen)
                try:
                    if not _Ellipse(hdc, cx - RADIUS, cy - RADIUS,
                                    cx + RADIUS + 1, cy + RADIUS + 1):
                        raise Rejected("Guide marker could not be painted.")
                finally:
                    native.SelectObject(hdc, oldpen)
                    native.DeleteObject(pen)
        finally:
            native.SelectObject(hdc, oldbrush)
        if placement.label is not None:
            x1, y1, x2, y2 = placement.label
            label = W.RECT(x1 - left, y1 - top, x2 - left, y2 - top)
            background = _CreateSolidBrush(0x002A2216)
            if not background:
                raise Rejected("Guide marker could not be painted.")
            brushes.append(background)
            if not _FillRect(hdc, C.byref(label), background):
                raise Rejected("Guide marker could not be painted.")
            label.left += 4
            label.right -= 4
            _SetBkMode(hdc, 1)  # transparent text background
            _SetTextColor(hdc, 0x00FFFFFF)
            font = _GetStockObject(17)  # DEFAULT_GUI_FONT
            oldfont = native.SelectObject(hdc, font)
            try:
                # SINGLELINE | VCENTER | END_ELLIPSIS | NOPREFIX
                _DrawText(hdc, "Guide: " + text, -1, C.byref(label), 0x8824)
            finally:
                native.SelectObject(hdc, oldfont)
    finally:
        for brush in brushes:
            native.DeleteObject(brush)
        _EndPaint(hwnd, C.byref(ps))


class GuideOverlay:
    """Native overlay scoped to one verified app-owned WorkspaceTarget."""

    def __init__(self, root, target):
        native.ensure_windows()
        if type(target) is not native.WorkspaceTarget:
            raise Rejected("Desktop guides are limited to the selected practice workspace.")
        self.target = target
        controller = native.GetAncestor(root.winfo_id(), 2)
        if not controller or native.owner(controller) != os.getpid():
            raise Rejected("Guide controller identity could not be verified.")
        self.controller = controller
        self._thread = None
        self._stop = None
        self._hwnd = None
        self._ready = None
        self._success = False
        self._closed = False
        self._failure_stage = "WORKER-START"

    @property
    def visible(self):
        hwnd = self._hwnd
        try:
            return bool(hwnd and native.IsWindow(hwnd)
                        and native.owner(hwnd) == os.getpid() and native.IsWindowVisible(hwnd))
        except Rejected:
            return False

    def _run(self, approved, placement, text, stop, ready):
        hwnd = None
        registered = False
        instance = None
        window_class = "AeroGuide_" + secrets.token_hex(10)
        painted = False
        paint_failed = False

        @native.WNDPROC
        def proc(window, message, wp, lp):
            nonlocal painted, paint_failed
            if message == 0x0084:  # WM_NCHITTEST
                return -1  # HTTRANSPARENT
            if message == 0x0021:  # WM_MOUSEACTIVATE
                return 3  # MA_NOACTIVATE
            if message == 0x0014:  # WM_ERASEBKGND
                return 1
            if message == 0x000F:  # WM_PAINT
                try:
                    _paint(window, placement, text)
                    painted = True
                except Exception:
                    paint_failed = True
                    stop.set()
                return 0
            if message in (0x0010, 0x0002):  # WM_CLOSE / WM_DESTROY
                stop.set()
                return 0
            return _DefProc(window, message, wp, lp)

        try:
            self._failure_stage = "SNAPSHOT"
            if stop.is_set() or _snapshot(self.target, self.controller) != approved:
                return
            self._failure_stage = "PRE-CREATE-Z-ORDER"
            _clear_z_order(approved[0], placement.bounds)
            self._failure_stage = "REGISTER"
            instance = _GetModuleHandle(None)
            wc = _WNDCLASS(0, proc, 0, 0, instance, None, None, None, None, window_class)
            if not instance or not _RegisterClass(C.byref(wc)):
                return
            registered = True
            self._failure_stage = "CREATE"
            left, top, right, bottom = placement.bounds
            hwnd = _CreateWindow(EX_STYLES, window_class, "Aero visual guide",
                                 0x80000000, left, top, right - left, bottom - top,
                                 None, None, instance, None)
            if not hwnd:
                return
            self._hwnd = hwnd
            self._failure_stage = "LAYERED"
            if not _Layered(hwnd, TRANSPARENT_KEY, 255, 1):
                return
            self._failure_stage = "PRE-SHOW-SNAPSHOT"
            if stop.is_set() or _snapshot(self.target, self.controller) != approved:
                return
            self._failure_stage = "PRE-SHOW-Z-ORDER"
            _clear_z_order(approved[0], placement.bounds, hwnd)
            foreground = native.GetForegroundWindow()
            expiry = time.monotonic() + TTL_SECONDS
            # Use the same nonactivating topmost reveal/readback as the
            # actual owned native popup primitive; avoid requiring the
            # final visible Z-order invariant while still hidden.
            self._failure_stage = "SHOW-TOPMOST"
            popup._show_verified_topmost(hwnd, placement.bounds, foreground)
            self._failure_stage = "POST-SHOW-SNAPSHOT"
            if stop.is_set() or _snapshot(self.target, self.controller) != approved:
                return
            self._failure_stage = "POST-SHOW-Z-ORDER"
            _clear_z_order(approved[0], placement.bounds, hwnd)
            self._failure_stage = "PAINT"
            _InvalidateRect(hwnd, None, True)
            _UpdateWindow(hwnd)
            if (paint_failed or not painted or stop.is_set()
                    or _GetWindowLong(hwnd, -20) & EX_STYLES != EX_STYLES
                    or native.GetForegroundWindow() != foreground):
                return
            # Verify actual own-HWND hit-test before ready; no input event.
            self._failure_stage = "HIT-TEST"
            if (not popup._hit_transparent(hwnd, placement.center)
                    or native.GetForegroundWindow() != foreground):
                return
            self._failure_stage = "FINAL-SNAPSHOT"
            if stop.is_set() or _snapshot(self.target, self.controller) != approved:
                return
            _clear_z_order(approved[0], placement.bounds, hwnd)
            self._success = True
            ready.set()
            msg = _MSG()
            while not stop.is_set() and time.monotonic() < expiry:
                # Pump only our window, then recheck without activating.
                for _ in range(64):
                    if not _PeekMessage(C.byref(msg), hwnd, 0, 0, 1):
                        break
                    _DispatchMessage(C.byref(msg))
                if (stop.is_set() or not native.IsWindow(hwnd)
                        or not native.IsWindowVisible(hwnd)
                        or _GetWindowLong(hwnd, -20) & EX_STYLES != EX_STYLES
                        or _snapshot(self.target, self.controller) != approved
                        or _rect(hwnd) != placement.bounds):
                    break
                _clear_z_order(approved[0], placement.bounds, hwnd)
                stop.wait(POLL_SECONDS)
        except popup.PopupRevealRejected as exc:
            self._failure_stage = exc.stage
        except Exception:
            pass  # No raw OS details or target information are retained.
        finally:
            if hwnd:
                _ShowWindow(hwnd, 0)  # SW_HIDE, on owning native thread
                _DestroyWindow(hwnd)
            if registered:
                _UnregisterClass(window_class, instance)
            self._hwnd = None
            ready.set()
            _OVERLAY_SLOT.release()

    def show(self, point: tuple[float, float], text: str = ""):
        if self._closed:
            raise Rejected("Desktop guide is closed.")
        self.hide()
        approved = _snapshot(self.target, self.controller)
        placement = _placement(approved[3], point, text)
        _clear_z_order(approved[0], placement.bounds)
        if not _OVERLAY_SLOT.acquire(blocking=False):
            raise Rejected("Another guide is still closing.")
        stop, ready = threading.Event(), threading.Event()
        self._stop, self._ready, self._success = stop, ready, False
        self._failure_stage = "WORKER-START"
        try:
            worker = threading.Thread(target=self._run,
                                      args=(approved, placement, text, stop, ready),
                                      name="aero-guide-overlay", daemon=True)
            self._thread = worker
            worker.start()
        except BaseException:
            _OVERLAY_SLOT.release()
            raise
        if not ready.wait(0.8) or not self._success or not self.visible:
            self.hide()
            # Fixed stage identifiers only; never log HWNDs, titles, text,
            # raw OS/provider exceptions or arbitrary application metadata.
            raise Rejected("Desktop guide could not be safely displayed. Stage: " +
                           ("VISIBILITY-LOST" if self._success else self._failure_stage))

    def hide(self):
        if self._stop:
            self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(0.35)

    def close(self):
        self._closed = True
        self.hide()
