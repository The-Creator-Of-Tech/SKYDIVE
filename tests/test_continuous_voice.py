"""Explicit natural conversation; synthetic local PCM/ASR/Bidi/desktop boundaries.

No microphone device, Gemini account or owner desktop is accessed.
"""
import asyncio
import json
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist.command_turn import CommandTurn
from skydive_assist.hands_free import LocalWakeCapture
from skydive_assist import live_guidance as live
from skydive_assist.live_guidance import FinalVoiceCommand,LiveUserEvent
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.concurrent_controller import CONTINUOUS_CONVERSATION
from skydive_assist.session import Rejected
from tests.test_hands_free import QUIET,SPEECH,candidate
from tests.test_live_guidance import FakeSD,FakeStream,Transport
from tests import test_agent_voice_session as voice_fixture


def drain(gate):
    sent=[]
    while (event:=gate.next_wire()) is not None:
        assert gate.sent(event)
        sent.append(event)
    return sent


def new_clip(cap):
    for block in [QUIET]*40+[SPEECH]*35+[QUIET]*100:
        cap.feed(block)


class ContinuousGateTests(unittest.TestCase):
    def test_continuous_requires_explicit_distinct_mode_and_no_wake_or_followup(self):
        for options in (dict(continuous=True),dict(final_capture=True,continuous=True),
                        dict(final_capture=True,hands_free=True,follow_up=True,continuous=True)):
            with self.subTest(options=options),self.assertRaises(ValueError):
                CommandTurn(**options)
        normal=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(normal);item=cap.take_candidate()
        self.assertFalse(normal.confirm_continuous_candidate(item.revision,item.pcm))
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate);item=cap.take_candidate()
        self.assertFalse(gate.confirm_handsfree_candidate(item.revision,item.pcm,"aero"))
        self.assertFalse(gate.confirm_continuous_candidate(item.revision,SPEECH*35))  # no quiet tail
        self.assertIsNone(gate.next_wire())
        self.assertTrue(gate.confirm_continuous_candidate(item.revision,item.pcm))
        wire=drain(gate)
        self.assertEqual([wire[0].kind,wire[-1].kind],["start","end"])
        sealed=gate.take_sealed()
        self.assertIsNone(sealed.wake)
        self.assertIsNone(sealed.follow_up_intent)
        self.assertEqual(sealed.pcm,item.pcm)
        self.assertTrue(gate.complete_final(sealed,"Explain this, please"))

    def test_second_vad_turn_without_any_wake_or_hold_and_stale_first_revoked(self):
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate);first=cap.take_candidate()
        self.assertTrue(gate.confirm_continuous_candidate(first.revision,first.pcm))
        drain(gate);first_sealed=gate.take_sealed()
        self.assertTrue(gate.complete_final(first_sealed,"What is visible?"))
        new_clip(cap)
        second=cap.take_candidate()
        self.assertIsNotNone(second)
        self.assertGreater(second.revision,first.revision)
        self.assertFalse(gate.valid_final(first.revision))
        self.assertTrue(gate.confirm_continuous_candidate(second.revision,second.pcm))
        drain(gate);sealed=gate.take_sealed()
        self.assertTrue(gate.complete_final(sealed,"Aur explain karo"))
        self.assertTrue(gate.valid_final(second.revision,"Aur explain karo"))

    def test_mute_stop_silence_and_unbroken_long_speech_never_upload(self):
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=LocalWakeCapture(gate)
        for _ in range(150):cap.feed(QUIET)
        self.assertIsNone(cap.take_candidate())
        self.assertIsNone(gate.next_wire())
        cap=candidate(gate);clip=cap.take_candidate()
        self.assertTrue(gate.set_hands_free_paused(True))
        self.assertFalse(gate.confirm_continuous_candidate(clip.revision,clip.pcm))
        self.assertIsNone(gate.next_wire())
        gate.close()
        new_clip(cap)
        self.assertIsNone(cap.take_candidate())
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=LocalWakeCapture(gate)
        for block in [QUIET]*40+[SPEECH]*900+[QUIET]*150:cap.feed(block)
        self.assertIsNone(cap.take_candidate())
        self.assertIsNone(gate.next_wire())

    def test_recent_playback_does_not_become_a_conversation_command(self):
        clock=[0.]
        gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate);clip=cap.take_candidate()
        gate.confirm_continuous_candidate(clip.revision,clip.pcm)
        drain(gate);sealed=gate.take_sealed();gate.complete_final(sealed,"Hello")
        self.assertTrue(gate.reserve_playback(revision=clip.revision))
        self.assertIsNone(candidate(gate).take_candidate())
        clock[0]=1.
        second=candidate(gate).take_candidate()
        self.assertIsNotNone(second)


class ContinuousLocalWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_onset_revokes_before_first_wire_and_only_finite_clip(self):
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate)
        stop=threading.Event();events=[]
        def user_event(event):
            self.assertIsNone(gate.next_wire())
            events.append(event)
        worker=asyncio.create_task(live._local_conversation_turns(cap,gate,stop,user_event,lambda _:None))
        try:
            await asyncio.sleep(.05)
            self.assertEqual(events,[LiveUserEvent("onset")])
            wire=drain(gate)
            self.assertEqual([wire[0].kind,wire[-1].kind],["start","end"])
            self.assertIsNotNone(gate.take_sealed())
        finally:
            stop.set();await asyncio.wait_for(worker,1)

    async def test_idle_session_closes_even_if_no_candidate_or_model(self):
        clock=[0.]
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=LocalWakeCapture(gate);stop=threading.Event();events=[];status=[]
        worker=asyncio.create_task(live._local_conversation_turns(cap,gate,stop,events.append,status.append,
                                clock=lambda:clock[0],inactivity=60.))
        await asyncio.sleep(.03)
        self.assertFalse(stop.is_set())
        clock[0]=60.1
        await asyncio.wait_for(worker,1)
        self.assertTrue(stop.is_set())
        self.assertTrue(gate.closed)
        self.assertEqual(events,[LiveUserEvent("onset")])
        self.assertIn("stopped after inactivity",status[-1])
        self.assertIsNone(gate.next_wire())


class ContinuousBidiTests(unittest.TestCase):
    def test_actual_live_entry_two_natural_turns_no_wake_recognizer_or_hold(self):
        gate=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        stop=threading.Event();accepted=[];events=[]
        class ConversationStream(FakeStream):
            def start(self):
                self.started=True
                if self.kind=="input":self.feed_turn()
            def feed_turn(self):
                callback=self.kwargs["callback"]
                for block in [QUIET]*40+[SPEECH]*35+[QUIET]*100:
                    callback(block,320,None,SimpleNamespace(input_overflow=False))
        class ConversationSD(FakeSD):
            def RawInputStream(self,**kw):return ConversationStream(self,"input",**kw)
        class Socket(Transport):
            def __init__(self,stop,sd):
                super().__init__(stop,sd);self.first_boundary=False;self.second_fed=False
            async def recv(self):
                if not self.ack_sent:return await super().recv()
                while not accepted:await asyncio.sleep(.005)
                if not self.first_boundary:
                    self.first_boundary=True
                    return json.dumps({"serverContent":{"turnComplete":True}})
                if not self.second_fed:
                    self.second_fed=True
                    input_stream=next(s for s in self.sd.streams if s.kind=="input")
                    input_stream.feed_turn()
                while len(accepted)<2:await asyncio.sleep(.005)
                stop.set()
                return json.dumps({"serverContent":{"turnComplete":True}})
        sd=ConversationSD();ws=Socket(stop,sd)
        def sink(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            accepted.append(dto);return True
        recognizer=Mock(side_effect=["What is visible?","Aur explain karo"])
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch.object(
            live,"_audio_module",return_value=sd),patch.object(live,"_connect",return_value=ws),patch.object(
            live,"transcribe_command_pcm",recognizer),patch.object(live,"_load_local_wake") as wake:
            live.run_live(live.MODEL,None,stop,events.append,seconds=4,command_turn=gate,
                final_command=sink,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                continuous_consent=True,user_event=lambda _:None)
        wake.assert_not_called()
        self.assertEqual([dto.transcript for dto in accepted],["What is visible?","Aur explain karo"])
        self.assertLess(accepted[0].revision,accepted[1].revision)
        self.assertEqual(recognizer.call_count,2)
        setup=ws.sent[0]["setup"]
        self.assertNotIn("tools",setup)
        self.assertNotIn("inputAudioTranscription",setup)
        self.assertTrue(setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        self.assertIn("continuous-vad",repr(events))
        wire=[v["realtimeInput"] for v in ws.sent[1:]]
        self.assertEqual(sum("activityStart" in v for v in wire),2)
        self.assertEqual(sum("activityEnd" in v for v in wire),2)
        self.assertTrue(gate.closed)

    def test_no_consent_or_mixed_profile_rejected_before_audio_or_provider(self):
        for mode in ("no-consent","wake-model","reply-slot","legacy-frames","missing-revocation",
                     "wrong-gate","not-bool"):
            with self.subTest(mode=mode):
                gate=CommandTurn(final_capture=True,hands_free=True,continuous=mode!="wrong-gate")
                options=dict(command_turn=gate,final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,
                    final_consent=True,continuous_consent=mode!="no-consent",user_event=lambda _:None)
                if mode=="wake-model":options.update(hands_free_model="fixture",hands_free_consent=True)
                if mode=="reply-slot":options["follow_up_consent"]=True
                if mode=="legacy-frames":options["hands_free_frames_consent"]=True
                if mode=="missing-revocation":options["user_event"]=None
                if mode=="not-bool":options["continuous_consent"]=1
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch.object(
                    live,"_connect") as connect,patch.object(live,"_audio_module") as audio:
                    with self.assertRaises(Rejected):
                        live.run_live(live.MODEL,None,threading.Event(),lambda _:None,seconds=2,**options)
                connect.assert_not_called();audio.assert_not_called()


class ContinuousControllerTests(unittest.TestCase):
    def test_real_consent_dialog_one_yes_or_cancel_and_wake_alternative(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().controller()
        c._dialog_parent=Mock()
        with patch("skydive_assist.control_session_ui._default_wake_model_candidate",return_value="local-fixture"),patch(
            "skydive_assist.concurrent_controller.messagebox.askyesnocancel",return_value=True) as dialog:
            self.assertIs(c._review_agent_voice_session(c.agent_voice_binding),CONTINUOUS_CONVERSATION)
        dialog.assert_called_once()
        disclosure=dialog.call_args.args[1]
        self.assertIn("nearby voices",disclosure)
        self.assertIn("local human review",disclosure)
        self.assertIn("60 seconds",disclosure)
        with patch("skydive_assist.control_session_ui._default_wake_model_candidate",return_value="local-fixture"),patch(
            "skydive_assist.concurrent_controller.messagebox.askyesnocancel",return_value=None) as dialog:
            self.assertIsNone(c._review_agent_voice_session(c.agent_voice_binding))
        dialog.assert_called_once()
        with patch("skydive_assist.control_session_ui._default_wake_model_candidate",return_value="local-fixture"),patch(
            "skydive_assist.concurrent_controller.messagebox.askyesnocancel",side_effect=[False,True]):
            self.assertEqual(c._review_agent_voice_session(c.agent_voice_binding),"local-fixture")

    def test_visible_pause_revokes_continuous_candidate_and_optional_vision(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().controller()
        c._compose=Mock()
        gate=c.command_turn=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate);clip=cap.take_candidate()
        visual=c.agent_voice_vision=Mock()
        self.assertTrue(c.control_hands_free_pause(True))
        self.assertTrue(gate.hands_free_paused)
        self.assertFalse(gate.confirm_continuous_candidate(clip.revision,clip.pcm))
        self.assertIsNone(gate.next_wire())
        visual.close.assert_called_once()
        self.assertTrue(c.control_hands_free_pause(False))
        self.assertFalse(gate.hands_free_paused)

    def test_actual_live_entry_uses_distinct_explicit_continuous_consent(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().live_entry_controller()
        c._review_agent_voice_session.return_value=CONTINUOUS_CONVERSATION
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch(
            "skydive_assist.concurrent_controller.run_live") as provider:
            self.assertTrue(c.live())
            c.media_worker.join(2)
        args=provider.call_args.kwargs
        self.assertTrue(args["continuous_consent"])
        self.assertTrue(args["command_turn"].continuous)
        self.assertTrue(args["command_turn"].hands_free)
        self.assertNotIn("hands_free_model",args)
        self.assertNotIn("hands_free_consent",args)
        self.assertIsNone(args["task_request"])
        self.assertTrue(callable(args["user_event"]))
        c._choose_live_mode.assert_not_called()

    def test_continuous_ambient_task_cannot_enter_preapproved_control_scope(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().controller()
        gate=c.command_turn=CommandTurn(final_capture=True,hands_free=True,continuous=True)
        cap=candidate(gate);clip=cap.take_candidate()
        gate.confirm_continuous_candidate(clip.revision,clip.pcm)
        drain(gate);sealed=gate.take_sealed()
        gate.complete_final(sealed,"Open the visible section")
        dto=FinalVoiceCommand(clip.revision,"Open the visible section")
        c.control_session=object()
        self.assertFalse(c._on_final_command(c.media_lease,dto))
        self.assertTrue(c.media_events.empty())
        c.control_session=None
        self.assertTrue(c._on_final_command(c.media_lease,dto))
        lease,kind,value=c.media_events.get_nowait()
        self.assertEqual(kind,"agent_voice_final")
        c.agent_voice_pending=(lease,*value)
        panel.ask.return_value=False  # exact local user refuses native task
        voice_fixture.TalkAndActDispatchTests().route(c,"desktop_task")
        c._review_agent_voice_route()
        panel.ask.assert_called_once()
        panel.question.set.assert_called_once_with(dto.transcript)
        self.assertIsNone(c.agent_voice_receipt_ticket)
        # Only classifier worker was admitted; no native scope or worker.
        self.assertEqual(c._start.call_count,1)
        self.assertEqual(c._start.call_args.args[0],"voice-intent")


if __name__=="__main__":
    unittest.main()
