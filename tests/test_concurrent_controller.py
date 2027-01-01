import queue
import threading
import unittest
from unittest.mock import Mock
from skydive_assist.concurrent_controller import ConcurrentDesktopController
from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
from skydive_assist.live_guidance import LiveUserEvent

class ConcurrentControllerTests(unittest.TestCase):
    def controller(self):
        c=object.__new__(ConcurrentDesktopController)
        c.coordinator=ConcurrentSessionCoordinator()
        c.media_lease=c.coordinator.start("media")
        c.action_lease=c.coordinator.start("action")
        c.cancel=c.action_lease.cancel
        c.lock=threading.Lock()
        c.generation=3
        c.stop_requested=False
        c.latest=None
        c.correction=False
        c.vision=None
        c.media_cache=None
        c.media_task=False
        c.screen_revoked=False
        c.screen_lock=threading.RLock()
        c.screen_epoch=0
        c.screen_ticket=None
        c.media_events=queue.Queue()
        c.bar=Mock()
        c._display=Mock()
        c.submit=Mock(return_value=True)
        c.heard=None
        c.voice_revision=0
        c.scope_voice_revision=None
        c.scope_task_call=None
        c.proposal_lock=threading.RLock()
        c.proposal=None
        c.displayed_proposal=None
        c.proposal_ids=set()
        c.cancelled_proposals=set()
        c.pending_voice_task=None
        c.scope_outcome=None
        c.task_outcomes=queue.Queue(maxsize=32)
        c.target=None
        c._busy=Mock(return_value=False)
        c.broker=Mock()
        self.assertTrue(c.coordinator.bind_broker(c.action_lease,c.broker))
        return c
    def test_exact_verified_result_arms_one_read_only_reply_and_controller_consumes_it(self):
        from types import SimpleNamespace
        from skydive_assist.control_session import ControlSession,ActionEvidence
        from skydive_assist.control_runner import ControlResult
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.live_guidance import FinalVoiceCommand
        from tests.test_hands_free import candidate,QUIET,SPEECH
        c=self.controller();c.coordinator.finish(c.action_lease)
        c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),
            allow_provider_frames=True,hands_free_consent=True,allow_reply_slot=True)
        c.control_choices=SimpleNamespace(allow_followup_reply=True)
        c.control_runner=Mock();c.control_runner.reply_offer_target_current.return_value=True
        c.control_reply_offer=None;c.control_final_pending=None
        c.command_turn=CommandTurn(final_capture=True,hands_free=True,follow_up=True)
        cap=candidate(c.command_turn);item=cap.take_candidate()
        self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,'cloudy'))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,'Search Python'))
        c.voice_revision=1
        scope=c.control_session;cmd=scope.begin_command('Search Python',1,item.revision,voice_current=lambda:True)
        p=scope.authorize(cmd,'launch','chrome');scope.claim(p)
        scope.finish(p,ActionEvidence('launch','chrome','browser-id',True,url='about:blank',blank=True))
        p=scope.authorize(cmd,'search','chrome',value='Python',target_verified=True);scope.claim(p)
        scope.finish(p,ActionEvidence('search','chrome','browser-id',True,url='https://www.google.com/search?q=Python',query='Python'))
        offer=scope.end_addressed_turn(cmd,offer_reply=True);self.assertIsNotNone(offer)
        result=ControlResult(('launch','search'),'Verified native steps.',reply_offer=offer)
        dto=FinalVoiceCommand(item.revision,'Search Python')
        c._accept_control_result(c.media_lease,(scope,c.control_runner,dto,1,c.generation,result))
        self.assertIs(c.control_reply_offer,offer)
        self.assertIsNone(c.command_turn.follow_up_deadline)  # not open before fresh quiet
        # Actual production LocalWakeCapture over synthetic 20 ms PCM blocks:
        # fresh quiet before rendering and a second quiet boundary after ack.
        for chunk in [QUIET]*25:cap.feed(chunk)
        deadline=c.command_turn.follow_up_deadline
        self.assertIsNotNone(deadline)
        c.bar.set_followup_reply_open.return_value=True
        c._compose_reply_slot(True,True,True,c.command_turn)
        c.bar.set_followup_reply_open.assert_called_once_with(True,deadline)
        for chunk in [QUIET]*25:cap.feed(chunk)
        self.assertTrue(c.command_turn.follow_up_post_ack_ready)
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        reply_clip=cap.take_candidate();self.assertIsNotNone(reply_clip)
        self.assertTrue(reply_clip.was_follow_up)
        reply_rev=reply_clip.revision
        c._on_user_event(c.media_lease,LiveUserEvent('onset',follow_up_candidate=True))
        self.assertTrue(scope.reply_offer_current(offer));self.assertIs(c.control_reply_offer,offer)
        self.assertTrue(c.command_turn.confirm_handsfree_candidate(reply_rev,reply_clip.pcm,None,local_intent='what is visible'))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,'What is visible?'))
        reply=FinalVoiceCommand(reply_rev,'What is visible?',follow_up=True,local_intent='what is visible')
        self.assertTrue(c._on_final_command(c.media_lease,reply))
        c._start=Mock(return_value=True)
        c.control_final_pending=(c.media_lease,reply,c.voice_revision)
        c._dispatch_control_final()
        c._start.assert_called_once()
        self.assertIsNone(c.control_reply_offer);self.assertFalse(scope.reply_offer_current(offer))
        self.assertTrue(scope._command.read_only);self.assertTrue(scope._command.follow_up)
        self.assertFalse(c._on_final_command(c.media_lease,reply))
    def test_actual_sealed_controller_entry_routes_direct_search_and_correction_revokes(self):
        from skydive_assist.control_session import ControlSession,UnifiedSessionAuthority,UnifiedRoutedCommand
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.live_guidance import FinalVoiceCommand
        from tests.test_hands_free import candidate
        c=self.controller();c.coordinator.finish(c.action_lease)
        authority=UnifiedSessionAuthority(authorized=True,ttl_seconds=30,max_commands=4,max_actions=6)
        ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True,
            authority=authority,lane="browser")
        ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,
            allow_provider_frames=True,authority=authority,lane="selected")
        authority.arm(initial_lane="selected")
        c.control_session=authority;c.control_runner=Mock()
        c.control_reply_offer=None;c.control_final_pending=None
        c.command_turn=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(c.command_turn);item=cap.take_candidate()
        self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,'cloudy'))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,'Search for bike lane design'))
        dto=FinalVoiceCommand(item.revision,'Search for bike lane design')
        c.voice_revision=1
        self.assertTrue(c._on_final_command(c.media_lease,dto))
        original=authority.begin_command;admitted=[]
        def admit(*args,**kwargs):
            route=original(*args,**kwargs);admitted.append(route);return route
        authority.begin_command=admit
        c._start=Mock(return_value=True)
        c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dispatch_control_final()
        c._start.assert_called_once();self.assertEqual(len(admitted),1)
        route=admitted[0];self.assertIs(type(route),UnifiedRoutedCommand)
        self.assertEqual(route.transcript,dto.transcript)
        self.assertEqual(authority.remaining_commands,3)
        self.assertTrue(authority.current(route))
        c._on_user_event(c.media_lease,LiveUserEvent('onset'))
        self.assertFalse(authority.current(route))
        self.assertTrue(route.cancel.is_set())
        c.control_runner.run.assert_not_called()

    def test_actual_input_revokes_action_not_voice_and_review_is_not_dispatch(self):
        c=self.controller()
        c._on_user_event(c.media_lease,LiveUserEvent("onset",""))
        self.assertTrue(c.cancel.is_set())
        self.assertFalse(c.media_lease.cancel.is_set())
        self.assertTrue(c.correction)
        self.assertEqual(c.generation,4)
        c.broker.stop.assert_called_once()
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","new objective"))
        lease,kind,c.heard=c.media_events.get_nowait()
        self.assertEqual(kind,"heard")
        c.submit.assert_not_called()
        self.assertTrue(c.use_heard())
        c.bar.set_input.assert_called_once_with("new objective")
        c.submit.assert_called_once_with("new objective")
        self.assertFalse(c.use_heard())
        self.assertTrue(c.action_lease.cancel.is_set())
    def test_deliberate_hold_revokes_even_when_recent_playback_refuses_capture(self):
        from skydive_assist.command_turn import CommandTurn
        c=self.controller(); c.command_turn=CommandTurn(); c.command_turn.note_playback()
        c._command_press()
        self.assertTrue(c.action_lease.cancel.is_set())
        self.assertFalse(c.media_lease.cancel.is_set())
        self.assertIsNone(c.command_revision)
        c.submit.assert_not_called()

    def test_deliberate_turn_requires_matching_locally_claimed_revision_and_human_review(self):
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller(); c.command_turn=CommandTurn()
        c._command_press(); rev=c.command_revision; self.assertIsInstance(rev,int)
        c.command_turn.capture(bytes(640))
        c._command_release()
        while (event:=c.command_turn.next_wire()) is not None:
            self.assertTrue(c.command_turn.sent(event))
        self.assertEqual(c.command_turn.review_fragment({"text":"Open Chrome","startOffset":"0s","endOffset":"0.02s"}),rev)
        self.assertTrue(c.command_turn.claim_proposal(rev))
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","Open Chrome"))
        self.assertFalse(c._on_task_request(c.media_lease,LiveTaskRequest("wrong","open_chrome","","Open Chrome")))
        req=LiveTaskRequest("actual","open_chrome","","Open Chrome",rev)
        self.assertTrue(c._on_task_request(c.media_lease,req)); proposal=c.proposal
        c.submit.assert_not_called()
        self.assertTrue(c._proposal_current(proposal))
        c._command_press() # exact old command review revoked by local redirection
        self.assertFalse(c._proposal_current(proposal)); c.submit.assert_not_called()

    def test_tool_proposal_requires_actual_transcript_and_user_click(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        req=LiveTaskRequest("call-1","notepad_draft","hello world","Open Notepad and type hello world")
        self.assertFalse(c._on_task_request(c.media_lease,req))
        c._on_user_event(c.media_lease,LiveUserEvent("onset",""))
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertFalse(c._on_task_request(c.media_lease,LiveTaskRequest("bad","notepad_draft","made up",req.transcript)))
        self.assertTrue(c._on_task_request(c.media_lease,req))
        self.assertFalse(c._on_task_request(c.media_lease,req))
        c.submit.assert_not_called()
        c._begin_proposed_task=Mock(return_value=True)
        c._begin_proposed_task.assert_not_called()
        c.heard=c.coordinator.current_review(c.media_lease)
        c.displayed_proposal=c.proposal
        self.assertTrue(c.use_heard())
        c._begin_proposed_task.assert_called_once()
        self.assertEqual(c._begin_proposed_task.call_args.args[0].request,req)
        c.submit.assert_not_called()
    def test_provider_cancel_between_final_review_and_start_never_dispatches(self):
        from unittest.mock import patch
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller();c.closing=False;c.media_target=None;c._revoke_screen=Mock()
        c.coordinator.finish(c.action_lease)
        req=LiveTaskRequest("cancel-race","open_chrome","","Open Chrome")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req)); proposal=c.proposal
        dispatched=[]
        def launch(*,consent_guard):
            self.assertTrue(consent_guard())
            c._on_task_cancel(c.media_lease,req.call_id)
            self.assertFalse(consent_guard())
            return c._start("launch",lambda *_:dispatched.append(True),"acting","test","local")
        c._confirm_launch_chrome=launch
        with patch("skydive_assist.desktop_app.DesktopController._start") as base:
            self.assertFalse(c._begin_proposed_task(proposal))
            base.assert_not_called()
        self.assertEqual(dispatched,[])

    def test_provider_cancel_after_lease_binding_before_worker_never_dispatches(self):
        from unittest.mock import patch
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller();c.closing=False;c.media_target=None;c._revoke_screen=Mock()
        c.coordinator.finish(c.action_lease)
        req=LiveTaskRequest("lease-race","open_chrome","","Open Chrome")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req)); proposal=c.proposal
        dispatched=[]; queued=[]
        def launch(*,consent_guard):
            self.assertTrue(consent_guard())
            return c._start("launch",lambda *_:dispatched.append(True),"acting","test","local")
        c._confirm_launch_chrome=launch
        def delayed_start(self,kind,fn,phase,message,privacy,**kw):
            queued.append(fn)
            return True
        with patch("skydive_assist.desktop_app.DesktopController._start",delayed_start):
            self.assertTrue(c._begin_proposed_task(proposal))
        self.assertIsNone(c.scope_task_call)
        self.assertEqual(c.active_task_call,req.call_id)
        c._on_task_cancel(c.media_lease,req.call_id)
        self.assertTrue(c.action_lease.cancel.is_set())
        queued[0](c.action_lease.cancel,c.generation)
        self.assertEqual(dispatched,[])
        self.assertIsNone(c.active_task_call)

    def test_stale_cancelled_proposal_cannot_authorize(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        req=LiveTaskRequest("call-1","open_chrome","","Open Chrome")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req))
        c.heard=c.coordinator.current_review(c.media_lease)
        c.displayed_proposal=c.proposal
        c._on_task_cancel(c.media_lease,"call-1")
        self.assertFalse(c.use_heard())
        c.submit.assert_not_called()
    def test_new_speech_reset_invalidates_old_review_and_supports_next_task(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","Open Chrome"))
        self.assertTrue(c._on_task_request(c.media_lease,LiveTaskRequest("one","open_chrome","","Open Chrome")))
        c._on_user_event(c.media_lease,LiveUserEvent("reset_review",""))
        self.assertIsNone(c.proposal)
        c._on_user_event(c.media_lease,LiveUserEvent("onset",""))
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","Open Notepad"))
        self.assertEqual(c.coordinator.current_review(c.media_lease).text,"Open Notepad")
        self.assertTrue(c._on_task_request(c.media_lease,LiveTaskRequest("two","open_notepad","","Open Notepad")))
    def test_selected_proposed_literal_uses_exact_app_scope(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        c.target=Mock()
        c.target.identity.app="notepad"
        c.preview_frame=Mock(identity=c.target.identity)
        c._review_local_exact=Mock(return_value=True)
        req=LiveTaskRequest("one","notepad_draft","open chrome","Type open chrome in Notepad")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req))
        c.heard=c.coordinator.current_review(c.media_lease)
        c.displayed_proposal=c.proposal
        c._review_local_exact.assert_not_called()
        self.assertTrue(c.use_heard())
        self.assertEqual(c._review_local_exact.call_args.args,("notepad","open chrome"))
        c.submit.assert_not_called()
    def test_no_target_review_once_routes_exact_local_scope_without_preview(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        c._review_local_exact=Mock(return_value=True)
        req=LiveTaskRequest("one","notepad_draft","hello","Open Notepad and type hello")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req))
        c.heard=c.coordinator.current_review(c.media_lease)
        c.displayed_proposal=c.proposal
        c._review_local_exact.assert_not_called()
        self.assertTrue(c.use_heard())
        c._review_local_exact.assert_called_once()
        self.assertEqual(c._review_local_exact.call_args.args,("notepad","hello"))
        self.assertFalse(c._review_local_exact.call_args.kwargs["save_requested"])
        c.submit.assert_not_called()
    def test_worker_only_reports_bounded_verified_final_outcome(self):
        from unittest.mock import patch
        from skydive_assist.live_guidance import LiveTaskRequest,LiveTaskOutcome
        c=self.controller()
        c.closing=False
        c._revoke_screen=Mock()
        c.media_target=None
        c.coordinator.finish(c.action_lease)
        req=LiveTaskRequest("call-1","notepad_draft","hello","Open Notepad and type hello")
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",req.transcript))
        self.assertTrue(c._on_task_request(c.media_lease,req))
        c.scope_outcome=c.proposal
        self.assertIsNone(c._next_task_outcome(c.media_lease))
        def actual_start(self,kind,fn,phase,message,privacy,**kw):
            fn(c.action_lease.cancel,1)
            return True
        with patch("skydive_assist.desktop_app.DesktopController._start",actual_start):
            self.assertTrue(c._start("exact-task",lambda cancel,gen:True,"acting","test","local"))
        self.assertEqual(c._next_task_outcome(c.media_lease),LiveTaskOutcome("call-1","completed"))
        self.assertIsNone(c._next_task_outcome(c.media_lease))
    def test_general_reviewed_voice_outcome_receipt_bound_to_exact_current_call(self):
        from unittest.mock import patch
        from skydive_assist.live_guidance import LiveTaskRequest,LiveTaskOutcome
        from skydive_assist.agent_runner import AgentRunResult
        from skydive_assist.conversation_receipt import ConversationReceipt
        for mode in ("completed","partial","cancelled","inconsistent","bare-bool","truthy-completed"):
            with self.subTest(mode=mode):
                c=self.controller(); c.closing=False; c._revoke_screen=Mock(); c.media_target=None
                c.coordinator.finish(c.action_lease)
                c.agent_panel=Mock(closed=False,target=Mock(),frame=Mock())
                text="Navigate the selected app"
                c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",text))
                request=LiveTaskRequest("voice-1","navigate_selected_app",text,text)
                self.assertTrue(c._on_task_request(c.media_lease,request))
                c.scope_outcome=c.proposal
                def synthetic_boundary(self,kind,fn,phase,message,privacy,**kw):
                    fn(c.action_lease.cancel,1)
                    return True
                evidence=ConversationReceipt(2,"focus",mode in ("completed","cancelled"))
                def actual_worker(cancel,_gen):
                    if mode=="cancelled":cancel.set()
                    if mode=="bare-bool":return True
                    if mode=="truthy-completed":return AgentRunResult(1,ConversationReceipt(2,"focus",True))
                    return AgentRunResult(mode!="partial",evidence)
                with patch("skydive_assist.desktop_app.DesktopController._start",synthetic_boundary):
                    self.assertTrue(c._start("general-agent",actual_worker,"acting","test","local"))
                expected_status="completed" if mode=="completed" else "cancelled" if mode=="cancelled" else "failed"
                self.assertEqual(c._next_task_outcome(c.media_lease),LiveTaskOutcome("voice-1",expected_status,evidence if mode in ("completed","partial") else None))
                self.assertIsNone(c._next_task_outcome(c.media_lease))

    def test_save_proposal_without_verified_old_draft_rejected(self):
        from skydive_assist.live_guidance import LiveTaskRequest
        c=self.controller()
        c.target=Mock()
        c.target.identity.app="notepad"
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","Desktop par save kar do"))
        self.assertFalse(c._on_task_request(c.media_lease,LiveTaskRequest("save","save_notepad","","Desktop par save kar do")))
    def test_manual_takeover_is_action_only_global_stop_both(self):
        c=self.controller()
        c._manual_takeover()
        self.assertTrue(c.cancel.is_set())
        self.assertFalse(c.media_lease.cancel.is_set())
        c.emergency_stop()
        self.assertTrue(c.media_lease.cancel.is_set())
        self.assertTrue(c.stop_requested)
    def test_no_frame_after_screen_revocation(self):
        c=self.controller()
        c._revoke_screen()
        self.assertIsNone(c._frame_source(c.media_lease))
    def test_queued_frame_revoke_and_exact_one_use_delivery(self):
        from unittest.mock import patch
        import time
        c=self.controller()
        target=Mock()
        target.identity.hwnd=44
        c.target=c.media_target=target
        frame=Mock(identity=target.identity,saved_path="",captured_at=time.monotonic(),png=b"approved",revision="r1")
        c._renew_screen()
        epoch=c.screen_epoch
        offered=c._offer_screen(c.media_lease,target,frame,epoch)
        with patch("skydive_assist.win32.GetForegroundWindow",return_value=44,create=True):
            self.assertEqual(offered,b"approved")
            c._revoke_screen()
            self.assertFalse(c._screen_delivery(c.media_lease,offered))
            c._renew_screen()
            self.assertIsNone(c._offer_screen(c.media_lease,target,frame,epoch))
            renewed=c._offer_screen(c.media_lease,target,frame,c.screen_epoch)
            self.assertTrue(c._screen_delivery(c.media_lease,renewed))
            self.assertFalse(c._screen_delivery(c.media_lease,renewed))
    def test_composed_connecting_state_no_invalid_meter_phase(self):
        c=self.controller()
        c.media_worker=Mock()
        c.media_worker.is_alive.return_value=True
        c.worker=None
        from skydive_assist.audio_meter import AudioMeter
        c.media_meter=AudioMeter()
        c.media_phase="connecting"
        c.media_message="Connecting"
        c.media_target=None
        c._busy=Mock(return_value=False)
        c._compose()
        c.bar.set_media_activity.assert_called_once_with(None,None)
        c.bar.set_status.assert_called_once_with("Connecting","connecting")
        self.assertTrue(c.bar.set_interaction_allowed.call_args.args[0]["submit"])

    def test_composed_real_audio_preserves_callback_stamp_between_polls(self):
        from skydive_assist.audio_meter import AudioMeter
        import struct
        c=self.controller()
        c.media_worker=Mock()
        c.media_worker.is_alive.return_value=True
        c.worker=None
        c.media_meter=AudioMeter()
        c.media_meter.observe("mic",struct.pack("<h",8192))
        c.media_phase="listening"
        c.media_message="Actual mic"
        c.media_target=None
        c._busy=Mock(return_value=False)
        expected=c.media_meter.reading_sample()[2]
        c._compose()
        c._compose()
        self.assertEqual(c.bar.set_media_activity.call_count,2)
        for call in c.bar.set_media_activity.call_args_list:
            self.assertEqual(call.args,("listening",.25))
            self.assertIs(call.kwargs["sample"],expected)

class LiveModeTests(unittest.TestCase):
    def controller(self, mode):
        c=object.__new__(ConcurrentDesktopController)
        c.coordinator=ConcurrentSessionCoordinator()
        c.media_worker=None
        c.lock=threading.Lock()
        c.generation=1
        c.stop_requested=False
        c.media_events=queue.Queue()
        c.kind=None
        c.target=None
        c.preview_frame=None
        c.vision=None
        c.screen_lock=threading.RLock()
        c.screen_epoch=0
        c.screen_ticket=None
        c.media_cache=None
        c.proposal_lock=threading.RLock()
        c.proposal=None
        c.displayed_proposal=None
        c.proposal_ids=set()
        c.cancelled_proposals=set()
        c.pending_voice_task=None
        c.scope_outcome=None
        c.task_outcomes=queue.Queue(maxsize=32)
        c.live_session_number=0
        c._remember=Mock()
        c._busy=Mock(return_value=False)
        c._choose_live_mode=Mock(return_value=(mode,30))
        c._dialog_parent=Mock()
        c._compose=Mock()
        return c
    def test_compatibility_actual_controller_sends_no_transcript_or_screen(self):
        from unittest.mock import patch
        c=self.controller("compat")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno") as consent:
            self.assertTrue(c.live())
            c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive())
            c._choose_live_mode.assert_called_once_with(False,compatibility=True)
            self.assertIsNone(run.call_args.args[1])
            self.assertIsNone(run.call_args.kwargs["user_event"])
            self.assertIsNone(run.call_args.kwargs["frame_source"])
            self.assertIsNone(run.call_args.kwargs["screen_guard"])
            self.assertIsNone(run.call_args.kwargs["task_request"])
            self.assertIsNone(run.call_args.kwargs["task_cancel"])
            self.assertIsNone(run.call_args.kwargs["task_outcome"])
            consent.assert_not_called()
    def test_spoken_task_mode_requires_consent_and_is_not_silent_fallback(self):
        from unittest.mock import patch
        c=self.controller("audio")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=False) as consent:
            self.assertFalse(c.live())
            consent.assert_called_once()
            run.assert_not_called()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True):
            self.assertTrue(c.live())
            c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive())
            self.assertTrue(callable(run.call_args.kwargs["user_event"]))
            self.assertTrue(callable(run.call_args.kwargs["task_request"]))
            self.assertTrue(callable(run.call_args.kwargs["task_cancel"]))
            self.assertTrue(callable(run.call_args.kwargs["task_outcome"]))
            self.assertIsNone(run.call_args.args[1])
            run.assert_called_once()
    def test_transcript_diagnostic_has_no_task_tool(self):
        from unittest.mock import patch
        c=self.controller("transcript")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True):
            self.assertTrue(c.live())
            c.media_worker.join(2)
            self.assertTrue(callable(run.call_args.kwargs["user_event"]))
            self.assertIsNone(run.call_args.kwargs["task_request"])
            self.assertIsNone(run.call_args.kwargs["task_cancel"])
            self.assertIsNone(run.call_args.kwargs["task_outcome"])

    def test_actual_control_entry_enables_hands_free_only_with_explicit_model(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from skydive_assist.control_session import ControlSession
        c=self.controller('unused')
        c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        c.control_choices=SimpleNamespace(ttl_seconds=30,allow_hands_free=True,
            hands_free_model_path=r'C:\LocalModel',allow_local_receipt_speech=False)
        with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-not-real-key'}),patch('skydive_assist.concurrent_controller.run_live') as run:
            self.assertTrue(c.live(control=True));c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive());run.assert_called_once()
            self.assertIs(run.call_args.kwargs['hands_free_consent'],True)
            self.assertEqual(run.call_args.kwargs['hands_free_model'],r'C:\LocalModel')
            self.assertTrue(run.call_args.kwargs['command_turn'].hands_free)
            self.assertTrue(callable(run.call_args.kwargs['user_event']))
            self.assertTrue(callable(run.call_args.kwargs['final_command']))
            self.assertIsNone(run.call_args.kwargs['task_request'])
        c=self.controller('unused');c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        c.control_choices=SimpleNamespace(ttl_seconds=30,allow_hands_free=True,hands_free_model_path=None,allow_local_receipt_speech=False)
        c._show_error=Mock()
        with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-not-real-key'}),patch('skydive_assist.concurrent_controller.run_live') as run:
            self.assertFalse(c.live(control=True));run.assert_not_called();c._show_error.assert_called_once()

    def test_hands_free_pause_revokes_exact_pending_native_and_voice_authority(self):
        from skydive_assist.control_session import ControlSession
        from skydive_assist.command_turn import CommandTurn
        from tests.test_hands_free import candidate
        c=self.controller('unused');c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        c.control_final_pending=None;c.bar=Mock();c.voice_revision=0;c.cancel=threading.Event();c.latest=None;c.correction=False
        c.media_lease=c.coordinator.start('media');c.command_turn=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,'cloudy'))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,'Chrome kholo'))
        cmd=c.control_session.begin_command('Chrome kholo',1,item.revision,voice_current=lambda:c.command_turn.valid_final(item.revision,'Chrome kholo'))
        action=c.coordinator.start('action')
        self.assertTrue(c.control_hands_free_pause(True))
        self.assertTrue(action.cancel.is_set());self.assertFalse(c.control_session.current(cmd))
        self.assertFalse(c.command_turn.valid_final(item.revision));self.assertTrue(c.command_turn.hands_free_paused)
        c.bar.clear_control_result.assert_called()
        self.assertTrue(c.control_hands_free_pause(False));self.assertFalse(c.command_turn.hands_free_paused)
        self.assertEqual(c._command_press(),'break') # Hold unavailable in this explicit hands-free session

    def test_opted_scoped_live_frames_connected_at_real_controller_entry(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from skydive_assist.control_session import ControlSession
        c=self.controller('unused')
        c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),
            allow_provider_frames=True,allow_live_frames=True,hands_free_consent=True,ttl_seconds=30)
        c.control_choices=SimpleNamespace(ttl_seconds=30,allow_hands_free=True,
            hands_free_model_path=r'C:\LocalModel',allow_local_receipt_speech=False)
        c.control_runner=Mock();c.control_final_pending=None
        with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-not-real-key'}),patch('skydive_assist.concurrent_controller.run_live') as run:
            self.assertTrue(c.live(control=True));c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive());run.assert_called_once()
            kwargs=run.call_args.kwargs
            self.assertIsNone(run.call_args.args[1])
            self.assertIs(kwargs['hands_free_frames_consent'],True)
            self.assertTrue(callable(kwargs['frame_source']))
            self.assertTrue(callable(kwargs['screen_guard']))
            self.assertIsNone(kwargs['task_request'])
            self.assertIsNone(kwargs['frame_source']())
            self.assertFalse(kwargs['screen_guard'](b'forged'))

    def test_actual_unified_controller_entry_uses_active_lane_ticket_gate(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from skydive_assist.control_session import ControlSession,UnifiedSessionAuthority
        from skydive_assist.unified_live_frames import UnifiedLiveFrames
        c=self.controller('unused')
        authority=UnifiedSessionAuthority(authorized=True,ttl_seconds=30,allow_live_frames=True)
        ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True,
            allow_live_frames=True,hands_free_consent=True,ttl_seconds=30,authority=authority,lane="browser")
        ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,
            hands_free_consent=True,ttl_seconds=30,authority=authority,lane="selected")
        authority.arm(initial_lane="selected")  # no selected-lane stream consent
        c.control_session=authority
        c.control_choices=SimpleNamespace(ttl_seconds=30,allow_hands_free=True,
            hands_free_model_path=r'C:\LocalModel',allow_local_receipt_speech=False)
        c.control_runner=Mock();c.control_final_pending=None
        with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-not-real-key'}),patch('skydive_assist.concurrent_controller.run_live') as run:
            self.assertTrue(c.live(control=True));c.media_worker.join(2)
            run.assert_called_once();kwargs=run.call_args.kwargs
            self.assertIs(kwargs['hands_free_frames_consent'],True)
            self.assertIs(type(c.scoped_live_frames),UnifiedLiveFrames)
            self.assertIsNone(kwargs['frame_source']())
            self.assertFalse(kwargs['screen_guard'](b'forged'))
            c.control_runner.capture_idle_live_frame.assert_not_called()
            self.assertIsNone(kwargs['task_request'])

    def test_actual_control_entry_separate_read_only_reply_consent(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from skydive_assist.control_session import ControlSession
        for enabled in (False,True):
            c=self.controller('unused')
            c.control_session=ControlSession(authorized=True,approved_apps=('chrome',),
                allow_provider_frames=True,hands_free_consent=True,allow_reply_slot=enabled,ttl_seconds=30)
            c.control_choices=SimpleNamespace(ttl_seconds=30,allow_hands_free=True,
                hands_free_model_path=r'C:\LocalModel',allow_local_receipt_speech=False,
                allow_followup_reply=enabled)
            with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-not-real-key'}),patch('skydive_assist.concurrent_controller.run_live') as run:
                self.assertTrue(c.live(control=True));c.media_worker.join(2)
                self.assertFalse(c.media_worker.is_alive());run.assert_called_once()
                kw=run.call_args.kwargs
                self.assertIs(kw.get('follow_up_consent',False),enabled)
                self.assertIs(kw['command_turn'].follow_up_enabled,enabled)
                self.assertIsNone(kw['task_request'])
