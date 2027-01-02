"""One exact selected known ordinary app, independent semantic broker.

This opt-in lane uses the existing dynamic planner and native UIA verification;
it is not application-wide input or execution authority. No arbitrary typing,
click, external dispatch, unknown-app mutation or model-created permission.
"""
import os
import threading
import time

from .agent_native import AgentNativeTarget
from .agent_planner import plan_step
from .agent_runner import run_agent
from .agent_session import (AgentSession, GoalCheck, NextAction, PolicyBroker,
                            same_observation, validate_observation,
                            MAX_APPROVAL_AGE, MAX_AGE)
from .control_session import ControlSession, _norm, _contains_literal, selected_structural_kinds
from .control_runner import ControlResult
from .local_interaction import parse_routine, resolve_routine
from .session import Rejected
from .semantic_guidance import explain_semantic, SemanticExplanation
from .retained_comparison import compare_retained



def _await_later_capture_tick(earlier,cancel,guard,*,clock=time.monotonic):
    """Require a genuine later monotonic tick before a postcondition capture.

    Windows clocks can have millisecond-scale granularity. Never synthesize
    timestamp increments or accept an equal-tick distinct opaque revision.
    Wait at most about 100ms and preserve the exact cancellation/guard.
    """
    for _ in range(21):
        if cancel.is_set() or guard() is not True:
            raise Rejected("Selected source recapture revoked.")
        if clock()>earlier:return
        if cancel.wait(.005):raise Rejected("Selected source recapture cancelled.")
    raise Rejected("Unable to establish a genuinely later selected source capture; no verified receipt.")


class StructuralControlRunner:
    """Own one explicitly consented exact app and its reviewed local frame.

    Only independently verified resulting frames can advance the same preview
    across commands; changed content or a different app cannot inherit it.
    An uncertain failure consumes the preview and requires a fresh arm.
    No autonomous broad completion
    reported when there is no independently specified final goal.
    """

    def __init__(self, scope, target, reviewed, *, planner=plan_step, explainer=explain_semantic,
                 comparator=compare_retained, paired=False, direct_output=None):
        if (type(scope) is not ControlSession or not scope.selected_structural or
                not scope.allow_provider_frames or type(target) is not AgentNativeTarget or
                target._known_navigation is not True or target.requires_action_review is not False or
                not callable(planner) or not callable(explainer) or not callable(comparator)):
            raise Rejected("Explicit known selected-app structural scope required.")
        validate_observation(reviewed, target.identity, max_age=MAX_APPROVAL_AGE)
        from .direct_summary_output import DirectSummaryOutput
        selected_output=getattr(scope,"selected_structural_direct_save",False)
        if (selected_output and ((paired and not getattr(scope,"selected_summary_aliases",())) or type(direct_output) is not DirectSummaryOutput
                or direct_output.identity_key!=scope.workspace_identity
                or os.path.normcase(direct_output.root)!=os.path.normcase(scope.output_directory))) or (not selected_output and direct_output is not None):
            raise Rejected("Exact selected-app direct-output capability required.")
        self.direct_output=direct_output
        self.scope, self.target, self.reviewed = scope, target, reviewed
        self._paired=paired is True
        if self._paired != bool(getattr(scope,"selected_targets",())):
            raise Rejected("Selected-window pair owner mismatch.")
        self.planner = planner
        self.explainer = explainer
        self.comparator = comparator
        self._closed = False
        self._used = False
        self._native_lane = threading.Lock()

    def close(self):
        self._closed = True
        if not self._paired:self.scope.close()
        if self.direct_output is not None:
            if not self._paired:self.direct_output.close()
            self.direct_output=None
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
            if self.direct_output is not None:
                self.scope.invalidate_selected_summary();self.scope.close()
            raise Rejected("Exact reviewed selected-app source or authority lost before explanation. No focus changed.")
        try:
            source_bound=self._paired or self.direct_output is not None
            if not source_bound:self.scope.reserve_read_only(command)
            current=self.target.observe()
            validate_observation(current,self.target.identity)
            if source_bound:
                self.scope.reserve_read_only(command,target_identity=self.target.identity,observation=current)
            reserved_at=time.monotonic()
            if not guard() or not same_observation(current,self.reviewed) or current.png!=self.reviewed.png or (self._paired and not self.scope.selected_state_current(command,current)):
                self._used=True
                if self.direct_output is not None:self.scope.invalidate_selected_summary();self.scope.close()
                raise Rejected("Selected app changed since the consented preview; no provider transfer.")
            frame=self.target.capture()
            if frame.identity!=current.identity or frame.png!=current.png or not guard():
                self._used=True
                if self.direct_output is not None:self.scope.invalidate_selected_summary();self.scope.close()
                raise Rejected("Read-only selected frame does not equal the reviewed image; no provider transfer.")
        except Exception:
            if self.direct_output is not None:self.scope.invalidate_selected_summary();self.scope.close()
            raise
        try:
            self.target.verify_frame(frame)
            if not guard():
                raise Rejected("Selected frame revoked before read-only explanation.")
            emit("thinking","Explaining exact reviewed selected app; no desktop input.")
            explanation=self.explainer(frame,command.transcript,remote_consent=True,guard_ok=guard)
            if type(explanation) is not SemanticExplanation or not guard():
                raise Rejected("Selected app explanation revoked or invalid.")
            self.target.verify_frame(frame)
            if getattr(command,"selected_summary_only",False):
                _await_later_capture_tick(max(current.captured_at,reserved_at),cancel,guard)
            after=self.target.observe()
            validate_observation(after,self.target.identity)
            if not guard() or not same_observation(current,after) or current.png!=after.png:
                raise Rejected("Selected app changed before explanation acceptance.")
            self.reviewed=after
            if getattr(command,"selected_summary_only",False):
                if self.scope.finish_selected_summary(command,current,after,explanation.text) is not True:
                    raise Rejected("Selected visible-content summary source could not be independently retained.")
                return ControlResult((),"Model summary retained from the exact reviewed visible content for optional direct save. Factual accuracy not independently verified. No input.",
                                     summary=explanation.text,source="Selected app")
            offer=None
            if getattr(command,"teaching_only",False) and explanation.control_id is not None:
                from .control_teaching import make_teaching_offer
                offer=make_teaching_offer(self.scope,command,frame,explanation)
            return ControlResult((),"Read-only model explanation of exact observed selected app. No desktop input.",
                                 summary=explanation.text,source="Selected app",guide=offer)
        except Exception:
            self._used=True
            if self.direct_output is not None:self.scope.invalidate_selected_summary();self.scope.close()
            raise

    def _compare_retained_current(self,command,cancel,*,guard_ok,emit):
        from .control_session import RetainedComparisonRequest,RetainedComparisonResult
        def guard():
            try:return (not self._closed and not cancel.is_set() and self.scope.current(command)
                and guard_ok() is True and self.target._window()==self.target.identity.hwnd
                and self.target._foreground()==self.target.identity.hwnd)
            except Exception:return False
        def capture():
            if not guard():raise Rejected("Exact active retained-summary source foreground lost.")
            actual=self.target.observe()
            validate_observation(actual,self.target.identity)
            if (not guard() or not same_observation(actual,self.reviewed) or actual.png!=self.reviewed.png):
                raise Rejected("Exact active retained-summary source changed.")
            return actual
        try:
            before=capture()
            request=self.scope.reserve_retained_comparison(command,target_identity=self.target.identity,observation=before)
            if type(request) is not RetainedComparisonRequest:raise Rejected("No exact retained comparison request.")
            def current():
                return guard() and self.scope.retained_comparison_current(command,request)
            if not current():raise Rejected("Retained comparison revoked before transfer.")
            emit("thinking","Comparing explicitly approved retained text snapshots only. No inactive capture, native action or file.")
            result=self.comparator(request,remote_consent=True,guard_ok=current)
            if type(result) is not RetainedComparisonResult or not current():
                raise Rejected("Retained comparison result invalid or revoked.")
            _await_later_capture_tick(max(before.captured_at,request.reserved_at),cancel,current)
            after=capture()
            if not current() or self.scope.finish_retained_comparison(command,request,before,after,result) is not True:
                raise Rejected("Retained comparison source ledger or active state no longer verified.")
            self.reviewed=after
            display=("Compared retained source IDs: "+", ".join(result.aliases)+".\n\n"+
                     result.comparison+"\n\nUncertainty: "+result.uncertainty)
            return ControlResult((),"Model comparison of retained snapshots only; no native action, file or factual verification.",
                                 summary=display,source="Retained snapshots")
        except Exception:
            self.scope.invalidate_selected_summary();self.scope.close()
            raise

    def _save_selected_summary(self,command,cancel,*,guard_ok,emit):
        from .control_session import SelectedSummarySaveEvidence,DirectSaveEvidence
        from .desktop_broker import _LinkedCancellation
        def guard():
            try:return (not self._closed and not cancel.is_set() and self.scope.current(command)
                and guard_ok() is True and self.target._window()==self.target.identity.hwnd
                and self.target._foreground()==self.target.identity.hwnd)
            except Exception:return False
        def actual_source():
            try:
                if not guard():raise Rejected("Exact reviewed summary source foreground lost.")
                actual=self.target.observe()
                validate_observation(actual,self.target.identity)
                if not guard() or not same_observation(actual,self.reviewed) or actual.png!=self.reviewed.png:
                    raise Rejected("Exact reviewed summary source changed.")
                return actual
            except Exception:
                self.scope.invalidate_selected_summary();self.scope.close()
                raise Rejected("Exact reviewed summary source or authority lost; re-arm after local review. No further file operation authorized.") from None
        combined=getattr(command,"combined_summary_save",False) is True
        text=self.scope.combined_summary_text(command) if combined else self.scope.summary_text
        count=self.scope.combined_summary_count(command) if combined else 1
        path=self.scope.save_command_path(command);leaf=command.output_name
        if self.direct_output is None or not text or not path or not leaf or (combined and (type(count) is not int or count<2)):
            raise Rejected("No current exact source-bound selected summary or direct output grant.")
        try:self.direct_output.check()
        except Exception:
            self.scope.invalidate_selected_summary();self.scope.close()
            raise
        before=actual_source()
        permit=self.scope.authorize(command,"direct_save","workspace",value=text,url=path,target_verified=True,
            workspace_identity=self.direct_output.identity_key,evidence=SelectedSummarySaveEvidence(before))
        began=False;returned=False
        try:
            self.scope.claim(permit)
            claimed_at=time.monotonic()
            # Authorization already pinned the exact fresh before capture.
            # During native create only the current claimed permit, native
            # foreground identity and bounded age are required; the distinct
            # chronologically later source is checked only at receipt time.
            def current():return (guard() and self.scope.permit_current(permit)
                                  and 0<=time.monotonic()-before.captured_at<=MAX_AGE)
            if not current():raise Rejected("Selected summary save revoked before creation.")
            emit("acting","Creating one new text file of explicitly retained source-labelled snapshots. No inactive capture, provider call or editor."
                 if combined else "Creating one exact new summary text file directly. No provider call or editor.")
            native_cancel=_LinkedCancellation(command.cancel,self.scope.deadline,time.monotonic)
            began=True
            evidence=self.direct_output.create(leaf,text,native_cancel,guard_ok=current)
            returned=True
            _await_later_capture_tick(max(before.captured_at,claimed_at),native_cancel,current)
            after=actual_source()
            if not guard() or not self.scope.selected_summary_save_current(permit,after):
                raise Rejected("Selected summary save revoked before receipt acceptance.")
            self.scope.finish(permit,DirectSaveEvidence(self.direct_output.identity_key,evidence,after))
            message=("Saved one new combined retained-summaries file: "+leaf+". "+str(count)+
                     " separately consented source snapshots; exact UTF-8 bytes verified. Inactive content may have changed; any labeled model comparison is not independently fact-verified. No provider call during save."
                     if combined else "Saved verified new selected-app summary directly: "+leaf+". Exact UTF-8 bytes verified; no editor opened.")
            return ControlResult(("direct_save",),message,saved=True)
        except Exception as exc:
            self.scope.fail(permit)
            self.scope.invalidate_selected_summary()
            if returned or (began and not isinstance(exc,Rejected)):
                raise Rejected("Direct output may have been created, but its current source or receipt could not be verified. Inspect the folder; no retry or cleanup.") from None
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
        if self.direct_output is not None and getattr(command,"direct_file_save",False):
            return self._save_selected_summary(command,cancel,guard_ok=guard_ok,emit=emit)
        if self.direct_output is not None and not command.read_only:
            raise Rejected("Selected-app summary export mode is read-only except its exact one-file save.")
        if getattr(command,"compare_retained_only",False):
            return self._compare_retained_current(command,cancel,guard_ok=guard_ok,emit=emit)
        if command.read_only:
            return self._explain_current(command,cancel,guard_ok=guard_ok,emit=emit)
        # A literal routine is resolved locally from actual reviewed UIA
        # state. This path cannot create scope or bypass the existing broker.
        local_intent = parse_routine(command.transcript) if self.planner is plan_step else None
        # Pure local admission failures must not consume the approved
        # preview. Only after preflight succeeds may the native lane be used.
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
        steps = min(1 if selected_tab is not None or local_intent is not None else 8, self.scope.remaining_actions)
        if seconds < 1 or steps < 1:
            raise Rejected("Selected structural scope expired or exhausted.")
        if local_intent is not None:
            # This is an *admission-only* check against the prior reviewed
            # snapshot. It cannot observe, reserve, focus or dispatch.
            # If it is ambiguous, the user can give a new explicit command.
            # Any subsequent dispatch still requires an independently fresh
            # matching observation and the full broker/cancellation checks.
            preflight=AgentSession(self.target.identity, command.transcript,
                command.epoch,time.monotonic(),seconds,steps,allowed_ops=allowed,
                goal=GoalCheck(selected_tab.id,"selected",True) if selected_tab is not None else None,
                allowed_control_ids=(selected_tab.id,) if selected_tab is not None else None)
            resolve_routine(local_intent,preflight,self.reviewed)
        self._used = True
        def authorized():
            # An approved target is not permission to change focus after
            # Stop, a revoked command or lost controller safety guard.
            # Check independently of foreground, since ordinary selected
            # window activation may legitimately occur before foreground
            # verification. The actual native broker still checks identity.
            try:
                return (not self._closed and not cancel.is_set()
                        and not command.cancel.is_set()
                        and self.scope.current(command) and guard_ok() is True)
            except Exception:
                return False
        def guard():
            try:
                return (authorized() and
                        self.target._foreground() == self.target.identity.hwnd)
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
            if not self._paired:
                if not authorized():
                    raise Rejected("Selected app authority lost before focus; no activation requested.")
                foreground(self.target, command.cancel)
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
                if local_intent is not None:
                    # Exact one-action request, unique current eligible
                    # control, no remote model call and no fallback on doubt.
                    proposal = resolve_routine(local_intent, session, frame)
                else:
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
            if not guard():
                raise Rejected("Selected structural receipt authority lost; an earlier verified step may already have occurred. Re-arm a fresh exact preview.")
            if verified_frames:
                validate_observation(verified_frames[-1], self.target.identity)
                if not guard():
                    raise Rejected("Selected structural receipt authority lost during validation; re-arm a fresh exact preview.")
                self.reviewed = verified_frames[-1]
                self._used = False
            if selected_tab is not None and receipt[-1].independently_verified_goal and verified==["select"]:
                return ControlResult(tuple(verified), "Exact requested safe visible tab selection independently verified.")
            if local_intent is not None and verified==[local_intent.kind]:
                return ControlResult(tuple(verified), "Requested local "+local_intent.kind+" independently verified. Ready for the next deliberate command.")
            return ControlResult(tuple(verified), "Selected app operations recorded; final objective needs review.")
        finally:
            timer.cancel()
