"""One-use idle live-screen delivery tickets for an explicitly armed scope.

This is a local source/sink gate, not native input, provider action authority,
or desktop-wide capture. The trusted controller/runner owns the actual
nonblocking shared capture/action lane and supplies only its exact owned app.
No raw frame is cached as a fallback; an image already handed to the network
cannot be recalled. The synchronous final guard performs no UIA capture.
"""
from dataclasses import dataclass, field
import threading
import time
import math

from .agent_native import AgentNativeTarget
from .agent_session import Observation, same_observation, validate_observation
from .control_session import ControlSession
from .control_screen import _current_host
from .desktop_broker import DesktopFrame, _validate_frame
from .freefall_frame_gate import inspect_fresh
from .public_browser import PublicBrowserTarget, BrowserObservation
from .session import Rejected


MAX_SECONDS = 120
MAX_CAPTURES = 120
MAX_SENDS = 120
INTERVAL = 1.0
TICKET_AGE = 1.0


@dataclass(frozen=True)
class LiveFrameSample:
    """Trusted runner's actual owned native observation, never model JSON."""
    target: object = field(repr=False)
    observation: object = field(repr=False)
    reviewed: Observation | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _Ticket:
    generation: int
    scope_epoch: tuple
    sample: LiveFrameSample = field(repr=False)
    png: bytes = field(repr=False)
    source_key: tuple = field(repr=False)
    revision: str = field(repr=False)
    captured_at: float


def _identity_key(identity):
    # Same non-public local identity key as the ControlRunner.
    return ":".join(str(getattr(identity, name)) for name in
                    ("app", "hwnd", "pid", "creation_time", "nonce"))


def _true(callback, *args):
    try:
        return callback(*args) is True
    except Exception:
        return False


class ScopedLiveFrames:
    """Finite separately consented idle image source and one-use sink guard.

    `capture_idle` must serialize capture with the actual runner action lock;
    None means no current eligible target, paused, or lane occupied. It must
    never activate a window. `target_current(sample)` is a trusted lightweight
    metadata/foreground/ownership check, not a model callback or UIA worker.
    `lease_current` and `idle_current` include local Stop, new VAD, pause and
    controller generation. The owner also calls invalidate immediately on
    those events, even if a callback remains in flight.
    """

    def __init__(self, scope, *, lease_current, idle_current, capture_idle,
                 target_current, media_marker=lambda:(), clock=time.monotonic):
        if (type(scope) is not ControlSession or scope.allow_live_frames is not True
                or scope.allow_provider_frames is not True or scope.hands_free_consent is not True
                or not all(callable(x) for x in (lease_current,idle_current,capture_idle,target_current,media_marker,clock))):
            raise Rejected("Live screen requires separate exact hands-free session consent.")
        now=clock()
        if type(now) not in (int,float) or not math.isfinite(now):
            raise Rejected("Invalid live screen clock.")
        self.scope=scope
        self._lease_current=lease_current
        self._idle_current=idle_current
        self._capture_idle=capture_idle
        self._target_current=target_current
        self._media_marker=media_marker
        self._clock=clock
        self._started=now
        self._deadline=min(now+MAX_SECONDS,scope.deadline)
        self._state=threading.Lock()
        self._capture_slot=threading.Lock()
        self._generation=0
        self._closed=False
        self._next=now
        self._captures=0
        self._sends=0
        self._seen=set()
        self._ticket=None
        self._baseline=None
        self._baseline_source=None
        self._activity=None
        self._target=None

    def _time_ok(self):
        try:
            now=self._clock()
            return (type(now) in (int,float) and math.isfinite(now) and
                    self._started<=now<=self._deadline)
        except Exception:
            return False

    @property
    def active(self):
        scope_live=self.scope.remaining_seconds>0
        with self._state:
            return (not self._closed and self._time_ok() and scope_live and
                    self._sends<MAX_SENDS and (self._captures<MAX_CAPTURES or self._ticket is not None))

    @property
    def activity(self):
        with self._state:return self._activity

    @property
    def counters(self):
        with self._state:return self._captures,self._sends

    def invalidate(self):
        """Immediate transient revocation; old capture cannot publish later."""
        with self._state:
            self._generation+=1
            self._ticket=None
            self._baseline=None
            self._baseline_source=None
            self._activity=None

    def close(self):
        """Permanent revocation, including any outstanding ticket or worker."""
        with self._state:
            self._closed=True
            self._generation+=1
            self._ticket=None
            self._baseline=None
            self._baseline_source=None
            self._activity=None
            self._target=None
            self._seen.clear()

    def _epoch(self):
        if not self._time_ok() or not _true(self._lease_current) or not _true(self._idle_current):
            return None
        try:
            scope_epoch=self.scope.idle_frame_epoch()
            marker=self._media_marker()
            return (scope_epoch,marker) if scope_epoch is not None and type(marker) is tuple else None
        except Exception:
            return None

    def _foreground(self,sample):
        try:
            target=sample.target
            if type(target) is PublicBrowserTarget:
                return target._require_foreground()==target.identity.hwnd
            if type(target) is AgentNativeTarget:
                return target._foreground()==target.identity.hwnd
        except Exception:
            pass
        return False

    def _validate_sample(self,sample,now):
        """Full fresh frame validation before bounded local change analysis."""
        if type(sample) is not LiveFrameSample or not _true(self._target_current,sample) or not self._foreground(sample):
            raise Rejected("Live screen target is not the exact current foreground app.")
        target=sample.target
        observed=sample.observation
        if type(target) is PublicBrowserTarget and not self.scope.selected_structural:
            if (type(observed) is not BrowserObservation or type(observed.frame) is not DesktopFrame or
                    observed.frame.identity!=target.identity or sample.reviewed is not None or
                    self.scope.current_target_identity("chrome")!=_identity_key(target.identity) or
                    target.scope.hosts!=self.scope.approved_hosts or observed.url!=self.scope.current_browser_url):
                raise Rejected("Live Chrome frame is outside the approved source.")
            frame=observed.frame
            _validate_frame(frame,target.identity,now)
            if (frame.saved_path or frame.saved_sha256 or frame.verified_text or
                    _current_host(observed,self.scope.approved_hosts) is None):
                raise Rejected("Live Chrome frame is not a committed approved public document.")
            source=("chrome",target.identity,observed.url)
        elif type(target) is AgentNativeTarget and self.scope.selected_structural:
            if (type(observed) is not Observation or type(sample.reviewed) is not Observation or
                    target._known_navigation is not True or target.requires_action_review is not False):
                raise Rejected("Live selected app lacks exact reviewed ordinary scope.")
            validate_observation(observed,target.identity,now)
            # A retained verified baseline need not be recent, but its immutable
            # structure and pixels must remain exactly equal to the new frame.
            validate_observation(sample.reviewed,target.identity,sample.reviewed.captured_at)
            if not same_observation(observed,sample.reviewed) or observed.png!=sample.reviewed.png:
                raise Rejected("Live selected app changed without an independently verified transition.")
            frame=observed
            source=("selected",target.identity,observed.state_digest)
        else:
            raise Rejected("Live screen cannot capture another application or private document.")
        if not 0<=now-frame.captured_at<=TICKET_AGE:
            raise Rejected("Live frame is too old for a fresh one-use delivery ticket.")
        return frame,source

    def _source_current(self,ticket):
        """Final lightweight exact source/target check; never calls UIA capture."""
        sample=ticket.sample
        try:
            if not (_true(self._target_current,sample) and self._foreground(sample)):
                return False
            target=sample.target
            if type(target) is PublicBrowserTarget:
                return (ticket.source_key==("chrome",target.identity,self.scope.current_browser_url)
                        and self.scope.current_target_identity("chrome")==_identity_key(target.identity)
                        and target.scope.hosts==self.scope.approved_hosts)
            if type(target) is AgentNativeTarget:
                return (self.scope.selected_structural and target._known_navigation is True
                        and target.requires_action_review is False and
                        ticket.source_key==("selected",target.identity,sample.reviewed.state_digest))
        except Exception:
            pass
        return False

    def capture(self):
        """Return current one-use bytes, or None (paused/invalid/no new frame)."""
        if not self._capture_slot.acquire(blocking=False):
            return None
        try:
            if not self._time_ok() or self.scope.remaining_seconds<=0:
                self.close()
                return None
            epoch=self._epoch()
            if epoch is None:
                self.invalidate()
                return None
            now=self._clock()
            with self._state:
                if self._closed or not self._time_ok() or self._sends>=MAX_SENDS:
                    return None
                if self._captures>=MAX_CAPTURES:
                    self._closed=True
                    self._ticket=None
                    self._baseline=None
                    return None
                if now<self._next:
                    return None
                self._captures+=1
                self._next=now+INTERVAL
                generation=self._generation
                # An unsent ticket is never revived by a duplicate capture.
                if self._ticket is not None:
                    self._baseline=None
                    self._baseline_source=None
                self._ticket=None
                baseline=self._baseline
                prior_source=self._baseline_source
            try:
                sample=self._capture_idle()
                if sample is None or self._epoch()!=epoch:
                    self.invalidate()
                    return None
                frame,source=self._validate_sample(sample,self._clock())
                with self._state:
                    if (self._closed or generation!=self._generation or frame.revision in self._seen or
                            (self._target is not None and self._target is not sample.target)):
                        return None
                activity,next_baseline=inspect_fresh(frame.png,frame.width,frame.height,frame.captured_at,
                                                       baseline if prior_source==(epoch,source) else None)
                # Create a unique bytes object, so replay of same-valued bytes
                # (including a previous heartbeat) cannot consume this ticket.
                png=memoryview(frame.png).tobytes()
                ticket=_Ticket(generation,epoch,sample,png,source,frame.revision,frame.captured_at)
                if self._epoch()!=epoch or not self._source_current(ticket):
                    self.invalidate()
                    return None
                with self._state:
                    if (self._closed or generation!=self._generation or not self._time_ok() or
                            not 0<=self._clock()-ticket.captured_at<=TICKET_AGE or
                            ticket.revision in self._seen):
                        return None
                    self._seen.add(ticket.revision)
                    self._target=sample.target
                    self._baseline=next_baseline
                    self._baseline_source=(epoch,source)
                    self._activity=activity
                    self._ticket=ticket if activity.kept else None
                    return png if activity.kept else None
            except Exception:
                # Raw native/private errors are never provider output. A failed
                # capture/validation requires a fresh explicit grant.
                self.close()
                return None
        finally:
            self._capture_slot.release()

    def consume(self,frame):
        """Transport's final one-use guard after serialization, before send."""
        with self._state:
            ticket=self._ticket
            if (self._closed or ticket is None or frame is not ticket.png or
                    self._sends>=MAX_SENDS or ticket.generation!=self._generation):
                return False
            # Consume before invoking any guard: even rejected delivery cannot
            # replay a ticket or race another provider send.
            self._ticket=None
        if (self._epoch()!=ticket.scope_epoch or not 0<=self._clock()-ticket.captured_at<=TICKET_AGE or
                not self._source_current(ticket) or self._epoch()!=ticket.scope_epoch):
            self.invalidate()
            return False
        with self._state:
            if (self._closed or ticket.generation!=self._generation or not self._time_ok() or
                    not 0<=self._clock()-ticket.captured_at<=TICKET_AGE or self._sends>=MAX_SENDS):
                return False
            self._sends+=1
            return True
