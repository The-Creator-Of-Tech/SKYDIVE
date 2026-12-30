"""One natural objective, repeated fresh planning and independently verified steps."""
import time
from .session import Rejected
from .agent_planner import plan_step

def run_agent(broker,reviewed,emit,*,planner=plan_step,guard_ok=lambda:True):
    """The caller owns an active native lane and explicit session consent.

    No deterministic task script or model-provided success flag. If an
    independent goal is not provided, verified steps return for user review.
    The network call may be in flight at Stop; no later dispatch is allowed.
    """
    from .agent_session import PolicyBroker,NextAction,StaleObservation,same_observation,MAX_AGE
    from .agent_task import AgentTaskRouter
    from .freefall_recovery import CycleGuard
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
    progress=[]
    recovery=CycleGuard(broker.scope.epoch,tuple(item["id"] for item in broker.app_choices) if multi else ("selected",))
    stale=0
    try:
        require()
        current=broker.observe()
        if not same_observation(current,reviewed):
            raise Rejected("AGENT: Initial selected-app state changed after review. Capture again.")
        for _ in range(broker.scope.max_actions+3):
            require()
            if time.monotonic()-broker.scope.authorized_at>broker.scope.ttl_seconds:
                raise Rejected("AGENT: Session time elapsed.")
            emit("thinking","Planning one semantic operation on the reviewed app.",current)
            kwargs={"remote_consent":True,"progress":tuple(progress),"guard_ok":guard}
            if multi:
                kwargs.update(app_choices=broker.app_choices,active_app=broker.active_grant,remaining_actions=broker.remaining_actions,
                              allow_draft=broker.allow_draft,working_notes=broker.working_notes)
            proposal=planner(broker.scope,current,**kwargs)
            require()
            if time.monotonic()-current.captured_at>MAX_AGE:
                stale+=1
                if stale>2:
                    raise Rejected("AGENT: Provider response arrived after observation expiry repeatedly; no action sent.")
                current=broker.observe()
                emit("capturing","Observation expired while planning; reobserving, no operation sent.",current)
                continue
            if type(proposal) is not NextAction:
                raise Rejected("AGENT: Planner returned invalid action type.")
            emit("acting","Reobserving and independently checking proposed operation.",None)
            before=current
            before_app=broker.active_grant if multi else "selected"
            try:
                receipt=broker.step(proposal,current)
            except StaleObservation:
                stale+=1
                if stale>2:
                    raise Rejected("AGENT: App changed repeatedly. No stale operation dispatched.")
                current=broker.observe()
                emit("capturing","App changed before dispatch; replanning on current evidence.",current)
                continue
            require()  # cancellation also gates verified receipt delivery
            current=receipt.observation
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
                    return True
                emit("paused","Review actual state: "+proposal.text,current)
                return False
            if receipt.needs_review and not receipt.verified:
                emit("paused","No independently verified state change. Review the visible result; no further operation authorized.",current)
                return False
            if not receipt.verified:
                raise Rejected("AGENT: Native effect was not independently verified.")
            progress.append({"kind":proposal.kind,"control":proposal.control_id,
                             "expected":proposal.expected,"verified":True,
                             "native_dispatched":getattr(receipt,"native_dispatched",True)})
            label=("Observed app-state transition (no native input): " if proposal.kind=="wait" else
                   "Exact authorized app switch independently verified: " if proposal.kind=="switch" else
                   "Native semantic operation independently verified: ")
            emit("capturing",label+proposal.kind,current)
            if receipt.completed:
                require()
                emit("idle","Actual authorized literal readback verified; no post-edit image sent." if proposal.kind=="edit" else "Independently specified observable goal verified.",current)
                require()
                return True
            # MIT-derived Freefall repeated-action algorithm on *independently
            # verified* typed transitions only. Never grants new action or
            # treats pixels/model feedback as evidence of task completion.
            decision=recovery.record(before,receipt,epoch=broker.scope.epoch,
                before_app=before_app,after_app=broker.active_grant if multi else "selected")
            if decision.review_required:
                require()
                emit("paused",decision.reason or "Verified state cycle detected; review before another operation.",current)
                return False
            if receipt.action_count>=broker.scope.max_actions:
                emit("paused","Bounded session used all steps; verified actions recorded. Review result.",current)
                return False
        raise Rejected("AGENT: Bounded planning limit reached.")
    finally:
        broker.close()
