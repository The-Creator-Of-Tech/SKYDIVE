"""Reuse already locally approved, exactly pinned routine plan stages.

This is not a task interpreter. It cannot initiate a plan, choose a target,
create grants, perform native input, or claim any goal. Ambiguity falls back
to the existing model planner. All native calls still go through the broker.
"""
from dataclasses import dataclass, replace
import time

from .agent_plan import PlanStage, PlannedAction
from .agent_session import (
    AgentSession, Observation, NextAction, EXPECTED, MAX_AGE,
    permitted_actions, needs_action_review, validate_action,
)
from .session import Rejected

_ROUTINE = frozenset({"scroll", "expand", "collapse", "focus", "select"})
_FOCUS_ROLES = frozenset({"tab-item", "tree-item", "group", "pane", "document"})


def _candidate(stage, scope, frame, active):
    # Labels are selectors of an approved stage, not instructions or grants.
    if (type(stage) is not PlanStage or type(scope) is not AgentSession
            or type(frame) is not Observation or frame.identity != scope.identity
            or scope.review_all_actions is not False or stage.app_id != active
            or stage.kind not in _ROUTINE or not stage.label.strip()
            or stage.kind == "select" and stage.role != "tab-item"
            or stage.kind in {"expand", "collapse"} and stage.role not in {"tree-item","group"}
            or stage.kind == "focus" and stage.role not in _FOCUS_ROLES):
        return None
    matches = [c for c in frame.controls if c.role == stage.role and c.name == stage.label]
    if len(matches) != 1:
        return None
    c = matches[0]
    try:
        if stage.kind not in permitted_actions(scope, frame).get(c.id, ()):
            return None
        action = NextAction(stage.kind, c.id, stage.direction, expected=EXPECTED[stage.kind])
        validate_action(action, scope, frame)
        if needs_action_review(action, frame, scope):
            return None
        return action
    except Rejected:
        return None


@dataclass(frozen=True)
class ApprovedFastPath:
    """Local ephemeral binding minted only after explicit plan review."""
    epoch: int
    identity: object
    app: str
    stages: tuple[PlanStage, ...]
    controls: tuple[str | None, ...]
    enabled: bool = False

    @classmethod
    def pin(cls, stages, scope, frame, active):
        # Only called after the runner's actual user authorization and fresh
        # same-pixel/state observation; pin IDs for already visible targets.
        ids = tuple(action.control_id if
                    (action := _candidate(stage, scope, frame, active)) is not None else None
                    for stage in stages)
        return cls(scope.epoch, scope.identity, active, stages, ids)

    def advance(self, stage, active):
        if not self.stages or self.stages[0] != stage or self.app != active:
            return None
        return replace(self, stages=self.stages[1:], controls=self.controls[1:], enabled=True)

    def propose(self, pending, scope, frame, active, remaining, *, clock=time.monotonic):
        if (not self.enabled or not self.stages or pending != self.stages
                or type(scope) is not AgentSession or scope.epoch != self.epoch
                or scope.identity != self.identity or active != self.app
                or type(frame) is not Observation or frame.identity != self.identity
                or not 0 <= clock() - frame.captured_at <= MAX_AGE
                or type(remaining) is not int or not len(pending) <= remaining <= scope.max_actions
                or not self.controls[0]):
            return None
        action = _candidate(pending[0], scope, frame, active)
        if action is None or action.control_id != self.controls[0]:
            return None
        return PlannedAction(pending, action)
