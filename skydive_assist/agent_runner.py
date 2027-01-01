"""One natural objective, repeated fresh planning and independently verified steps."""
import time
from dataclasses import dataclass
from .conversation_receipt import ConversationReceipt
from .session import Rejected
from .agent_planner import plan_step

@dataclass(frozen=True)
class AgentRunResult:
    """Local worker result only: never a model-created authorization."""
    completed: bool
    receipt: ConversationReceipt


def run_agent(broker,reviewed,emit,*,planner=plan_step,guard_ok=lambda:True,summary_sink=None,verified_receipt_sink=None,structured_plan=False,plan_review=None,voice_context=None,fast_path=True):
    """The caller owns an active native lane and explicit session consent.

    No deterministic task script or model-provided success flag. If an
    independent goal is not provided, verified steps return for user review.
    The network call may be in flight at Stop; no later dispatch is allowed.
    """
    from .agent_session import PolicyBroker,NextAction,StaleObservation,same_observation,MAX_AGE
    from .agent_task import AgentTaskRouter
    from .freefall_recovery import CycleGuard
    from .freefall_context import EvidenceContext
    multi=type(broker) is AgentTaskRouter
    if type(broker) is not PolicyBroker and not multi:
        raise Rejected("AGENT: A scoped policy broker is required.")
    def guard():
        try:
            return not broker.cancel.is_set() and guard_ok() is True
        except Exception:
            return False
    def require():
        if not guard():
            raise Rejected("AGENT: Scope stopped or manual activity guard unavailable.")
    if voice_context is not None:
        from .agent_voice_intent import voice_context_fields
        voice_context_fields(voice_context)
    if type(structured_plan) is not bool or type(fast_path) is not bool:
        raise Rejected("AGENT: Invalid local plan mode.")
    if structured_plan:
        from .agent_plan import PlanLedger,has_negative_constraint,requires_plan_review
        if has_negative_constraint(broker.scope.objective):
            broker.close()
            raise Rejected("AGENT-INTENT: Explicit negative or unchanged constraint; no inferred native action authorized.")
        if plan_review is not None and not callable(plan_review):
            broker.close()
            raise Rejected("AGENT-PLAN: Invalid local plan review callback.")
        if broker.scope.literal_text is not None or (multi and broker.allow_draft):
            raise Rejected("AGENT: Ordered navigation plan cannot grant literal editing or draft authority.")
        ledger=PlanLedger(broker.plan_grants if multi else {"selected":broker.scope.allowed_ops},
                          broker.scope.max_actions)
    else:
        ledger=None
    from .agent_fast_path import ApprovedFastPath
    approved_fast=None
    epoch=broker.scope.epoch
    ids=tuple(item["id"] for item in broker.app_choices) if multi else ("selected",)
    history=EvidenceContext(epoch,ids,deadline=broker.scope.authorized_at+broker.scope.ttl_seconds)
    recovery=CycleGuard(epoch,ids)
    stale=0
    verified_steps=0
    spent=0
    last_action="none"
    independently_verified_goal=False
    try:
        require()
        current=broker.observe()
        if not same_observation(current,reviewed):
            raise Rejected("AGENT: Initial selected-app state changed after review. Capture again.")
        for _ in range(broker.scope.max_actions+3):
            require()
            if time.monotonic()-broker.scope.authorized_at>broker.scope.ttl_seconds:
                raise Rejected("AGENT: Session time elapsed.")
            active=broker.active_grant if multi else "selected"
            remaining=broker.remaining_actions if multi else broker.scope.max_actions-spent
            proposal=(approved_fast.propose(ledger.pending,broker.scope,current,active,remaining)
                      if fast_path and approved_fast is not None and ledger is not None else None)
            if proposal is None:
                emit("thinking","Planning one semantic operation on the reviewed app.",current)
                progress,feedback=history.snapshot(epoch=epoch)
                kwargs={"remote_consent":True,"progress":progress,"feedback":feedback,"guard_ok":guard,
                        "remaining_actions":remaining}
                if multi:
                    kwargs.update(app_choices=broker.app_choices,active_app=broker.active_grant,remaining_actions=broker.remaining_actions,
                                  allow_draft=broker.allow_draft,working_notes=broker.working_notes)
                if ledger is not None:
                    kwargs["plan_state"]=ledger.projection()
                if voice_context is not None:
                    kwargs["voice_context"]=voice_context
                proposal=planner(broker.scope,current,**kwargs)
            else:
                emit("thinking","Binding an exact previously approved routine stage to the fresh verified control.",current)
            require()
            if time.monotonic()-current.captured_at>MAX_AGE:
                approved_fast=None
                stale+=1
                if stale>2:
                    raise Rejected("AGENT: Provider response arrived after observation expiry repeatedly; no action sent.")
                history.feedback("observation_expired",epoch=epoch)
                current=broker.observe()
                emit("capturing","Observation expired while planning; reobserving, no operation sent.",current)
                continue
            if ledger is not None:
                prior=ledger.pending
                proposal=ledger.admit(proposal,broker.scope,current,broker.active_grant if multi else "selected",
                                      broker.remaining_actions if multi else broker.scope.max_actions-spent)
                if proposal.kind not in ("done","guide"):
                    emit("thinking",f"Scoped plan: {ledger.verified} verified, {len(ledger.pending)} pending.",current)
                    if prior != ledger.pending and requires_plan_review(broker.scope.objective,ledger.pending,scope=broker.scope,frame=current,action=proposal,review_all=broker.scope.review_all_actions):
                        require()
                        if plan_review is None or plan_review(broker.scope,ledger.pending,current) is not True:
                            raise Rejected("AGENT-PLAN: Ordered plan not locally approved; no planned operation sent.")
                        require()
                        # Human review may take longer than native observation
                        # age. Reobserve the exact same approved app/control and
                        # pixels; never dispatch against pre-review state.
                        fresh=broker.observe()
                        if not same_observation(current,fresh) or current.png!=fresh.png:
                            raise Rejected("AGENT-PLAN: App changed during local plan review; no operation sent.")
                        current=fresh
                        if fast_path:
                            approved_fast=ApprovedFastPath.pin(ledger.pending,broker.scope,current,
                                                              broker.active_grant if multi else "selected")
                    elif prior != ledger.pending:
                        # A direct one-stage authorization exception is not
                        # an explicit reviewed plan grant for a fast suffix.
                        approved_fast=None
            if type(proposal) is not NextAction:
                raise Rejected("AGENT: Planner returned invalid action type.")
            emit("acting","Reobserving and independently checking proposed operation.",None)
            before=current
            before_app=broker.active_grant if multi else "selected"
            try:
                receipt=broker.step(proposal,current)
            except StaleObservation:
                approved_fast=None
                stale+=1
                if stale>2:
                    raise Rejected("AGENT: App changed repeatedly. No stale operation dispatched.")
                history.feedback("observation_changed",epoch=epoch)
                current=broker.observe()
                emit("capturing","App changed before dispatch; replanning on current evidence.",current)
                continue
            require()  # cancellation also gates verified receipt delivery
            current=receipt.observation
            spent=receipt.action_count
            if multi and proposal.kind=="note":
                emit("capturing","Collected bounded unverified model working note for this task (no native input).",current)
                if receipt.action_count>=broker.scope.max_actions:
                    emit("paused","Task step budget reached; working notes were not verified as results.",current)
                    return False
                continue
            if multi and proposal.kind=="draft":
                require()
                emit("draft",proposal.text,current)
                return False  # a local untrusted text preview is never executed or verified completion
            if proposal.kind in ("done","guide"):
                if receipt.completed:
                    emit("idle","Independent observable goal verified.",current)
                    require()
                    independently_verified_goal=True
                    return True
                emit("paused","Review actual state: "+proposal.text,current)
                return False
            if receipt.needs_review and not receipt.verified:
                history.feedback("no_verified_effect",epoch=epoch)
                emit("paused","No independently verified state change. Review the visible result; no further operation authorized.",current)
                return False
            if not receipt.verified:
                raise Rejected("AGENT: Native effect was not independently verified.")
            if receipt.action != proposal:
                raise Rejected("AGENT: Verified receipt does not belong to the proposed operation.")
            history.record(before,receipt,epoch=epoch,before_app=before_app,
                           after_app=broker.active_grant if multi else "selected",scope=broker.scope)
            if verified_receipt_sink is not None:
                require()
                if multi or not callable(verified_receipt_sink):
                    raise Rejected("AGENT: Selected-app verified receipt sink is invalid.")
                if verified_receipt_sink(before,receipt) is not True:
                    raise Rejected("AGENT: Local selected-app receipt was not independently retained.")
                require()
            if ledger is not None:
                stage=ledger.pending[0]
                ledger.record(receipt,broker.active_grant if multi else "selected")
                if approved_fast is not None:
                    approved_fast=approved_fast.advance(stage,broker.active_grant if multi else "selected")
            verified_steps+=1
            last_action=proposal.kind
            label=("Observed app-state transition (no native input): " if proposal.kind=="wait" else
                   "Exact authorized app switch independently verified: " if proposal.kind=="switch" else
                   "Native semantic operation independently verified: ")
            emit("capturing",label+proposal.kind,current)
            if receipt.completed:
                require()
                emit("idle","Actual authorized literal readback verified; no post-edit image sent." if proposal.kind=="edit" else "Independently specified observable goal verified.",current)
                require()
                independently_verified_goal=True
                return True
            # MIT-derived Freefall repeated-action algorithm on *independently
            # verified* typed transitions only. Never grants new action or
            # treats pixels/model feedback as evidence of task completion.
            decision=recovery.record(before,receipt,epoch=broker.scope.epoch,
                before_app=before_app,after_app=broker.active_grant if multi else "selected")
            if decision.review_required:
                require()
                history.feedback("cycle_review",epoch=epoch)
                emit("paused",decision.reason or "Verified state cycle detected; review before another operation.",current)
                return False
            if ledger is not None and ledger.exhausted:
                require()
                emit("paused",f"All {ledger.verified} planned operations independently verified. Review whether the requested objective is fully achieved.",current)
                return False
            if receipt.action_count>=broker.scope.max_actions:
                emit("paused","Bounded session used all steps; verified actions recorded. Review result.",current)
                return False
        raise Rejected("AGENT: Bounded planning limit reached.")
    finally:
        try:
            if summary_sink is not None and callable(summary_sink):
                summary_sink(ConversationReceipt(verified_steps,last_action,independently_verified_goal and guard()))
        finally:
            history.close()
            broker.close()
