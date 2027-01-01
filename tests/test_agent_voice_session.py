"""Talk & Act controller integration; synthetic audio/provider and UI boundaries.

Uses actual sealed-turn revision/lease and actual controller dispatch. Native
desktop, microphone hardware and Gemini access are intentionally not exercised.
"""
import asyncio
import base64
import json
import threading
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist.agent_voice_intent import classify_voice_intent, VoiceIntent, VoiceTaskContext, voice_context_fields
from skydive_assist.conversation_receipt import ConversationReceipt
from skydive_assist.command_turn import CommandTurn
from skydive_assist.live_guidance import FinalVoiceCommand, LiveUserEvent
from skydive_assist.session import Rejected
from tests import test_concurrent_controller as concurrent_fixture
from tests.test_final_voice_command import seal


def response(route):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps({"route":route})}]}}]}


class VoiceRouteTests(unittest.TestCase):
    def test_same_exact_utterance_and_context_no_native_scope(self):
        transport=Mock(return_value=response("desktop_task"))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True):
            actual=classify_voice_intent("Nahi, doosra tab kholo", context=("Open the first tab",),
                remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertEqual(actual,VoiceIntent("desktop_task"))
        request=json.loads(transport.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(request,{"current_utterance":"Nahi, doosra tab kholo",
                                  "previous_addressed_utterances":["Open the first tab"]})
        self.assertEqual(set(request),{"current_utterance","previous_addressed_utterances"})

    def test_reject_malformed_duplicate_and_extra_model_action(self):
        bad=[
            '{"route":"desktop_task","objective":"launch arbitrary app"}',
            '{"route":"conversation","route":"desktop_task"}',
            '{"route":"anything"}',
            '{"route":["desktop_task"]}',
            'not json',
        ]
        for value in bad:
            with self.subTest(value=value):
                result=response("desktop_task")
                result["candidates"][0]["content"]["parts"][0]["text"]=value
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True):
                    with self.assertRaises(Rejected):
                        classify_voice_intent("Explain this",remote_consent=True,guard_ok=lambda:True,
                                              transport=Mock(return_value=result))

    def test_revoke_before_send_or_after_response(self):
        transport=Mock(return_value=response("desktop_task"))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True):
            with self.assertRaises(Rejected):
                classify_voice_intent("Open the next tab",remote_consent=False,guard_ok=lambda:True,transport=transport)
            transport.assert_not_called()
            current=[True]
            def cancelled(*args):
                current[0]=False
                return response("desktop_task")
            with self.assertRaises(Rejected):
                classify_voice_intent("Open the next tab",remote_consent=True,guard_ok=lambda:current[0],transport=cancelled)


class ProviderReplyTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlapping_unidentified_provider_audio_never_relabelled(self):
        from skydive_assist import live_guidance as live
        gate=CommandTurn(final_capture=True)
        first=seal(gate)
        progress=live._Progress()
        self.assertTrue(progress.provider_reply.start(first))
        second=seal(gate)
        self.assertFalse(progress.provider_reply.start(second))
        stop=threading.Event()
        pcm=b"\x02\x03"*240
        audio=live._Audio(None,stop,command_turn=gate)
        encoded={"serverContent":{"modelTurn":{"parts":[{"inlineData":{
            "mimeType":"audio/pcm;rate=24000","data":base64.b64encode(pcm).decode("ascii")}}]}}}
        terminal={"serverContent":{"turnComplete":True}}
        class Socket:
            def __init__(self):self.index=0
            async def recv(inner):
                index=inner.index
                inner.index+=1
                if index in (0,2):
                    return json.dumps(encoded)
                if index in (1,3):
                    self.assertEqual(bytes(audio.output),b"")
                    return json.dumps(terminal)
                if index==4:
                    third=seal(gate)
                    self.assertTrue(progress.provider_reply.start(third))
                    return json.dumps(encoded)
                self.assertEqual(bytes(audio.output),pcm)
                stop.set()
                return json.dumps({})
        await asyncio.wait_for(live._speaker(Socket(),audio,stop,lambda _m:None,progress,
                                              command_turn=gate),1)

    async def test_previous_revision_blocks_delayed_audio_without_new_provider_start(self):
        from skydive_assist import live_guidance as live
        gate=CommandTurn(final_capture=True)
        first=seal(gate)
        progress=live._Progress()
        progress.provider_reply.start(first)
        seal(gate)
        audio=live._Audio(None,threading.Event(),command_turn=gate)
        self.assertFalse(audio.enqueue(b"\x02\x03"*240,expected_revision=progress.provider_reply.current()))
        self.assertEqual(bytes(audio.output),b"")


class ContextualPlannerTests(unittest.TestCase):
    def test_prior_receipt_is_separate_actual_planner_field_and_new_goal_stays_exact(self):
        from skydive_assist.agent_session import AgentSession,PolicyBroker
        from skydive_assist.agent_runner import run_agent
        from skydive_assist.agent_planner import plan_step
        from tests import test_agent_session as fixture
        from tests import test_agent_plan as plan_fixture
        target=fixture.TestNative(time.monotonic)
        current="Expand that same section now"
        prior=VoiceTaskContext("Find the section", "failed", ConversationReceipt(1,"scroll",False))
        broker=PolicyBroker(AgentSession(target.identity,current,1,time.monotonic()),target,guard_ok=lambda:True)
        prompts=[]
        def transport(url,payload,key):
            detail=json.loads(payload["contents"][0]["parts"][0]["text"])
            prompts.append(detail)
            return plan_fixture.answer([plan_fixture.stage("selected","expand","tree-item")],"expand",fixture.EID)
        review=Mock(return_value=True)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True):
            result=run_agent(broker,target.observe(),Mock(),planner=lambda *a,**kw:plan_step(*a,transport=transport,**kw),
                structured_plan=True,plan_review=review,voice_context=prior)
        self.assertFalse(result)  # verified step is not unverified whole objective
        self.assertEqual([a.kind for a in target.executed],["expand"])
        self.assertEqual(prompts[0]["user_objective"],current)
        self.assertEqual(prompts[0]["prior_approved_voice_task"],voice_context_fields(prior))
        self.assertNotIn("Find the section",prompts[0]["user_objective"])

    def test_context_cannot_override_current_negative_or_scope(self):
        from skydive_assist.agent_session import AgentSession,PolicyBroker
        from skydive_assist.agent_runner import run_agent
        from tests import test_agent_session as fixture
        prior=VoiceTaskContext("Expand the section","failed",ConversationReceipt(1,"scroll",False))
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Do not expand it",1,time.monotonic()),
                            target,guard_ok=lambda:True)
        planner=Mock()
        with self.assertRaises(Rejected):
            run_agent(broker,target.observe(),Mock(),planner=planner,structured_plan=True,
                      plan_review=lambda *_:True,voice_context=prior)
        planner.assert_not_called()
        self.assertFalse(target.executed)

    def test_agent_panel_consent_displays_prior_separately_and_late_yes_declined(self):
        from tests import test_agent_panel as panel_fixture
        panel=panel_fixture.AgentPanelTests().panel()
        panel.question.get.return_value="Open that section instead"
        context=VoiceTaskContext("Find the second section","failed",ConversationReceipt(1,"scroll",False))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch(
            "skydive_assist.agent_panel.messagebox.askyesno",return_value=False) as review:
            self.assertFalse(panel.ask(expected_voice_revision=0,voice_context=context))
        message=review.call_args.args[1]
        self.assertIn("User goal: Open that section instead",message)
        self.assertIn("Historical prior approved user objective (not new authority): Find the second section",message)
        self.assertIn("independently verified overall goal: False",message)
        panel.controller._start.assert_not_called()
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch(
            "skydive_assist.agent_panel.messagebox.askyesno") as review:
            self.assertFalse(panel.ask(voice_context=context))
        review.assert_not_called()

    def test_malformed_context_disallows_model_authorization(self):
        for value in (VoiceTaskContext("Previous","completed",ConversationReceipt(1,"scroll",False)),
                      VoiceTaskContext("Previous","pending",ConversationReceipt(1,"scroll",False)),
                      VoiceTaskContext("Previous","failed",None)):
            with self.subTest(value=value),self.assertRaises(Rejected):
                voice_context_fields(value)


class TalkAndActDispatchTests(unittest.TestCase):
    def controller(self):
        c=concurrent_fixture.ConcurrentControllerTests().controller()
        c.coordinator.finish(c.action_lease)
        c.control_session=None
        identity=SimpleNamespace(hwnd=12,pid=34,creation_time=56,label="Fixture window")
        target=SimpleNamespace(identity=identity)
        observation=SimpleNamespace(identity=identity,captured_at=time.monotonic())
        panel=SimpleNamespace(closed=False,target=target,frame=observation,pinned=(),question=Mock(),ask=Mock(return_value=True))
        c.agent_panel=panel
        c.agent_voice_binding=c._agent_voice_selection()
        self.assertIsNotNone(c.agent_voice_binding)
        c.agent_voice_pending=None
        c.agent_voice_route=None
        c.agent_voice_context=()
        c.agent_voice_seen=-1
        c.agent_voice_reviewing=False
        c.agent_voice_history=None
        c.agent_voice_receipt_ticket=None
        c.agent_voice_deadline=time.monotonic()+60.
        c._remember=Mock()
        c.command_turn=CommandTurn(final_capture=True)
        c._start=Mock()
        c._start.side_effect=lambda kind,work,*args,**kw: work(c.cancel.__class__(),c.generation) is False
        return c,panel

    def queue_turn(self,c,text):
        revision=seal(c.command_turn)
        sealed=c.command_turn.take_sealed()
        self.assertTrue(c.command_turn.complete_final(sealed,text))
        dto=FinalVoiceCommand(revision,text)
        self.assertTrue(c._on_final_command(c.media_lease,dto))
        lease,kind,value=c.media_events.get_nowait()
        self.assertEqual(kind,"agent_voice_final")
        c.agent_voice_pending=(lease,*value)
        return dto

    def route(self,c,route):
        with patch("skydive_assist.agent_voice_intent.classify_voice_intent",return_value=VoiceIntent(route)) as classify:
            c._dispatch_agent_voice()
        lease,kind,value=c.media_events.get_nowait()
        self.assertEqual(kind,"agent_voice_route")
        c.agent_voice_route=value
        return classify

    def test_real_sealed_command_to_existing_agent_ask_exact_text(self):
        c,panel=self.controller()
        dto=self.queue_turn(c,"Doosra visible tab kholo")
        classify=self.route(c,"desktop_task")
        classify.assert_called_once()
        self.assertEqual(classify.call_args.args[0],dto.transcript)
        c._review_agent_voice_route()
        panel.question.set.assert_called_once_with(dto.transcript)
        panel.ask.assert_called_once()
        guard=panel.ask.call_args.kwargs["consent_guard"]
        self.assertTrue(guard())
        self.assertEqual(panel.ask.call_args.kwargs["expected_voice_revision"],c.voice_revision)
        self.assertFalse(c._on_final_command(c.media_lease,dto))  # not replayed

    def test_contextual_followup_preserves_exact_new_goal_and_verified_history(self):
        c,panel=self.controller()
        first=self.queue_turn(c,"Expand the left section")
        self.route(c,"desktop_task")
        c._review_agent_voice_route()
        history=c._agent_voice_prior(c.agent_voice_binding)
        self.assertEqual(history,VoiceTaskContext(first.transcript,"pending"))
        ticket=c.agent_voice_receipt_ticket
        receipt=ConversationReceipt(1,"expand",False)
        self.assertTrue(c._accept_agent_voice_result((ticket,"failed",receipt)))
        prior=c._agent_voice_prior(c.agent_voice_binding)
        self.assertEqual(prior,VoiceTaskContext(first.transcript,"failed",receipt))
        self.assertIn("Overall requested goal not independently verified",c._display.call_args.args[1])
        panel.ask.reset_mock();panel.question.set.reset_mock()
        second=self.queue_turn(c,"Ab uske neeche wala tab select karo")
        classifier=self.route(c,"desktop_task")
        self.assertIs(classifier.call_args.kwargs["prior_task"],prior)
        c._review_agent_voice_route()
        panel.question.set.assert_called_once_with(second.transcript)
        self.assertIs(panel.ask.call_args.kwargs["voice_context"],prior)
        self.assertEqual(c._agent_voice_prior(c.agent_voice_binding),VoiceTaskContext(second.transcript,"pending"))
        self.assertFalse(c._accept_agent_voice_result((ticket,"failed",receipt)))  # stale old result cannot overwrite
        self.assertEqual(c._agent_voice_prior(c.agent_voice_binding).objective,second.transcript)

    def test_actual_start_wrapper_only_surfaces_typed_worker_receipt(self):
        from skydive_assist.agent_runner import AgentRunResult
        for mode in ("complete","partial","bare-bool","cancelled"):
            with self.subTest(mode=mode):
                c,panel=self.controller()
                first=self.queue_turn(c,"Inspect the visible section")
                self.route(c,"desktop_task")
                c.closing=False;c.media_target=None;c._revoke_screen=Mock()
                del c._start  # actual concurrent _start/coordinator, only base thread boundary mocked
                actual=ConversationReceipt(1,"scroll",mode=="complete")
                def worker(cancel,generation):
                    if mode=="cancelled":
                        cancel.set()
                    return True if mode=="bare-bool" else AgentRunResult(mode=="complete",actual)
                def ask(**options):
                    self.assertTrue(options["consent_guard"]())
                    return c._start("general-agent",worker,"acting","fixture","local")
                panel.ask.side_effect=ask
                def boundary(_self,kind,fn,phase,message,privacy,**kwargs):
                    fn(c.action_lease.cancel,c.generation)
                    return True
                with patch("skydive_assist.desktop_app.DesktopController._start",boundary):
                    c._review_agent_voice_route()
                if mode=="cancelled":
                    self.assertTrue(c.media_events.empty())
                    continue
                lease,kind,entry=c.media_events.get_nowait()
                self.assertEqual(kind,"agent_voice_result")
                self.assertTrue(c._accept_agent_voice_result(entry))
                context=c._agent_voice_prior(c.agent_voice_binding)
                if mode=="bare-bool":
                    self.assertEqual(context,VoiceTaskContext(first.transcript,"unverified"))
                else:
                    self.assertEqual(context.receipt,actual)
                    self.assertEqual(context.status,"completed" if mode=="complete" else "failed")

    def test_receipt_never_speaks_or_records_fake_completion(self):
        from skydive_assist.local_receipt_speech import ReceiptSpeechStatus as S
        from skydive_assist.live_guidance import _receipt_current
        c,panel=self.controller()
        c.local_receipt_lock=threading.RLock()
        c.local_receipt_muted=False
        c.local_receipt_last_revision=-1
        c.local_receipt_active=None
        c.local_receipt_pending=None
        c.agent_voice_deadline=time.monotonic()+60.
        dto=self.queue_turn(c,"Inspect that tab")
        self.route(c,"desktop_task");c._review_agent_voice_route()
        ticket=c.agent_voice_receipt_ticket
        receipt=ConversationReceipt(1,"select",False)
        self.assertTrue(c._accept_agent_voice_result((ticket,"completed",receipt)))  # inconsistent actual proof
        self.assertIsNone(c.local_receipt_pending)
        self.assertEqual(c._agent_voice_prior(c.agent_voice_binding).status,"unverified")
        self.assertFalse(c._accept_agent_voice_result((ticket,"failed",receipt)))  # duplicate rejected
        c._on_user_event(c.media_lease,LiveUserEvent("onset"))
        dto=self.queue_turn(c,"Select that tab now")
        self.route(c,"desktop_task");c._review_agent_voice_route()
        ticket=c.agent_voice_receipt_ticket
        self.assertTrue(c._accept_agent_voice_result((ticket,"failed",receipt)))
        request=c._take_agent_voice_receipt(c.media_lease,c.agent_voice_binding,c.command_turn)
        self.assertEqual(request.status,S.VERIFIED_STEPS)
        self.assertTrue(_receipt_current(request,c.command_turn,c.media_lease.cancel))
        c._on_user_event(c.media_lease,LiveUserEvent("onset"))
        self.assertTrue(request.cancel.is_set())

    def test_conversation_no_desktop_action(self):
        c,panel=self.controller()
        self.queue_turn(c,"Explain why plants need sunlight")
        self.route(c,"conversation")
        c._review_agent_voice_route()
        panel.ask.assert_not_called()
        self.assertEqual(c.agent_voice_context,("Explain why plants need sunlight",))

    def test_stale_new_speech_cannot_dispatch(self):
        c,panel=self.controller()
        self.queue_turn(c,"Open that tab")
        self.route(c,"desktop_task")
        stale=c.agent_voice_route
        c._on_user_event(c.media_lease,LiveUserEvent("onset"))
        c.agent_voice_route=stale  # emulate late queued delivery
        c._review_agent_voice_route()
        panel.ask.assert_not_called()

    def test_stale_scope_and_media_stop_block_review(self):
        for mode in ("different app","stale frame","media cancelled"):
            with self.subTest(mode=mode):
                c,panel=self.controller()
                self.queue_turn(c,"Open that tab")
                self.route(c,"desktop_task")
                if mode=="different app":
                    panel.target=SimpleNamespace(identity=SimpleNamespace(hwnd=99,pid=34,creation_time=56,label="Other"))
                    panel.frame=SimpleNamespace(identity=panel.target.identity,captured_at=time.monotonic())
                elif mode=="stale frame":
                    panel.frame.captured_at-=60
                else:
                    c.coordinator.cancel_media()
                c._review_agent_voice_route()
                panel.ask.assert_not_called()

    def live_entry_controller(self):
        c,panel=self.controller()
        c.coordinator.finish(c.media_lease)
        c.agent_voice_binding=None
        c._media_busy=Mock(return_value=False)
        c.kind=None
        c.preview_frame=None
        c.control_choices=None
        c.live_session_number=0
        c._review_agent_voice_session=Mock(return_value="")
        c._choose_live_mode=Mock()
        c._remember=Mock()
        c._compose=Mock()
        c.show_panel=Mock()
        c._show_error=Mock()
        return c,panel

    def test_live_button_starts_same_addressed_session_without_legacy_task_lane(self):
        for wake in ("","fixture-local-wake"):
            with self.subTest(wake=wake):
                c,panel=self.live_entry_controller()
                c._review_agent_voice_session.return_value=wake
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True), patch(
                    "skydive_assist.concurrent_controller.run_live") as live:
                    self.assertTrue(c.live())
                    c.media_worker.join(2)
                    self.assertFalse(c.media_worker.is_alive())
                c._choose_live_mode.assert_not_called()
                c._review_agent_voice_session.assert_called_once()
                self.assertIsNone(live.call_args.args[1])  # no automatic screen capture
                args=live.call_args.kwargs
                self.assertTrue(args["command_turn"].final_capture)
                self.assertEqual(args["command_turn"].hands_free,bool(wake))
                self.assertTrue(args["final_consent"])
                self.assertTrue(callable(args["final_command"]))
                self.assertIsNone(args["task_request"])
                self.assertIsNone(args["task_outcome"])
                self.assertIsNone(args["frame_source"])
                self.assertEqual(args.get("hands_free_model"),wake or None)
                self.assertIsNone(c.agent_voice_binding)  # media exit revokes
                panel.ask.assert_not_called()

    def test_panel_start_talk_and_act_uses_real_continuous_entry(self):
        from skydive_assist.agent_panel import AgentPanel
        from skydive_assist.concurrent_controller import CONTINUOUS_CONVERSATION
        c,panel=self.live_entry_controller()
        panel.controller=c
        c._review_agent_voice_session.return_value=CONTINUOUS_CONVERSATION
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True), patch(
            "skydive_assist.concurrent_controller.run_live") as live:
            self.assertTrue(AgentPanel.start_talk_and_act(panel))
            c.media_worker.join(2)
        self.assertTrue(live.call_args.kwargs["continuous_consent"])
        self.assertTrue(live.call_args.kwargs["command_turn"].continuous)
        c._choose_live_mode.assert_not_called()
        panel.ask.assert_not_called()

    def test_panel_entry_never_falls_back_or_cancels_existing_session(self):
        from skydive_assist.agent_panel import AgentPanel
        for scenario in ("stale", "missing", "different panel", "already live", "no key"):
            with self.subTest(scenario=scenario):
                c,panel=self.live_entry_controller()
                panel.controller=c
                if scenario=="stale":
                    panel.frame.captured_at-=60
                elif scenario=="missing":
                    panel.frame=None
                elif scenario=="different panel":
                    c.agent_panel=None
                elif scenario=="already live":
                    c._media_busy.return_value=True
                env={} if scenario=="no key" else {"GEMINI_API_KEY":"synthetic-test-key"}
                with patch.dict(os.environ,env,clear=True), patch(
                    "skydive_assist.concurrent_controller.run_live") as live:
                    self.assertFalse(AgentPanel.start_talk_and_act(panel))
                live.assert_not_called()
                c._choose_live_mode.assert_not_called()
                c._review_agent_voice_session.assert_not_called()
                c._show_error.assert_called_once()
                self.assertFalse(c.stop_requested)

    def test_declined_unified_consent_never_runs_provider(self):
        c,panel=self.live_entry_controller()
        c._review_agent_voice_session.return_value=None
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True), patch(
            "skydive_assist.concurrent_controller.run_live") as live:
            self.assertFalse(c.live())
        live.assert_not_called()
        c._choose_live_mode.assert_not_called()

    def test_addressed_exact_stop_is_local_revocation_not_model_route(self):
        for text in ("Stop","Bas karo"):
            with self.subTest(text=text):
                c,panel=self.controller()
                revision=seal(c.command_turn)
                sealed=c.command_turn.take_sealed()
                self.assertTrue(c.command_turn.complete_final(sealed,text))
                c.emergency_stop=Mock(side_effect=lambda:c.coordinator.stop_all())
                self.assertTrue(c._on_final_command(c.media_lease,FinalVoiceCommand(revision,text)))
                c.emergency_stop.assert_called_once()
                self.assertTrue(c.media_lease.cancel.is_set())
                self.assertTrue(c.media_events.empty())
                panel.ask.assert_not_called()

    def test_no_final_turn_or_wakefree_never_dispatch(self):
        c,panel=self.controller()
        self.assertFalse(c._on_final_command(c.media_lease,FinalVoiceCommand(1,"Anything")))
        revision=seal(c.command_turn);sealed=c.command_turn.take_sealed()
        self.assertTrue(c.command_turn.complete_final(sealed,"Click"))
        self.assertFalse(c._on_final_command(c.media_lease,FinalVoiceCommand(revision,"Click",True,"what is visible")))
        panel.ask.assert_not_called()


if __name__=="__main__":
    unittest.main()
