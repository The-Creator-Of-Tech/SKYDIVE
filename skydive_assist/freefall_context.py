"""Bounded evidence history for one locally authorized task.

Recent-history and feedback windows adapted from Freefall brain/loop.py
(_planner_history) and brain/prompt.py (build_context), upstream commit
548a00995765f6f5c8c3d8b6a3b9ddf98026ba88.
Copyright (c) 2026 Freefall contributors; MIT (see third-party notices).

Unlike command-text history, only trusted broker receipts enter verified
history. Historical context is not current visual evidence or authority.
No text, labels, pixels, paths, hashes, credentials, or model notes stored.
"""
from dataclasses import dataclass
import math
import re
import time

from .agent_session import (
    AgentReceipt, AgentSession, NextAction, Observation, OPS, EXPECTED,
    MAX_ACTIONS, MAX_TTL, verify_transition,
)
from .semantic_window import SemanticWindow
from .session import Rejected

HISTORY_LIMIT = 12
FEEDBACK_LIMIT = 6
FEEDBACK_CODES = frozenset({
    "observation_expired", "observation_changed", "no_verified_effect", "cycle_review",
})


def _id(value, prefix, length):
    return type(value) is str and re.fullmatch(prefix + "[0-9a-f]{" + str(length) + "}", value) is not None


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class _Evidence:
    step: int
    before_app: str
    after_app: str
    kind: str
    control: str
    direction: str
    expected: str
    native_dispatched: bool
    state_deltas: tuple[tuple[str, bool | float, bool | float], ...]

    def public(self):
        return {"step": self.step, "before_app": self.before_app, "after_app": self.after_app,
                "kind": self.kind, "control": self.control, "direction": self.direction,
                "expected": self.expected, "verified": True, "native_dispatched": self.native_dispatched,
                "state_deltas": [dict(field=f, before=a, after=b) for f,a,b in self.state_deltas],
                "trust": "verified historical effect; reobserve before action"}


class EvidenceContext:
    """Single-threaded local runner ledger; never an action authorization token."""

    def __init__(self, epoch, app_ids=("selected",), *, deadline, clock=time.monotonic):
        if (type(epoch) is not int or epoch < 0 or type(app_ids) is not tuple
                or not 1 <= len(app_ids) <= 4
                or (app_ids != ("selected",) and not all(_id(v, "app-", 24) for v in app_ids))
                or len(set(app_ids)) != len(app_ids) or not callable(clock)
                or not _finite(deadline)):
            raise Rejected("Invalid local evidence context scope.")
        now = clock()
        if not _finite(now) or not 0 < deadline-now <= MAX_TTL:
            raise Rejected("Invalid local evidence context deadline.")
        self._epoch = epoch
        self._apps = frozenset(app_ids)
        self._deadline = deadline
        self._clock = clock
        self._closed = False
        self._identities = {}
        self._history = []
        self._feedback = []
        self._last_step = 0

    def _check(self, epoch):
        now = self._clock()
        if (self._closed or type(epoch) is not int or epoch != self._epoch
                or not _finite(now) or now >= self._deadline):
            self.close()
            raise Rejected("Evidence context expired, revoked, or belongs to another task.")

    def close(self):
        self._closed = True
        self._history.clear()
        self._feedback.clear()
        self._identities.clear()

    def feedback(self, code, *, epoch):
        self._check(epoch)
        if type(code) is not str or code not in FEEDBACK_CODES:
            raise Rejected("Unrecognized local feedback code.")
        self._feedback.append(code)
        self._feedback = self._feedback[-FEEDBACK_LIMIT:]

    def snapshot(self, *, epoch):
        self._check(epoch)
        # Freefall _planner_history and build_context bound the model's
        # confirmed commands to the last 12 and recovery feedback to six.
        # Structures are projected anew, never exposing internal references.
        start = max(0, len(self._history) - HISTORY_LIMIT)
        return (tuple(entry.public() for entry in self._history[start:]),
                tuple(self._feedback[-FEEDBACK_LIMIT:]))

    def record(self, before, receipt, *, epoch, before_app="selected", after_app="selected", scope=None):
        self._check(epoch)
        if (type(before) is not Observation or type(receipt) is not AgentReceipt
                or receipt.verified is not True or receipt.needs_review is not False
                or type(receipt.completed) is not bool or type(receipt.action_count) is not int
                or not self._last_step < receipt.action_count <= MAX_ACTIONS
                or type(receipt.native_dispatched) is not bool
                or type(before_app) is not str or before_app not in self._apps
                or type(after_app) is not str or after_app not in self._apps):
            raise Rejected("Historical effect lacks a scoped verified broker receipt.")
        after, action = receipt.observation, receipt.action
        if (type(after) is not Observation or type(action) is not NextAction
                or type(before.identity) is not SemanticWindow or type(after.identity) is not SemanticWindow
                or not _id(before.revision, "", 32) or not _id(after.revision, "", 32)
                or not _id(before.state_digest, "", 64) or not _id(after.state_digest, "", 64)
                or not _finite(before.captured_at) or not _finite(after.captured_at)
                or before.captured_at > after.captured_at
                or before.identity == after.identity and before.revision == after.revision
                or type(action.kind) is not str or type(action.direction) is not str
                or type(action.expected) is not str or type(action.amount) is not int
                or action.amount != 1 or type(action.text) is not str or action.text != ""):
            raise Rejected("Malformed historical broker effect.")
        deltas = ()
        if action.kind == "switch":
            valid = (before_app != after_app and before.identity != after.identity
                     and action.control_id == after_app and action.direction == ""
                     and action.expected == "app_switched" and receipt.native_dispatched)
        else:
            directions = {"scroll": ("up", "down", "left", "right"),
                          "tab_focus": ("forward", "backward")}
            valid = (action.kind in OPS and before_app == after_app and before.identity == after.identity
                     and _id(action.control_id, "ui-", 24)
                     and action.expected == EXPECTED.get(action.kind)
                     and action.direction in directions.get(action.kind, ("",))
                     and receipt.native_dispatched == (action.kind != "wait")
                     and (action.kind != "edit" or type(scope) is AgentSession and scope.epoch == epoch)
                     and verify_transition(action, before, after, scope))
            if valid:
                old = next(c for c in before.controls if c.id == action.control_id)
                new = next(c for c in after.controls if c.id == action.control_id)
                fields = ("expanded", "selected", "focused", "toggled", "pointer_here",
                          "scroll_vertical", "scroll_horizontal")
                changes = []
                for f in fields:
                    a, b = getattr(old, f), getattr(new, f)
                    if ((type(a) is bool and type(b) is bool
                         or _finite(a) and _finite(b) and 0 <= a <= 100 and 0 <= b <= 100)
                            and a != b):
                        changes.append((f, a, b))
                deltas = tuple(changes)
        if not valid:
            raise Rejected("Historical effect does not match trusted structural transition.")
        pinned = dict(self._identities)
        for app, identity in ((before_app, before.identity), (after_app, after.identity)):
            if (app in pinned and pinned[app] != identity
                    or any(other != app and known == identity for other, known in pinned.items())):
                raise Rejected("Historical effect changed authorized app identity.")
            pinned[app] = identity
        self._identities = pinned
        self._last_step = receipt.action_count
        self._history.append(_Evidence(receipt.action_count,before_app,after_app,
                action.kind,action.control_id,action.direction,action.expected,
                receipt.native_dispatched,deltas))
        self._history = self._history[-HISTORY_LIMIT:]


def validate_projection(progress, app_ids, feedback):
    """Validate and copy the historical DTO at the provider boundary.

    Shape checks cannot mint a trusted receipt; caller must be the local
    ledger. Reject unexpected strings, keys, types, and out-of-scope IDs
    rather than forwarding them to the model.
    """
    def reject():
        raise Rejected("Invalid scoped historical context projection.")

    if (type(app_ids) is not tuple or not 1 <= len(app_ids) <= 4
            or (app_ids != ("selected",) and not all(_id(v, "app-", 24) for v in app_ids))
            or len(set(app_ids)) != len(app_ids)
            or type(progress) is not tuple or len(progress) > HISTORY_LIMIT
            or type(feedback) is not tuple or len(feedback) > FEEDBACK_LIMIT
            or not all(type(v) is str and v in FEEDBACK_CODES for v in feedback)):
        reject()
    fields = {"step", "before_app", "after_app", "kind", "control", "direction", "expected",
              "verified", "native_dispatched", "state_deltas", "trust"}
    boolean_fields = {"expanded", "selected", "focused", "toggled", "pointer_here"}
    percent_fields = {"scroll_vertical", "scroll_horizontal"}
    directions = {"scroll": ("up", "down", "left", "right"),
                  "tab_focus": ("forward", "backward")}
    last_step = 0
    last_app = None
    output = []
    for item in progress:
        if (type(item) is not dict or not all(type(k) is str for k in item)
                or set(item) != fields or type(item["step"]) is not int
                or not last_step < item["step"] <= MAX_ACTIONS
                or not all(type(item[k]) is str for k in
                           ("before_app", "after_app", "kind", "control", "direction", "expected", "trust"))
                or item["before_app"] not in app_ids or item["after_app"] not in app_ids
                or last_app is not None and item["before_app"] != last_app
                or item["verified"] is not True or type(item["native_dispatched"]) is not bool
                or item["trust"] != "verified historical effect; reobserve before action"
                or type(item["state_deltas"]) is not list or len(item["state_deltas"]) > 7):
            reject()
        kind, direction = item["kind"], item["direction"]
        if kind == "switch":
            if (item["before_app"] == item["after_app"] or item["control"] != item["after_app"]
                    or direction != "" or item["expected"] != "app_switched"
                    or not item["native_dispatched"] or item["state_deltas"]):
                reject()
        elif (kind not in OPS or item["before_app"] != item["after_app"]
                or not _id(item["control"], "ui-", 24)
                or direction not in directions.get(kind, ("",))
                or item["expected"] != EXPECTED.get(kind)
                or item["native_dispatched"] != (kind != "wait")):
            reject()
        seen = {}
        deltas = []
        for delta in item["state_deltas"]:
            if (type(delta) is not dict or not all(type(k) is str for k in delta)
                    or set(delta) != {"field", "before", "after"}
                    or type(delta["field"]) is not str or delta["field"] in seen):
                reject()
            f, a, b = delta["field"], delta["before"], delta["after"]
            if not (f in boolean_fields and type(a) is bool and type(b) is bool
                    or f in percent_fields and _finite(a) and _finite(b)
                    and 0 <= a <= 100 and 0 <= b <= 100):
                reject()
            if a == b:
                reject()
            seen[f] = (a, b)
            deltas.append(dict(field=f, before=a, after=b))
        # Known semantic postconditions must remain consistent in the public
        # projection. No literal editor content or hash is ever transmitted.
        if kind == "scroll":
            f = "scroll_vertical" if direction in ("up","down") else "scroll_horizontal"
            if f not in seen or (seen[f][1] > seen[f][0]) != (direction in ("down","right")):
                reject()
        elif kind in {"expand","collapse","select","focus","move","tab_focus"}:
            f, transition = {"expand":("expanded",(False,True)),
                             "collapse":("expanded",(True,False)),
                             "select":("selected",(False,True)),
                             "focus":("focused",(False,True)),
                             "move":("pointer_here",(False,True)),
                             "tab_focus":("focused",(False,True))}[kind]
            if seen.get(f) != transition:
                reject()
        elif kind == "toggle" and "toggled" not in seen:
            reject()
        elif kind == "click" and "toggled" not in seen and seen.get("selected") != (False,True):
            reject()
        elif kind == "wait" and not (set(seen) & {"expanded","selected","toggled","scroll_vertical","scroll_horizontal"}):
            reject()
        last_step, last_app = item["step"], item["after_app"]
        output.append(dict(item, state_deltas=deltas))
    return tuple(output), tuple(feedback)
