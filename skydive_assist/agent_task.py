"""Multi-window task scope; planner proposes switches, but can never create grants.

All grants are created locally after explicit preview/review. Only one verified
foreground target is active at a time, using the existing independent broker.
Switching is a real verified OS activation, not a model-reported effect. No
unapproved window, application launch, global input, implicit sharing or shell.
"""
from dataclasses import dataclass
import re
import secrets
import threading
import time
from typing import Any

from .agent_session import (AgentSession, AgentReceipt, NextAction, PolicyBroker,
    StaleObservation, same_observation, validate_scope, validate_observation,
    MAX_AGE, MAX_ACTIONS, MAX_TTL)
from .session import Rejected

MAX_GRANTS = 4
MAX_REVIEW_AGE = 90.0
MAX_NOTES = 5


def new_grant_id():
    return "app-" + secrets.token_hex(12)


@dataclass(frozen=True)
class AppGrant:
    id: str
    target: Any
    reviewed: Any
    scope: AgentSession


def valid_switch(action, choices, current):
    """Exact untrusted proposal schema; ID is a local grant, not HWND/path."""
    return (type(action) is NextAction and action.kind == "switch" and
            type(action.control_id) is str and action.control_id in choices and
            action.control_id != current and action.direction == "" and
            type(action.amount) is int and action.amount == 1 and
            action.expected == "app_switched" and action.text == "")


def valid_text_proposal(action):
    """Local model note/draft preview only, never a native writable payload."""
    return (type(action) is NextAction and action.kind in {"note","draft"} and
            action.control_id == "" and action.direction == "" and action.expected == "" and
            type(action.amount) is int and action.amount == 1 and type(action.text) is str and
            1<=len(action.text)<=(500 if action.kind=="note" else 1000) and bool(action.text.strip()) and
            all(ch.isprintable() or ch in "\n\t" for ch in action.text))


class AgentTaskRouter:
    """One local task with one finite budget across explicitly reviewed apps.

    No switch if the current or newly focused app is not the exact grant. The
    first freshly observed image of each newly activated window must match its
    explicit local preview, rather than treating a prior app's consent as
    permission to capture a newly changed/private screen. Subsequent images
    remain within that grant's task scope and independent native broker.
    """
    def __init__(self, grants, *, start, activate, foreground, guard_ok,
                 approval=None, cancel=None, clock=time.monotonic, allow_draft=False):
        if (type(grants) is not tuple or not 1 <= len(grants) <= MAX_GRANTS or
                not all(callable(fn) for fn in (activate, foreground, guard_ok)) or
                type(allow_draft) is not bool or
                (approval is not None and not callable(approval)) or
                (cancel is not None and not isinstance(cancel,threading.Event))):
            raise Rejected("Invalid local multi-app task grants.")
        self.clock=clock
        now=clock()
        self._cancel=cancel if cancel is not None else threading.Event()
        self._grants={}
        self._brokers={}
        self._seen=set()
        self._last={}
        self._current=None
        self._spent=0
        self._allow_draft=allow_draft
        self._notes=[]
        self._closed=False
        self._completed=False
        self._lane=threading.Lock()
        self._activate=activate
        self._foreground=foreground
        self._guard=guard_ok
        self._approval=approval
        identities=[]
        base=None
        for grant in grants:
            if (type(grant) is not AppGrant or type(grant.id) is not str or
                    re.fullmatch(r"app-[0-9a-f]{24}", grant.id) is None or
                    grant.id in self._grants or grant.target.identity != grant.scope.identity or
                    any(grant.scope.identity==identity for identity in identities)):
                raise Rejected("Malformed or duplicate exact local app grant.")
            validate_scope(grant.scope,now)
            if not 0 <= now-grant.reviewed.captured_at <= MAX_REVIEW_AGE:
                raise Rejected("Approved local app preview expired; capture again.")
            validate_observation(grant.reviewed,grant.scope,grant.reviewed.captured_at)
            if base is None:
                base=grant.scope
            elif (grant.scope.objective,grant.scope.epoch,grant.scope.authorized_at,
                  grant.scope.ttl_seconds,grant.scope.max_actions) != (
                    base.objective,base.epoch,base.authorized_at,base.ttl_seconds,base.max_actions):
                raise Rejected("App grants must share one exact objective, epoch and budget.")
            identities.append(grant.scope.identity)
            self._grants[grant.id]=grant
        if start not in self._grants:
            raise Rejected("Initial exact app grant missing.")
        if sum(g.scope.goal is not None or "edit" in g.scope.allowed_ops for g in grants)>1:
            raise Rejected("Choose one independent final goal or approved literal for this task.")
        self._active=start
        for gid,grant in self._grants.items():
            def current(gid=gid):
                return self._active==gid and self._live() and self._foreground(self._grants[gid].target) is True
            def review(request,gid=gid):
                return (self._approval is not None and self._active==gid and self._live()
                        and self._approval(request,self._grants[gid].target) is True)
            # Approval is a separate local callback; model cannot grant it.
            self._brokers[gid]=PolicyBroker(grant.scope,grant.target,guard_ok=current,
                clock=clock,cancel=self._cancel,approval=review if approval is not None else None)

    @property
    def cancel(self): return self._cancel
    @property
    def scope(self): return self._grants[self._active].scope
    @property
    def completed(self): return self._completed
    @property
    def action_count(self): return self._spent
    @property
    def remaining_actions(self): return self.scope.max_actions-self._spent
    @property
    def active_grant(self): return self._active
    @property
    def allow_draft(self): return self._allow_draft
    @property
    def working_notes(self): return tuple(dict(note) for note in self._notes)
    @property
    def plan_grants(self):
        """Local approved operation set per opaque reviewed app grant."""
        return {gid: grant.scope.allowed_ops for gid,grant in self._grants.items()}

    @property
    def app_choices(self):
        return tuple({"id":gid,"label":grant.scope.identity.label,
                      "active":gid==self._active,
                      "mode":"exact local blank literal" if "edit" in grant.scope.allowed_ops else ("all native actions require exact local review" if grant.scope.review_all_actions else "scoped semantic navigation")}
                     for gid,grant in self._grants.items())

    def _live(self):
        if self._cancel.is_set() or self._closed:
            return False
        try:
            validate_scope(self.scope,self.clock())
            return self._guard() is True
        except Exception:
            return False

    def _check(self):
        if not self._live():
            self.stop()
            raise Rejected("Scoped multi-app task stopped or expired.")

    def stop(self):
        # No waiting on native operation; immediate monotonic cancellation.
        self._cancel.set()
        self._closed=True
        self._current=None
        self._notes.clear()
        for broker in self._brokers.values():
            broker.stop()

    def close(self):
        if not self._lane.acquire(blocking=False):
            self.stop()
            return
        try:
            self._closed=True
            self._current=None
            self._notes.clear()
            for broker in self._brokers.values():
                broker.close()
        finally:
            self._lane.release()

    def _capture(self):
        self._check()
        grant=self._grants[self._active]
        frame=self._brokers[self._active].observe()
        self._check()
        if self._active not in self._seen:
            # Initial consent explicitly reviewed this image. Do not silently
            # upload a changed screen when first activating another app.
            if (not same_observation(frame,grant.reviewed) or frame.png!=grant.reviewed.png):
                self.stop()
                raise Rejected("First app observation changed after local preview. Review again; nothing sent.")
            self._seen.add(self._active)
        self._current=frame
        self._last[self._active]=frame
        return frame

    def observe(self):
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another scoped task operation is in flight.")
        try:
            return self._capture()
        finally:
            self._lane.release()

    def step(self, action, observed):
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another scoped task operation is in flight.")
        try:
            self._check()
            if observed is not self._current:
                raise Rejected("Task proposal did not use the exact current app observation.")
            if type(action) is not NextAction:
                raise Rejected("Invalid typed task action.")
            if action.kind not in ("guide","done") and self.remaining_actions<=0:
                raise Rejected("Total multi-app action budget exhausted.")
            if action.kind in {"note","draft"}:
                if not self._allow_draft or not valid_text_proposal(action) or (action.kind=="note" and len(self._notes)>=MAX_NOTES):
                    raise Rejected("Model text preview outside local approved draft scope or budget.")
                frame=self._capture()
                if not same_observation(observed,frame) or frame.png!=observed.png:
                    raise StaleObservation("App changed before collecting local model text; no native input.")
                self._check()
                self._spent+=1
                if action.kind=="note":
                    # Never describe model text as independently verified facts.
                    # Kept only for this approved task; not native input or instructions.
                    self._notes.append({"app":self._active,"text":action.text,"trust":"unverified model working note"})
                return AgentReceipt(frame,action,False,False,action.kind=="draft",self._spent,
                                    self.clock()-self.scope.authorized_at,False)
            if action.kind == "switch":
                if not valid_switch(action,self._grants,self._active):
                    raise Rejected("Switch target outside explicit task grant or already active.")
                fresh=self._capture()
                if not same_observation(observed,fresh):
                    raise StaleObservation("App changed before switch; no activation requested.")
                old=self._grants[self._active].target
                new=self._grants[action.control_id].target
                self._check()
                if self._foreground(old) is not True:
                    raise Rejected("Foreground changed before scoped app switch.")
                self._spent+=1
                self._current=None
                if self._activate(old,new,self._cancel) is not True:
                    raise Rejected("Windows did not activate the exact approved app; no fallback input.")
                self._active=action.control_id
                self._check()
                if self._foreground(new) is not True:
                    raise Rejected("Exact target app foreground was not independently verified.")
                frame=self._capture()
                # A genuine switch is proved by exact identity/foreground of a
                # distinct approved target and actual fresh native observation.
                return AgentReceipt(frame,action,True,False,False,self._spent,
                                    self.clock()-self.scope.authorized_at)
            receipt=self._brokers[self._active].step(action,observed)
            self._check()
            if action.kind not in ("guide","done"):
                self._spent+=1
            self._current=receipt.observation
            self._last[self._active]=receipt.observation
            self._completed=receipt.completed
            return AgentReceipt(receipt.observation,action,receipt.verified,receipt.completed,
                                receipt.needs_review,self._spent,receipt.elapsed,receipt.native_dispatched)
        except StaleObservation:
            raise
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Scoped app switch or native task failed safely.") from None
        finally:
            self._lane.release()
