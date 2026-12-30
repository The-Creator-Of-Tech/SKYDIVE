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
    if type(broker) is not PolicyBroker:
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
            proposal=planner(broker.scope,current,remote_consent=True,progress=tuple(progress),guard_ok=guard)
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
            try:
                receipt=broker.step(proposal,current)
            except StaleObservation:
                stale+=1
                if stale>2:
                    raise Rejected("AGENT: App changed repeatedly. No stale operation dispatched.")
                current=broker.observe()
                emit("capturing","App changed before dispatch; replanning on current evidence.",current)
                continue
            if guard_ok() is not True:
                raise Rejected("AGENT: Scope stopped before delivery of native receipt.")
            current=receipt.observation
            if proposal.kind in ("done","guide"):
                if receipt.completed:
                    emit("idle","Independent observable goal verified.",current)
                    return True
                emit("paused","Review actual state: "+proposal.text,current)
                return False
            if not receipt.verified:
                raise Rejected("AGENT: Native effect was not independently verified.")
            progress.append({"kind":proposal.kind,"control":proposal.control_id,
                             "expected":proposal.expected,"verified":True})
            emit("capturing","Native semantic operation independently verified: "+proposal.kind,current)
            if receipt.completed:
                emit("idle","Actual authorized literal readback verified; no post-edit image sent." if proposal.kind=="edit" else "Independently specified observable goal verified.",current)
                return True
            if receipt.action_count>=broker.scope.max_actions:
                emit("paused","Bounded session used all steps; verified actions recorded. Review result.",current)
                return False
        raise Rejected("AGENT: Bounded planning limit reached.")
    finally:
        broker.close()
