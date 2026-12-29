"""Independent audio and action leases; user input can revoke, never authorize."""
from dataclasses import dataclass
import secrets
import threading
import time
from .session import Rejected

@dataclass(frozen=True)
class LaneLease:
    lane: str
    generation: int
    nonce: str
    cancel: threading.Event

@dataclass(frozen=True)
class HeardReview:
    media_generation: int
    revision: int
    text: str
    updated_at: float

class ConcurrentSessionCoordinator:
    """One media lane and one native action lane, no queued action authority.

    Provider input transcription is an untrusted speech recognition signal.
    It can revoke an action; it never grants scope or executes a command.
    Only explicit controller user consent can create a new action lease.
    """
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.lock=threading.RLock()
        self._epochs={"media":0,"action":0}
        self._active={"media":None,"action":None}
        self._broker=None
        self._heard=""
        self._review_revision=0
        self._heard_at=0.

    def start(self,lane):
        if lane not in self._active:
            raise Rejected("Unknown session lane.")
        with self.lock:
            if self._active[lane] is not None:
                raise Rejected("That session lane is still active or cleaning up.")
            self._epochs[lane]+=1
            lease=LaneLease(lane,self._epochs[lane],secrets.token_hex(16),threading.Event())
            self._active[lane]=lease
            if lane=="media":
                self._heard=""
                self._review_revision+=1
                self._heard_at=0.
            return lease

    def current(self,lease):
        with self.lock:
            return (type(lease) is LaneLease and self._active.get(lease.lane) is lease
                    and not lease.cancel.is_set())

    def bind_broker(self,lease,broker):
        """A late broker after voice correction/Stop cannot acquire action authority."""
        with self.lock:
            if (not self.current(lease) or lease.lane!="action" or self._broker is not None):
                broker.stop()
                return False
            self._broker=broker
            return True

    def finish(self,lease):
        with self.lock:
            if self._active.get(lease.lane) is not lease:
                return False
            # Normal completion invalidates the lease without setting its
            # cancellation event, so already verified terminal UI evidence
            # can still be delivered. A prior cancelled lease stays cancelled.
            if lease.lane=="action" and self._broker is not None:
                self._broker.stop()
                self._broker=None
            if lease.lane=="media":
                self._heard=""
                self._review_revision+=1
                self._heard_at=0.
            self._active[lease.lane]=None
            return True

    def cancel_action(self):
        """Immediate cancellation only; media remains active."""
        with self.lock:
            lease=self._active["action"]
            if lease is None or lease.cancel.is_set():
                return False
            lease.cancel.set()
            if self._broker is not None:
                self._broker.stop()
            return True

    def cancel_media(self):
        with self.lock:
            lease=self._active["media"]
            if lease is None:
                return False
            lease.cancel.set()
            self._heard=""
            self._review_revision+=1
            return True

    def stop_all(self):
        with self.lock:
            self.cancel_action()
            self.cancel_media()

    def on_input_event(self,media_lease,event):
        """Accept only the actual internal provider-input DTO, never model output."""
        from .live_guidance import LiveUserEvent
        if type(event) is not LiveUserEvent:
            return False,None
        with self.lock:
            if not self.current(media_lease) or media_lease.lane!="media":
                return False,None
            if event.kind=="reset_review" and not event.text:
                self._heard=""
                self._review_revision+=1
                self._heard_at=0.
                return False,None
            if event.kind=="onset" and not event.text:
                # Provider's early nonempty input-transcription signal, not
                # inferred speaker playback or claimed instantaneous speech onset.
                self._heard_at=self.clock()
                return self.cancel_action(),None
            if (event.kind!="transcript_partial" or not isinstance(event.text,str)
                    or not event.text.strip() or len(event.text)>1000
                    or any(not ch.isprintable() and ch not in "\n\t" for ch in event.text)):
                return False,None
            disarmed=self.cancel_action()
            fragment=event.text
            # Providers may send incremental or cumulative fragments. Preserve
            # actual received text only; user explicitly reviews it before scope.
            if fragment.startswith(self._heard):
                self._heard=fragment
            elif not self._heard.endswith(fragment):
                self._heard=(self._heard+" "+fragment).strip() if self._heard else fragment
            self._heard=self._heard[-1000:]
            self._review_revision+=1
            self._heard_at=self.clock()
            return disarmed,HeardReview(media_lease.generation,self._review_revision,
                                        self._heard,self._heard_at)

    def current_review(self,media_lease):
        """Read an exact current input-transcription revision; not task authority."""
        with self.lock:
            if (not self.current(media_lease) or media_lease.lane!="media"
                    or not self._heard.strip()):
                return None
            return HeardReview(media_lease.generation,self._review_revision,self._heard,self._heard_at)

    def reviewed_text(self,media_lease,revision):
        """User initiated copy into editable request, not execution authority."""
        with self.lock:
            if (not self.current(media_lease) or media_lease.lane!="media"
                    or revision!=self._review_revision or not self._heard.strip()):
                raise Rejected("Heard text changed or media ended. Review the latest input.")
            value=self._heard
            self._heard=""
            self._review_revision+=1
            return value
