"""Independent consented voice and desktop task lanes.

A transcript can revoke a task, not authorize one. The broker is the only
source of task frames; no independent capture races native execution.
"""
from .provider_credentials import get_session_key
import os
from hashlib import sha256
import queue
import secrets
import threading
import time
from tkinter import messagebox

from .desktop_app import DesktopController
from .desktop_broker import _same_state, _validate_frame
from .session import Rejected
from .session_coordinator import ConcurrentSessionCoordinator
from .live_guidance import run_live, LiveFailure, MODEL as LIVE_MODEL, capture_callback_pending
from .audio_meter import AudioMeter
from .task_voice_review import PendingVoiceTask,match_task_to_transcript


# Exact local consent token, not a model string or a path.
CONTINUOUS_CONVERSATION=object()


class ConcurrentDesktopController(DesktopController):
    def __init__(self, root):
        self.control_session=None
        self.control_runner=None
        self.control_final_pending=None
        self.agent_voice_binding=None
        self.agent_voice_pending=None
        self.agent_voice_route=None
        self.agent_voice_context=()
        self.agent_voice_seen=-1
        self.agent_voice_reviewing=False
        self.agent_voice_task_guard=None
        self.agent_voice_task_ticket=None
        self.agent_voice_receipt_ticket=None
        self.agent_voice_history=None
        self.agent_voice_ledger=()
        self.agent_voice_state_lock=threading.RLock()
        self.agent_voice_state_epoch=0
        self.agent_voice_deadline=0.
        self.agent_voice_vision=None
        self.agent_voice_vision_draining=None
        self.control_choices=None
        self.semantic_pending=None
        self.semantic_approval=None
        self.semantic_objective=None
        self.semantic_context=()
        self.semantic_calls=0
        self.semantic_seen=-1
        self.semantic_reviewed_revision=-1
        self.semantic_reviewing=False
        self.scoped_live_frames=None
        self.scoped_frames_cancel=threading.Event()
        self.scoped_frames_sent=False
        self.control_guide_offer=None
        self.control_reply_offer=None
        self.local_receipt_lock=threading.RLock()
        self.local_receipt_pending=None
        self.local_receipt_active=None
        self.local_receipt_muted=True
        self.local_receipt_last_revision=-1
        self.command_turn=None
        self.command_revision=None
        self.coordinator=ConcurrentSessionCoordinator()
        self.action_lease=None
        self.media_lease=None
        self.media_worker=None
        self.media_events=queue.Queue()
        self.media_meter=None
        self.media_phase="idle"
        self.media_message=""
        self.media_terminal=None
        self.media_target=None
        self.vision=None
        self.media_cache=None
        self.media_revision=None
        self.screen_observation_status=""
        self.media_task=False
        self.screen_revoked=False
        self.screen_lock=threading.RLock()
        self.screen_epoch=0
        self.screen_ticket=None
        self.correction=False
        self.heard=None
        self.voice_revision=0
        self.scope_voice_revision=None
        self.scope_task_call=None
        self.active_task_call=None
        self.proposal_lock=threading.RLock()
        self.proposal=None
        self.displayed_proposal=None
        self.proposal_ids=set()
        self.cancelled_proposals=set()
        self.pending_voice_task=None
        self.scope_outcome=None
        self.task_outcomes=queue.Queue(maxsize=32)
        self.live_session_number=0
        self.live_current="Stopped"
        self.task_current="No task"
        super().__init__(root)

    def _media_busy(self):
        return bool(self.media_worker and self.media_worker.is_alive())

    def _busy(self):
        # During global stop/exit do not detach a target before media cleanup.
        return (super()._busy() or (getattr(self,"stop_requested",False)
                                   or getattr(self,"closing",False)) and self._media_busy()
                or self._media_busy() and self.media_target is not None and self.media_phase=="connecting")

    def _display(self,phase,message,privacy=None):
        if not str(message).startswith("LIVE-"):
            self.task_current=str(message)
        if not self._media_busy():
            result=super()._display(phase,message,privacy)
            self._current_labels()
            return result
        self.phase=phase
        if privacy is not None:
            self.privacy=privacy
        self.status.set(str(message))
        self._compose()

    def _current_labels(self):
        live=getattr(self,"live_current","Stopped")
        task=getattr(self,"task_current","No task")
        self.bar.set_current_status(live,task)
        if hasattr(self,"panel_live_status"):
            self.panel_live_status.set("Current Live: "+live)
            self.panel_task_status.set("Current task: "+task)

    def _remember(self,text):
        stamp=time.strftime("%H:%M:%S")
        label=str(text)
        if not label.startswith("[Live #"):
            label="[Task/controller] "+label
        super()._remember(stamp+" "+label)

    def settings(self):
        if self._media_busy():
            self._display(self.phase,"Stop Live before changing provider setup.")
            return False
        return super().settings()

    def dictate(self):
        if self._media_busy():
            self.bar.show_activity()
            return False
        return super().dictate()

    def _revoke_screen(self):
        with self.screen_lock:
            self.screen_epoch+=1
            self.screen_ticket=None
            self.screen_revoked=True
            self.media_cache=None
            self.media_task=False
            vision=self.vision
        if vision:
            vision.stop()

    def _renew_screen(self, *, task=False):
        """Called only after explicit screen consent on main UI thread."""
        with self.screen_lock:
            self.screen_epoch+=1
            self.screen_ticket=None
            self.media_cache=None
            self.screen_revoked=False
            self.media_task=task

    def _offer_screen(self,lease,target,frame,epoch):
        with self.screen_lock:
            if (epoch!=self.screen_epoch or self.screen_revoked
                    or lease is not self.media_lease or lease.cancel.is_set()
                    or target is not self.media_target or target is not self.target
                    or frame.identity!=target.identity or frame.saved_path):
                return None
            self.screen_ticket=(epoch,lease,target,frame,self.media_task)
            self.media_revision=frame.revision
            return frame.png

    def _screen_delivery(self,lease,png):
        """One-use scope token rechecked at actual WebSocket video dispatch."""
        from . import win32 as native
        with self.screen_lock:
            ticket=self.screen_ticket
            self.screen_ticket=None
            if ticket is None:
                return False
            epoch,owner,target,frame,task=ticket
            if (png is not frame.png or epoch!=self.screen_epoch or self.screen_revoked
                    or owner is not lease or lease is not self.media_lease or lease.cancel.is_set()
                    or target is not self.media_target or target is not self.target
                    or target.identity!=frame.identity or frame.saved_path
                    or time.monotonic()-frame.captured_at> (1.5 if task else 10)
                    or task and (not self.media_task or not self.action_lease or self.action_lease.cancel.is_set())
                    or native.GetForegroundWindow()!=target.identity.hwnd):
                return False
            return True

    def _detach(self):
        self._revoke_screen()
        super()._detach()

    def submit(self,objective,*,expected_app=None,reviewed_proposal=None):
        if getattr(self,"control_session",None) is not None:
            return self._submit_typed_routine(objective) if reviewed_proposal is None and expected_app is None else False
        # A speech correction or cancellation during a task-scope dialog
        # invalidates the exact proposal before any lease may be opened.
        self.scope_voice_revision=(reviewed_proposal.voice_revision if reviewed_proposal else self.voice_revision)
        self.scope_task_call=(reviewed_proposal.request.call_id if reviewed_proposal else None)
        try:
            if reviewed_proposal and not self._proposal_current(reviewed_proposal):
                return False
            return super().submit(objective,expected_app=expected_app)
        finally:
            self.scope_voice_revision=None
            self.scope_task_call=None

    def _submit_typed_routine(self, objective):
        from .local_interaction import parse_routine
        from .live_guidance import LiveUserEvent
        scope=self.control_session;gate=getattr(self,"command_turn",None);lease=getattr(self,"media_lease",None)
        if (not getattr(scope,"selected_structural",False) or gate is None or not gate.local_clip_only or
                parse_routine(objective) is None):
            self._display("paused","During this scoped session, type exact local navigation requests only in a reviewed selected app, or use deliberate voice.")
            return False
        if (self._busy() or self.stop_requested or scope.remaining_seconds<=0 or
                not self.coordinator.current(lease) or getattr(self,"control_final_pending",None) is not None or
                self._current_semantic_objective(scope,gate) is not None):
            self._display("paused","Wait for the existing turn or resolve the pending request first. No new action.")
            return False
        self._cancel_local_receipt()
        self._drop_control_reply()
        scope.revoke_command()
        self._invalidate_scoped_frames()
        self._clear_result_guide()
        command=gate.accept_typed_routine(objective)
        if command is None:
            self._display("paused","Wait for the active voice capture to finish. No typed action authorized.")
            return False
        self._on_user_event(lease,LiveUserEvent("onset"))
        self.control_final_pending=(lease,command,self.voice_revision)
        self._dispatch_control_final()
        return True

    @staticmethod
    def _current_deliberate_turn(gate,dto):
        from .local_interaction import TypedRoutineCommand
        from .live_guidance import FinalVoiceCommand
        if gate is None: return False
        if type(dto) is TypedRoutineCommand:
            return gate.valid_typed_routine(dto)
        return type(dto) is FinalVoiceCommand and gate.valid_final(dto.revision,dto.transcript)

    def _new_cancel(self):
        return self.action_lease.cancel

    def _start(self,kind,fn,phase,message,privacy,*,review_generation=None):
        # Separate idle Live capture and the native action admission boundary.
        # Merely invalidating a frame is insufficient: AgentNativeTarget.observe
        # updates its own current observation. Hold this nonblocking barrier
        # before publishing an action lease or starting its worker so neither
        # lane can race a capture still completing on that same target.
        draining=getattr(self,"agent_voice_vision_draining",None)
        visual=getattr(self,"agent_voice_vision",None)
        held=[]
        try:
            for source in (draining,visual):
                if source is None or any(source is value for value in held):
                    continue
                if not source.try_begin_action():
                    self._display("paused","Selected-window visual observation is still completing. Retry the same task; no native input started.")
                    return False
                held.append(source)
            return self._start_with_lease(kind,fn,phase,message,privacy,review_generation=review_generation)
        finally:
            for source in reversed(held):
                source.end_action_start()
                if source is getattr(self,"agent_voice_vision_draining",None):
                    self.agent_voice_vision_draining=None

    def _start_with_lease(self,kind,fn,phase,message,privacy,*,review_generation=None):
        if getattr(self,"control_session",None) is not None and kind!="control-agent":
            self._display("paused","End the active deliberate control session before starting another desktop task.")
            return False
        if review_generation is None:
            review_generation=self._review_generation()
        if not self._review_valid(review_generation):
            return False
        if self._busy() or self.closing:
            return False
        approved_proposal=getattr(self,"scope_outcome",None)
        approved_call=getattr(self,"scope_task_call",None)
        approved_voice=self.scope_voice_revision
        voice_task_guard=getattr(self,"agent_voice_task_guard",None) if kind=="general-agent" else None
        voice_task_ticket=getattr(self,"agent_voice_task_ticket",None) if kind=="general-agent" else None
        if approved_proposal is not None:
            approved_call=approved_proposal.request.call_id
            approved_voice=approved_proposal.voice_revision
        def proposal_valid():
            return ((approved_voice is None or approved_voice==self.voice_revision)
                    and (voice_task_guard is None or voice_task_guard())
                    and (approved_call is None or approved_call not in self.cancelled_proposals)
                    and (approved_proposal is None or self._proposal_current(approved_proposal)))
        with self.proposal_lock:
            valid=proposal_valid()
        if not valid:
            self._display("paused","Voice input or exact provider proposal changed while authorizing. Review again.")
            return False
        if self.vision:
            self.vision.stop()
            if self.vision.pending:
                self._revoke_screen()
                self._display("paused","Waiting for local capture cleanup; retry the task.")
                return False
        # Invalidate prior preview delivery even if the same app is used.
        # Sharing actual broker frames in Live requires separate renewed consent.
        self._revoke_screen()
        same_screen=(kind=="task" and self.target is not None and self.media_target is self.target
                     and self._media_busy() and self.media_lease and not self.media_lease.cancel.is_set())
        if same_screen and messagebox.askyesno("Share this task with Live?",
            "In addition to the authorized Gemini task, share fresh verified frames from this selected app "
            "with the active Live conversation? No saved filename or unrelated screen. "
            "Decline to keep Live audio-only.",parent=self._dialog_parent()):
            if self._review_valid(review_generation) and self.media_lease and not self.media_lease.cancel.is_set() and self.media_target is self.target:
                self._renew_screen(task=True)
        if not self._review_valid(review_generation):
            return False
        # Bind exact voice proposal and action lease under the same lock as
        # provider cancellation. This also covers the race after final local
        # review but before worker creation. The call stays bound through the
        # accepted worker; clearing the modal's temporary field cannot lose it.
        with self.proposal_lock:
            if not proposal_valid():
                self._revoke_screen()
                return False
            lease=self.coordinator.start("action")
            self.action_lease=lease
            self.active_task_call=approved_call
        def wrapped(cancel,generation):
            # Only actual verified worker completion returns True. Neither a
            # model proposal nor task launch/queue alone reports success.
            status="failed"
            conversation=None
            try:
                with self.proposal_lock:
                    accepted_scope=proposal_valid()
                if lease.cancel.is_set() or not accepted_scope:
                    status="cancelled"
                    return
                result=fn(cancel,generation)
                from .agent_runner import AgentRunResult
                from .conversation_receipt import receipt_fields
                if kind=="general-agent":
                    status="cancelled" if lease.cancel.is_set() else "failed"
                    # General planner tasks require the exact typed result.
                    # Bare True or malformed output is never proof of a goal.
                    if type(result) is AgentRunResult and type(result.completed) is bool and status!="cancelled":
                        candidate="completed" if result.completed else "failed"
                        if receipt_fields(result.receipt,candidate) is not None:
                            status=candidate
                            conversation=result.receipt
                else:
                    status="cancelled" if lease.cancel.is_set() else "completed" if result is True else "failed"
            except Exception:
                status="cancelled" if lease.cancel.is_set() else "failed"
                raise
            finally:
                if voice_task_ticket is not None and not lease.cancel.is_set():
                    pending,binding,gate=voice_task_ticket
                    if self._agent_voice_current(pending,binding,gate):
                        # The exact trusted AgentRunResult was checked above.
                        # An exception/no typed report never fabricates evidence.
                        self.media_events.put((pending[0],"agent_voice_result",
                            (voice_task_ticket,status,conversation)))
                if approved_proposal is not None:
                    if lease.cancel.is_set():
                        status="cancelled"
                        conversation=None
                    self._queue_task_outcome(approved_proposal,status,conversation)
                self.coordinator.finish(lease)
                with self.proposal_lock:
                    if self.active_task_call==approved_call:
                        self.active_task_call=None
                self._revoke_screen()
        accepted=super()._start(kind,wrapped,phase,message,privacy,review_generation=review_generation)
        if not accepted:
            self.coordinator.finish(lease)
            with self.proposal_lock:
                if self.active_task_call==approved_call:
                    self.active_task_call=None
            self._revoke_screen()
        return accepted

    def _bind_broker(self,broker,cancel,generation):
        if not self.coordinator.bind_broker(self.action_lease,broker):
            return False
        return super()._bind_broker(broker,cancel,generation)

    def _emit(self,generation,phase,message,frame=None):
        super()._emit(generation,phase,message,frame)
        if frame is not None and self.media_task:
            with self.lock:
                if (generation==self.generation and not self.cancel.is_set()
                        and self.media_target is self.target and frame.identity==self.target.identity
                        and not frame.saved_path and not self.screen_revoked):
                    self.media_cache=frame
                elif frame.saved_path:
                    self._revoke_screen()

    def _invalidate_action(self):
        with self.lock:
            self.cancel.set()
            self.generation+=1
            self.latest=None
            self.correction=True
            self._revoke_screen()

    def control_toggle(self, *, simple=False):
        """Only this visible local gesture can arm routine spoken control."""
        if self.control_session is not None or getattr(self,"agent_voice_binding",None) is not None:
            self.stop()
            return False
        if self._busy() or self._media_busy() or not self.hotkey.available or self.closing:
            self._display("paused","CONTROL: End other work first and ensure emergency stop is available.")
            return False
        if not get_session_key().strip():
            self.live_current="LIVE-KEY: no configured key"
            self._show_error("LIVE-KEY: No Gemini API key configured. Open Settings, enter your own key, then Start. No microphone or network was opened.")
            return False
        from .control_session_ui import review_control_session,review_standard_control_session
        from .document_workflow import _selected_path,_parent_snapshot
        from .control_session import ControlSession
        from .control_runner import ControlRunner
        from .agent_native import AgentNativeTarget
        generation=self._review_generation()
        panel=getattr(self,"agent_panel",None)
        target=getattr(panel,"target",None)
        reviewed=getattr(panel,"frame",None)
        def eligible():
            return (panel is not None and not panel.closed and panel.target is target
                    and panel.frame is reviewed and type(target) is AgentNativeTarget
                    and target._known_navigation is True and not target.requires_action_review
                    and reviewed is not None and reviewed.identity==target.identity
                    and 0<=time.monotonic()-reviewed.captured_at<=30)
        pins=tuple(getattr(panel,"pinned",())) if panel is not None else ()
        def set_eligible():
            if not eligible() or not 1<=len(pins)<=3 or len(getattr(panel,"pinned",()))!=len(pins):return False
            handles={target.identity.hwnd};labels={target.identity.label.casefold()}
            for index,(pin,frame) in enumerate(pins):
                current_pin,current_frame=panel.pinned[index]
                if (current_pin is not pin or current_frame is not frame or type(pin) is not AgentNativeTarget
                        or pin._known_navigation is not True or pin.requires_action_review is not False
                        or frame is None or frame.identity!=pin.identity or pin is target
                        or pin.identity.hwnd in handles or pin.identity.label.casefold() in labels
                        or not 0<=time.monotonic()-frame.captured_at<=45):return False
                handles.add(pin.identity.hwnd);labels.add(pin.identity.label.casefold())
            return True
        label=target.identity.label if eligible() else None
        opts={"selected_structural_label":label}
        if set_eligible():
            if len(pins)==1:opts["pinned_structural_label"]=pins[0][0].identity.label
            else:opts["pinned_structural_labels"]=tuple(pin.identity.label for pin,_ in pins)
        choices=(review_standard_control_session if simple is True else review_control_session)(self._dialog_parent(),**opts)
        if choices is None or not self._review_valid(generation):
            return False
        direct_output=None
        try:
            folder=getattr(choices,"output_folder",None)
            if choices.output_path is not None and folder is not None:
                raise Rejected("CONTROL: Choose either one exact new file or one dedicated output folder.")
            selected=_selected_path(choices.output_path) if choices.output_path else None
            if selected is not None and os.path.lexists(selected):
                raise Rejected("CONTROL: Output file already exists.")
            # Folder consent pins the actual local ordinary ancestor chain
            # using an absent sentinel child only for path validation. It is
            # never created or named by the model, and grants no folder edits.
            if folder is not None:
                sentinel=_selected_path(os.path.join(folder,"AeroScope-"+secrets.token_hex(12)+".txt"))
                if os.path.lexists(sentinel):
                    raise Rejected("CONTROL: Unable to pin the selected output directory.")
                output_parents=_parent_snapshot(sentinel)
            else:
                output_parents=_parent_snapshot(selected) if selected else None
            if choices.allow_provider_speech is not True:
                raise Rejected("CONTROL: Deliberate speech consent required.")
            selected_summary_source=None
            selected_export=getattr(choices,"selected_structural_direct_save",False)
            export_aliases=getattr(choices,"selected_structural_export_aliases",())
            comparison=getattr(choices,"allow_retained_comparison",False)
            compound=getattr(choices,"allow_compound_research",False)
            compound_comparison=getattr(choices,"allow_compound_comparison",False)
            subject_comparison=getattr(choices,"allow_subject_comparison",False)
            if type(subject_comparison) is not bool or (subject_comparison and compound_comparison is not True):
                raise Rejected("CONTROL: Separate subject comparison visible-text consent requires compound comparison.")
            if type(compound_comparison) is not bool or (compound_comparison and compound is not True):
                raise Rejected("CONTROL: Separate explicit research comparison consent requires the bounded research grant.")
            if type(compound) is not bool or (compound and (getattr(choices,"direct_file_save",False) is not True or selected_export
                    or choices.allow_provider_frames is not True or folder is None)):
                raise Rejected("CONTROL: Separate bounded public research consent requires the exact selected browser direct output grant.")
            if type(export_aliases) is not tuple:raise Rejected("CONTROL: Exact explicit selected summary alias consent required.")
            if type(comparison) is not bool or (comparison and (selected_export is not True or len(export_aliases)<2)):
                raise Rejected("CONTROL: Separate explicit retained-summary comparison consent requires at least two export sources.")
            if selected_export:
                export_set=(getattr(choices,"selected_structural_pair",False) or getattr(choices,"selected_structural_set",False))
                if selected_export is not True or not eligible() or (export_set and (not export_aliases or not set_eligible())) or (not export_set and export_aliases):
                    raise Rejected("CONTROL: Exact reviewed summary source and explicit alias export consent required.")
                if not export_set:
                    from .control_session import SelectedTargetGrant
                    selected_summary_source=SelectedTargetGrant("current window",target.identity,reviewed.state_digest,sha256(reviewed.png).hexdigest())
            elif export_aliases:
                raise Rejected("CONTROL: Export alias permissions require separately selected direct summary mode.")
            if getattr(choices,"direct_file_save",False) or selected_export:
                from .direct_summary_output import DirectSummaryOutput
                direct_output=DirectSummaryOutput(folder,confirmed=True)
            selected_targets=()
            pair_choice=getattr(choices,"selected_structural_pair",False)
            set_choice=getattr(choices,"selected_structural_set",False)
            if pair_choice or set_choice:
                if (type(pair_choice) is not bool or type(set_choice) is not bool or pair_choice==set_choice
                        or (pair_choice and len(pins)!=1) or (set_choice and len(pins) not in (2,3)) or not set_eligible()):
                    raise Rejected("CONTROL: Exact locally reviewed preview set changed or expired; review all selected windows again.")
                from .control_session import SelectedTargetGrant
                aliases=("pinned window",) if len(pins)==1 else tuple(f"pinned window {n}" for n in range(1,len(pins)+1))
                entries=tuple((alias,t,f) for alias,(t,f) in zip(aliases,pins))+(("current window",target,reviewed),)
                selected_targets=tuple(SelectedTargetGrant(alias,t.identity,f.state_digest,sha256(f.png).hexdigest()) for alias,t,f in entries)
            unified=getattr(choices,"unified_control",False)
            if type(unified) is not bool:
                raise Rejected("CONTROL: Composite permission must be explicitly chosen.")
            if unified:
                if (not eligible() or choices.selected_structural is not True or choices.allow_provider_frames is not True
                        or getattr(choices,"unified_selected_frames",False) is not True
                        or getattr(choices,"unified_browser_frames",False) is not True
                        or "chrome" not in choices.applications or getattr(choices,"allow_live_scoped_frames",False)
                        or getattr(choices,"allow_followup_reply",False)):
                    raise Rejected("CONTROL: Composite requires separately reviewed current app and approved isolated browser; no ambient frame/reply scope.")
                if selected_targets and not set_eligible():
                    raise Rejected("CONTROL: Composite review set changed or expired.")
                if selected_export and ("notepad" in choices.applications or getattr(choices,"direct_file_save",False)):
                    raise Rejected("CONTROL: Composite permits only one explicit file-output lane.")
                from .control_session import UnifiedSessionAuthority
                from .unified_control_runner import UnifiedControlRunner
                from .control_structural import StructuralControlRunner
                limits=dict(ttl_seconds=choices.ttl_seconds,max_commands=choices.max_commands,max_actions=choices.max_actions)
                browser_live=getattr(choices,"unified_live_browser_frames",False)
                selected_live=getattr(choices,"unified_live_selected_frames",False)
                if (type(browser_live) is not bool or type(selected_live) is not bool or
                        (browser_live or selected_live) and (getattr(choices,"allow_hands_free",False) is not True or choices.ttl_seconds>120) or
                        selected_live and (selected_targets or selected_export)):
                    raise Rejected("CONTROL: Separate unified live-frame consent requires an eligible source, hands-free and at most 120 seconds.")
                authority=UnifiedSessionAuthority(authorized=True,allow_live_frames=browser_live or selected_live,**limits)
                browser_scope=ControlSession(authorized=True,approved_apps=choices.applications,
                    approved_hosts=choices.domains,browser_engine=getattr(choices,"browser_engine","chrome"),
                    output_path=None if selected_export else choices.output_path,
                    output_folder=None if selected_export else folder,allow_provider_frames=True,**limits,
                    hands_free_consent=getattr(choices,"allow_hands_free",False),allow_live_frames=browser_live,
                    direct_file_save=getattr(choices,"direct_file_save",False) and not selected_export,
                    allow_compound_research=compound,allow_compound_comparison=compound_comparison,allow_subject_comparison=subject_comparison,
                    workspace_identity=direct_output.identity_key if direct_output is not None and not selected_export else None,
                    authority=authority,lane="browser")
                selected_scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,
                    output_folder=folder if selected_export else None,allow_provider_frames=True,**limits,
                    hands_free_consent=getattr(choices,"allow_hands_free",False),allow_live_frames=selected_live,selected_targets=selected_targets,
                    selected_route_identity=None if selected_targets else target.identity,
                    active_selected_alias="current window" if selected_targets else None,
                    selected_structural_direct_save=selected_export,selected_summary_source=selected_summary_source,selected_summary_aliases=export_aliases,
                    allow_retained_comparison=comparison,
                    workspace_identity=direct_output.identity_key if direct_output is not None and selected_export else None,
                    authority=authority,lane="selected")
                browser_runner=ControlRunner(browser_scope,output_path=None if selected_export else choices.output_path,
                    output_parents=None if selected_export else output_parents,switch_foreground=self._switch_foreground,
                    direct_output=direct_output if not selected_export else None)
                if selected_targets:
                    from .control_structural_pair import StructuralControlPairRunner
                    selected_runner=StructuralControlPairRunner(selected_scope,pins[0],(target,reviewed),
                        switch_foreground=self._switch_foreground,additional_pins=pins[1:],direct_output=direct_output if selected_export else None)
                else:
                    selected_runner=StructuralControlRunner(selected_scope,target,reviewed,
                        direct_output=direct_output if selected_export else None)
                authority.arm(initial_lane="selected")
                runner=UnifiedControlRunner(authority,browser_runner,selected_runner,switch_foreground=self._switch_foreground)
                self.control_runner=runner
                scope=authority
                direct_output=None
                if selected_targets:panel.pinned=[];panel._pin_label()
                panel.target=None;panel._clear_preview()
                panel.status.set("Exact reviewed and isolated browser lanes authorized; one shared session budget. Focus Current window.")
            else:
                scope=ControlSession(authorized=True,approved_apps=choices.applications,
                    approved_hosts=choices.domains,browser_engine=getattr(choices,"browser_engine","chrome"),
                    output_path=choices.output_path,output_folder=folder,
                    allow_provider_frames=choices.allow_provider_frames,ttl_seconds=choices.ttl_seconds,
                    max_commands=choices.max_commands,max_actions=choices.max_actions,
                    selected_structural=choices.selected_structural,
                    allow_live_frames=getattr(choices,"allow_live_scoped_frames",False),hands_free_consent=getattr(choices,"allow_hands_free",False),
                    allow_reply_slot=getattr(choices,"allow_followup_reply",False),
                    direct_file_save=getattr(choices,"direct_file_save",False),
                    allow_compound_research=compound,allow_compound_comparison=compound_comparison,allow_subject_comparison=subject_comparison,
                    workspace_identity=direct_output.identity_key if direct_output is not None else None,
                    selected_targets=selected_targets,active_selected_alias="current window" if selected_targets else None,
                    selected_structural_direct_save=selected_export,selected_summary_source=selected_summary_source,selected_summary_aliases=export_aliases,
                    allow_retained_comparison=comparison)
                if choices.selected_structural:
                    if not eligible():
                        scope.close()
                        raise Rejected("CONTROL: Exact locally reviewed ordinary app preview expired or changed; review anew.")
                    if selected_targets:
                        if not set_eligible():
                            scope.close();raise Rejected("CONTROL: Every exact reviewed preview must remain current at arm.")
                        from .control_structural_pair import StructuralControlPairRunner
                        runner=StructuralControlPairRunner(scope,pins[0],(target,reviewed),
                                                           switch_foreground=self._switch_foreground,additional_pins=pins[1:],direct_output=direct_output)
                        direct_output=None
                        # Sole ownership transferred only after all typed exact
                        # scopes have been constructed; do not close the detached pin.
                        self.control_runner=runner
                        panel.pinned=[]
                        panel._pin_label()
                        panel.target=None
                        panel._clear_preview()
                        panel.status.set("Exact reviewed window set transferred. Focus Current window before a command.")
                    else:
                        from .control_structural import StructuralControlRunner
                        runner=StructuralControlRunner(scope,target,reviewed,direct_output=direct_output)
                        self.control_runner=runner
                        direct_output=None  # transfer the exact pinned output capability
                        panel.target=None
                        panel._clear_preview()
                        panel.status.set("Exact selected app transferred to the finite Control session.")
                else:
                    self.control_runner=ControlRunner(scope,output_path=choices.output_path,
                        output_parents=output_parents,switch_foreground=self._switch_foreground,direct_output=direct_output)
                    direct_output=None  # exact resource ownership transferred to the runner
            self._close_scoped_frames()
            self._drop_control_reply()
            self.control_guide_offer=None
            self.control_choices=choices
            self.control_session=scope
            self._cancel_local_receipt()
            self.local_receipt_muted=not choices.allow_local_receipt_speech
            self.local_receipt_last_revision=-1
            if not self.live(control=True):
                self._close_control()
                return False
            self._compose()
            return True
        except Rejected as exc:
            if direct_output is not None:
                direct_output.close()
            self._close_control()
            self._display("error",str(exc))
            return False

    def _local_receipt_authorized(self):
        if getattr(self,"agent_voice_binding",None) is not None:
            return time.monotonic()<getattr(self,"agent_voice_deadline",0.) and not self.stop_requested
        scope=getattr(self,"control_session",None)
        choices=getattr(self,"control_choices",None)
        return (scope is not None and scope.remaining_seconds>0 and
                getattr(choices,"allow_local_receipt_speech",False) is True and not self.stop_requested)

    def _cancel_local_receipt(self):
        lock=getattr(self,"local_receipt_lock",None)
        if lock is None:
            return
        with lock:
            active=self.local_receipt_active
            if active is not None:
                active.cancel.set()
            self.local_receipt_pending=None
            self.local_receipt_active=None

    def control_local_mute(self,muted):
        """Only local UI mute. Unmute never creates new speech authority."""
        if type(muted) is not bool or not self._local_receipt_authorized():
            return False
        with self.local_receipt_lock:
            self.local_receipt_muted=muted
            if muted:
                self._cancel_local_receipt()
                self._drop_control_reply()
        self._compose()
        return True

    def _queue_local_receipt(self,scope,dto,result,*,presented=False):
        # Only fixed typed, independently earned statuses cross this locally
        # owned queue. Never send result.message, page/summary text, URL or a
        # model-selected phrase to synthesis. No full objective claim.
        if not self._local_receipt_authorized() or not hasattr(self,"local_receipt_lock"):
            return False
        from .local_receipt_speech import ReceiptSpeechStatus
        from .live_guidance import LocalReceiptRequest
        from .control_runner import ControlResult
        if (type(result) is not ControlResult or scope is not self.control_session
                or type(result.verified_actions) is not tuple
                or any(type(x) is not str for x in result.verified_actions)):
            return False
        if result.saved is True and ("save" in result.verified_actions or "direct_save" in result.verified_actions):
            status=ReceiptSpeechStatus.SAVED_VERIFIED
        elif result.source is not None and result.choices:
            if presented is not True:
                return False
            status=ReceiptSpeechStatus.CLARIFICATION_NEEDED
        elif result.source is not None and result.summary:
            if presented is not True:
                return False
            status=ReceiptSpeechStatus.EXPLANATION_READY
        elif result.verified_actions and all(x in {"launch","search","open_link","back","draft","save","scroll","expand","collapse","focus","wait","switch","select"} for x in result.verified_actions):
            status=ReceiptSpeechStatus.VERIFIED_STEPS
        else:
            return False
        with self.local_receipt_lock:
            gate=self.command_turn
            if (self.local_receipt_muted or gate is None or not gate.valid_final(dto.revision,dto.transcript)
                    or not self._local_receipt_authorized() or dto.revision<=self.local_receipt_last_revision):
                return False
            self._cancel_local_receipt()
            request=LocalReceiptRequest(dto.revision,status,threading.Event(),scope.deadline)
            self.local_receipt_last_revision=dto.revision
            self.local_receipt_active=request
            self.local_receipt_pending=request
            return True

    def _take_local_receipt(self,lease,scope,gate):
        """Called by actual Live media lane; one current request only."""
        with self.local_receipt_lock:
            request=self.local_receipt_pending
            self.local_receipt_pending=None
            if request is None:
                return None
            if (scope is not self.control_session or lease is not self.media_lease or gate is not self.command_turn
                    or gate is None or not self.coordinator.current(lease) or self.local_receipt_muted or not self._local_receipt_authorized()
                    or request.cancel.is_set() or not gate.valid_final(request.revision)):
                request.cancel.set()
                return None
            return request

    def _invalidate_scoped_frames(self):
        share=getattr(self,"scoped_live_frames",None)
        if share is not None:
            share.invalidate()
            from .unified_live_frames import UnifiedLiveFrames
            if type(share) is UnifiedLiveFrames:self.scoped_frames_sent=False

    def _close_scoped_frames(self):
        cancel=getattr(self,"scoped_frames_cancel",None)
        if cancel is not None:cancel.set()
        share=getattr(self,"scoped_live_frames",None)
        if share is not None:share.close()
        self.scoped_frames_sent=False

    def _clear_result_guide(self):
        self.control_guide_offer=None
        bar=getattr(self,"bar",None)
        if hasattr(bar,"set_result_guide_available"):
            bar.set_result_guide_available(False)

    def control_show_result_guide(self):
        """One explicit local ring-only gesture on exact current teaching result."""
        value=getattr(self,"control_guide_offer",None)
        self._clear_result_guide()
        if value is None:return False
        if self._busy():
            self._display("paused","Local capture still finishing. Request a fresh teaching explanation; no marker shown.")
            return False
        from .control_teaching import ControlTeachingOffer, show_teaching_offer
        scope,runner,dto,revision,original_generation,lease,offer=value
        gate=getattr(self,"command_turn",None)
        def authority():
            return (type(offer) is ControlTeachingOffer and scope is self.control_session
                    and runner is self.control_runner and scope.remaining_seconds>0 and gate is self.command_turn
                    and lease is self.media_lease and self.coordinator.current(lease)
                    and self.voice_revision==revision and gate is not None
                    and gate.valid_final(dto.revision,dto.transcript) and not self.stop_requested
                    and time.monotonic()<offer.expires_at)
        if self.generation!=original_generation or self.cancel.is_set() or not authority():return False
        self._invalidate_scoped_frames()
        try:hwnd=int(self.bar.window.winfo_id())
        except Exception:return False
        def run(cancel,generation):
            def current():return authority() and generation==self.generation and not cancel.is_set()
            if not current():return False
            show_teaching_offer(offer,hwnd,cancel,current,lambda phase,msg:self._emit(generation,phase,msg))
            return False  # ring only, no desktop-action completion claim
        return self._start("control-agent",run,"thinking","Revalidating exact read-only teaching marker; focus the selected app.","Local ring only • no upload")

    def _drop_control_reply(self):
        """Revoke the local continuation only, never confer a new command."""
        offer=getattr(self,"control_reply_offer",None)
        self.control_reply_offer=None
        scope=getattr(self,"control_session",None)
        gate=getattr(self,"command_turn",None)
        if scope is not None and offer is not None:
            scope.cancel_reply_offer(offer)
        if gate is not None and callable(getattr(gate,"cancel_follow_up",None)):
            gate.cancel_follow_up()

    def _close_control(self):
        """Revoke immediately, only dispose native targets after workers stop."""
        self._cancel_local_receipt()
        self._drop_control_reply()
        self._close_scoped_frames()
        self._clear_result_guide()
        scope=getattr(self,"control_session",None)
        if scope is not None:
            scope.close()
        self.local_receipt_muted=True
        self.control_final_pending=None
        self.semantic_pending=None
        self.semantic_approval=None
        self.semantic_objective=None
        self.semantic_context=()
        self.semantic_calls=0
        self.semantic_seen=-1
        self.semantic_reviewed_revision=-1
        if hasattr(self.bar,"clear_control_result"):
            self.bar.clear_control_result()
        if getattr(self,"control_runner",None) is not None and not self._busy():
            self.control_runner.close()
            self.control_runner=None
            self.control_session=None
            self.control_choices=None

    def _agent_voice_selection(self):
        """Identity of the locally selected/pinned windows; no provider capture."""
        panel=getattr(self,"agent_panel",None)
        if panel is None or panel.closed or panel.target is None or panel.frame is None:
            return None
        from .agent_task import MAX_GRANTS,MAX_REVIEW_AGE
        pairs=tuple(getattr(panel,"pinned",()))+((panel.target,panel.frame),)
        if (not 1<=len(pairs)<=MAX_GRANTS or any(t.identity!=f.identity for t,f in pairs)
                or len({(t.identity.hwnd,t.identity.pid,t.identity.creation_time) for t,_ in pairs})!=len(pairs)):
            return None
        if not all(0<=time.monotonic()-f.captured_at<=MAX_REVIEW_AGE for _,f in pairs):
            return None
        if not 0<=time.monotonic()-panel.frame.captured_at<=30:
            return None
        return panel,tuple(t.identity for t,_ in pairs)

    def _agent_voice_visual_pairs(self,binding):
        # Only exact ordinary AgentNativeTarget local previews, not a literal
        # editor target or an arbitrary selected application descriptor.
        from .agent_native import AgentNativeTarget
        panel=binding[0]
        if panel is not getattr(self,"agent_panel",None) or panel.closed:
            return None
        pairs=tuple(getattr(panel,"pinned",()))+((panel.target,panel.frame),)
        if (not pairs or any(type(t) is not AgentNativeTarget or f is None or f.identity!=t.identity for t,f in pairs)
                or tuple(t.identity for t,_ in pairs)!=binding[1]):
            return None
        return pairs

    def _review_agent_voice_visual(self,pairs):
        labels="\n".join(t.identity.label for t,_ in pairs)
        return messagebox.askyesno("Share selected windows with Live voice?",
            "Allow Gemini Live to receive fresh images of only these reviewed ordinary windows while they are foreground?\n"
            +labels+"\n\nAt most one frame per second for up to two minutes. No entire desktop, background windows, "
            "password controls or unreviewed apps; privacy/identity checks can stop sharing. Images may contain other visible "
            "text, so keep non-sensitive content only. Native tasks use their existing verified observation, not a competing capture. "
            "This is visual context, not action authority. Stop ends sharing. No keeps the session voice-only.",
            parent=self._dialog_parent()) is True

    def _agent_voice_visual_marker(self,binding,gate,lease):
        if (binding is not getattr(self,"agent_voice_binding",None) or gate is not getattr(self,"command_turn",None)
                or lease is not self.media_lease or not self.coordinator.current(lease)
                or gate.closed or getattr(self,"stop_requested",False)):
            return None
        current=getattr(self,"action_lease",None)
        marker=(self.generation,self.voice_revision,gate.handsfree_capture_marker[0])
        if current is not None and self.coordinator.current(current):
            return ("task",current,*marker) if getattr(self,"kind",None)=="general-agent" else None
        worker=getattr(self,"worker",None)
        if ((worker is not None and worker.is_alive()) or getattr(self,"agent_voice_reviewing",False)
                or getattr(self,"agent_voice_pending",None) is not None or getattr(self,"agent_voice_route",None) is not None):
            return None
        return ("idle",*marker)

    def _offer_agent_voice_observation(self,ticket,generation,frame):
        """Only exact voice-originated AgentPanel broker observations are offered."""
        vision=getattr(self,"agent_voice_vision",None)
        if vision is None or ticket is None or generation!=self.generation:
            return False
        pending,binding,gate=ticket
        if not self._agent_voice_current(pending,binding,gate):
            return False
        marker=self._agent_voice_visual_marker(binding,gate,pending[0])
        return bool(marker is not None and marker[0]=="task" and vision.offer_task(frame,marker))

    def _agent_voice_current(self,pending,binding,gate,*,fresh=False):
        lease,dto,revision=pending
        if (binding is None or binding is not getattr(self,"agent_voice_binding",None)
                or gate is None or gate is not getattr(self,"command_turn",None)
                or not gate.valid_final(dto.revision,dto.transcript)
                or revision!=self.voice_revision or lease is not self.media_lease
                or not self.coordinator.current(lease) or self.stop_requested
                or time.monotonic()>=getattr(self,"agent_voice_deadline",0.)):
            return False
        if fresh:
            selection=self._agent_voice_selection()
            return (selection is not None and selection[0] is binding[0] and selection[1]==binding[1])
        return True

    def _agent_voice_state_guard(self):
        lock=getattr(self,"agent_voice_state_lock",None)
        if lock is None:
            # Test-only uninitialized controller fixtures; production creates
            # this RLock before any media/action worker can exist.
            lock=threading.RLock()
            self.agent_voice_state_lock=lock
        return lock

    def _clear_agent_voice_turns(self,*,end=False):
        with self._agent_voice_state_guard():
            self.agent_voice_state_epoch=getattr(self,"agent_voice_state_epoch",0)+1
            self.agent_voice_pending=None
            self.agent_voice_route=None
            self.agent_voice_receipt_ticket=None
            vision=getattr(self,"agent_voice_vision",None)
            if end:
                # Revoke binding and memory before any cleanup callback can
                # reenter. No result from this scope may later restore it.
                self.agent_voice_binding=None
                self.agent_voice_context=()
                self.agent_voice_seen=-1
                self.agent_voice_history=None
                self.agent_voice_ledger=()
                self.agent_voice_deadline=0.
            else:
                previous=getattr(self,"agent_voice_history",None)
                if previous is not None and previous[1].status=="pending":
                    from .agent_voice_intent import VoiceTaskContext
                    aborted=VoiceTaskContext(previous[1].objective,"unverified")
                    ledger=getattr(self,"agent_voice_ledger",())
                    if ledger and previous[0] is getattr(self,"agent_voice_binding",None):
                        self._record_agent_voice_context(previous[0],ledger[-1][0],aborted)
                    elif previous[0] is getattr(self,"agent_voice_binding",None):
                        self.agent_voice_history=(previous[0],aborted)
            if vision is not None:
                if end:
                    vision.close()
                    # Preserve the draining capture barrier even when the
                    # media binding ended. No new native observer overlaps.
                    if vision.try_begin_action():
                        vision.end_action_start()
                    else:
                        self.agent_voice_vision_draining=vision
                else:
                    vision.invalidate()
            if end:
                self.agent_voice_vision=None
            self._cancel_local_receipt()

    def _agent_voice_prior(self,binding):
        with self._agent_voice_state_guard():
            entry=getattr(self,"agent_voice_history",None)
            return entry[1] if entry is not None and entry[0] is binding else None

    def _record_agent_voice_context(self,binding,revision,context,*,current=None,expected_epoch=None):
        """Bounded atomic history transition; reject stale/reentrant updates."""
        from .agent_voice_intent import advance_voice_history
        with self._agent_voice_state_guard():
            epoch=getattr(self,"agent_voice_state_epoch",0)
            ledger=getattr(self,"agent_voice_ledger",())
            def valid():
                return ((current is None or current() is True)
                        and binding is not None and binding is getattr(self,"agent_voice_binding",None)
                        and epoch==getattr(self,"agent_voice_state_epoch",0)
                        and (expected_epoch is None or expected_epoch==epoch)
                        and ledger is getattr(self,"agent_voice_ledger",()))
            if not valid():
                return False
            try:
                advanced=advance_voice_history(ledger,revision,context)
            except Rejected:
                return False
            # The pure helper is bounded, but another callback may revoke
            # the scope or reenter cleanup before the value is assigned.
            if not valid():
                return False
            self.agent_voice_ledger=advanced
            self.agent_voice_history=(binding,context)
            return True

    def _agent_voice_projection(self,binding):
        from .agent_voice_intent import VoiceTaskHistory
        with self._agent_voice_state_guard():
            prior=self._agent_voice_prior(binding)
            ledger=getattr(self,"agent_voice_ledger",())
            if prior is not None and len(ledger)>1 and ledger[-1][1] is prior:
                return VoiceTaskHistory(ledger)
            return prior

    def _append_agent_voice_context(self,pending,binding,gate):
        with self._agent_voice_state_guard():
            epoch=getattr(self,"agent_voice_state_epoch",0)
            if (not self._agent_voice_current(pending,binding,gate)
                    or epoch!=getattr(self,"agent_voice_state_epoch",0)
                    or binding is not getattr(self,"agent_voice_binding",None)):
                return False
            self.agent_voice_context=(self.agent_voice_context+(pending[1].transcript,))[-4:]
            return True

    def _accept_agent_voice_result(self,entry):
        with self._agent_voice_state_guard():
            ticket,status,receipt=entry
            pending,binding,gate=ticket
            if (ticket is not getattr(self,"agent_voice_receipt_ticket",None)
                    or not self._agent_voice_current(pending,binding,gate)):
                return False
            self.agent_voice_receipt_ticket=None
            from .agent_voice_intent import VoiceTaskContext
            from .conversation_receipt import receipt_fields
            from .local_receipt_speech import ReceiptSpeechStatus
            from .live_guidance import LocalReceiptRequest
            dto=pending[1]
            fields=receipt_fields(receipt,status)
            if fields is None:
                previous=VoiceTaskContext(dto.transcript,"unverified")
                message="The task ended without an independently verified result."
                spoken=ReceiptSpeechStatus.FAILED
            else:
                previous=VoiceTaskContext(dto.transcript,status,receipt)
                message=(f"Verified {fields['verified_steps']} operations"
                         + (f"; last: {fields['last_verified_action']}." if fields['verified_steps'] else ".")
                         + (" Independent requested goal verified." if fields['independently_verified_goal']
                            else " Overall requested goal not independently verified."))
                spoken=(ReceiptSpeechStatus.COMPLETED_VERIFIED if fields["independently_verified_goal"] else
                        ReceiptSpeechStatus.VERIFIED_STEPS if fields["verified_steps"] else ReceiptSpeechStatus.FAILED)
            current=lambda:self._agent_voice_current(pending,binding,gate)
            epoch=getattr(self,"agent_voice_state_epoch",0)
            if (not self._record_agent_voice_context(binding,dto.revision,previous,current=current,expected_epoch=epoch)
                    or not current() or epoch!=getattr(self,"agent_voice_state_epoch",0)):
                return False
            self._display("idle",message)
            self._remember(message)
            lock=getattr(self,"local_receipt_lock",None)
            if lock is not None:
                with lock:
                    if (fields is not None and self._agent_voice_current(pending,binding,gate) and self._local_receipt_authorized()
                            and not self.local_receipt_muted and dto.revision>self.local_receipt_last_revision):
                        self._cancel_local_receipt()
                        request=LocalReceiptRequest(dto.revision,spoken,threading.Event(),
                            min(self.agent_voice_deadline,time.monotonic()+12.),status,receipt)
                        self.local_receipt_last_revision=dto.revision
                        self.local_receipt_active=request
                        self.local_receipt_pending=request
            return True


    def _take_agent_voice_receipt(self,lease,binding,gate):
        with self.local_receipt_lock:
            request=self.local_receipt_pending
            self.local_receipt_pending=None
            if request is None:
                return None
            if (binding is not self.agent_voice_binding or lease is not self.media_lease or gate is not self.command_turn
                    or not self.coordinator.current(lease) or self.local_receipt_muted or not self._local_receipt_authorized()
                    or request.cancel.is_set() or not gate.valid_final(request.revision)):
                request.cancel.set()
                return None
            return request

    def _dispatch_agent_voice(self):
        """UI thread: route one current sealed utterance, never model output as input."""
        pending=getattr(self,"agent_voice_pending",None)
        binding=getattr(self,"agent_voice_binding",None)
        gate=getattr(self,"command_turn",None)
        if pending is None or self._busy() or getattr(self,"agent_voice_reviewing",False):
            return
        self.agent_voice_pending=None
        lease,dto,revision=pending
        if dto.revision<=getattr(self,"agent_voice_seen",-1) or not self._agent_voice_current(pending,binding,gate):
            return
        self.agent_voice_seen=dto.revision
        context=getattr(self,"agent_voice_context",())
        prior=self._agent_voice_prior(binding)
        projection=self._agent_voice_projection(binding)
        visual=getattr(self,"agent_voice_vision",None)
        visual_context=bool(visual is not None and visual.context_available)
        def run(cancel,generation):
            from .agent_voice_intent import classify_voice_intent
            def current():
                return (not cancel.is_set() and generation==self.generation
                        and self._agent_voice_current(pending,binding,gate))
            if not current():
                return False
            route=classify_voice_intent(dto.transcript,context=context,prior_task=projection,
                visual_context=bool(visual_context and visual is not None and visual.context_available),
                remote_consent=True,guard_ok=current)
            if current():
                self.media_events.put((lease,"agent_voice_route",(pending,binding,gate,route,prior)))
            return False
        self.scope_voice_revision=revision
        try:
            self._start("voice-intent",run,"thinking","Understanding your addressed voice turn.",
                        "Addressed text only → Gemini; no native authority")
        finally:
            self.scope_voice_revision=None

    def _review_agent_voice_route(self):
        entry=getattr(self,"agent_voice_route",None)
        if entry is None or self._busy() or getattr(self,"agent_voice_reviewing",False):
            return
        self.agent_voice_route=None
        pending,binding,gate,route,prior=entry
        from .agent_voice_intent import VoiceIntent, VoiceTaskContext
        if (type(route) is not VoiceIntent or not self._agent_voice_current(pending,binding,gate)
                or self._agent_voice_prior(binding) is not prior):
            return
        lease,dto,revision=pending
        if route.route=="conversation":
            self._append_agent_voice_context(pending,binding,gate)
            return  # Live already speaks; no desktop prompt.
        if route.route!="desktop_task":
            self._display("paused","I could not distinguish a desktop task from conversation. Say your intended task again.")
            return
        def current():
            return self._agent_voice_current(pending,binding,gate,fresh=True)
        if not current():
            self._display("paused","Selected app review expired or changed. Refresh the exact app previews and repeat your request.")
            return
        panel=binding[0]
        if not self._append_agent_voice_context(pending,binding,gate):
            return
        with self._agent_voice_state_guard():
            review_epoch=getattr(self,"agent_voice_state_epoch",0)
        self.agent_voice_reviewing=True
        self.agent_voice_task_guard=current
        self.agent_voice_task_ticket=(pending,binding,gate)
        try:
            # The planner consumes the EXACT current locally recognized text.
            # AgentPanel.ask independently displays scope/goal and obtains
            # authorization; its broker alone controls native effects.
            panel.question.set(dto.transcript)
            options={"expected_voice_revision":revision,"consent_guard":current}
            if prior is not None:
                options["voice_context"]=self._agent_voice_projection(binding)
            if panel.ask(**options) is True:
                with self._agent_voice_state_guard():
                    same_turn=lambda:self._agent_voice_current(pending,binding,gate)
                    if self._record_agent_voice_context(binding,dto.revision,VoiceTaskContext(dto.transcript,"pending"),
                            current=same_turn,expected_epoch=review_epoch):
                        self.agent_voice_receipt_ticket=self.agent_voice_task_ticket
        finally:
            self.agent_voice_task_guard=None
            self.agent_voice_task_ticket=None
            self.agent_voice_reviewing=False

    def _on_final_command(self,lease,command):
        from .live_guidance import FinalVoiceCommand
        gate=getattr(self,"command_turn",None)
        scope=getattr(self,"control_session",None)
        if (type(command) is not FinalVoiceCommand or lease is not self.media_lease
                or not self.coordinator.current(lease) or gate is None
                or not gate.valid_final(command.revision,command.transcript) or self.stop_requested):
            return False
        # Exact, current addressed Stop is revocation only. Never send it
        # to a model classifier or wait for a native-task review.
        from .voice_activity import is_stop_only
        if is_stop_only(command.transcript):
            self.emergency_stop()
            return True
        if gate.continuous and scope is not None:
            # Continuous speech is not authenticated/addressed by a wake.
            # It can never enter the separately preapproved routine native
            # control lane; only exact per-task human-reviewed AgentPanel.
            return False
        if scope is None:
            binding=getattr(self,"agent_voice_binding",None)
            if (binding is None or command.follow_up or command.local_intent is not None
                    or command.revision<=getattr(self,"agent_voice_seen",-1)):
                return False
            self.media_events.put((lease,"agent_voice_final",(command,self.voice_revision)))
            return True
        if command.follow_up and (not gate.valid_follow_up(command.revision,command.transcript,command.local_intent)
                or not scope.reply_offer_current(getattr(self,"control_reply_offer",None))
                or self.control_runner.reply_offer_target_current(self.control_reply_offer) is not True):
            return False
        self.media_events.put((lease,"control_final",(command,self.voice_revision)))
        return True

    def _accept_control_result(self,lease,value):
        """Local UI result; only fixed optional local status speech, never a new action or provider send."""
        from .control_runner import ControlResult
        scope,runner,dto,revision,generation,result=value
        gate=getattr(self,"command_turn",None)
        if (scope is not self.control_session or runner is not self.control_runner
                or scope.remaining_seconds<=0 or lease is not self.media_lease
                or not self.coordinator.current(lease) or self.stop_requested
                or generation!=self.generation or self.cancel.is_set() or self.voice_revision!=revision
                or not self._current_deliberate_turn(gate,dto)
                or type(result) is not ControlResult):
            if type(result) is ControlResult and result.reply_offer is not None:
                scope.cancel_reply_offer(result.reply_offer)
            return False
        displayed=False
        if result.source is not None and (result.summary or result.choices):
            displayed=self.bar.set_control_result(explanation=result.summary,source=result.source,choices=result.choices)
        self._clear_result_guide()
        if displayed is True and result.guide is not None:
            from .control_teaching import ControlTeachingOffer
            if type(result.guide) is ControlTeachingOffer and time.monotonic()<result.guide.expires_at:
                self.control_guide_offer=(scope,runner,dto,revision,generation,lease,result.guide)
                if hasattr(self.bar,"set_result_guide_available"):
                    self.bar.set_result_guide_available(True)
        queued=self._queue_local_receipt(scope,dto,result,presented=displayed is True)
        offer=result.reply_offer
        if offer is not None:
            # Only an addressed verified receipt can mint one exact expiring
            # local reply slot; actual wake gate still waits fresh physical quiet.
            eligible=(not dto.follow_up and bool(result.verified_actions)
                      and getattr(self.control_choices,"allow_followup_reply",False) is True
                      and scope.reply_offer_current(offer)
                      and runner.reply_offer_target_current(offer) is True
                      and getattr(gate,"hands_free",False) and not gate.hands_free_paused)
            if eligible:
                self.control_reply_offer=offer
                if not gate.arm_follow_up(dto.revision,offer.expires):
                    self._drop_control_reply()
            else:
                scope.cancel_reply_offer(offer)
        return displayed or queued

    def _semantic_current(self,pending,scope,runner,gate):
        lease,dto,revision=pending
        return (scope is not None and self.control_session is scope and self.control_runner is runner
                and scope.remaining_seconds>0 and lease is self.media_lease and self.coordinator.current(lease)
                and gate is self.command_turn and self.voice_revision==revision and gate is not None
                and self._current_deliberate_turn(gate,dto) and not self.stop_requested)

    def _remember_semantic_user_turn(self,transcript):
        from .semantic_intent import _plain
        if _plain(transcript,350):
            context=getattr(self,"semantic_context",())
            self.semantic_context=(context+(transcript,))[-6:]

    def _current_semantic_objective(self,scope,gate):
        from .semantic_intent import PendingObjective
        entry=getattr(self,"semantic_objective",None)
        if entry is None:return None
        owner,owner_gate,draft,expiry=entry
        if (owner is not scope or owner_gate is not gate or scope is not self.control_session or gate is not self.command_turn or
                type(draft) is not PendingObjective or time.monotonic()>=expiry or scope.remaining_seconds<=0 or self.stop_requested or
                getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is not True):
            self.semantic_objective=None
            self.semantic_context=()
            return None
        return draft

    def _retain_semantic_objective(self,scope,gate,plan,previous,dto):
        from .semantic_intent import next_pending
        if self._current_semantic_objective(scope,gate) is not previous:return False
        objective=next_pending(plan,previous,dto.transcript)
        if objective is None:
            self.semantic_objective=None
            return True
        self.semantic_objective=(scope,gate,objective,min(scope.deadline,time.monotonic()+240))
        return True

    @staticmethod
    def _semantic_requirements_text(requirements,criteria):
        if not requirements:return ""
        labels={"hard":"Mandatory","soft":"Preference","exclude":"Exclude"}
        relations={"equals":"equals","includes":"contains","at_most":"at most","at_least":"at least"}
        lines=[]
        for rule in requirements:
            index=int(rule.criterion_id.split()[-1])-1
            lines.append(f"{labels[rule.strength]}: {criteria[index]} {relations[rule.relation]} {rule.value} {rule.unit}".strip())
        return "\n\nReviewed eligibility requirements:\n"+"\n".join(lines)

    @staticmethod
    def _semantic_draft_text(draft):
        if draft is None:return ""
        return ("\n\nProposed pending objective (not authorized): "+draft.topic+
                ("\nConstraints: "+"; ".join(draft.constraints) if draft.constraints else "")+
                ("\nCriteria: "+"; ".join(draft.criteria) if draft.criteria else "")+
                ("\nRequested distinct qualifying subjects: "+str(draft.target_subject_count) if draft.target_subject_count else "")+
                ("\nRequested source visit budget: "+str(draft.source_budget) if draft.source_budget else "")+
                ("\nRequested recommendation count: "+str(draft.recommendation_count) if draft.recommendation_count is not None else "")+
                ("\nFull ranking requested (not supported by the current report)." if draft.ranking_requested else "")+
                "\nSave requested: "+("yes" if draft.output_requested else "not yet")+
                ("\nStill needed: "+", ".join(draft.missing) if draft.missing else "")+
                ConcurrentDesktopController._semantic_requirements_text(draft.requirements,draft.criteria))

    def _start_semantic_proposal(self,pending,scope,runner,gate):
        from .semantic_intent import capabilities_for, propose_semantic_intent
        lease,dto,revision=pending
        from .local_interaction import TypedRoutineCommand
        if type(dto) is TypedRoutineCommand:
            gate.discard_typed_routine(dto)
            self.scoped_completed_revision=dto.revision
            self._display("paused","Typed navigation is local-only; no provider planning or action.")
            return
        if (dto.revision<=getattr(self,"semantic_seen",-1) or getattr(self,"semantic_calls",0)>=min(8,scope.max_commands) or scope.remaining_commands<=0
                or not self._semantic_current(pending,scope,runner,gate)):
            self._display("paused","Semantic proposal budget exhausted or session expired; no action.")
            self.scoped_completed_revision=dto.revision
            return
        capabilities=capabilities_for(scope)
        previous=self._current_semantic_objective(scope,gate)
        context=getattr(self,"semantic_context",())
        self.semantic_calls=getattr(self,"semantic_calls",0)+1
        self.semantic_seen=dto.revision
        self.semantic_pending=None
        self.semantic_approval=None
        def run(cancel,generation):
            from .manual_activity import ManualActivityGuard
            activity=ManualActivityGuard(self._manual_takeover)
            def current():
                return (not cancel.is_set() and generation==self.generation and activity.available
                        and self.hotkey.available and self._semantic_current(pending,scope,runner,gate)
                        and self._current_semantic_objective(scope,gate) is previous
                        and getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is True)
            queued=False
            try:
                if not self.hotkey.available or not activity.start() or not current():
                    raise Rejected("Native user-priority guard unavailable; no semantic transfer.")
                plan=propose_semantic_intent(dto.transcript,capabilities,context=context,pending=previous,
                    remote_consent=True,guard_ok=current)
                if not current():return False
                self.media_events.put((lease,"semantic_plan",(pending,scope,runner,gate,capabilities,plan,previous,generation,time.monotonic())))
                queued=True
                return False
            finally:
                if not queued:
                    self.scoped_completed_revision=dto.revision
                    if self._semantic_current(pending,scope,runner,gate):
                        # A failed current correction never silently restores
                        # an older objective; a later command starts fresh.
                        self.semantic_objective=None;self.semantic_context=()
                activity.close()
        if not self._start("control-agent",run,"thinking","Interpreting the deliberate task as a bounded semantic proposal.",
                           "Opted-in text-only semantic planning; no native action yet"):
            self._display("paused","Semantic planner could not start; no action.")

    def _dispatch_semantic_review(self):
        entry=getattr(self,"semantic_pending",None)
        if entry is None or self._busy() or getattr(self,"semantic_reviewing",False):return
        self.semantic_pending=None
        pending,scope,runner,gate,caps,plan,previous,generation,issued=entry
        lease,dto,revision=pending
        def current():
            return (generation==self.generation and not self.cancel.is_set() and 0<=time.monotonic()-issued<=45
                    and self._semantic_current(pending,scope,runner,gate)
                    and self._current_semantic_objective(scope,gate) is previous
                    and getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is True)
        if not current() or dto.revision<=getattr(self,"semantic_reviewed_revision",-1):return
        self.semantic_reviewed_revision=dto.revision
        from .semantic_intent import SemanticPlan,canonical_command,canonical_sequence,capabilities_for,local_filename_plan,next_pending,semantic_output_scope,output_location_matches
        if type(plan) is not SemanticPlan or capabilities_for(scope)!=caps:return
        try:
            if plan.draft is not None:next_pending(plan,previous,dto.transcript)
            elif previous is not None:raise Rejected("Missing current pending objective.")
        except Rejected:
            self._display("paused","Semantic objective stale or incomplete; no action.")
            self.scoped_completed_revision=dto.revision
            return
        if plan.status in ("clarify","unsupported"):
            self._remember_semantic_user_turn(dto.transcript)
            if plan.status=="clarify":self._retain_semantic_objective(scope,gate,plan,previous,dto)
            else:self.semantic_objective=None;self.semantic_context=()
            self._display("paused","Semantic "+plan.status+": "+plan.clarification+" No native action.")
            self.bar.show_activity()
            self._remember("[Semantic proposal] "+plan.clarification+self._semantic_draft_text(plan.draft))
            self.scoped_completed_revision=dto.revision
            return
        local_leaf=False
        if plan.status=="needs_filename":
            target=semantic_output_scope(plan,scope)
            if target is None or not output_location_matches(dto.transcript,target):
                self._display("paused","Requested output location does not match the explicitly granted local destination. Review the intended folder; no native action.")
                self.scoped_completed_revision=dto.revision
                return
            filled=local_filename_plan(plan,caps,scope,transcript=dto.transcript)
            if filled is None:
                self._retain_semantic_objective(scope,gate,plan,previous,dto)
                self._remember_semantic_user_turn(dto.transcript)
                self._display("paused","No safe default filename in the current approved folder. Specify one new .txt filename; no action.")
                self.scoped_completed_revision=dto.revision
                return
            plan=filled;local_leaf=True
            # The provider never sees the locally selected leaf. The exact
            # adjusted plan is bound to the same original sealed turn.
            entry=(pending,scope,runner,gate,caps,plan,previous,generation,issued)
        try:command_text=canonical_command(plan,caps)
        except Rejected:command_text=None
        commands=canonical_sequence(plan,caps) if command_text is None else None
        if command_text is None and commands is None:
            self.semantic_objective=None;self.semantic_context=()
            self._display("paused","This multi-operation plan is not yet executable as one guarded task. No partial action was sent.")
            self._remember("[Semantic plan, not executed] "+plan.goal+self._semantic_draft_text(plan.draft))
            self.bar.show_activity()
            self.scoped_completed_revision=dto.revision
            return
        # Exact native command and original user words are visible together.
        # A single-use local click, not a model answer, authorizes the mapping.
        # No local scope changes are granted by this review. The ordinary
        # independent admission, action budget and broker remain authoritative.
        destination=""
        output_kind=plan.steps[-1].kind
        if output_kind in ("save_direct","save_notepad","save_combined","research_report","subject_report"):
            target=semantic_output_scope(plan,scope)
            if target is None or not target.output_directory or not output_location_matches(dto.transcript,target):
                self._display("paused","Requested output location does not match the explicitly granted local destination. Review the intended folder; no native action.")
                self.scoped_completed_revision=dto.revision
                return
            import ntpath
            output_folder=target.output_directory
            path_join=ntpath.join if ntpath.splitdrive(output_folder)[0] else os.path.join
            leaf=plan.steps[-1].argument.rsplit("\n",1)[-1]
            path=path_join(output_folder,leaf)
            if target.output_path is not None:
                from .control_session import _same_output
                if not _same_output(path,target.output_path,target._root):
                    self._display("paused","Proposed filename does not match the exact locally selected new file. No native action.")
                    self.scoped_completed_revision=dto.revision
                    return
                path=target.output_path
            destination="\n\nExact proposed new local file: "+str(path)
        exact_operation=command_text if commands is None else "\n".join(f"{i}. {text}" for i,text in enumerate(commands,1))
        if commands is not None and caps.selected_sequence:
            exact_operation+="\n\nReviewed source aliases: "+", ".join(alias+" ("+(name or "reviewed app")+")" for alias,name in caps.selected_sequence)
            exact_operation+="\nEach source is freshly verified when foreground; inactive snapshots may later change. Any model comparison is labeled, not fact-verified."
        self.semantic_reviewing=True
        try:
            approved=messagebox.askyesno("Review semantic task",
                "You said:\n"+dto.transcript+"\n\nAI interpretation:\n"+plan.goal+
                self._semantic_draft_text(plan.draft)+
                self._semantic_requirements_text(plan.steps[-1].requirements,plan.steps[-1].criteria)+
                ("\n\nTarget independently evidence-qualified subjects: "+str(plan.steps[-1].target_subject_count)+
                 "; approved source visit budget: "+str(plan.steps[-1].count)+". Shortfall will be reported, with no extra search or unsupported candidate." if plan.steps[-1].target_subject_count else "")+
                ("\n\nRequested recommendation count: "+str(plan.steps[-1].recommendation_count)+". No additional choice or ranking will be fabricated." if plan.steps[-1].recommendation_count is not None else "")+
                ("\n\nCorrection/new objective: prior constraints are retained unless you explicitly reset them." if plan.draft is not None and plan.draft.mode=="replace" else "")+
                "\n\nExact proposed operation/sequence (within your existing local permissions):\n"+exact_operation+
                ("\n\nFilename was unspecified; the exact existing file grant or this new leaf was selected locally, not by Gemini. Decline and say save as a different filename, or cancel." if local_leaf else "")+destination+"\n\nNo additional apps, websites or file locations are granted. Execute exactly this operation?",
                default="no",parent=self._dialog_parent())
        finally:self.semantic_reviewing=False
        if not approved or not current() or capabilities_for(scope)!=caps:
            reason=("Semantic proposal declined" if not approved else
                    "Semantic proposal expired while awaiting review" if time.monotonic()-issued>45 else
                    "Semantic proposal no longer matches the active session")
            self._display("paused",reason+"; no native action.")
            self.scoped_completed_revision=dto.revision
            return
        self._remember_semantic_user_turn(dto.transcript)
        self.semantic_approval=entry
        self._execute_control_final(pending,reviewed_entry=entry)

    def _dispatch_control_final(self):
        pending=self.control_final_pending
        if pending is None or self._busy() or getattr(self,"semantic_reviewing",False):return
        self.control_final_pending=None
        lease,dto,revision=pending
        scope=self.control_session;runner=self.control_runner;gate=self.command_turn
        if not self._semantic_current(pending,scope,runner,gate):return
        self._invalidate_scoped_frames()
        self._clear_result_guide()
        from .local_interaction import TypedRoutineCommand,parse_routine
        # Explicit typed requests never fall through to semantic inference
        # (which may transfer text or frames). Even a change after submission
        # must be resolved by a new deliberate local turn, not a new planner.
        if type(dto) is TypedRoutineCommand:
            if (getattr(scope,"selected_structural",False)
                    and parse_routine(dto.transcript) is not None
                    and self._current_semantic_objective(scope,gate) is None):
                self._execute_control_final(pending)
            else:
                gate.discard_typed_routine(dto)
                self.scoped_completed_revision=dto.revision
                self._display("paused","Typed navigation target or pending objective changed; no provider planning or action. Reissue in the reviewed app.")
            return
        # The general local navigation lane is direct only for a sealed
        # deliberate command in the already reviewed selected-app scope.
        if (not dto.follow_up and getattr(scope,"selected_structural",False)
                and parse_routine(dto.transcript) is not None
                and self._current_semantic_objective(scope,gate) is None):
            self._execute_control_final(pending)
            return
        if not dto.follow_up and getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is True:
            from .semantic_intent import exact_local_request,cancels_output,cancel_pending_output,continues_read_only_without_output
            previous=self._current_semantic_objective(scope,gate)
            if cancels_output(dto.transcript):
                self._drop_control_reply();scope.revoke_command()
                cancelled=cancel_pending_output(previous)
                self.semantic_objective=(scope,gate,cancelled,min(scope.deadline,time.monotonic()+240)) if cancelled is not None else None
                self.semantic_pending=None;self.semantic_approval=None
                if continues_read_only_without_output(dto.transcript):
                    # The positive source collection is still a distinct
                    # deliberate current turn, with no file authority.
                    self._start_semantic_proposal(pending,scope,runner,gate)
                    return
                self._remember_semantic_user_turn(dto.transcript)
                self.scoped_completed_revision=dto.revision
                self._display("paused","Save request cancelled locally. No file action authorized; the earlier topic remains a draft only." if cancelled is not None else "Save request cancelled locally. No file action authorized.")
                return
            if previous is not None or not exact_local_request(dto.transcript):
                self._drop_control_reply()
                self._start_semantic_proposal(pending,scope,runner,gate)
                return
        self._execute_control_final(pending)

    def _execute_control_final(self,pending,*,reviewed_entry=None):
        lease,dto,revision=pending
        scope=self.control_session;runner=self.control_runner;gate=self.command_turn
        def current():return self._semantic_current(pending,scope,runner,gate)
        if not current():return
        from .local_interaction import TypedRoutineCommand,parse_routine
        if type(dto) is TypedRoutineCommand and (reviewed_entry is not None or
                not getattr(scope,"selected_structural",False) or parse_routine(dto.transcript) is None
                or self._current_semantic_objective(scope,gate) is not None):
            gate.discard_typed_routine(dto)
            self.scoped_completed_revision=dto.revision
            self._display("paused","Typed navigation is no longer current for the reviewed app; no action.")
            return
        command_text=None;commands=None
        if reviewed_entry is not None:
            # One-use exact local approval receipt, not an arbitrary replacement
            # string. Re-evaluate the proposal and all session bindings before
            # admission. The only producer is the accepted trusted modal.
            if getattr(self,"semantic_approval",None) is not reviewed_entry:return
            self.semantic_approval=None
            original,approved_scope,approved_runner,approved_gate,caps,plan,previous,generation,issued=reviewed_entry
            from .semantic_intent import canonical_command,canonical_sequence,capabilities_for
            if (original is not pending or approved_scope is not scope or approved_runner is not runner or approved_gate is not gate or
                    generation!=self.generation or not 0<=time.monotonic()-issued<=45 or self.cancel.is_set() or
                    self._current_semantic_objective(scope,gate) is not previous or
                    getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is not True or caps!=capabilities_for(scope)):
                return
            command_text=canonical_command(plan,caps)
            commands=canonical_sequence(plan,caps) if command_text is None else None
            if command_text is None and commands is None:return
        try:
            if dto.follow_up:
                if command_text is not None or commands is not None:raise Rejected("Wake-free replies cannot authorize a semantic plan.")
                offer=getattr(self,"control_reply_offer",None)
                self.control_reply_offer=None
                if not gate.valid_follow_up(dto.revision,dto.transcript,dto.local_intent):
                    scope.cancel_reply_offer(offer)
                    raise Rejected("CONTROL: Wake-free read-only reply no longer current.")
                command=scope.begin_followup(offer,dto.transcript,revision,dto.revision,
                    voice_current=current,local_intent=dto.local_intent)
            else:
                self._drop_control_reply()
                # Only the trusted UI review path supplies changed text;
                # voice current still binds the original actual sealed DTO.
                if commands is not None:
                    command=scope.begin_reviewed_sequence(commands,revision,dto.revision,voice_current=current)
                else:
                    command=scope.begin_command(dto.transcript if command_text is None else command_text,
                        revision,dto.revision,voice_current=current)
                self.semantic_objective=None  # accepted exact turn supersedes untrusted draft
                if (type(dto) is not TypedRoutineCommand and command_text is None and commands is None
                        and getattr(getattr(self,"control_choices",None),"allow_semantic_intent",False) is True):
                    self._remember_semantic_user_turn(dto.transcript)
        except Rejected as exc:
            self.scoped_completed_revision=dto.revision
            self._display("paused",str(exc))
            return
        def run(cancel,generation):
            from .manual_activity import ManualActivityGuard
            from .control_runner import ControlResult
            activity=ManualActivityGuard(self._manual_takeover)
            result=None
            accepted=False
            try:
                if not self.hotkey.available or not activity.start() or not current():
                    raise Rejected("CONTROL: Native user-priority guard unavailable; no action.")
                result=runner.run(command,cancel,foreground=self._foreground,
                    guard_ok=lambda:activity.available and self.hotkey.available,
                    bind_broker=lambda broker:self._bind_broker(broker,cancel,generation),
                    emit=lambda phase,msg:self._emit(generation,phase,msg))
                if type(result) is not ControlResult or cancel.is_set() or not current():
                    return False
                self.media_events.put((lease,"control_result",(scope,runner,dto,revision,generation,result)))
                accepted=True
                self._emit(generation,"idle",result.message)
                return False  # Verified steps are not an independently proven entire objective.
            finally:
                self.scoped_completed_revision=dto.revision
                if not accepted or type(result) is not ControlResult or result.reply_offer is None:
                    scope.revoke_command()
                activity.close()
        if not self._start("control-agent",run,"thinking","Planning deliberately spoken task within local grant.",
                           "Active scoped voice control; no ambient authority"):
            self.scoped_completed_revision=dto.revision
            scope.revoke_command()

    def _manual_takeover(self):
        if getattr(self,"agent_voice_binding",None) is not None:
            with self.proposal_lock:
                self.voice_revision+=1
            self._clear_agent_voice_turns()
        self._cancel_local_receipt()
        self._drop_control_reply()
        self._invalidate_scoped_frames()
        self.control_guide_offer=None
        scope=getattr(self,"control_session",None)
        if scope is not None:
            scope.invalidate_selected_summary()
            scope.revoke_command()
        self.control_final_pending=None
        self.semantic_pending=None
        self.semantic_approval=None
        self.semantic_objective=None
        self.semantic_context=()
        if self.coordinator.cancel_action():
            self._invalidate_action()

    def emergency_stop(self):
        self._clear_agent_voice_turns(end=True)
        self._cancel_local_receipt()
        self._drop_control_reply()
        self._close_scoped_frames()
        self.control_guide_offer=None
        scope=getattr(self,"control_session",None)
        if scope is not None:
            scope.close()
        self.control_final_pending=None
        self.semantic_pending=None
        self.semantic_approval=None
        self.semantic_objective=None
        self.semantic_context=()
        gate=getattr(self,"command_turn",None)
        if gate is not None:
            gate.close()
        self.command_revision=None
        # Invalidate modal generation before stopping lanes; no old review can restart.
        super().emergency_stop()
        self.coordinator.stop_all()
        with self.proposal_lock:
            self.proposal=None
            self.pending_voice_task=None
        self._revoke_screen()

    def control_hands_free_pause(self,paused):
        """Visible local mic processing pause/resume; never a model gesture."""
        from .live_guidance import LiveUserEvent
        gate=getattr(self,"command_turn",None)
        scope=getattr(self,"control_session",None)
        lease=getattr(self,"media_lease",None)
        agent_voice=getattr(self,"agent_voice_binding",None) is not None
        if (type(paused) is not bool or not agent_voice and (scope is None or scope.remaining_seconds<=0)
                or gate is None or gate.closed or not getattr(gate,"hands_free",False)
                or not self.coordinator.current(lease) or self.stop_requested):
            return False
        if agent_voice:
            accepted=gate.set_hands_free_paused(paused)
            if paused:
                visual=getattr(self,"agent_voice_vision",None)
                if visual is not None:
                    visual.close()  # explicit microphone pause also ends optional sharing
                self._on_user_event(lease,LiveUserEvent("onset"))
                self._clear_agent_voice_turns()
            if gate.closed:
                self.coordinator.cancel_media()
            self._compose()
            return accepted is True
        if paused:
            self.semantic_objective=None
            self.semantic_pending=None
            self.semantic_approval=None
            self.semantic_context=()
            self._cancel_local_receipt()
            self._drop_control_reply()
            self._close_scoped_frames()  # explicit pause ends separate live-frame share; no silent restart
            self._clear_result_guide()
        accepted=gate.set_hands_free_paused(paused)
        if paused:
            # Revoke even if an already in-flight provider upload means the
            # gate had to close the entire session; no audio is recalled.
            scope.revoke_command()
            self.control_final_pending=None
            self._on_user_event(lease,LiveUserEvent("onset"))
            if hasattr(self.bar,"clear_control_result"):
                self.bar.clear_control_result()
        if gate.closed:
            scope.close()
            self.coordinator.cancel_media()
            self._display("paused","Hands-free session ended after pause. Arm a new session to resume.")
        self._compose()
        return accepted is True

    def _command_press(self):
        """Trusted local button interaction, never reachable from model tools.

        Deliberate input revokes old objective even if new audio cannot start.
        Exact input recognition remains a review, not desktop authority.
        """
        from .live_guidance import LiveUserEvent
        self._cancel_local_receipt()  # even a press refused due to recent playback revokes queued local PCM
        self._drop_control_reply()
        gate=getattr(self,"command_turn",None)
        lease=getattr(self,"media_lease",None)
        if (gate is None or gate.closed or getattr(gate,"hands_free",False) or not self.coordinator.current(lease)
                or getattr(self,"command_revision",None) is not None):
            return "break"
        scope=getattr(self,"control_session",None)
        if scope is not None:
            scope.revoke_command()
            self.control_final_pending=None
            self._invalidate_scoped_frames()
            self._clear_result_guide()
            if hasattr(self.bar,"clear_control_result"):
                self.bar.clear_control_result()
        self._on_user_event(lease,LiveUserEvent("reset_review"))
        self._on_user_event(lease,LiveUserEvent("onset"))
        self.heard=None
        self.displayed_proposal=None
        self._show_heard(None)
        self.command_revision=gate.press()
        if hasattr(self,"panel_command_button"):
            self.panel_command_button.configure(text="Hold • speaking" if self.command_revision is not None else "Hold again after playback stops")
        return "break"

    def _command_release(self):
        gate=getattr(self,"command_turn",None)
        revision=getattr(self,"command_revision",None)
        self.command_revision=None
        if gate is not None and revision is not None:
            gate.release(revision)
        if hasattr(self,"panel_command_button"):
            self.panel_command_button.configure(text="Hold to talk • scoped control" if self.control_session is not None else "Hold to command • review heard goal")
        return "break"

    def _command_abort(self):
        self._cancel_local_receipt()
        # Losing the deliberate local hold cannot leave an open mic turn.
        if getattr(self,"command_revision",None) is not None:
            self.command_revision=None
            gate=getattr(self,"command_turn",None)
            if gate is not None:
                gate.close()
            scope=getattr(self,"control_session",None)
            if scope is not None:
                scope.close()
                self.coordinator.cancel_action()
            self.coordinator.cancel_media()
            self._revoke_screen()
        return "break"

    def _command_current(self,request):
        gate=getattr(self,"command_turn",None)
        revision=getattr(request,"command_revision",None)
        return (revision is None if gate is None else gate.valid_review(revision))

    def _on_user_event(self,lease,event):
        from .live_guidance import LiveUserEvent
        if type(event) is LiveUserEvent and self.coordinator.current(lease) and event.kind=="followup_rejected":
            if lease is self.media_lease:
                self._drop_control_reply()
            return
        if type(event) is LiveUserEvent and self.coordinator.current(lease) and event.kind in {"onset","reset_review"}:
            if lease is self.media_lease and getattr(self,"agent_voice_binding",None) is not None:
                self._clear_agent_voice_turns()
            gate=getattr(self,"command_turn",None)
            scope=getattr(self,"control_session",None)
            if lease is self.media_lease and scope is not None and gate is not None and getattr(gate,"hands_free",False):
                # Local VAD onset may conservatively cancel an old task even
                # when the later candidate is not addressed. It never grants
                # a new action or sends unaddressed PCM. Clear UI on UI thread.
                self._cancel_local_receipt()
                self._invalidate_scoped_frames()
                self.control_guide_offer=None
                offer=getattr(self,"control_reply_offer",None)
                preserve=(event.kind=="onset" and getattr(event,"follow_up_candidate",False) is True
                          and scope.reply_offer_current(offer)
                          and self.control_runner.reply_offer_target_current(offer) is True)
                if not preserve:
                    self._drop_control_reply()
                    scope.revoke_command()
                self.control_final_pending=None
                self.media_events.put((lease,"control_reset",None))
            with self.proposal_lock:
                stale_proposal=self.proposal
                had_proposal=bool(self.proposal or self.displayed_proposal or self.pending_voice_task)
                self.voice_revision+=1
                self.proposal=None
                self.pending_voice_task=None
            if stale_proposal is not None:
                self._queue_task_outcome(stale_proposal,"cancelled")
            if event.kind=="reset_review":
                self.media_events.put((lease,"heard_reset",None))
            elif had_proposal:
                self.media_events.put((lease,"proposal_clear",None))
        disarmed,review=self.coordinator.on_input_event(lease,event)
        if disarmed:
            self._invalidate_action()
        if review:
            self.media_events.put((lease,"heard",review))

    def _proposal_current(self,proposal):
        return (proposal.lease is self.media_lease and self.coordinator.current(proposal.lease)
                and proposal.voice_revision==self.voice_revision
                and proposal.request.call_id not in self.cancelled_proposals
                and self._command_current(proposal.request))

    def _on_task_request(self,lease,request):
        """Provider tool proposes review only; never launches or executes."""
        from .live_guidance import LiveTaskRequest
        if type(request) is not LiveTaskRequest or not self.coordinator.current(lease) or not self._command_current(request):
            return False
        review=self.coordinator.current_review(lease)
        revision=self.voice_revision
        target=self.target
        selected=target.identity.app if target is not None else None
        if request.intent=="navigate_selected_app":
            panel=getattr(self,"agent_panel",None)
            if panel is None or panel.closed or panel.target is None or panel.frame is None:
                return False
            selected="general-agent"
        if request.intent=="save_notepad":
            from .desktop_broker import DesktopReceipt
            prior=getattr(self,"retained_receipt",None)
            if (target is None or type(prior) is not DesktopReceipt or not prior.completed
                    or prior.action.kind!="replace_text" or prior.frame.saved_path
                    or prior.frame.identity!=target.identity):
                return False
        if (review is None or review.text!=request.transcript or time.monotonic()-review.updated_at>20
                or not match_task_to_transcript(request.intent,request.objective,review.text,selected)):
            return False
        proposal=PendingVoiceTask(lease,request,review.revision,revision)
        with self.proposal_lock:
            if (revision!=self.voice_revision or lease.cancel.is_set()
                    or request.call_id in self.proposal_ids or len(self.proposal_ids)>=128
                    or self.proposal is not None or self.pending_voice_task is not None
                    or self.scope_task_call is not None):
                return False
            self.proposal_ids.add(request.call_id)
            self.proposal=proposal
        self.media_events.put((lease,"task_proposal",proposal))
        return True

    def _on_task_cancel(self,lease,call_id):
        """Invalidate only an unconsumed proposal or scope-review flow."""
        if lease is not self.media_lease:
            return
        with self.proposal_lock:
            if call_id not in self.proposal_ids:
                return
            self.cancelled_proposals.add(call_id)
            if self.proposal and self.proposal.request.call_id==call_id:
                self.proposal=None
            if self.pending_voice_task and self.pending_voice_task[0].request.call_id==call_id:
                self.pending_voice_task=None
            authorizing=self.scope_task_call==call_id or getattr(self,"active_task_call",None)==call_id
        if authorizing and self.coordinator.cancel_action():
            self._invalidate_action()
        self.media_events.put((lease,"proposal_clear",None))

    def _queue_task_outcome(self,proposal,status,receipt=None):
        """Only local explicit review/worker completion creates a bounded result."""
        from .live_guidance import LiveTaskOutcome
        if status not in {"completed","failed","cancelled"}:
            return
        if (proposal.lease is not self.media_lease or not self.coordinator.current(proposal.lease)
                or proposal.request.call_id in self.cancelled_proposals):
            return
        try:
            self.task_outcomes.put_nowait((proposal.lease,LiveTaskOutcome(proposal.request.call_id,status,receipt)))
        except queue.Full:
            # Do not fabricate completion or block the native worker; UI
            # still holds actual verified native status.
            pass

    def _next_task_outcome(self,lease):
        while self.coordinator.current(lease):
            try:
                owner,outcome=self.task_outcomes.get_nowait()
            except queue.Empty:
                return None
            if owner is lease and outcome.call_id not in self.cancelled_proposals:
                return outcome
        return None

    def _with_proposal_scope(self,proposal,fn):
        if not self._proposal_current(proposal):
            return False
        self.scope_voice_revision=proposal.voice_revision
        self.scope_task_call=proposal.request.call_id
        try:
            return fn()
        finally:
            self.scope_voice_revision=None
            self.scope_task_call=None

    def native_check(self):
        if self._media_busy():
            self._display("paused","LOCAL-TEST: Stop Live first to isolate the actual local Notepad diagnostic.")
            return False
        return super().native_check()

    def _begin_proposed_task(self,proposal):
        req=proposal.request
        expected="notepad" if req.intent in {"notepad_draft","open_notepad"} else "chrome"
        if not self._proposal_current(proposal):
            return False
        # Exact task authority is copied out of the voice lease only after
        # the user's independent final local review. Any new speech still
        # changes this revision and disarms pending/active native work.
        self.scope_voice_revision=proposal.voice_revision
        self.scope_task_call=req.call_id
        self.scope_outcome=proposal
        accepted=False
        try:
            if req.intent=="navigate_selected_app":
                panel=getattr(self,"agent_panel",None)
                if panel is None or panel.closed or panel.target is None or panel.frame is None:
                    return False
                panel.question.set(req.objective)
                accepted=panel.ask(expected_voice_revision=proposal.voice_revision,
                                   consent_guard=lambda:self._proposal_current(proposal))
                return accepted
            if req.intent=="save_notepad":
                accepted=self._review_retained_save(consent_guard=lambda:self._proposal_current(proposal))
                return accepted
            if req.intent.startswith("open_"):
                launch=self._confirm_launch_notepad if expected=="notepad" else self._confirm_launch_chrome
                accepted=launch(consent_guard=lambda:self._proposal_current(proposal))
                return accepted
            save_requested=expected=="notepad" and any(word in req.transcript.casefold()
                                                   for word in ("save","सेव","सहेज"))
            accepted=self._review_local_exact(expected,req.objective,save_requested=save_requested,
                        consent_guard=lambda:self._proposal_current(proposal))
            return accepted
        finally:
            if not accepted:
                self._queue_task_outcome(proposal,"cancelled")
            self.scope_voice_revision=None
            self.scope_task_call=None
            self.scope_outcome=None

    def _show_heard(self,text,proposal=None):
        self.bar.set_heard_review(text,proposal)
        if hasattr(self,"panel_heard_status"):
            value="Heard: "+str(text)[:220] if text else "Heard/proposed task: none"
            if proposal:
                value+="\nAI proposed (not executed): "+str(proposal)[:180]
            self.panel_heard_status.set(value)
            self.panel_review_button.configure(state="normal" if text else "disabled")

    def use_heard(self):
        if not self.heard or not self.media_lease or self._busy():
            self._display("paused","REVIEW: No current heard task is ready, or native task cleanup is active.")
            return False
        with self.proposal_lock:
            proposed=self.displayed_proposal
            if proposed is not None:
                if self.proposal is not proposed:
                    return False
                self.proposal=None
        if getattr(self,"command_turn",None) is not None and proposed is None:
            self._display("paused","COMMAND: No current deliberate-turn proposal to review. Hold again or enter an explicit typed request.")
            return False
        if proposed:
            current=self.coordinator.current_review(self.media_lease)
            if (not self._proposal_current(proposed) or current is None
                    or current.revision!=proposed.heard_revision
                    or time.monotonic()-current.updated_at>20):
                self._queue_task_outcome(proposed,"cancelled")
                return False
        try:
            value=self.coordinator.reviewed_text(self.media_lease,
                       proposed.heard_revision if proposed else self.heard.revision)
        except Rejected:
            if proposed:
                self._queue_task_outcome(proposed,"cancelled")
            return False
        self.heard=None
        self.displayed_proposal=None
        self._show_heard(None)
        self.bar.set_input(proposed.request.objective if proposed else value)
        if proposed:
            return self._begin_proposed_task(proposed)
        return self.submit(value)

    def _frame_source(self,lease):
        if not self.coordinator.current(lease) or self.screen_revoked:
            return None
        with self.screen_lock:
            target=self.media_target
            epoch=self.screen_epoch
            # Starting a new fresh observation (even if it is duplicate or
            # unavailable) invalidates any older not-yet-consumed image.
            self.screen_ticket=None
        if target is None or target is not self.target:
            self._revoke_screen()
            return None
        from . import win32 as native
        if native.GetForegroundWindow()!=target.identity.hwnd:
            if self.media_task and self.media_cache is None:
                # Explicit renewed task is waiting for its first foreground
                # observation. No frame exists to send.
                return None
            # Losing foreground ends this exact screen scope. The microphone
            # lane stays open; another task requires renewed screen consent.
            self._revoke_screen()
            return None
        try:
            if self.media_task:
                frame=self.media_cache
                if not frame or frame.revision==self.media_revision or time.monotonic()-frame.captured_at>1.5:
                    return None
                _validate_frame(frame,target.identity,time.monotonic())
                if frame.saved_path:
                    self._revoke_screen()
                    return None
            else:
                if not self.vision or not self.vision.active:
                    self._revoke_screen()
                    return None
                prior_activity=self.vision.activity
                frame=self.vision.next_frame()
                activity=self.vision.activity
                if activity is not None and activity is not prior_activity:
                    label=("fresh heartbeat" if activity.heartbeat else "fresh changed frame" if activity.kept and activity.mode=="exact_pixels" else "fresh frame" if activity.kept else "duplicate omitted")
                    self.media_events.put((lease,"frame_activity",label))  # local display only
                if frame is None:
                    return None
                self.vision.check_delivery(frame)
                self.media_events.put((lease,"frame",frame))
            if (self.screen_revoked or not self.coordinator.current(lease)
                    or self.media_target is not self.target
                    or native.GetForegroundWindow()!=target.identity.hwnd):
                return None
            return self._offer_screen(lease,target,frame,epoch)
        except Rejected:
            self._revoke_screen()
            return None

    def _review_agent_voice_session(self,binding):
        """One explicit session choice; provider text route is not app authority."""
        from .control_session_ui import _default_wake_model_candidate
        model_path=_default_wake_model_candidate()
        labels="\n".join(i.label for i in binding[1])
        disclosure=("Talk with Aero and ask it to inspect or navigate these locally reviewed windows:\n"
                    +labels+"\n\nOnly deliberate audio goes to Gemini Live and independent speech recognition. "
                    "The exact transcript and up to four earlier addressed turns plus up to four prior approved objectives and content-free verified receipts may go to Gemini for text routing. This history is held only in memory during the scoped session. "
                    "A proposed desktop task opens the existing local review of its exact goal, historical prior task context, approved windows and provider images. "
                    "A fixed local Windows voice may speak the independently verified result status; the visible count and overall-goal proof remain authoritative. "
                    "No other apps, ambient instructions or unapproved sensitive operations gain authority. "
                    "Session ends after five minutes or Stop. Use non-sensitive content and headphones. "
                    "You can interrupt native work with new speech onset, physical input or Stop.")
        continuous=messagebox.askyesnocancel("Start natural continuous conversation?",
            disclosure+"\n\nYes — keep the microphone active and converse without saying a wake word or holding a button. "
            "The local voice-activity detector sends finite speech clips (including possible nearby voices) to Gemini twice; "
            "it does not authenticate who spoke. No desktop task executes from ambient speech: each exact proposed goal and app scope "
            "requires local human review before native work. Playback/quiet periods block capture; no acoustic barge-in. "
            "After 60 seconds of inactivity the session closes. Pause mic stops new uploads; Stop closes the device. "
            "\n\nNo — choose local wake or Hold instead. Cancel — do not start.",
            parent=self._dialog_parent())
        if continuous is None:
            return None
        if continuous is True:
            return CONTINUOUS_CONVERSATION
        if model_path:
            choice=messagebox.askyesnocancel("Start Talk & Act?",
                disclosure+"\n\nYes: locally matched Aero/Cloudy wake phrases (nearby voices may match; not speaker authentication). "
                "No: Hold talk instead. Cancel: do not start.",parent=self._dialog_parent())
            return None if choice is None else (model_path if choice else "")
        accepted=messagebox.askyesno("Start Talk & Act?",
            disclosure+"\n\nHold talk to speak. No installed bundled wake model was found.",parent=self._dialog_parent())
        return "" if accepted else None

    def live(self, *, control=False, require_agent_panel=None):
        review_generation=self._review_generation()
        if require_agent_panel is not None:
            # The named Talk & Act entry may never become another mode or
            # cancel an existing session merely because a preview expired.
            if control or require_agent_panel is not getattr(self,"agent_panel",None) or require_agent_panel.closed:
                self._show_error("Talk & Act requires the current selected-app panel. Open it and capture a fresh local preview.")
                return False
            if self._media_busy() or self._busy() or getattr(self,"control_session",None) is not None:
                self._show_error("Stop the existing Live/control session or wait for the active task before starting Talk & Act.")
                return False
        if self._media_busy():
            if getattr(self,"agent_voice_binding",None) is not None:
                self._clear_agent_voice_turns(end=True)
                if self.coordinator.cancel_action():
                    self._invalidate_action()
            gate=getattr(self,"command_turn",None)
            if gate is not None:
                gate.close()
            self.command_revision=None
            self.coordinator.cancel_media()
            self._revoke_screen()
            return False
        draining=getattr(self,"agent_voice_vision_draining",None)
        if draining is not None:
            if not draining.try_begin_action():
                self._show_error("Previous selected-window observation is still completing. Wait for local cleanup before starting Live.")
                return False
            draining.end_action_start()
            if draining is getattr(self,"agent_voice_vision_draining",None):
                self.agent_voice_vision_draining=None
        if self.kind=="dictation" and self._busy():
            return False
        if not get_session_key().strip():
            self.live_current="LIVE-KEY: no configured key"
            self._show_error("LIVE-KEY: No Gemini API key configured. Open Settings, enter your own key, then start Live. No microphone or network was opened.")
            return False
        available=(not self._busy() and self.target is not None and self.preview_frame is not None
                   and self.preview_frame.identity==self.target.identity and not self.preview_frame.saved_path)
        if getattr(self,"control_session",None) is not None and not control:
            self.stop()
            return False
        binding=self._agent_voice_selection() if not control else None
        if require_agent_panel is not None and (binding is None or binding[0] is not require_agent_panel):
            self._show_error("Talk & Act requires a fresh local preview (30 seconds). Capture and review the selected app again; clear and recapture expired pinned apps. No microphone or network opened.")
            return False
        wake_choice=None
        agent_vision_pairs=None
        if binding is not None:
            wake_choice=self._review_agent_voice_session(binding)
            if wake_choice is None:
                return False
            current=self._agent_voice_selection()
            if current is None or current[0] is not binding[0] or current[1]!=binding[1]:
                self._show_error("Selected app review changed during Talk & Act consent.")
                return False
            visual_pairs=self._agent_voice_visual_pairs(binding)
            if visual_pairs is not None and self._review_agent_voice_visual(visual_pairs):
                # Re-check exact target object membership after the consent
                # dialog. A different/expired preview is never silently used.
                now_pairs=self._agent_voice_visual_pairs(binding)
                if now_pairs is None or any(a[0] is not b[0] or a[1] is not b[1] for a,b in zip(visual_pairs,now_pairs)):
                    self._show_error("Selected app review changed during Live vision consent.")
                    return False
                agent_vision_pairs=visual_pairs
            choice=("agent-voice",120 if agent_vision_pairs is not None else 300)
        else:
            choice=("control",self.control_choices.ttl_seconds) if control and self.control_session is not None else self._choose_live_mode(available,compatibility=True)
        if choice is None:
            return False
        mode,seconds=choice
        attached=mode=="screen"
        agent_voice=mode=="agent-voice"
        deliberate=mode in {"command","control","agent-voice"}
        transcript=mode in {"transcript","audio","screen","command"}
        task_mode=mode in {"audio","screen","command"}
        local_control_cap=1800 if mode=="control" and getattr(self,"control_session",None) is not None and not self.control_session.allow_live_frames else 300
        if (mode not in {"compat","transcript","audio","screen","command","control","agent-voice"} or type(seconds) is not int
                or not 1<=seconds<=(120 if attached else local_control_cap) or attached and not available):
            self._show_error("LIVE-SESSION: Invalid session duration or sharing mode.")
            return False
        # Separate explicit consent for input transcripts and any task sharing.
        if transcript and not messagebox.askyesno("Consent to reviewed voice corrections?",
            ("Gemini can propose supported exact desktop tasks or a dynamic selected-app navigation goal for your review. Proposals are held only in memory and never grant task authority. "
             "You must review and authorize actual work. Only matching reviewed call ID, terminal status, verified step count, last verified action kind and whether the independent goal was verified may be returned to Live, never screen content, file paths or document text. " if task_mode else "Input transcription only; no model task requests are enabled. ")
            +("Deliberate mode only sends microphone PCM while the local hold button is pressed; unsupported provider offsets or overlapping playback reject the candidate. " if deliberate else "")
            +"Actual input speech fragments may stop an active task. If a screen is attached, later separately authorized tasks in that exact app "
            "may share their verified current frames. Voice remains active if screen sharing pauses. Continue?",
            parent=self._dialog_parent()):
            return False
        with self.lock:
            if self.stop_requested or review_generation!=self.generation:
                return False
            lease=self.coordinator.start("media")
        from .command_turn import CommandTurn
        continuous=bool(agent_voice and wake_choice is CONTINUOUS_CONVERSATION)
        hands_free=bool(continuous or agent_voice and wake_choice or control and getattr(self.control_choices,"allow_hands_free",False) is True)
        hands_free_model=None if continuous else wake_choice if agent_voice and hands_free else getattr(self.control_choices,"hands_free_model_path",None) if hands_free else None
        if hands_free and not continuous and (type(hands_free_model) is not str or not hands_free_model):
            self.coordinator.finish(lease)
            self._show_error("Hands-free requires a locally selected extracted offline Vosk model; no microphone opened.")
            return False
        follow_up=bool(hands_free and not continuous and getattr(self.control_choices,"allow_followup_reply",False) is True)
        control_scope=getattr(self,"control_session",None) if control else None
        # Local addressed listening needs no idle Gemini Live connection.
        # Explicit separate live-image scopes retain the reviewed Bidi path.
        clip_only=bool(control_scope is not None and not control_scope.allow_live_frames)
        command_gate=CommandTurn(final_capture=control or agent_voice,hands_free=hands_free,follow_up=follow_up,
                                 continuous=continuous,local_clip_only=clip_only) if deliberate else None
        self._clear_agent_voice_turns(end=True)
        self.agent_voice_binding=binding if agent_voice else None
        if agent_voice:
            self.agent_voice_deadline=time.monotonic()+seconds
            self.local_receipt_muted=False
            self.local_receipt_last_revision=-1
        self.command_turn=command_gate
        self.command_revision=None
        self.media_lease=lease
        scoped_frames=None
        agent_frames=None
        if agent_voice and agent_vision_pairs is not None:
            from .agent_voice_vision import AgentVoiceVision
            expected_targets=tuple(t for t,_ in agent_vision_pairs)
            def agent_lease():
                return (binding is self.agent_voice_binding and lease is self.media_lease
                        and self.coordinator.current(lease) and command_gate is self.command_turn
                        and not command_gate.closed and not command_gate.hands_free_paused
                        and not self.stop_requested)
            def selection_current():
                panel=binding[0]
                pairs=tuple(getattr(panel,"pinned",()))+((panel.target,panel.frame),)
                return (panel is getattr(self,"agent_panel",None) and not panel.closed
                        and len(pairs)==len(expected_targets)
                        and all(pair[0] is target for pair,target in zip(pairs,expected_targets))
                        and tuple(t.identity for t in expected_targets)==binding[1])
            def foreground_hwnd():
                from . import win32
                return win32.GetForegroundWindow()
            try:
                agent_frames=AgentVoiceVision(agent_vision_pairs,authorized=True,lease_current=agent_lease,
                    selection_current=selection_current,
                    marker=lambda:self._agent_voice_visual_marker(binding,command_gate,lease),
                    foreground=foreground_hwnd,deadline=self.agent_voice_deadline)
            except Rejected as exc:
                command_gate.close()
                self.coordinator.finish(lease)
                self._clear_agent_voice_turns(end=True)
                self._show_error(str(exc))
                return False
            self.agent_voice_vision=agent_frames
        if hands_free and control_scope is not None and control_scope.allow_live_frames:
            from .scoped_live_frames import ScopedLiveFrames
            runner=self.control_runner
            frame_cancel=threading.Event()
            self.scoped_frames_cancel=frame_cancel
            self.scoped_frames_sent=False
            self.scoped_completed_revision=None
            def live_lease():
                return (not frame_cancel.is_set() and lease is self.media_lease and self.coordinator.current(lease)
                        and control_scope is self.control_session and runner is self.control_runner
                        and command_gate is self.command_turn and not command_gate.closed
                        and not command_gate.hands_free_paused and not self.stop_requested)
            def idle_current():
                # The source itself runs under the shared capture callback
                # slot, so don't recursively treat that slot as a command.
                worker=getattr(self,"worker",None)
                return (not (worker is not None and worker.is_alive())
                        and self.control_final_pending is None)
            def media_marker():
                marker=command_gate.handsfree_capture_marker
                revision,state,_=marker
                if state=="idle" or (state=="review" and self.scoped_completed_revision==revision):
                    return marker
                return None
            from .control_session import UnifiedSessionAuthority
            if type(control_scope) is UnifiedSessionAuthority:
                from .unified_live_frames import UnifiedLiveFrames
                frame_gate=UnifiedLiveFrames
            else:
                frame_gate=ScopedLiveFrames
            scoped_frames=frame_gate(control_scope,lease_current=live_lease,idle_current=idle_current,
                capture_idle=lambda:runner.capture_idle_live_frame(frame_cancel),target_current=runner.live_frame_target_current,
                media_marker=media_marker)
            self.scoped_live_frames=scoped_frames
        self.media_target=self.target if attached else None
        snapshot=self.preview_frame if attached else None
        target=self.media_target
        self._revoke_screen()
        if attached:
            self._renew_screen()
        initial_epoch=self.screen_epoch
        self.media_revision=None
        self.media_terminal=None
        self.vision=None
        self.screen_observation_status=""
        self.heard=None
        with self.proposal_lock:
            self.proposal=None
            self.displayed_proposal=None
            self.proposal_ids.clear()
            self.cancelled_proposals.clear()
            self.pending_voice_task=None
        while True:
            try:
                self.task_outcomes.get_nowait()
            except queue.Empty:
                break
        self.live_session_number+=1
        self.live_current=f"#{self.live_session_number} Connecting: "+("Talk & Act" if agent_voice else "scoped hands-free control" if hands_free else "scoped control" if control else "task review" if task_mode else "transcript only" if transcript else "compatibility voice")
        self._remember(f"[Live #{self.live_session_number}] New session started; previous entries are historical.")
        meter=AudioMeter()
        self.media_meter=meter
        self.media_phase="connecting"
        self.media_message=("Connecting: Talk & Act, continuous conversation." if continuous else "Connecting: Talk & Act, local wake." if agent_voice and hands_free else "Connecting: Talk & Act, Hold talk." if agent_voice else "Connecting: local wake and scoped hands-free control." if hands_free else "Connecting: deliberate scoped control." if control else "Connecting: speech review enabled." if transcript
                            else "Connecting: compatibility voice only.")
        def run():
            try:
                if lease.cancel.is_set():
                    return
                initial=None
                if attached:
                    from .vision_session import VisionSession
                    self._foreground(target,lease.cancel)
                    current=target.capture()
                    if not _same_state(snapshot,current):
                        raise Rejected("LIVE-SCREEN: Approved app changed. Review another capture.")
                    self.vision=VisionSession(target,current,ttl_seconds=seconds,change_gate=True)
                    initial=self._offer_screen(lease,target,current,initial_epoch)
                    if initial is None:
                        raise Rejected("LIVE-SCREEN: Screen scope ended during capture.")
                def status(msg):
                    lower=msg.lower()
                    if agent_frames is not None and "approved selected-app frame sent." in lower:
                        agent_frames.note_sent()
                    elif agent_frames is not None and "selected-app frame sharing unavailable; no further images." in lower:
                        agent_frames.close()
                    if scoped_frames is not None and "approved selected-app frame sent." in lower:
                        self.media_events.put((lease,"scoped_frame_sent",None))
                    elif scoped_frames is not None and "selected-app frame sharing unavailable; no further images." in lower:
                        frame_cancel.set()
                        scoped_frames.close()
                        self.media_events.put((lease,"scoped_frame_ended",None))
                    phase=("idle" if any(x in lower for x in ("stopped","session ended","time limit reached","guidance reached"))
                           else "listening" if any(x in lower for x in ("microphone active","guidance active","audio active","voice reply received","microphone pcm sent","held command","final held","local receipt","local status","scoped frame","scoped frames","selected-app frame"))
                           else "connecting")
                    self.media_events.put((lease,phase,msg))
                from .remote_dictation import COMMAND_TRANSCRIPT_MODEL
                final_args=({"final_command":lambda dto:self._on_final_command(lease,dto),
                             "command_model":COMMAND_TRANSCRIPT_MODEL,"final_consent":True} if control or agent_voice else {})
                if continuous:
                    final_args["continuous_consent"]=True
                elif hands_free:
                    final_args.update(hands_free_model=hands_free_model,hands_free_consent=True)
                if follow_up:
                    final_args["follow_up_consent"]=True
                if scoped_frames is not None:
                    final_args["hands_free_frames_consent"]=True
                if agent_frames is not None:
                    final_args["agent_voice_frames_consent"]=True
                if agent_voice:
                    final_args["local_receipt"]=lambda:self._take_agent_voice_receipt(lease,binding,command_gate)
                elif control and getattr(self.control_choices,"allow_local_receipt_speech",False) is True:
                    final_args["local_receipt"]=lambda:self._take_local_receipt(lease,control_scope,command_gate)
                run_live(LIVE_MODEL,initial,lease.cancel,status,seconds=seconds,
                         frame_source=agent_frames.capture if agent_frames is not None else scoped_frames.capture if scoped_frames is not None else (lambda:self._frame_source(lease)) if attached else None,
                         meter=meter,user_event=(lambda event:self._on_user_event(lease,event)) if transcript or hands_free or agent_voice else None,
                         allow_paused_frames=attached or scoped_frames is not None or agent_frames is not None,
                         screen_guard=agent_frames.consume if agent_frames is not None else scoped_frames.consume if scoped_frames is not None else (lambda png:self._screen_delivery(lease,png)) if attached else None,
                         task_request=(lambda req:self._on_task_request(lease,req)) if task_mode else None,
                         task_cancel=(lambda cid:self._on_task_cancel(lease,cid)) if task_mode else None,
                         task_outcome=(lambda:self._next_task_outcome(lease)) if task_mode else None,
                         command_turn=command_gate,**final_args)
            except Exception as exc:
                if not lease.cancel.is_set():
                    detail=(f"LIVE-{exc.stage.upper()}/{exc.category.upper()}"
                            f"{' ['+exc.profile+']' if exc.profile else ''}: {exc}" if isinstance(exc,LiveFailure)
                            else str(exc) if isinstance(exc,Rejected)
                            else "LIVE-INTERNAL: unexpected local Live failure.")
                    self.media_events.put((lease,"error",detail))
            finally:
                if command_gate is not None:
                    command_gate.close()
                if control_scope is not None:
                    self._close_scoped_frames()
                    self._cancel_local_receipt()
                    control_scope.close()
                    if self.coordinator.cancel_action():
                        self._invalidate_action()
                if agent_voice:
                    # End the exact voice grant before any late route/scope
                    # or task can be admitted. Do not leave work running.
                    self._clear_agent_voice_turns(end=True)
                    if self.coordinator.cancel_action():
                        self._invalidate_action()
                self._revoke_screen()
                meter.close()
                self.coordinator.finish(lease)
        self.media_worker=threading.Thread(target=run,name="aero-independent-live",daemon=True)
        self.media_worker.start()
        if deliberate and not control:
            self.show_panel()
        self._compose()
        return True

    def _compose_reply_slot(self, active,busy,hands_free,gate):
        if not hasattr(self.bar,"set_followup_reply_open"):
            return
        offer=getattr(self,"control_reply_offer",None)
        deadline=getattr(gate,"follow_up_deadline",None)
        actual=bool(active and busy and hands_free and offer is not None and
                    self.control_session.reply_offer_current(offer) and deadline is not None)
        if actual and self.control_runner.reply_offer_target_current(offer) is not True:
            self._drop_control_reply()
            actual=False
        rendered=self.bar.set_followup_reply_open(actual,deadline if actual else None)
        if actual:
            if rendered is True:
                gate.acknowledge_follow_up_visible(gate.follow_up_pending_revision,deadline)
            else:
                self._drop_control_reply()

    def _compose(self):
        self._current_labels()
        busy=self._media_busy()
        gate=getattr(self,"command_turn",None)
        hands_free=bool(gate is not None and getattr(gate,"hands_free",False))
        continuous=bool(gate is not None and getattr(gate,"continuous",False))
        if hasattr(self,"panel_command_button"):
            self.panel_command_button.configure(state="normal" if busy and gate is not None and not gate.closed and not hands_free
                                               and self.media_phase!="connecting" else "disabled")
        agent_active=getattr(self,"agent_voice_binding",None) is not None
        active=getattr(self,"control_session",None) is not None
        if hasattr(self.bar,"set_control_session"):
            self.bar.set_control_session(active or agent_active,("Continuous conversation • review native tasks" if continuous else "Talk & Act • per-task exact local scope review") if agent_active else (("Unified reviewed/isolated browser • active: "+str(self.control_session.active_lane)) if hasattr(self.control_session,"active_lane") else ("Exact selected app; bounded structural control" if self.control_session.selected_structural else "Isolated public "+("Microsoft Edge" if self.control_session.browser_engine=="edge" else "Google Chrome")+" / new Notepad scope")) if active else "")
        if hasattr(self.bar,"set_local_receipt_voice"):
            authorized=(active or agent_active) and self._local_receipt_authorized()
            self.bar.set_local_receipt_voice(authorized=authorized,muted=getattr(self,"local_receipt_muted",True))
        if hasattr(self.bar,"set_live_scoped_frames"):
            share=getattr(self,"scoped_live_frames",None)
            visual=getattr(self,"agent_voice_vision",None)
            self.bar.set_live_scoped_frames(bool(visual is not None and visual.sharing
                or share is not None and share.active and getattr(self,"scoped_frames_sent",False)))
        if hasattr(self.bar,"set_hands_free"):
            self.bar.set_hands_free(active=(active or agent_active) and busy and hands_free and not gate.closed,
                                    paused=bool(getattr(gate,"hands_free_paused",True)))
        self._compose_reply_slot(active,busy,hands_free,gate)
        if hasattr(self.bar,"set_control_hold_available"):
            self.bar.set_control_hold_available((active or agent_active) and busy and gate is not None and not gate.closed and not hands_free and self.media_phase!="connecting")
        if not busy:
            if self.kind!="dictation":
                self.bar.set_media_activity(None,0.)
            self.bar.set_interaction_allowed(None)
            return
        action=bool(self.worker and self.worker.is_alive())
        canceled=self.media_lease.cancel.is_set()
        phase,level,sample=self.media_meter.reading_sample() if self.media_meter else ("connecting",0.,None)
        if canceled:
            self.bar.set_status("Stopping Live; waiting for cleanup.","stopping")
        elif action:
            action_phase=self.phase if self.phase in {"capturing","acting","thinking","connecting","stopping"} else "acting"
            self.bar.set_status(self.status.get(),action_phase)
        else:
            media_phase=self.media_phase if self.media_phase in {"listening","speaking","connecting"} else "stopping"
            self.bar.set_status(self.media_message,media_phase)
        self.bar.set_privacy("Live cleanup • no new input" if canceled else
                             ("Local wake paused • no new audio candidate" if getattr(gate,"hands_free_paused",False) else
                              "Local wake • matched clips + scoped app → Gemini" if self.control_session.allow_provider_frames else
                              "Local wake • matched clips only → Gemini") if active and hands_free else
                             ("Held speech + scoped app → Gemini" if self.control_session.allow_provider_frames else "Held speech only → Gemini") if active else
                             (("Continuous mic • " if continuous else "Local wake • " if hands_free else "Hold • ")+
                              ("Mic paused • no new clips" if continuous and getattr(gate,"hands_free_paused",False)
                               else "approved foreground images + finite conversation clips → Gemini" if continuous and getattr(self,"agent_voice_vision",None) is not None and self.agent_voice_vision.sharing
                               else "finite conversation clips → Gemini; review native goals" if continuous
                               else "approved foreground images + addressed audio → Gemini" if getattr(self,"agent_voice_vision",None) is not None and self.agent_voice_vision.sharing
                               else "addressed audio + routing text → Gemini; visual waiting/paused" if getattr(self,"agent_voice_vision",None) is not None and self.agent_voice_vision.active
                               else "addressed audio + routing text → Gemini")) if agent_active else
                             "Explicit hold only → Gemini" if gate is not None else
                             ("Mic + app → Gemini"+(" • "+getattr(self,"screen_observation_status","") if getattr(self,"screen_observation_status","") and not self.media_task else "")) if not self.screen_revoked else
                             "Mic → Gemini • screen paused" if self.media_target else "Mic only → Gemini")
        actual_phase=phase if not canceled and phase in {"listening","speaking"} else None
        if actual_phase is None:
            self.bar.set_media_activity(None,None)
        else:
            self.bar.set_media_activity(actual_phase,level,sample=sample)
        ready=not self._busy() and not canceled and not active
        typed_ready=bool(active and not self._busy() and not canceled and gate is not None
                         and getattr(gate,"local_clip_only",False) and self.control_session.selected_structural)
        self.bar.set_interaction_allowed({"submit":ready or typed_ready,"capture":ready,"select":ready,
                                          "mic":True,"live":True,"guide":ready})

    def poll(self):
        if self.correction:
            self.correction=False
            self._clear_result_guide()
            if hasattr(self.bar,"clear_control_result"):
                self.bar.clear_control_result()
            # Text-only routing cannot touch a window. A correction during
            # that phase revokes the route but need not destroy app previews.
            # Any actual native action cancellation still invalidates all.
            if not (getattr(self,"agent_voice_binding",None) is not None and getattr(self,"kind",None)=="voice-intent"):
                self._invalidate_semantic_scope()
            self.preview_frame=None
            self.pending_guide=None
            self.bar.set_preview(None)
            self.bar.set_guide_available(False)
            self._display("paused","User input stopped the desktop task. Hold talk for the next scoped command." if getattr(self,"control_session",None) is not None else "User input stopped the desktop task. Review a fresh preview and authorize a new task.")
        while True:
            try:
                lease,kind,value=self.media_events.get_nowait()
            except queue.Empty:
                break
            if lease is not self.media_lease or lease.cancel.is_set() or self.stop_requested:
                continue
            if kind=="control_final":
                dto,revision=value
                self.control_final_pending=(lease,dto,revision)
            elif kind=="agent_voice_final":
                dto,revision=value
                self.agent_voice_pending=(lease,dto,revision)
            elif kind=="agent_voice_route":
                self.agent_voice_route=value
            elif kind=="agent_voice_result":
                self._accept_agent_voice_result(value)
            elif kind=="semantic_plan":
                self.semantic_pending=value
            elif kind=="control_result":
                self._accept_control_result(lease,value)
            elif kind=="control_reset":
                self._clear_result_guide()
                if hasattr(self.bar,"clear_control_result"):
                    self.bar.clear_control_result()
            elif kind=="scoped_frame_sent":
                share=getattr(self,"scoped_live_frames",None)
                if share is not None and share.active:self.scoped_frames_sent=True
            elif kind=="scoped_frame_ended":
                self.scoped_frames_sent=False
            elif kind=="heard":
                self.heard=value
                self.displayed_proposal=None
                self._show_heard(value.text)
            elif kind=="task_proposal":
                with self.proposal_lock:
                    ready=self.proposal is value
                if ready and self._proposal_current(value):
                    self.displayed_proposal=value
                    req=value.request
                    description=req.intent.replace("_"," ") + (": "+req.objective if req.objective else "")
                    self._show_heard(req.transcript,description)
                    self.bar.show_activity()
            elif kind=="heard_reset":
                self.heard=None
                self.displayed_proposal=None
                self._show_heard(None)
            elif kind=="proposal_clear":
                self.displayed_proposal=None
                self._show_heard(self.heard.text if self.heard else None)
            elif kind=="frame_activity":
                if not self.screen_revoked and value in ("fresh heartbeat","fresh changed frame","fresh frame","duplicate omitted"):
                    self.screen_observation_status=value
            elif kind=="frame":
                if not self.screen_revoked:
                    self.bar.set_preview(value.png)
            else:
                if kind=="idle" and value=="Live guidance stopped." and self.media_terminal:
                    kind,value=self.media_terminal
                if kind in {"idle","error"}:
                    self.media_terminal=(kind,value)
                    self._remember(f"[Live #{self.live_session_number}] {value}")
                    if kind=="error":
                        self.bar.show_activity()
                self.media_phase,self.media_message=kind,value
                self.live_current=f"#{self.live_session_number} {value}"
        if self.media_worker and not self._media_busy():
            gate=getattr(self,"command_turn",None)
            if gate is not None:
                gate.close()
            self.command_turn=None
            self.command_revision=None
            self.media_worker=None
            self._clear_agent_voice_turns(end=True)
            self.heard=None
            with self.proposal_lock:
                self.proposal=None
                self.displayed_proposal=None
                self.pending_voice_task=None
            self._show_heard(None)
            if self.media_terminal is None:
                self.live_current=f"#{self.live_session_number} Stopped"
            if self.media_terminal and not self._busy() and not self.stop_requested:
                self._display(*self.media_terminal,"No screen / mic shared")
            self.media_terminal=None
        super().poll()
        if not self.closing:
            if getattr(self,"control_session",None) is not None:
                if self.stop_requested or self.control_session.remaining_seconds<=0:
                    if hasattr(self.bar,"clear_control_result"):
                        self.bar.clear_control_result()
                if not self._media_busy():
                    self._close_control()
                elif not self._busy():
                    self._dispatch_control_final()
                    self._dispatch_semantic_review()
            elif getattr(self,"agent_voice_binding",None) is not None and self._media_busy() and not self._busy():
                self._review_agent_voice_route()
                self._dispatch_agent_voice()
            self._compose()
