"""Finite, local recovery guard over broker-verified transitions.

Repeated-action test adapted from Freefall src/freefall/brain/recover.py,
commit 548a00995765f6f5c8c3d8b6a3b9ddf98026ba88.
Copyright (c) 2026 Freefall contributors; MIT (see third-party notices).
Unlike Freefall's textual feedback, this guard stops the task for local
review. It never dispatches, retries, grants permission or verifies a goal.
"""
from collections import deque
from dataclasses import dataclass
import math
import re

from .agent_session import AgentReceipt, NextAction, Observation, OPS, EXPECTED, MAX_ACTIONS
from .semantic_window import SemanticWindow

REPEAT_TURNS = 3


@dataclass(frozen=True)
class RecoveryDecision:
    review_required: bool
    reason: str | None = None


def _id(value, prefix, length):
    return type(value) is str and re.fullmatch(prefix + "[0-9a-f]{" + str(length) + "}", value) is not None


class CycleGuard:
    """One local task epoch, at most four immutable transition signatures."""
    def __init__(self, epoch, app_ids=("selected",)):
        if (type(epoch) is not int or epoch < 0 or type(app_ids) is not tuple
                or not 1 <= len(app_ids) <= 4
                or (app_ids != ("selected",) and not all(_id(v, "app-", 24) for v in app_ids))
                or len(set(app_ids)) != len(app_ids)):
            raise ValueError("Invalid local recovery scope.")
        self._epoch = epoch
        self._apps = frozenset(app_ids)
        self._identities = {}
        self._history = deque(maxlen=4)
        self._last_count = 0
        self._decision = RecoveryDecision(False)

    def _pause(self, reason):
        self._decision = RecoveryDecision(True, reason)
        return self._decision

    def record(self, before, receipt, *, epoch, before_app="selected", after_app="selected"):
        if self._decision.review_required:
            return self._decision
        if (type(epoch) is not int or epoch != self._epoch
                or type(before_app) is not str or before_app not in self._apps
                or type(after_app) is not str or after_app not in self._apps
                or type(receipt) is not AgentReceipt or receipt.verified is not True
                or receipt.needs_review is not False or type(receipt.completed) is not bool
                or type(receipt.action_count) is not int
                or not self._last_count < receipt.action_count <= MAX_ACTIONS):
            return self._pause("Recovery evidence did not match the active task; review required.")
        after = receipt.observation
        action = receipt.action
        if (type(before) is not Observation or type(after) is not Observation
                or type(action) is not NextAction
                or type(before.identity) is not SemanticWindow
                or type(after.identity) is not SemanticWindow
                or not _id(before.revision, "", 32) or not _id(after.revision, "", 32)
                or (before.identity == after.identity and before.revision == after.revision)
                or not _id(before.state_digest, "", 64) or not _id(after.state_digest, "", 64)
                or type(before.captured_at) not in (int, float)
                or type(after.captured_at) not in (int, float)
                or not math.isfinite(before.captured_at) or not math.isfinite(after.captured_at)
                or before.captured_at > after.captured_at
                or type(action.kind) is not str or type(action.direction) is not str
                or type(action.amount) is not int or action.amount != 1
                or action.text != "" or type(action.text) is not str
                or type(action.expected) is not str
                or type(receipt.native_dispatched) is not bool):
            return self._pause("Malformed verified transition; review required.")
        if action.kind == "switch":
            valid = (before_app != after_app and before.identity != after.identity
                     and action.control_id == after_app and action.expected == "app_switched"
                     and action.direction == "" and receipt.native_dispatched)
        else:
            directions = {"scroll": ("up", "down", "left", "right"),
                          "tab_focus": ("forward", "backward")}
            valid = (action.kind in OPS and before_app == after_app and before.identity == after.identity
                     and _id(action.control_id, "ui-", 24)
                     and action.expected == EXPECTED.get(action.kind)
                     and action.direction in directions.get(action.kind, ("",))
                     and receipt.native_dispatched == (action.kind != "wait"))
        if not valid:
            return self._pause("Verified transition did not match the scoped action; review required.")
        for app, identity in ((before_app, before.identity), (after_app, after.identity)):
            if (app in self._identities and self._identities[app] != identity
                    or any(other != app and pinned == identity for other, pinned in self._identities.items())):
                return self._pause("Authorized app identity changed; review required.")
            self._identities[app] = identity
        self._last_count = receipt.action_count
        if receipt.completed:
            return self._decision
        if before.identity == after.identity and before.state_digest == after.state_digest:
            return self._pause("No independently observed semantic progress; review required.")
        self._history.append((before_app, before.state_digest,
                              (action.kind, action.control_id, action.direction, action.amount, action.expected),
                              after_app, after.state_digest))
        # Freefall Recover._same_actions (MIT), adapted to trusted transition
        # signatures, not model command strings or screen text.
        h = list(self._history)
        if len(h) >= REPEAT_TURNS and h[-1] and all(x == h[-1] for x in h[-REPEAT_TURNS:]):
            return self._pause("Repeated verified transition; review before another operation.")
        if len(h) == 4 and bool(h[0] and h[1]) and h[0] != h[1] and h[0] == h[2] and h[1] == h[3]:
            return self._pause("Repeated verified state cycle; review before another operation.")
        return self._decision
