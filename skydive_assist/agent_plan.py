"""Model-proposed ordered plan, locally checked against scoped action receipts.

A plan is a navigation proposal, not authorization and not proof of the
natural-language objective. No stage executes directly. Existing PolicyBroker
and AgentTaskRouter retain fresh observation, approval, dispatch and effect
verification. A revised plan may add bounded prerequisite steps but may not
silently discard still-pending stages.
"""
from dataclasses import dataclass
from .agent_session import NextAction, AgentReceipt, EXPECTED, ROLES, permitted_actions
from .session import Rejected

MAX_PLAN_STAGES = 12
PLAN_OPS = frozenset(EXPECTED) - {"edit"}


@dataclass(frozen=True)
class PlanStage:
    app_id: str
    kind: str
    role: str
    label: str
    direction: str = ""

    def public(self):
        return {"app_id": self.app_id, "kind": self.kind, "role": self.role,
                "label": self.label, "direction": self.direction}


@dataclass(frozen=True)
class PlannedAction:
    stages: tuple[PlanStage, ...]
    action: NextAction


def decode_stages(value):
    if type(value) is not list or len(value) > MAX_PLAN_STAGES:
        raise Rejected("AGENT-PLAN: Invalid bounded ordered plan.")
    result = []
    for item in value:
        if (type(item) is not dict or set(item) != {"app_id","kind","role","label","direction"}
                or any(type(v) is not str for v in item.values())
                or not 1 <= len(item["app_id"]) <= 48
                or len(item["label"]) > 160 or not item["label"].isprintable() and item["label"] != ""
                or item["kind"] not in PLAN_OPS | {"switch"}):
            raise Rejected("AGENT-PLAN: Invalid typed plan stage.")
        stage = PlanStage(**item)
        if stage.kind == "switch":
            if stage.role or stage.label or stage.direction:
                raise Rejected("AGENT-PLAN: Switch stage must name only an approved app grant.")
        elif (stage.role not in ROLES or
              (stage.direction not in {"up","down","left","right"} if stage.kind == "scroll" else bool(stage.direction))):
            raise Rejected("AGENT-PLAN: Invalid semantic plan target or direction.")
        result.append(stage)
    return tuple(result)


def has_negative_constraint(objective):
    """Independent conservative veto, not a natural-language task parser.

    A model may miss negation or exclusions. When recognizable prohibitions are
    present, do not infer *any* mutating plan from that ambiguous mixed goal.
    The user can request a narrower affirmative task; preserve all explicit
    exclusions rather than silently ignore them.
    """
    import re
    import unicodedata
    if type(objective) is not str:
        return True
    value = unicodedata.normalize("NFKC",objective).casefold().replace("’", "'").replace("‘", "'")
    if re.search(r"\b(?:do\s+not|don\s*['’]?\s*t|never|avoid|without|not|no|except|exclude|unchanged|untouched|leave\s+(?:it|them|everything)\s+alone|cannot|can['’]?t|mustn['’]?t|shouldn['’]?t|mat|nahi|nahin|naheen|nahī[nñ]?)\b",value):
        return True
    return any(token in value for token in ("मत","नहीं","नही","बिना","छोड़ दो","जैसा है","जैसी है","अपरिवर्तित"))


def requires_plan_review(objective, stages, *, scope=None, frame=None, action=None, review_all=False):
    """Exempt only a uniquely bound, direct routine utterance from plan review.

    This is not a task parser: the provider still proposes the operation and
    all unsupported/qualified/inferred utterances use the compact review.
    Check all eligible controls across roles, not just the model's chosen role.
    """
    import re
    if (review_all or len(stages)!=1 or type(objective) is not str
            or scope is None or frame is None or type(action) is not NextAction):
        return True
    s=stages[0]
    words={"scroll":("scroll","स्क्रॉल"),"expand":("expand","विस्तार"),
           "collapse":("collapse","सिकोड़ो"),"focus":("focus","फोकस"),
           "select":("select","choose","चुनो"),"wait":("wait","इंतजार")}
    if s.kind not in words or s.kind=="select" and s.role!="tab-item":
        return True
    value=" ".join(objective.casefold().strip().rstrip(".").split())
    if value.startswith("please "):
        value=value[7:]
    if value.endswith(" please"):
        value=value[:-7]
    label=" ".join(s.label.casefold().split())
    if not label and s.kind not in {"scroll","wait"}:
        return True
    phrases=set()
    for verb in words[s.kind]:
        if s.kind=="scroll":
            stem=verb+" "+s.direction
            phrases.update((stem+" "+label,stem+" in "+label,stem+" on "+label) if label else (stem,))
        elif label:
            phrases.update((verb+" "+label,verb+" the "+label))
        else:
            phrases.add(verb)
    # Unbound qualifiers, other targets, compound instructions or inferred
    # verbs cannot be exempted by a mere substring match.
    if value not in phrases:
        return True
    permitted=permitted_actions(scope,frame)
    candidates=[]
    for control in frame.controls:
        if s.kind not in permitted.get(control.id,()):
            continue
        if label and " ".join(control.name.casefold().split()) != label:
            continue
        if s.kind=="scroll":
            position=control.scroll_vertical if s.direction in {"up","down"} else control.scroll_horizontal
            if position is None or position==(0 if s.direction in {"up","left"} else 100):
                continue
        candidates.append(control.id)
    return candidates != [action.control_id]

class PlanLedger:
    def __init__(self, grants, max_actions):
        self.grants = {app: frozenset(ops) & PLAN_OPS for app,ops in grants.items()}
        if not self.grants or type(max_actions) is not int or not 1 <= max_actions <= 64:
            raise Rejected("AGENT-PLAN: Missing local operation budgets.")
        self.max_actions = max_actions
        self.pending = ()
        self.verified = 0
        self.started = False
        self._action = None

    def projection(self):
        return {"approved_operations": {app: sorted(ops) for app,ops in self.grants.items()},
                "pending": [stage.public() for stage in self.pending],
                "verified_stage_count": self.verified}

    def admit(self, proposal, scope, frame, active, remaining):
        if (type(proposal) is not PlannedAction or type(proposal.action) is not NextAction
                or type(proposal.stages) is not tuple
                or any(type(stage) is not PlanStage for stage in proposal.stages)
                or active not in self.grants or type(remaining) is not int
                or not 0 <= remaining <= self.max_actions):
            raise Rejected("AGENT-PLAN: Invalid structured proposal or current app scope.")
        stages, action = proposal.stages, proposal.action
        if decode_stages([stage.public() for stage in stages]) != stages:
            raise Rejected("AGENT-PLAN: Invalid structured plan stage.")
        if action.kind in {"guide","done"}:
            # A provider can always ask to stop safely, but cannot erase
            # unfinished stages nor proclaim a completed natural-language goal.
            if stages != self.pending:
                raise Rejected("AGENT-PLAN: Provider attempted to discard pending stages.")
            self._action = None
            return action
        if not 1 <= len(stages) <= min(remaining, MAX_PLAN_STAGES):
            raise Rejected("AGENT-PLAN: Ordered plan exceeds remaining local action budget.")
        # Replanning may insert at most two verified prerequisites before
        # the existing suffix. Original obligations remain immutable.
        if self.started:
            if not self.pending:
                raise Rejected("AGENT-PLAN: Completed plan cannot mint further operations.")
            extra = len(stages) - len(self.pending)
            if not 0 <= extra <= 2 or stages[extra:] != self.pending:
                raise Rejected("AGENT-PLAN: Replan attempted to replace or discard an unfinished stage.")
        current = active
        for stage in stages:
            if stage.app_id not in self.grants:
                raise Rejected("AGENT-PLAN: Unapproved planned app.")
            if stage.kind == "switch":
                if stage.app_id == current:
                    raise Rejected("AGENT-PLAN: Invalid planned app switch.")
                current = stage.app_id
            elif stage.app_id != current or stage.kind not in self.grants[current]:
                raise Rejected("AGENT-PLAN: Planned operation exceeds its approved app scope.")
        first = stages[0]
        if action.kind != first.kind or action.direction != first.direction:
            raise Rejected("AGENT-PLAN: Proposed action does not implement the first pending stage.")
        if first.kind == "switch":
            if action.control_id != first.app_id or action.expected != "app_switched":
                raise Rejected("AGENT-PLAN: Proposed switch does not implement the planned app grant.")
        else:
            controls = [c for c in frame.controls if c.role == first.role and c.name == first.label]
            if (len(controls) != 1 or controls[0].id != action.control_id
                    or action.kind not in permitted_actions(scope,frame).get(controls[0].id,()) or action.expected != EXPECTED[action.kind]):
                raise Rejected("AGENT-PLAN: Planned control is ambiguous, absent or does not match fresh UIA.")
        self.started = True
        self.pending = stages
        self._action = action
        return action

    def record(self, receipt, active):
        if (type(receipt) is not AgentReceipt or not receipt.verified or receipt.action != self._action
                or not self.pending or active != self.pending[0].app_id):
            raise Rejected("AGENT-PLAN: Native receipt does not verify the active planned operation.")
        self.pending = self.pending[1:]
        self.verified += 1
        self._action = None

    @property
    def exhausted(self):
        return self.started and not self.pending
