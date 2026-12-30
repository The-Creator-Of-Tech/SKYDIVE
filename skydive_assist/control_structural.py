"""One exact selected known ordinary app, independent semantic broker.

This opt-in lane uses the existing dynamic planner and native UIA verification;
it is not application-wide input or execution authority. No arbitrary typing,
click, external dispatch, unknown-app mutation or model-created permission.
"""
import threading
import time

from .agent_native import AgentNativeTarget
from .agent_planner import plan_step
from .agent_runner import run_agent
from .agent_session import (AgentSession, GoalCheck, NextAction, PolicyBroker,
                            same_observation, validate_observation,
                            MAX_APPROVAL_AGE)
from .control_session import ControlSession, _norm, _contains_literal, selected_structural_kinds
from .control_runner import ControlResult
from .session import Rejected
from .semantic_guidance import explain_semantic, SemanticExplanation



class StructuralControlRunner:
    """Own one explicitly consented exact app and its reviewed local frame.

    Only independently verified resulting frames can advance the same preview
    across commands; changed content or a different app cannot inherit it.
    An uncertain failure consumes the preview and requires a fresh arm.
    No autonomous broad completion
    reported when there is no independently specified final goal.
    """

    def __init__(self, scope, target, reviewed, *, planner=plan_step, explainer=explain_semantic, paired=False):
        if (type(scope) is not ControlSession or not scope.selected_structural or
                not scope.allow_provider_frames or type(target) is not AgentNativeTarget or
                target._known_navigation is not True or target.requires_action_review is not False or
                not callable(planner) or not callable(explainer)):
            raise Rejected("Explicit known selected-app structural scope required.")
        validate_observation(reviewed, target.identity, max_age=MAX_APPROVAL_AGE)
        self.scope, self.target, self.reviewed = scope, target, reviewed
        self._paired=paired is True
        if self._paired != bool(getattr(scope,"selected_targets",())):
            raise Rejected("Selected-window pair owner mismatch.")
        self.planner = planner
        self.explainer = explainer
        self._closed = False
        self._used = False
        self._native_lane = threading.Lock()

    def close(self):
        self._closed = True
        if not self._paired:self.scope.close()
        self.target.close()

    def _explain_current(self,command,cancel,*,guard_ok,emit):
        # The same reviewed exact native target and screenshot are required.
        # No SetForegroundWindow, pointer, input, broker or mutation is used.
        def guard():
            try:
                return (not self._closed and not cancel.is_set() and self.scope.current(command)
                        and guard_ok() is True and self.target._foreground()==self.target.identity.hwnd)
            except Exception:
                return False
        if not guard():
            raise Rejected("Focus the exact reviewed selected app before read-only explanation; no focus changed.")
        if not self._paired:self.scope.reserve_read_only(command)
        current=self.target.observe()
        validate_observation(current,self.target.identity)
        if self._paired:
            self.scope.reserve_read_only(command,target_identity=self.target.identity,observation=current)
        if not guard() or not same_observation(current,self.reviewed) or current.png!=self.reviewed.png or (self._paired and not self.scope.selected_state_current(command,current)):
            self._used=True
            raise Rejected("Selected app changed since the consented preview; no provider transfer.")
        frame=self.target.capture()
        if frame.identity!=current.identity or frame.png!=current.png or not guard():
            self._used=True
            raise Rejected("Read-only selected frame does not equal the reviewed image; no provider transfer.")
        try:
            self.target.verify_frame(frame)
            if not guard():
                raise Rejected("Selected frame revoked before read-only explanation.")
            emit("thinking","Explaining exact reviewed selected app; no desktop input.")
            explanation=self.explainer(frame,command.transcript,remote_consent=True,guard_ok=guard)
            if type(explanation) is not SemanticExplanation or not guard():
                raise Rejected("Selected app explanation revoked or invalid.")
            self.target.verify_frame(frame)
            after=self.target.observe()
            validate_observation(after,self.target.identity)
            if not guard() or not same_observation(current,after) or current.png!=after.png:
                raise Rejected("Selected app changed before explanation acceptance.")
            self.reviewed=after
            offer=None
            if getattr(command,"teaching_only",False) and explanation.control_id is not None:
                from .control_teaching import make_teaching_offer
                offer=make_teaching_offer(self.scope,command,frame,explanation)
            return ControlResult((),"Read-only model explanation of exact observed selected app. No desktop input.",
                                 summary=explanation.text,source="Selected app",guide=offer)
        except Exception:
            self._used=True
            raise

    def capture_idle_live_frame(self,cancel):
        if not self._native_lane.acquire(blocking=False):return None
        try:
            if self._closed or self._used or cancel.is_set() or self.scope.idle_frame_epoch() is None:return None
            try:
                if self.target._foreground()!=self.target.identity.hwnd:return None
            except Rejected:return None
            actual=self.target.observe()
            validate_observation(actual,self.target.identity)
            if (cancel.is_set() or self.scope.idle_frame_epoch() is None
                    or not same_observation(actual,self.reviewed) or actual.png!=self.reviewed.png):
                raise Rejected("Reviewed selected-app state changed; live frames revoked.")
            from .scoped_live_frames import LiveFrameSample
            return LiveFrameSample(self.target,actual,self.reviewed)
        finally:
            self._native_lane.release()

    def live_frame_target_current(self,sample):
        if self._closed or self._used or self._native_lane.locked() or sample.target is not self.target or sample.reviewed is not self.reviewed:
            return False
        try:
            return (sample.observation.identity==self.target.identity and same_observation(sample.observation,self.reviewed)
                    and sample.observation.png==self.reviewed.png and self.target._foreground()==self.target.identity.hwnd)
        except (Rejected,AttributeError):
            return False

    def run(self, command, cancel, *, foreground, guard_ok, bind_broker, emit):
        if not self._native_lane.acquire(blocking=False):
            raise Rejected("CONTROL: Local observation still finishing; no competing action.")
        try:
            return self._run_owned(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
        finally:
            self._native_lane.release()

    def _run_owned(self, command, cancel, *, foreground, guard_ok, bind_broker, emit):
        if self._closed or self._used or not self.scope.current(command) or command.search_query is not None:
            raise Rejected("Selected app preview consumed or command stale; re-arm a fresh exact preview.")
        if command.ordinal_only or command.reference_only:
            raise Rejected("Visual reference is not independently grounded in this selected app. Speak the exact safe visible control name and operation; no input.")
        if command.read_only:
            return self._explain_current(command,cancel,guard_ok=guard_ok,emit=emit)
        self._used = True
        allowed = selected_structural_kinds(command)
        if not allowed:
            raise Rejected("Command does not explicitly authorize a supported structural operation.")
        selected_tab=None
        if "select" in allowed:
            # Selection is a different local capability from a model guess.
            # Exact safe labels originate only from the known reviewed native
            # adapter; private/unlabeled document tabs are not eligible.
            if allowed!=("select",):
                raise Rejected("Select one exact named visible tab in a separate deliberate command.")
            tabs=[c for c in self.reviewed.controls if c.role=="tab-item" and c.name and _contains_literal(command.transcript,c.name)]
            if len(tabs)!=1 or tabs[0].selected is not False or "select" not in tabs[0].capabilities:
                raise Rejected("No unique unselected exact safe visible named tab in the reviewed app. No operation.")
            selected_tab=tabs[0]
        seconds = int(self.scope.remaining_seconds)
        steps = min(1 if selected_tab is not None else 8, self.scope.remaining_actions)
        if seconds < 1 or steps < 1:
            raise Rejected("Selected structural scope expired or exhausted.")
        def guard():
            try:
                return (not self._closed and not cancel.is_set() and self.scope.current(command)
                        and guard_ok() is True and self.target._foreground() == self.target.identity.hwnd)
            except Exception:
                return False
        # Expiry is propagated into the actual native operation's cancellation
        # Event, not merely checked after the native call has returned.
        timer = threading.Timer(seconds, command.cancel.set)
        timer.daemon = True
        timer.start()
        verified = []
        verified_frames = []
        receipt = []
        try:
            if not self._paired:foreground(self.target, command.cancel)
            if not guard():
                raise Rejected("Selected app lost the independent native foreground guard.")
            session = AgentSession(self.target.identity, command.transcript, command.epoch,
                                   time.monotonic(), seconds, steps, allowed_ops=allowed,
                                   goal=GoalCheck(selected_tab.id,"selected",True) if selected_tab is not None else None,
                                   allowed_control_ids=(selected_tab.id,) if selected_tab is not None else None)
            broker = PolicyBroker(session, self.target, guard_ok=guard, cancel=command.cancel)
            if bind_broker(broker) is not True:
                broker.stop()
                raise Rejected("Could not install selected structural broker as active cancellation owner.")
            first = True
            def bounded_planner(session, frame, **kwargs):
                nonlocal first
                if not guard():
                    raise Rejected("Selected structural grant revoked before planning.")
                if self._paired and not self.scope.selected_state_current(command,frame):
                    raise Rejected("Selected pair state changed; no provider transfer.")
                if first:
                    # Broker's semantic equality itself is insufficient to
                    # bind consent to the reviewed first provider image.
                    if not same_observation(frame, self.reviewed) or frame.png != self.reviewed.png:
                        raise Rejected("Reviewed selected-app image changed; no provider transfer.")
                    first = False
                proposal = self.planner(session, frame, **kwargs)
                if not guard() or type(proposal) is not NextAction:
                    raise Rejected("Invalid or stale selected structural proposal.")
                if proposal.kind not in ("done", "guide"):
                    if proposal.kind not in allowed:
                        raise Rejected("Proposed structural operation was not expressly authorized by this voice command.")
                    controls=[c for c in frame.controls if c.id==proposal.control_id]
                    if len(controls)!=1:
                        raise Rejected("Proposed structural target not uniquely observed.")
                    control=controls[0]
                    if selected_tab is not None and (control.id!=selected_tab.id or control.name!=selected_tab.name or control.role!="tab-item"):
                        raise Rejected("Exact reviewed named tab changed. No select.")
                    self.scope.reserve_structural(command,kind=proposal.kind,role=control.role,label=control.name,
                        **({"target_identity":self.target.identity,"observation":frame,"control_id":proposal.control_id} if self._paired else {}))
                return proposal
            def report(phase, message, observation):
                # These prefixes are emitted by the existing trusted runner
                # only after its broker verified the actual transition.
                prefix = "Native semantic operation independently verified: "
                wait = "Observed app-state transition (no native input): wait"
                if phase == "capturing" and message == wait:
                    verified.append("wait")
                    verified_frames.append(observation)
                elif phase == "capturing" and message.startswith(prefix) and message[len(prefix):] in allowed:
                    verified.append(message[len(prefix):])
                    verified_frames.append(observation)
                emit(phase, message)
            run_agent(broker, self.reviewed, report, planner=bounded_planner,
                      guard_ok=guard, summary_sink=receipt.append,
                      **({"verified_receipt_sink":lambda before,result:self.scope.record_selected_transition(command,before,result)} if self._paired else {}))
            if not receipt or receipt[-1].verified_steps != len(verified):
                raise Rejected("Selected structural verified-step receipt mismatch.")
            if verified_frames and guard():
                validate_observation(verified_frames[-1], self.target.identity)
                self.reviewed = verified_frames[-1]
                self._used = False
            if selected_tab is not None and receipt[-1].independently_verified_goal and verified==["select"]:
                return ControlResult(tuple(verified), "Exact requested safe visible tab selection independently verified.")
            return ControlResult(tuple(verified), "Selected app operations recorded; final objective needs review.")
        finally:
            timer.cancel()
