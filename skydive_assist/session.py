"""Model-independent trust boundary. Only immutable, explicitly approved actions."""
from dataclasses import dataclass
from hashlib import sha256
from threading import RLock
from time import monotonic
from typing import Protocol
import re
import secrets

MAX_NOTE = 8000

class Rejected(RuntimeError):
    """An unsafe, expired or inconsistent action was rejected."""

@dataclass(frozen=True)
class Frame:
    target: str
    png: bytes
    width: int
    height: int
    controls: tuple[str, ...]
    regions: tuple[tuple[str, tuple[int, int, int, int]], ...] = ()
    state_digest: str = ""

    @property
    def digest(self):
        return sha256(self.png + repr((self.width, self.height, self.controls, self.regions, self.state_digest)).encode()).hexdigest()

    @property
    def approval_digest(self):
        # Exact known native controls (not coordinates) expose all relevant
        # document/counter state. Caret blink and focus paint may vary without
        # changing that state. Trust only the adapter's complete state digest,
        # the control bounds, and dimensions. A target without such state
        # must match the actual captured image exactly.
        if not self.state_digest:
            return self.digest
        return sha256(repr((self.width, self.height, self.controls, self.regions,
                            self.state_digest)).encode()).hexdigest()

@dataclass(frozen=True)
class Action:
    kind: str
    control: str
    text: str = ""

    def validate(self):
        if not all(isinstance(v, str) for v in (self.kind, self.control, self.text)):
            raise Rejected("Action fields must be strings.")
        if self.kind == "click":
            if self.control not in {"count", "reset"} or self.text:
                raise Rejected("Only the workspace count/reset buttons may be clicked.")
        elif self.kind == "type":
            if self.control != "note" or not isinstance(self.text, str):
                raise Rejected("Only the workspace note field accepts text.")
            if not 1 <= len(self.text) <= MAX_NOTE:
                raise Rejected("Text must be 1–8000 characters.")
            if any(not c.isprintable() and c != "\n" for c in self.text):
                raise Rejected("Control characters and shortcuts are not permitted.")
        else:
            raise Rejected("Unknown or unsupported action.")

@dataclass(frozen=True)
class Proposal:
    token: str
    generation: int
    revision: str
    target: str
    digest: str
    created: float
    action: Action

class Target(Protocol):
    def capture(self) -> Frame: ...
    def execute(self, action: Action, observed_frame: Frame) -> None: ...
    def close(self) -> None: ...

class Session:
    """One selected target. Fresh capture and one-time approval are mandatory."""
    def __init__(self, max_age=20.0, clock=monotonic):
        self._lock = RLock()
        self._target = None
        self._frame = None
        self._revision = None
        self._generation = 0
        self._proposal = None
        self._paused = True
        self._max_age = max_age
        self._clock = clock

    @property
    def generation(self):
        with self._lock:
            return self._generation

    def select(self, target: Target):
        with self._lock:
            self._invalidate()
            self._target = target
            self._paused = False

    def _invalidate(self):
        self._generation += 1
        self._frame = None
        self._revision = None
        self._proposal = None

    def pause(self):
        with self._lock:
            self._paused = True
            self._invalidate()

    def resume(self):
        with self._lock:
            if self._target is None:
                raise Rejected("Select a workspace first.")
            self._paused = False
            self._invalidate()

    def stop(self):
        with self._lock:
            self._paused = True
            self._invalidate()
            self._target = None

    def capture(self):
        with self._lock:
            if self._paused or self._target is None:
                raise Rejected("Session stopped or paused.")
            self._proposal = None
            self._frame = self._revision = None
            self._frame = self._target.capture()
            self._revision = secrets.token_hex(16)
            return self._frame, self._revision, self._generation

    def propose(self, action, revision, generation):
        with self._lock:
            if self._paused or self._frame is None:
                raise Rejected("Capture the workspace first.")
            if generation != self._generation or revision != self._revision:
                raise Rejected("Stale request; capture again.")
            action.validate()
            if action.control not in self._frame.controls:
                raise Rejected("The requested control is not in the selected workspace.")
            self._proposal = Proposal(secrets.token_hex(16), self._generation, revision,
                                      self._frame.target, self._frame.approval_digest,
                                      self._clock(), action)
            return self._proposal

    def reject(self):
        with self._lock:
            self._proposal = None

    def approve(self, token):
        with self._lock:
            current = self._proposal
            self._proposal = None
            if current is None or not isinstance(token, str) or not secrets.compare_digest(current.token, token):
                raise Rejected("No matching pending approval.")
            if self._paused or current.generation != self._generation:
                raise Rejected("Session changed.")
            if self._clock() - current.created > self._max_age:
                raise Rejected("Approval expired; capture again.")
            observed = self._target.capture()
            if (observed.target != current.target or observed.approval_digest != current.digest
                    or current.action.control not in observed.controls):
                raise Rejected("Workspace changed; review a fresh capture.")
            try:
                self._target.execute(current.action, observed)
            finally:
                self._invalidate()

class RequestEpoch:
    """UI-owned async task identity. Frame revision alone is insufficient."""
    def __init__(self):
        self._value = 0
    def invalidate(self):
        self._value += 1
        return self._value
    def accepts(self, value):
        return value == self._value

def parse_direct(request):
    """Explicit deterministic commands are a real offline control path, not AI."""
    if not isinstance(request, str):
        raise Rejected("Please type a request.")
    cmd = request.strip()
    if re.fullmatch(r"(click|press) (count|increment)( button)?", cmd, re.I):
        return Action("click", "count")
    if re.fullmatch(r"(click|press) reset( button)?", cmd, re.I):
        return Action("click", "reset")
    m = re.fullmatch(r"(?:type|write|set note:?) (.+)", cmd, re.I)
    if m:
        action = Action("type", "note", m.group(1))
        action.validate()
        return action
    raise Rejected("Offline commands: click count, click reset, or type <text>.")
