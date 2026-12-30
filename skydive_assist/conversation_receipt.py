"""Finite, content-free native receipt summary for an explicitly consented Live call.

The controller alone constructs these from its trusted local task ledger. This
is historical evidence, never a grant to execute subsequent speech or image
instructions. No paths, UI labels, spoken content or model-supplied fields.
"""
from dataclasses import dataclass

MAX_VERIFIED_STEPS = 64
ACTION_KINDS = frozenset({"none", "scroll", "expand", "collapse", "select",
    "edit", "focus", "toggle", "move", "wait", "click", "switch", "search",
    "replace_text", "save_as", "launch", "guide", "done"})


@dataclass(frozen=True)
class ConversationReceipt:
    verified_steps: int
    last_action_kind: str
    independently_verified_goal: bool


def receipt_fields(receipt, status):
    """Fixed, strictly typed wire schema, or None for malformed/inconsistent input."""
    if (type(receipt) is not ConversationReceipt or type(status) is not str
            or status not in {"completed", "failed", "cancelled"}
            or type(receipt.verified_steps) is not int
            or not 0 <= receipt.verified_steps <= MAX_VERIFIED_STEPS
            or type(receipt.last_action_kind) is not str
            or receipt.last_action_kind not in ACTION_KINDS
            or (receipt.verified_steps == 0) != (receipt.last_action_kind == "none")
            or type(receipt.independently_verified_goal) is not bool
            or receipt.independently_verified_goal != (status == "completed")):
        return None
    return {"verified_steps": receipt.verified_steps,
            "last_verified_action": receipt.last_action_kind,
            "independently_verified_goal": receipt.independently_verified_goal}
