"""Bounded, consented selected-window observations; no desktop-wide capture.

The controller owns user consent and delivery. This session only returns real
frames from a previously reviewed exact native target. It never opens another
window, uploads, clicks, retains a frame archive or starts a background thread.
Invoke next_frame from the controller's single observation worker. A native
task must hold the same capture gate for its entire run (including preview and
verification); do not acquire an independent vision frame during that task.
"""
import math
import threading
import time

from .desktop_broker import MAX_FRAME_AGE, _identity_valid, _same_state, _validate_frame
from .desktop_native import DesktopTarget
from .freefall_frame_gate import inspect_fresh
from .session import Rejected


class VisionSession:
    """One read-only preview scope, valid until a change, timeout or Stop.

    reviewed_frame is the exact user-reviewed local preview. Creating this
    object is the caller's explicit consent boundary, not an action authority.
    The initial and subsequent frames must be fresh, same selected identity,
    same reviewed semantic state, foreground verified by DesktopTarget and
    never a saved local filename. No automatic scope expansion or resumption.
    """
    def __init__(self, target, reviewed_frame, *, gate=None, ttl_seconds=300,
                 interval_seconds=1.0, change_gate=False, clock=time.monotonic):
        if type(target) is not DesktopTarget or not _identity_valid(target.identity):
            raise Rejected("A verified selected Windows application is required.")
        if (type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300
                or type(interval_seconds) not in (int, float)
                or not math.isfinite(interval_seconds) or not 1 <= interval_seconds <= 10
                or type(change_gate) is not bool):
            raise Rejected("Invalid selected-screen observation duration or cadence.")
        now = clock()
        _validate_frame(reviewed_frame, target.identity, now)
        if reviewed_frame.saved_path:
            raise Rejected("Saved local filenames are not eligible for continuous screen sharing.")
        self._target = target
        self._identity = target.identity
        self._reviewed = reviewed_frame
        self._clock = clock
        self._deadline = now + ttl_seconds
        self._interval = interval_seconds
        self._next = now
        self._gate = gate if gate is not None else threading.Lock()
        self._state = threading.Lock()
        self._stop = threading.Event()
        self._pending = False
        self._recent = None
        self._seen = {reviewed_frame.revision}
        self._change_gate = change_gate
        self._baseline = None
        self._activity = None

    @property
    def activity(self):
        """Latest local visual activity counters/geometry; not action evidence."""
        with self._state:
            return self._activity

    @property
    def identity(self):
        return self._identity

    @property
    def active(self):
        if self._clock() >= self._deadline:
            self.stop()
        return not self._stop.is_set()

    @property
    def pending(self):
        with self._state:
            return self._pending

    def stop(self):
        """Invalidate immediately; in-flight capture results are discarded."""
        self._stop.set()
        with self._state:
            self._reviewed = None
            self._recent = None
            self._seen.clear()
            self._baseline = None
            self._activity = None

    def _check(self):
        if not self.active:
            raise Rejected("Selected screen observation stopped or expired.")
        if self._target.identity != self._identity:
            self.stop()
            raise Rejected("Selected application identity changed; select and review again.")

    def next_frame(self):
        """One fresh local app frame, or None if cadence/gate currently busy.

        The native adapter independently checks exact foreground/identity before
        and after observation; any failure stops this session. The controller
        must check its own consent/stop token immediately before provider send.
        """
        self._check()
        if not self._gate.acquire(blocking=False):
            return None
        try:
            self._check()
            with self._state:
                if self._pending or self._clock() < self._next:
                    return None
                self._pending = True
                # Once a new capture starts, no superseded frame is current
                # for delivery. A skipped duplicate must not revive it.
                self._recent = None
            try:
                self._check()
                frame = self._target.capture()
                self._check()
                _validate_frame(frame, self._identity, self._clock())
                # Check stop inside lock before publishing any frame. No old
                # frames returned after a changed selected scope or Stop.
                with self._state:
                    if self._stop.is_set() or self._clock() >= self._deadline:
                        raise Rejected("Selected screen observation stopped or expired.")
                    if (self._reviewed is None or frame.revision in self._seen or frame.saved_path
                            or not _same_state(self._reviewed, frame)):
                        raise Rejected("Selected application content changed; review and authorize again.")
                    baseline = self._baseline
                # Perform bounded advisory pixel analysis outside the state
                # lock; Stop can invalidate immediately during this work.
                # Only a fresh identity/state-validated frame reaches it.
                activity = next_baseline = None
                if self._change_gate:
                    activity, next_baseline = inspect_fresh(
                        frame.png, frame.width, frame.height, frame.captured_at, baseline)
                self._check()
                with self._state:
                    # Frame was already strictly validated before analysis
                    # and DesktopFrame is frozen; recheck freshness instead
                    # of redundantly decoding/verifying the same immutable PNG.
                    now = self._clock()
                    if (self._stop.is_set() or now >= self._deadline
                            or not 0 <= now-frame.captured_at <= MAX_FRAME_AGE
                            or self._reviewed is None or self._target.identity != self._identity
                            or frame.revision in self._seen or frame.saved_path
                            or not _same_state(self._reviewed, frame)):
                        raise Rejected("Selected screen observation stopped, stale or changed.")
                    self._seen.add(frame.revision)
                    self._next = self._clock() + self._interval
                    if activity is not None:
                        self._baseline = next_baseline
                        self._activity = activity
                    kept = activity is None or activity.kept
                    self._recent = frame if kept else None
                # Return only the current freshly captured image. Neither
                # matching pixels nor the advisory heartbeat can authorize input.
                return frame if kept else None
            except Rejected:
                self.stop()
                raise
            except Exception:
                self.stop()
                raise Rejected("Selected screen observation failed safely; select and review again.") from None
            finally:
                with self._state:
                    self._pending = False
        finally:
            self._gate.release()

    def check_delivery(self, frame):
        """Fail closed when an observation is no longer current for delivery.

        This is a final local pre-send check, not an atomic guarantee of
        cancellation for bytes already handed to a network transport.
        """
        self._check()
        _validate_frame(frame, self._identity, self._clock())
        with self._state:
            if (self._stop.is_set() or self._reviewed is None
                    or frame is not self._recent or frame.saved_path
                    or not _same_state(self._reviewed, frame)):
                raise Rejected("No current approved selected-app frame to deliver.")
