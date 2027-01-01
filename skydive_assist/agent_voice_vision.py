"""Explicit selected-window visual context for a sealed Talk & Act session.

Only the locally reviewed native targets may supply frames. Idle observation
uses their existing privacy/foreground/UIA checks. While a native task owns
the action lane, accept only an observation from that same existing broker;
never start a second native observer, activate, select or execute anything.
"""
from dataclasses import dataclass, field
import threading
import time
import math
from .agent_native import AgentNativeTarget
from .agent_session import Observation, validate_observation, MAX_APPROVAL_AGE
from .session import Rejected

MAX_FRAME_AGE=1.5
MAX_SHARE_SECONDS=120
FRAME_INTERVAL=1.


def _true(fn,*args):
    try:
        return fn(*args) is True
    except Exception:
        return False


@dataclass(frozen=True)
class _ImageTicket:
    marker: tuple
    target: object = field(repr=False)
    frame: Observation = field(repr=False)
    epoch: int


class AgentVoiceVision:
    """One-session frame source and one-use final delivery guard.

    All callbacks are local controller-owned; no model output can mint source
    IDs or consent. Focus outside the approved set pauses delivery. A changed
    selection, detached app, stop or expired consent permanently closes it.
    The final guard does not do a new UIA capture; already submitted bytes
    cannot be recalled. Previous snapshots are not proof of present UI state.
    """
    def __init__(self,pairs,*,authorized,lease_current,selection_current,marker,
                 foreground,clock=time.monotonic,deadline=None):
        if (authorized is not True or type(pairs) is not tuple or not 1<=len(pairs)<=4
                or not all(callable(x) for x in (lease_current,selection_current,marker,foreground,clock))):
            raise Rejected("Live vision needs explicit exact reviewed-window consent.")
        now=clock()
        if type(now) not in (float,int) or not math.isfinite(now):
            raise Rejected("Invalid live vision clock.")
        targets={}
        for item in pairs:
            if type(item) is not tuple or len(item)!=2:
                raise Rejected("Invalid reviewed visual window.")
            target,frame=item
            # Literal-editor sessions and arbitrary target types are excluded.
            if type(target) is not AgentNativeTarget or target.identity.hwnd in targets:
                raise Rejected("Live vision only supports exact reviewed ordinary app targets.")
            validate_observation(frame,target.identity,now,max_age=MAX_APPROVAL_AGE)
            targets[target.identity.hwnd]=target
        self._targets=targets
        self._lease_current=lease_current
        self._selection_current=selection_current
        self._marker=marker
        self._foreground=foreground
        self._clock=clock
        self._deadline=min(now+MAX_SHARE_SECONDS,deadline if type(deadline) in (float,int) and math.isfinite(deadline) else now+MAX_SHARE_SECONDS)
        self._lock=threading.RLock()
        self._capture_lock=threading.Lock()
        self._closed=False
        self._epoch=0
        self._ticket=None
        self._offered=None
        self._next=now
        self._last_sent=None
        self._last_dispatched=None
        self._last_context=None

    def close(self):
        with self._lock:
            self._closed=True
            self._epoch+=1
            self._ticket=self._offered=self._last_sent=self._last_dispatched=self._last_context=None

    def invalidate(self):
        """Revoke pending observations on input/task transitions, remain opted in."""
        with self._lock:
            self._epoch+=1
            self._ticket=self._offered=self._last_sent=self._last_dispatched=None

    def _live(self):
        with self._lock:
            if self._closed:
                return False
        if (not _true(self._lease_current) or not _true(self._selection_current)
                or self._clock()>=self._deadline or any(getattr(t,"_closed",True) for t in self._targets.values())):
            self.close()
            return False
        return True

    def _current_marker(self):
        try:
            marker=self._marker()
            return marker if type(marker) is tuple and len(marker)>=2 and marker[0] in {"idle","task"} else None
        except Exception:
            return None

    def _foreground_target(self):
        try:
            return self._targets.get(self._foreground())
        except Exception:
            return None

    @property
    def active(self):
        return self._live()

    @property
    def sharing(self):
        """Actual recent sent image, same scope and foreground; not mere consent."""
        if not self._live():
            return False
        with self._lock:
            last=self._last_sent
            return bool(last is not None and last[0] is self._foreground_target()
                        and 0<=self._clock()-last[1]<=MAX_FRAME_AGE
                        and last[2]==self._current_marker())

    @property
    def context_available(self):
        """A recently delivered snapshot can inform voice; NOT current UI proof."""
        if not self._live():
            return False
        with self._lock:
            item=self._last_context
            return bool(item is not None and item[0] is self._foreground_target()
                        and 0<=self._clock()-item[1]<=3.)

    def _target_current(self,target,frame):
        if (type(frame) is not Observation or frame.identity!=target.identity
                or target is not self._foreground_target()
                or getattr(target,"_last",None) is not frame
                or not 0<=self._clock()-frame.captured_at<=MAX_FRAME_AGE):
            return False
        # Existing native metadata identity/ordinary-window/popup checks, not
        # a new UIA operation. Any failure denies this image.
        try:
            return (target._foreground()==target.identity.hwnd and target is self._foreground_target()
                    and getattr(target,"_last",None) is frame and frame.identity==target.identity
                    and 0<=self._clock()-frame.captured_at<=MAX_FRAME_AGE)
        except Exception:
            if target is self._foreground_target():
                self.close()  # identity/privacy check failed on selected foreground
            return False

    def offer_task(self,frame,marker):
        """Receive an actual broker-owned observation; never capture here."""
        if not self._live() or type(frame) is not Observation or type(marker) is not tuple or len(marker)<2 or marker[0]!="task":
            return False
        target=self._foreground_target()
        if target is None or not self._target_current(target,frame):
            return False
        with self._lock:
            if self._closed or marker!=self._current_marker():
                return False
            self._offered=_ImageTicket(marker,target,frame,self._epoch)
            return True

    def try_begin_action(self):
        """Reserve capture/act admission before controller publishes a lease.

        Nonblocking: an in-flight idle observation must finish before any
        new native action starts, even if its frame was just invalidated.
        The controller holds this lock through action lease publication and
        actual worker startup. Later capture sees the active lease and may
        consume only existing broker observations.
        """
        return self._capture_lock.acquire(blocking=False)

    def end_action_start(self):
        self._capture_lock.release()

    def capture(self):
        """Frame source executed on the existing bounded callback worker."""
        if not self._capture_lock.acquire(blocking=False):
            return None
        try:
            if not self._live():
                return None
            now=self._clock()
            marker=self._current_marker()
            target=self._foreground_target()
            with self._lock:
                if self._closed or now<self._next or marker is None or target is None:
                    return None
                self._next=now+FRAME_INTERVAL
                self._ticket=None
                epoch=self._epoch
                offered=self._offered if marker[0]=="task" else None
                self._offered=None
            if marker[0]=="task":
                # Never independently observe a window while native execution
                # owns the action lane, including modal/transition periods.
                if offered is None or offered.marker!=marker or offered.target is not target or offered.epoch!=epoch:
                    return None
                frame=offered.frame
            else:
                if not self._live() or marker!=self._current_marker():
                    return None
                try:
                    if target._foreground()!=target.identity.hwnd:
                        return None
                    frame=target.observe()
                except Exception:
                    # Native privacy/identity checks rejected capture. No
                    # fallback to cached frames or other windows.
                    if target is self._foreground_target():
                        self.close()
                    return None
            if not self._live() or marker!=self._current_marker() or not self._target_current(target,frame):
                return None
            try:
                validate_observation(frame,target.identity,self._clock())
            except Rejected:
                return None
            with self._lock:
                if self._closed or epoch!=self._epoch or marker!=self._current_marker() or not self._target_current(target,frame):
                    return None
                self._ticket=_ImageTicket(marker,target,frame,epoch)
                return frame.png
        finally:
            self._capture_lock.release()

    def consume(self,png):
        """One-use final delivery check immediately before websocket submission."""
        if not self._live():
            return False
        with self._lock:
            ticket=self._ticket
            self._ticket=None
            if (self._closed or ticket is None or ticket.epoch!=self._epoch
                    or png is not ticket.frame.png or ticket.marker!=self._current_marker()
                    or not self._target_current(ticket.target,ticket.frame)):
                return False
            # Only the exact current native image is eligible. This is local
            # dispatch proof, not provider receipt or image understanding.
            self._last_dispatched=(ticket.target,self._clock(),ticket.marker)
            return True

    def note_sent(self):
        # Called only after the existing websocket send returned successfully.
        with self._lock:
            value=self._last_dispatched
            self._last_dispatched=None
            if (not self._closed and value is not None and value[0] is self._foreground_target()
                    and value[2]==self._current_marker() and self._live()):
                self._last_sent=value
                self._last_context=(value[0],value[1])
                return True
            return False
