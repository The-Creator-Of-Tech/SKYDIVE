"""Bounded application-independent navigation, separate from model authority.

The user/controller creates an immutable session after exact selected-app
scope review. A planner proposes one semantic action; this broker owns fresh
observations, local policy, dispatch, Stop, and actual postcondition checks.
No arbitrary pointer, input text, shell, file, network, or unknown button
invocation is provided by this navigation lane.
"""
from dataclasses import dataclass
from io import BytesIO
from hashlib import sha256
import ntpath
import math
import re
import threading
import time
from typing import Protocol

from PIL import Image
from .semantic_window import SemanticWindow
from .session import Rejected

MAX_ACTIONS = 8
MAX_AGE = 10.0
MAX_TTL = 120
MAX_CONTROLS = 96
MAX_OBSERVATIONS = 32
OPS = frozenset({"scroll", "expand", "collapse", "select", "edit"})
EMPTY_HASH = sha256(b"").hexdigest()
EXPECTED = {"scroll": "scroll_changed", "expand": "expanded", "collapse": "collapsed", "select": "selected", "edit": "literal_verified"}
SCROLL_ROLES = frozenset({"pane", "document", "list", "tree", "group", "table", "scrollbar"})
EXPAND_ROLES = frozenset({"tree-item", "group"})
SELECT_ROLES = frozenset({"tab-item"})
ROLES = SCROLL_ROLES | EXPAND_ROLES | SELECT_ROLES | frozenset({
    "button", "checkbox", "combobox", "editor", "hyperlink", "menu-item",
    "radio-button", "slider", "spinner", "tab", "list-item", "text"})


@dataclass(frozen=True)
class AgentControl:
    id: str
    role: str
    name: str
    bounds: tuple[int, int, int, int]
    capabilities: tuple[str, ...]
    expanded: bool | None = None
    selected: bool | None = None
    scroll_vertical: float | None = None
    scroll_horizontal: float | None = None
    text_length: int | None = None
    text_sha256: str | None = None


@dataclass(frozen=True)
class Observation:
    identity: SemanticWindow
    revision: str
    captured_at: float
    state_digest: str
    png: bytes
    width: int
    height: int
    controls: tuple[AgentControl, ...]


@dataclass(frozen=True)
class GoalCheck:
    control_id: str
    field: str
    value: bool | float


@dataclass(frozen=True)
class AgentSession:
    """Controller-minted after explicit bounded app/objective consent."""
    identity: SemanticWindow
    objective: str
    epoch: int
    authorized_at: float
    ttl_seconds: int = MAX_TTL
    max_actions: int = MAX_ACTIONS
    allowed_ops: tuple[str, ...] = ("scroll", "expand", "collapse", "select")
    goal: GoalCheck | None = None
    literal_text: str | None = None
    literal_control_id: str | None = None


@dataclass(frozen=True)
class NextAction:
    kind: str
    control_id: str
    direction: str = ""
    amount: int = 1
    expected: str = ""
    text: str = ""  # guide/done only; never native input


@dataclass(frozen=True)
class AgentReceipt:
    observation: Observation
    action: NextAction
    verified: bool
    completed: bool
    needs_review: bool
    action_count: int
    elapsed: float


class NavigationTarget(Protocol):
    identity: SemanticWindow
    def observe(self) -> Observation: ...
    def execute(self, action: NextAction, observed: Observation, cancel: threading.Event) -> None: ...


class StaleObservation(Rejected):
    """Pre-dispatch mismatch only; no native action crossed the gate."""


def _plain(value, limit, empty=False):
    return (type(value) is str and len(value) <= limit and (empty or bool(value.strip()))
            and all(c.isprintable() for c in value))


def _cid(value):
    return type(value) is str and re.fullmatch(r"ui-[0-9a-f]{24}", value) is not None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _percent(value):
    return value is None or (_number(value) and 0 <= value <= 100)


def _identity(value):
    return (type(value) is SemanticWindow and type(value.hwnd) is int and value.hwnd > 0
            and type(value.pid) is int and value.pid > 0
            and type(value.creation_time) is int and value.creation_time > 0
            and _plain(value.executable, 1024) and _plain(value.window_class, 128))


def _literal_digest(text):
    normalized = text.replace("\r\n","\n").replace("\r","\n")
    return len(normalized), sha256(normalized.encode("utf-8")).hexdigest()


def _literal_valid(text):
    return (type(text) is str and 1 <= len(text) <= 1000 and bool(text.strip())
            and all(c.isprintable() or c in "\n\r\t" for c in text))


def _literal_identity(identity):
    return _identity(identity) and ntpath.basename(identity.executable).casefold() == "notepad.exe"


def _validate_goal(goal):
    if type(goal) is not GoalCheck or not _cid(goal.control_id) or type(goal.field) is not str:
        raise Rejected("Invalid explicit navigation goal.")
    if goal.field in {"expanded", "selected"}:
        if type(goal.value) is not bool:
            raise Rejected("Invalid explicit navigation goal.")
    elif goal.field in {"scroll_vertical", "scroll_horizontal"}:
        if goal.value is None or not _percent(goal.value):
            raise Rejected("Invalid explicit navigation goal.")
    else:
        raise Rejected("Unsupported final navigation proof.")


def validate_scope(scope, now=None):
    now = time.monotonic() if now is None else now
    if (type(scope) is not AgentSession or not _identity(scope.identity) or
            not _plain(scope.objective, 1000) or type(scope.epoch) is not int or scope.epoch < 0 or
            not _number(scope.authorized_at) or not _number(now)
            or type(scope.ttl_seconds) is not int or not 1 <= scope.ttl_seconds <= MAX_TTL
            or not 0 <= now - scope.authorized_at <= scope.ttl_seconds
            or type(scope.max_actions) is not int or not 1 <= scope.max_actions <= MAX_ACTIONS
            or type(scope.allowed_ops) is not tuple or any(type(v) is not str or v not in OPS for v in scope.allowed_ops)
            or len(set(scope.allowed_ops)) != len(scope.allowed_ops) or not scope.allowed_ops):
        raise Rejected("A valid current explicit selected-app navigation session is required.")
    if "edit" in scope.allowed_ops:
        if (scope.allowed_ops != ("edit",) or scope.goal is not None
                or not _literal_identity(scope.identity) or not _literal_valid(scope.literal_text)
                or not _cid(scope.literal_control_id)):
            raise Rejected("Literal edit needs separate exact fresh Notepad and text review.")
    elif scope.literal_text is not None or scope.literal_control_id is not None:
        raise Rejected("Navigation scope cannot authorize a literal edit.")
    if scope.goal is not None:
        _validate_goal(scope.goal)


def validate_observation(obs, scope_or_identity, now=None):
    """Strict local validation of immutable, bounded, fresh native evidence."""
    identity = scope_or_identity.identity if type(scope_or_identity) is AgentSession else scope_or_identity
    now = time.monotonic() if now is None else now
    if (type(obs) is not Observation or not _identity(identity) or obs.identity != identity
            or type(obs.revision) is not str or re.fullmatch(r"[0-9a-f]{32}", obs.revision) is None
            or type(obs.state_digest) is not str or re.fullmatch(r"[0-9a-f]{64}", obs.state_digest) is None
            or not _number(obs.captured_at) or not 0 <= now-obs.captured_at <= MAX_AGE
            or type(obs.width) is not int or type(obs.height) is not int
            or not 1 <= obs.width <= 3840 or not 1 <= obs.height <= 2160 or obs.width*obs.height > 8_400_000
            or type(obs.png) is not bytes or not 1 <= len(obs.png) <= 4_000_000
            or type(obs.controls) is not tuple or len(obs.controls) > MAX_CONTROLS):
        raise Rejected("Native navigation observation is invalid, stale or outside selected scope.")
    try:
        with Image.open(BytesIO(obs.png), formats=["PNG"]) as img:
            if img.format != "PNG" or img.size != (obs.width, obs.height):
                raise ValueError
            img.verify()
    except Exception:
        raise Rejected("Native navigation PNG is invalid.") from None
    seen = set()
    for c in obs.controls:
        if (type(c) is not AgentControl or not _cid(c.id) or c.id in seen
                or type(c.role) is not str or c.role not in ROLES or not _plain(c.name, 128, True)
                or type(c.bounds) is not tuple or len(c.bounds) != 4
                or any(type(v) is not int for v in c.bounds)
                or type(c.capabilities) is not tuple
                or any(type(v) is not str or v not in OPS for v in c.capabilities)
                or len(set(c.capabilities)) != len(c.capabilities)
                or (c.expanded is not None and type(c.expanded) is not bool)
                or (c.selected is not None and type(c.selected) is not bool)
                or not _percent(c.scroll_vertical) or not _percent(c.scroll_horizontal)
                or ((c.text_length is None) != (c.text_sha256 is None))
                or (c.text_length is not None and
                    (c.role != "editor" or not _literal_identity(identity)
                     or type(c.text_length) is not int or not 0 <= c.text_length <= 1000
                     or type(c.text_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", c.text_sha256) is None))
                or ("edit" in c.capabilities and
                    (c.role != "editor" or c.text_length != 0 or c.text_sha256 != EMPTY_HASH
                     or not _literal_identity(identity)))):

            raise Rejected("Native navigation control evidence is malformed.")
        l,t,r,b = c.bounds
        if not 0 <= l < r <= obs.width or not 0 <= t < b <= obs.height:
            raise Rejected("Native navigation control is outside the visible selected app.")
        seen.add(c.id)


def same_observation(a, b):
    """Semantic/layout equality, not a claim that document pixels cannot change."""
    return (type(a) is Observation and type(b) is Observation and a.identity == b.identity
            and a.state_digest == b.state_digest and (a.width,a.height)==(b.width,b.height)
            and a.controls == b.controls)


same_observation_state = same_observation


def permitted_actions(scope, observation):
    """Local conservative roles and trusted discovered pattern/state intersection."""
    if type(scope) is not AgentSession or type(observation) is not Observation or observation.identity != scope.identity:
        raise Rejected("Navigation scope mismatch.")
    allowed = set(scope.allowed_ops)
    out = {}
    for c in observation.controls:
        ops = []
        caps = set(c.capabilities) & allowed
        if "scroll" in caps and c.role in SCROLL_ROLES and (c.scroll_vertical is not None or c.scroll_horizontal is not None):
            ops.append("scroll")
        if "expand" in caps and c.role in EXPAND_ROLES and c.expanded is False:
            ops.append("expand")
        if "collapse" in caps and c.role in EXPAND_ROLES and c.expanded is True:
            ops.append("collapse")
        if "select" in caps and c.role in SELECT_ROLES and c.selected is False:
            ops.append("select")
        if ("edit" in caps and scope.allowed_ops == ("edit",)
                and c.id == scope.literal_control_id and c.role == "editor"
                and _literal_identity(scope.identity) and _literal_valid(scope.literal_text)
                and c.text_length == 0 and c.text_sha256 == EMPTY_HASH):
            ops.append("edit")
        if ops:
            out[c.id] = tuple(ops)
    return out


def _control(observation, cid):
    return next((c for c in observation.controls if c.id == cid), None)


def validate_action(action, scope, observation):
    """Untrusted planner output cannot select arbitrary control, text or coordinate."""
    if (type(action) is not NextAction or type(action.kind) is not str or
            type(action.control_id) is not str or type(action.direction) is not str
            or type(action.amount) is not int or action.amount != 1
            or type(action.expected) is not str or not _plain(action.text, 600, True)):
        raise Rejected("Malformed navigation proposal.")
    if action.kind in {"guide", "done"}:
        if action.direction or action.expected or (action.kind=="done" and action.control_id):
            raise Rejected("Invalid read-only guidance or final review.")
        if action.kind=="guide" and (_control(observation,action.control_id) is None or not action.text.strip()):
            raise Rejected("Guide must refer to a reviewed visible control.")
        return
    if (action.kind not in OPS or action.kind not in permitted_actions(scope, observation).get(action.control_id, ())
            or action.expected != EXPECTED[action.kind] or action.text):
        raise Rejected("Navigation action is outside actual observed approved capabilities.")
    c = _control(observation, action.control_id)
    if action.kind == "scroll":
        if action.direction not in {"up","down","left","right"}:
            raise Rejected("Invalid navigation scroll direction.")
        value = c.scroll_vertical if action.direction in {"up","down"} else c.scroll_horizontal
        if value is None or (action.direction in {"up","left"} and value <= 0) or (action.direction in {"down","right"} and value >= 100):
            raise Rejected("Observed scroll direction is unavailable or at boundary.")
    elif action.direction:
        raise Rejected("Only scrolling accepts a direction.")


def goal_satisfied(scope, observation):
    goal = scope.goal
    if goal is None:
        return False
    c = _control(observation,goal.control_id)
    if c is None:
        return False
    actual = getattr(c,goal.field,None)
    if goal.field in {"expanded","selected"}:
        return type(actual) is bool and actual is goal.value
    return actual is not None and abs(actual-goal.value) <= .01


def verify_transition(action, before, after, scope=None):
    """Independent trusted postcondition; a changed digest alone is insufficient."""
    old, new = _control(before,action.control_id), _control(after,action.control_id)
    if before.state_digest == after.state_digest or old is None or new is None or old.role != new.role or old.name != new.name:
        return False
    if action.kind == "edit":
        if (type(scope) is not AgentSession or scope.allowed_ops != ("edit",)
                or scope.literal_control_id != action.control_id or not _literal_valid(scope.literal_text)
                or old.role != "editor" or old.text_length != 0 or old.text_sha256 != EMPTY_HASH
                or old.id != new.id or "edit" in new.capabilities):
            return False
        length,digest = _literal_digest(scope.literal_text)
        return new.text_length == length and new.text_sha256 == digest
    if action.kind == "expand":
        return old.expanded is False and new.expanded is True
    if action.kind == "collapse":
        return old.expanded is True and new.expanded is False
    if action.kind == "select":
        return old.selected is False and new.selected is True
    if action.kind == "scroll":
        field = "scroll_vertical" if action.direction in {"up","down"} else "scroll_horizontal"
        a,b = getattr(old,field),getattr(new,field)
        return (a is not None and b is not None and
                (b > a if action.direction in {"down","right"} else b < a))
    return False


class PolicyBroker:
    """One scoped native lane, no queued calls, independent Stop and verification."""
    def __init__(self, scope, target, *, guard_ok, clock=time.monotonic, cancel=None):
        validate_scope(scope, clock())
        if target.identity != scope.identity or not callable(guard_ok):
            raise Rejected("Exact selected target and independent activity guard required.")
        self.scope, self.target, self.guard_ok, self.clock = scope,target,guard_ok,clock
        if cancel is not None and not isinstance(cancel,threading.Event):
            raise Rejected("Navigation cancellation token is invalid.")
        self._cancel=cancel if cancel is not None else threading.Event()
        self._closed=False
        self._lane=threading.Lock()
        self._current=None
        self._seen=set()
        self._actions=0
        self._stale=0
        self._completed=False

    @property
    def cancel(self): return self._cancel
    @property
    def completed(self): return self._completed

    def stop(self):
        self._cancel.set()
        self._closed=True
        self._current=None

    def _finish(self):
        # Terminal review/completion revokes this broker, not a shared user
        # cancellation token (which would erase the verified receipt).
        self._closed=True
        self._current=None

    def close(self):
        """Revoke completed/reviewed authority without canceling receipt delivery.

        If a worker still owns the native lane, closing is a Stop instead.
        Caller must use stop() for user interruption, not close().
        """
        if not self._lane.acquire(blocking=False):
            self.stop()
            return
        try:
            self._finish()
        finally:
            self._lane.release()

    def _check(self):
        if self._cancel.is_set() or self._closed:
            raise Rejected("Navigation stopped. No further action authorized.")
        try:
            validate_scope(self.scope,self.clock())
            if self.target.identity != self.scope.identity or self.guard_ok() is not True:
                raise Rejected("Navigation scope or activity guard changed.")
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Navigation scope or activity guard unavailable.") from None

    def _capture(self):
        self._check()
        if len(self._seen) >= MAX_OBSERVATIONS:
            self.stop()
            raise Rejected("Navigation observation limit reached.")
        try:
            obs=self.target.observe()
            self._check()
            validate_observation(obs,self.scope,self.clock())
            if obs.revision in self._seen:
                raise Rejected("Native navigation reused an observation revision.")
            self._seen.add(obs.revision)
            return obs
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Native navigation observation failed.") from None

    def observe(self):
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another navigation operation is active; nothing queued.")
        try:
            self._current=None
            self._current=self._capture()
            return self._current
        finally:
            self._lane.release()

    def step(self, action, observed):
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another navigation operation is active; nothing queued.")
        dispatched=False
        try:
            self._check()
            if observed is not self._current:
                raise Rejected("Navigation proposal did not use the exact current observation.")
            validate_observation(observed,self.scope,self.clock())
            validate_action(action,self.scope,observed)
            fresh=self._capture()
            self._current=None
            if not same_observation(observed,fresh):
                self._stale += 1
                if self._stale > 2:
                    self.stop()
                    raise Rejected("Selected app repeatedly changed before dispatch.")
                raise StaleObservation("Selected app changed before dispatch; no input sent. Re-observe.")
            validate_action(action,self.scope,fresh)
            self._check()
            if action.kind in {"guide","done"}:
                done=action.kind=="done" and goal_satisfied(self.scope,fresh)
                self._completed=done
                # Closing after a final/guide review avoids fresh authority.
                self._finish()
                return AgentReceipt(fresh,action,done,done,not done,self._actions,self.clock()-self.scope.authorized_at)
            if self._actions >= self.scope.max_actions:
                raise Rejected("Navigation action limit reached.")
            self._actions+=1
            dispatched=True
            # Native adapter must check same exact scope/foreground/semantic
            # action state and this cancel token immediately before UIA call.
            if action.kind == "edit":
                # Separate actual fresh Notepad adapter only. Literal is
                # local scope data, NEVER model action text.
                execute_literal = getattr(self.target,"execute_literal",None)
                if not callable(execute_literal):
                    raise Rejected("Selected target has no verified local literal edit adapter.")
                execute_literal(action,fresh,self.scope.literal_text,self._cancel)
            else:
                self.target.execute(action,fresh,self._cancel)
            self._check()
            result=self._capture()
            if not verify_transition(action,fresh,result,self.scope):
                raise Rejected("Actual navigation postcondition was not verified. No further action.")
            self._check()
            self._completed=action.kind=="edit" or goal_satisfied(self.scope,result)
            self._current=result
            receipt=AgentReceipt(result,action,True,self._completed,False,self._actions,self.clock()-self.scope.authorized_at)
            if self._completed:
                self._finish()
            return receipt
        except StaleObservation:
            if dispatched:
                self.stop()
                raise Rejected("Navigation changed after native dispatch; result uncertain.") from None
            raise
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Native navigation execution or verification failed.") from None
        finally:
            self._lane.release()
