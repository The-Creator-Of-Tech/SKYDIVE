"""Original low-level Win32 popup primitives for the selected-app desktop guide.

No target-selection, practice runtime, capture, input or execution authority.
The actual DesktopGuide owns identity, foreground, semantics, scope and TTL.
"""
from dataclasses import dataclass
import ctypes as C
from ctypes import wintypes as W
import math
import sys
import threading

from . import win32 as native
from .freefall_guide_geometry import GuideArrow, scoped_guide_arrow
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
    arrow: GuideArrow | None = None


def _valid_point(point):
    return (isinstance(point, tuple) and len(point) == 2
            and all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1
                    for v in point))


def _placement(client, point, text=""):
    """Map normalized image coordinates to exact screen pixels; no mouse APIs."""
    if not _valid_point(point):
        raise Rejected("Guide point must be two finite normalized coordinates.")
    if not isinstance(text, str) or len(text) > MAX_LABEL or any(not c.isprintable() for c in text):
        raise Rejected("Guide label must be short printable text.")
    left, top, right, bottom = client
    width, height = right - left, bottom - top
    if not 1 <= width <= 3840 or not 1 <= height <= 2160 or width * height > 8_400_000:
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
    if text and label is None:
        raise Rejected("Approved guide label does not fit the selected app.")
    bounds = ring if label is None else (
        min(ring[0], label[0]), min(ring[1], label[1]),
        max(ring[2], label[2]), max(ring[3], label[3]))
    # Add a local, in-scope direction cue only to an already reviewed
    # labelled guide and only when its entire painted footprint fits.
    arrow = scoped_guide_arrow(client, (x, y), RADIUS, label) if label is not None else None
    if arrow is not None:
        a = arrow.bounds
        bounds = (min(bounds[0], a[0]), min(bounds[1], a[1]),
                  max(bounds[2], a[2]), max(bounds[3], a[3]))
    return Placement(bounds, (x, y), label, arrow)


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
    _Polyline = native.bind(native.g, "Polyline", W.BOOL,
                            native.HDC, C.POINTER(W.POINT), C.c_int)
    _SetBkMode = native.bind(native.g, "SetBkMode", C.c_int, native.HDC, C.c_int)
    _SetTextColor = native.bind(native.g, "SetTextColor", W.DWORD, native.HDC, W.DWORD)
    _DrawText = native.bind(native.u, "DrawTextW", C.c_int,
                            native.HDC, W.LPCWSTR, C.c_int, C.POINTER(W.RECT), W.UINT)


def _rect(hwnd):
    rect = W.RECT()
    if not native.GetWindowRect(hwnd, C.byref(rect)):
        raise Rejected("Guide window bounds could not be verified.")
    return (rect.left, rect.top, rect.right, rect.bottom)


class PopupRevealRejected(Rejected):
    """Fixed reveal stage, never raw window/provider data."""
    def __init__(self, stage):
        if stage not in ("SHOW-API", "SHOW-READBACK"):
            raise ValueError("Unknown popup reveal stage.")
        self.stage = stage
        super().__init__("GUIDE-" + stage + ": Native nonactivating popup reveal could not be verified.")


def _show_verified_topmost(hwnd, bounds, foreground):
    """One native nonactivating reveal, followed by exact HWND readback.

    Do not require final visible Z-order state of a still-hidden popup;
    callers validate their selected-target identity/occlusion before and
    immediately after this operation.
    """
    left, top, right, bottom = bounds
    if not _SetWindowPos(hwnd, native.HWND(-1), left, top, right-left,
                         bottom-top, SWP_NOACTIVATE | SWP_SHOWWINDOW):
        raise PopupRevealRejected("SHOW-API")
    if (not native.IsWindowVisible(hwnd) or _rect(hwnd) != bounds
            or _GetWindowLong(hwnd, -20) & EX_STYLES != EX_STYLES
            or native.GetForegroundWindow() != foreground):
        raise PopupRevealRejected("SHOW-READBACK")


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
                    if placement.arrow is not None:
                        # Only local Freefall-derived geometry is accepted;
                        # native Guide remains hit-transparent, nonactivating
                        # and scoped to the complete verified popup bounds.
                        arrow = placement.arrow
                        for line in ((arrow.start, arrow.tip),
                                     (arrow.head[0], arrow.tip, arrow.head[1])):
                            points = (W.POINT * len(line))(
                                *(W.POINT(x-left, y-top) for x, y in line))
                            if not _Polyline(hdc, points, len(line)):
                                raise Rejected("Guide arrow could not be painted.")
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
                if not _DrawText(hdc, "Guide: " + text, -1, C.byref(label), 0x8824):
                    raise Rejected("Guide label could not be painted.")
            finally:
                native.SelectObject(hdc, oldfont)
    finally:
        for brush in brushes:
            native.DeleteObject(brush)
        _EndPaint(hwnd, C.byref(ps))


def _hit_transparent(hwnd, center):
    """Verify the own popup's real signed hit-test result, not mouse injection."""
    x, y = center
    if not (-32768 <= x <= 32767 and -32768 <= y <= 32767):
        return False
    packed = C.c_int32(((y & 0xffff) << 16) | (x & 0xffff)).value
    answer = C.c_size_t()
    return bool(native.SendTimeout(hwnd, 0x0084, 0, packed, 0x0002 | 0x0020,
                                   250, C.byref(answer))
                and C.c_ssize_t(answer.value).value == -1)
