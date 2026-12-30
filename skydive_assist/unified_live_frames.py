"""One finite active-lane-only live image gate for explicit unified consent.

Reuses the exact native per-child source/sink guards. A shared wrapper owns
one global cadence, total capture/send budget and deadline; switching never
recreates a child gate or revives a prior image. No inactive capture or
provider task authority.
"""
import threading
import time
from .control_session import UnifiedSessionAuthority
from .scoped_live_frames import ScopedLiveFrames, MAX_CAPTURES, MAX_SENDS, MAX_SECONDS, INTERVAL
from .session import Rejected


class UnifiedLiveFrames:
    def __init__(self,authority,*,lease_current,idle_current,capture_idle,target_current,media_marker,clock=time.monotonic):
        if (type(authority) is not UnifiedSessionAuthority or authority.allow_live_frames is not True
                or not all(callable(x) for x in (lease_current,idle_current,capture_idle,target_current,media_marker,clock))):
            raise Rejected("Exact separate unified live-frame consent required.")
        self.authority=authority;self._clock=clock
        self._deadline=min(authority.deadline,clock()+MAX_SECONDS)
        self._state=threading.Lock();self._capture_slot=threading.Lock()
        self._closed=False;self._generation=0;self._pending=None;self._next=clock()
        self._gates={}
        for lane,scope in authority.live_scopes:
            def current(scope=scope):
                try:return (not self._closed and self._clock()<=self._deadline and self.authority.active_live_scope is scope and lease_current() is True)
                except Exception:return False
            self._gates[scope]=ScopedLiveFrames(scope,lease_current=current,idle_current=idle_current,
                capture_idle=lambda scope=scope:capture_idle() if self.authority.active_live_scope is scope else None,
                target_current=lambda sample,scope=scope:self.authority.active_live_scope is scope and target_current(sample) is True,
                media_marker=media_marker,clock=clock)
        if not self._gates:raise Rejected("No separately approved unified streaming source.")

    def _gate(self):return self._gates.get(self.authority.active_live_scope)
    @property
    def counters(self):
        pairs=[gate.counters for gate in self._gates.values()]
        return sum(x for x,_ in pairs),sum(y for _,y in pairs)
    @property
    def active(self):
        gate=self._gate();captures,sends=self.counters
        with self._state:pending=self._pending is not None
        return (not self._closed and self._clock()<=self._deadline and self.authority.remaining_seconds>0
                and (captures<MAX_CAPTURES or pending) and sends<MAX_SENDS and gate is not None and gate.active)
    @property
    def activity(self):
        gate=self._gate();return gate.activity if gate is not None else None

    def invalidate(self):
        with self._state:
            self._generation+=1;self._pending=None
        for gate in self._gates.values():gate.invalidate()

    def close(self):
        with self._state:
            self._closed=True;self._generation+=1;self._pending=None
        for gate in self._gates.values():gate.close()

    def capture(self):
        if not self._capture_slot.acquire(blocking=False):return None
        try:
            gate=self._gate();captures,sends=self.counters;now=self._clock()
            with self._state:
                if self._closed:return None
                if now>self._deadline or captures>=MAX_CAPTURES or sends>=MAX_SENDS:
                    exhausted=True
                else:exhausted=False
                if not exhausted and (gate is None or now<self._next):return None
                if not exhausted:
                    self._next=now+INTERVAL;self._pending=None;generation=self._generation
            if exhausted:self.close();return None
            if self.authority.remaining_seconds<=0:self.close();return None
            # Child performs its own active-scope/foreground/media checks,
            # exact raw frame validation, change gate and one-use ticket.
            epoch=gate._epoch()
            if epoch is None:
                gate.invalidate()
                return None
            frame=gate.capture()
            if frame is None:return None
            with self._state:
                if (self._closed or generation!=self._generation or self._gate() is not gate
                        or gate._epoch()!=epoch):
                    return None
                self._pending=(gate,frame,generation,epoch)
            return frame
        finally:self._capture_slot.release()

    def consume(self,frame):
        with self._state:
            pending=self._pending
            if (self._closed or pending is None or frame is not pending[1]
                    or pending[2]!=self._generation or self._clock()>self._deadline):return False
            self._pending=None
        gate,_,generation,epoch=pending
        if self._gate() is not gate or gate._epoch()!=epoch or self.counters[1]>=MAX_SENDS:return False
        if gate.consume(frame) is not True:return False
        with self._state:
            # Even a switch away and back (same child object) or an atomic
            # VAD onset after the child's check invalidates final transport.
            return (not self._closed and generation==self._generation
                    and self._gate() is gate and gate._epoch()==epoch)
