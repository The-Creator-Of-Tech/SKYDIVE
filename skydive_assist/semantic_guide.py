"""Read-only marker for one explicitly reviewed semantic app control.

No input or capture. The exact selected target must revalidate its last
approved frame and visible semantic metadata before and during display.
Document content/pixel equality is not established by metadata verification.
"""
import ctypes as C
import os
import secrets
import threading
import time

from . import desktop_native as adapter
from . import native_popup as popup
from . import win32 as native
from .semantic_window import SemanticWindowTarget, SemanticFrame, SemanticControl
from .semantic_guidance import SemanticExplanation, _frame_payload
from .session import Rejected

SEMANTIC_CHECK_INTERVAL = 0.2
MAX_SEMANTIC_AGE = 1.0
_CHECK_SLOT = threading.Lock()


def _guide_point(frame, explanation, identity, now):
    if (type(frame) is not SemanticFrame or frame.identity != identity
            or type(explanation) is not SemanticExplanation or not isinstance(explanation.text, str)
            or not 1 <= len(explanation.text) <= 600 or not explanation.text.isprintable()
            or type(explanation.control_id) is not str):
        raise Rejected("Approve an exact observed semantic control and guidance first.")
    _frame_payload(frame, now)  # validates local supplied PNG and bounded metadata only
    matching = [item for item in frame.controls
                if type(item) is SemanticControl and item.id == explanation.control_id]
    if len(matching) != 1:
        raise Rejected("Guide control is not in the reviewed selected app.")
    l,t,r,b = matching[0].bounds
    return ((l+r-1)/2 / max(1,frame.width-1),
            (t+b-1)/2 / max(1,frame.height-1))


def _placement(geometry, point, label=""):
    if (type(geometry) is not tuple or len(geometry) != 4
            or any(type(v) is not int for v in geometry)):
        raise Rejected("Guide geometry is outside supported application bounds.")
    x, y, width, height = geometry
    return popup._placement((x, y, x+width, y+height), point, label)


def _cheap_geometry(identity, controller):
    """Fast local window metadata only, used to keep the popup responsive."""
    if (not native.IsWindow(controller) or native.owner(controller) != os.getpid()
            or native.GetAncestor(controller, 2) != controller):
        raise Rejected("Guide controller is no longer available.")
    handle = identity.hwnd
    if (native.GetForegroundWindow() != handle or not native.IsWindow(handle)
            or native.owner(handle) != identity.pid
            or not native.IsWindowVisible(handle) or native.IsIconic(handle)):
        raise Rejected("Guide target lost its exact foreground or window identity.")
    return adapter._geometry(handle)


class SemanticGuide:
    """Use controller HWND resolved on Tk main thread; show on a worker thread."""

    def __init__(self, controller_hwnd: int, target, frame: SemanticFrame,
                 explanation: SemanticExplanation, *, cancel=None, label=""):
        native.ensure_windows()
        if type(target) is not SemanticWindowTarget:
            raise Rejected("Semantic guide requires the exact selected read-only application.")
        if type(controller_hwnd) is not int or controller_hwnd <= 0:
            raise Rejected("Native guide controller is invalid.")
        controller = native.GetAncestor(controller_hwnd, 2)
        if not controller or not native.IsWindow(controller) or native.owner(controller) != os.getpid():
            raise Rejected("Native guide controller identity could not be verified.")
        if cancel is not None and not isinstance(cancel, threading.Event):
            raise Rejected("Native guide requires a valid cancellation token.")
        self.target = target
        self.frame = frame
        self.explanation = explanation
        self.identity = target.identity
        self.controller = controller
        self.point = _guide_point(frame, explanation, self.identity, time.monotonic())
        # The controller must explicitly display the exact optional label
        # before obtaining consent. No arbitrary provider-supplied label.
        if (type(label) is not str or (label and
                (label != explanation.text or len(label) > popup.MAX_LABEL or not label.isprintable()))):
            raise Rejected("Guide label must be the exact separately reviewed short explanation.")
        self.label = label
        self.cancel = cancel or threading.Event()
        self._stop = threading.Event()
        self._checker_stop = threading.Event()
        self._ready = threading.Event()
        self._checker_ok = threading.Event()
        self._lock = threading.Lock()
        self._last_check = 0.0
        self._checker = None
        self._thread = None
        self._hwnd = None
        self._success = False
        self._closed = False
        self._shown = False
        self._verified_hit_transparent=False

    def _cancelled(self):
        return self.cancel.is_set() or self._stop.is_set() or self._closed

    @property
    def visible(self):
        hwnd = self._hwnd
        try:
            return bool(hwnd and native.IsWindow(hwnd)
                        and native.owner(hwnd) == os.getpid() and native.IsWindowVisible(hwnd))
        except Rejected:
            return False

    def _check_worker(self, geometry, digest):
        try:
            while not self._cancelled() and not self._checker_stop.is_set():
                started = time.monotonic()
                self.target.verify_frame(self.frame)
                current_geometry = _cheap_geometry(self.identity, self.controller)
                if self._cancelled() or self._checker_stop.is_set():
                    return
                if (self.target.identity != self.identity or current_geometry != geometry
                        ):
                    self._stop.set()
                    return
                # A stale or blocked semantic call can't perpetually renew
                # visibility merely by finishing eventually.
                if time.monotonic() - started > MAX_SEMANTIC_AGE:
                    self._stop.set()
                    return
                with self._lock:
                    self._last_check = time.monotonic()
                self._checker_ok.set()
                if self._checker_stop.wait(SEMANTIC_CHECK_INTERVAL):
                    return
        except Exception:
            self._stop.set()
        finally:
            _CHECK_SLOT.release()

    def _start_checker(self, geometry, digest):
        if not _CHECK_SLOT.acquire(blocking=False):
            raise Rejected("Another selected app guide verification is still completing.")
        try:
            self._checker = threading.Thread(target=self._check_worker,
                                             args=(geometry, digest),
                                             name="aero-desktop-guide-check", daemon=True)
            self._checker.start()
        except BaseException:
            _CHECK_SLOT.release()
            raise

    def _current(self, geometry, placement, hwnd=None):
        if self._cancelled() or self.target.identity != self.identity:
            return False
        if _cheap_geometry(self.identity, self.controller) != geometry:
            return False
        with self._lock:
            current = time.monotonic() - self._last_check <= MAX_SEMANTIC_AGE
        if not current:
            return False
        popup._clear_z_order(self.identity.hwnd, placement.bounds, hwnd)
        return True

    def _run(self, geometry, placement):
        hwnd = None
        registered = False
        instance = None
        window_class = "AeroDesktopGuide_" + secrets.token_hex(10)
        painted = False
        paint_failed = False

        @native.WNDPROC
        def proc(window, message, wp, lp):
            nonlocal painted, paint_failed
            if message == 0x0084:  # WM_NCHITTEST
                return -1  # HTTRANSPARENT
            if message == 0x0021:  # WM_MOUSEACTIVATE
                return 3  # MA_NOACTIVATE
            if message == 0x0014:
                return 1
            if message == 0x000F:
                try:
                    popup._paint(window, placement, self.label)
                    painted = True
                except Exception:
                    paint_failed = True
                    self._stop.set()
                return 0
            if message in (0x0010, 0x0002):
                self._stop.set()
                return 0
            return popup._DefProc(window, message, wp, lp)

        try:
            # Never show until an independent current semantic check completed.
            if not self._checker_ok.wait(MAX_SEMANTIC_AGE) or not self._current(geometry, placement):
                return
            instance = popup._GetModuleHandle(None)
            wc = popup._WNDCLASS(0, proc, 0, 0, instance, None, None, None, None, window_class)
            if not instance or not popup._RegisterClass(C.byref(wc)):
                return
            registered = True
            left, top, right, bottom = placement.bounds
            hwnd = popup._CreateWindow(popup.EX_STYLES, window_class, "Aero desktop guide",
                                       0x80000000, left, top, right-left, bottom-top,
                                       None, None, instance, None)
            if not hwnd:
                return
            self._hwnd = hwnd
            if not popup._Layered(hwnd, popup.TRANSPARENT_KEY, 255, 1):
                return
            if not self._current(geometry, placement, hwnd):
                return
            foreground = native.GetForegroundWindow()
            if (not popup._SetWindowPos(hwnd, native.HWND(-1), left, top, right-left,
                                       bottom-top, popup.SWP_NOACTIVATE)
                    or popup._GetWindowLong(hwnd, -20) & popup.EX_STYLES != popup.EX_STYLES
                    or native.GetForegroundWindow() != foreground):
                return
            if not self._current(geometry, placement, hwnd):
                return
            expiry = time.monotonic() + popup.TTL_SECONDS
            if (not popup._SetWindowPos(hwnd, None, left, top, right-left, bottom-top,
                                       popup.SWP_NOACTIVATE | popup.SWP_NOZORDER
                                       | popup.SWP_SHOWWINDOW)
                    or not native.IsWindowVisible(hwnd)
                    or popup._rect(hwnd) != placement.bounds
                    or popup._GetWindowLong(hwnd, -20) & popup.EX_STYLES != popup.EX_STYLES
                    or native.GetForegroundWindow() != foreground):
                return
            popup._InvalidateRect(hwnd, None, True)
            popup._UpdateWindow(hwnd)
            if (paint_failed or not painted or
                    not self._current(geometry, placement, hwnd)):
                return
            # Actual HWND hit-test on the owning native message thread; no
            # mouse event or focus change is generated by WM_NCHITTEST.
            if (not popup._hit_transparent(hwnd, placement.center)
                    or native.GetForegroundWindow() != foreground):
                return
            self._verified_hit_transparent=True
            self._success = True
            self._ready.set()
            msg = popup._MSG()
            while not self._cancelled() and time.monotonic() < expiry:
                for _ in range(64):
                    if not popup._PeekMessage(C.byref(msg), hwnd, 0, 0, 1):
                        break
                    popup._DispatchMessage(C.byref(msg))
                if (not native.IsWindow(hwnd) or not native.IsWindowVisible(hwnd)
                        or popup._GetWindowLong(hwnd, -20) & popup.EX_STYLES != popup.EX_STYLES
                        or popup._rect(hwnd) != placement.bounds
                        or not self._current(geometry, placement, hwnd)):
                    break
                self._stop.wait(popup.POLL_SECONDS)
        except Exception:
            pass
        finally:
            self._checker_stop.set()
            if hwnd:
                popup._ShowWindow(hwnd, 0)
                popup._DestroyWindow(hwnd)
            if registered:
                popup._UnregisterClass(window_class, instance)
            self._hwnd = None
            self._ready.set()
            popup._OVERLAY_SLOT.release()

    def show(self):
        """Revalidate the exact foreground selection, then show one marker."""
        if self._shown or self._cancelled():
            raise Rejected("Desktop guide approval was already used or cancelled.")
        self._shown = True
        if not popup._OVERLAY_SLOT.acquire(blocking=False):
            raise Rejected("Another guide is still closing.")
        worker_started = False
        try:
            _guide_point(self.frame, self.explanation, self.identity, time.monotonic())
            if self.target.identity != self.identity:
                raise Rejected("Guide target identity changed.")
            geometry = _cheap_geometry(self.identity, self.controller)
            self.target.verify_frame(self.frame)
            if self._cancelled() or _cheap_geometry(self.identity,self.controller) != geometry:
                raise Rejected("Guide state changed. Review a fresh control preview.")
            if (self.frame.width,self.frame.height) != geometry[2:]:
                raise Rejected("Guide frame and native geometry do not match.")
            placement = _placement(geometry, self.point, self.label)
            popup._clear_z_order(self.identity.hwnd, placement.bounds)
            self._start_checker(geometry, self.frame.state_digest)
            self._thread = threading.Thread(target=self._run, args=(geometry, placement),
                                            name="aero-desktop-guide", daemon=True)
            self._thread.start()
            worker_started = True
            if not self._ready.wait(MAX_SEMANTIC_AGE + 0.5) or not self._success or not self.visible:
                raise Rejected("Desktop guide could not be safely displayed.")
        except BaseException:
            self.close()
            raise
        finally:
            if not worker_started:
                popup._OVERLAY_SLOT.release()

    @property
    def pending(self):
        return bool((self._thread and self._thread.is_alive()) or (self._checker and self._checker.is_alive()))

    def close(self):
        self._closed = True
        self._stop.set()
        self._checker_stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(0.35)
