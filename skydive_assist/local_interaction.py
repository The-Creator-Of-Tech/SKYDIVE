"""Local, user-directed structural intent and target resolution.

This module cannot capture, dispatch, grant scope, read files, or send data.
It translates one explicit ordinary navigation request into an independently
validated action, or declines ambiguous/unsupported requests. The native
broker remains the sole executor and postcondition verifier.
"""
from dataclasses import dataclass
import re
import unicodedata

from .agent_session import AgentSession, Observation, NextAction, EXPECTED, permitted_actions, validate_action, needs_action_review
from .session import Rejected


@dataclass(frozen=True)
class TypedRoutineCommand:
    """Exact explicit trusted local text submission, never voice evidence."""
    revision: int
    transcript: str
    follow_up: bool = False
    local_intent: str | None = None


@dataclass(frozen=True)
class RoutineIntent:
    kind: str
    direction: str = ""
    label: str = ""
    reference: bool = False


def _norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def parse_routine(text):
    """Only complete, positive, single local UI navigation utterances."""
    if type(text) is not str or not 0 < len(text) <= 160 or not text.isprintable():
        return None
    n = _norm(text).strip(" .!")
    if any(ch in n for ch in "?;:\n\r") or re.search(r"\b(?:not|don't|dont|never|without|except|instead of|mat|nahi|nahin|and|then|aur|phir)\b", n):
        return None
    n = re.sub(r"^(?:(?:hey |ok |okay )?(?:aero|cloudy|skydive|bro)[, ]+|(?:please|kindly|now|ab)[, ]+)+", "", n)
    n = re.sub(r"\s+(?:please|karo|kar do|ker do)$", "", n)
    directions = {"up": "up", "down": "down", "left": "left", "right": "right",
                  "upar": "up", "oopar": "up", "neeche": "down", "niche": "down",
                  "neechey": "down", "ऊपर": "up", "नीचे": "down", "बाएँ": "left", "दाएँ": "right"}
    d = "|".join(map(re.escape, directions))
    m = re.fullmatch(r"(?:scroll|स्क्रॉल) (" + d + r")", n)
    if m:
        return RoutineIntent("scroll", directions[m[1]])
    m = re.fullmatch(r"(" + d + r") (?:scroll|स्क्रॉल)", n)
    if m:
        return RoutineIntent("scroll", directions[m[1]])
    m = re.fullmatch(r"(?:scroll|स्क्रॉल) (?:this|this page|this pane|this window|is page|isko) (" + d + r")", n)
    if m:
        return RoutineIntent("scroll", directions[m[1]], reference=True)
    m = re.fullmatch(r"scroll (?:the )?(.{1,80}) (" + d + r")", n)
    if m:
        return RoutineIntent("scroll", directions[m[2]], m[1])
    m = re.fullmatch(r"(?:select|choose|open|switch to|click(?: on)?) (?:the )?(.{1,80}) tab", n)
    if not m:
        m = re.fullmatch(r"(.{1,80}) tab (?:kholo|chuno|select|click)", n)
    if m and m[1] not in {"this", "that", "first", "second", "third", "next", "previous"}:
        return RoutineIntent("select", label=m[1])
    m = re.fullmatch(r"(expand|collapse|focus) (?:the )?(.{1,80})", n)
    if m and m[2] not in {"this", "that", "it"}:
        return RoutineIntent(m[1], label=m[2])
    return None


def resolve_routine(intent, session, observation):
    """Bind only a unique, currently permitted, non-reviewable local control."""
    if type(intent) is not RoutineIntent or type(session) is not AgentSession or type(observation) is not Observation:
        raise Rejected("No current reviewed local UI command.")
    if session.identity != observation.identity or intent.kind not in session.allowed_ops:
        raise Rejected("Requested operation is outside the selected-app grant.")
    allowed = permitted_actions(session, observation)
    matches = []
    for c in observation.controls:
        if intent.kind not in allowed.get(c.id, ()):
            continue
        if intent.label and _norm(c.name) != intent.label:
            continue
        if intent.kind == "select" and c.role != "tab-item":
            continue
        if intent.kind == "focus" and c.role not in {"pane", "document", "list", "tree", "group", "table", "scrollbar", "tab-item", "tab", "tree-item"}:
            continue
        if intent.reference and c.pointer_here is not True and c.focused is not True:
            continue
        step = NextAction(intent.kind, c.id, intent.direction, expected=EXPECTED[intent.kind])
        try:
            validate_action(step, session, observation)
            if not needs_action_review(step, observation, session):
                matches.append(step)
        except Rejected:
            continue
    if len(matches) != 1:
        raise Rejected("No unique safe visible target for this command. Say the exact control name or select a fresh app. No input sent.")
    return matches[0]

