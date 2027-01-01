"""Scoped Talk & Act visual pipeline tests, synthetic native/transport boundaries.

Exercises actual gate/controller/Bidi serialization. No real Windows screen,
Gemini account, microphone hardware or user documents are accessed.
"""
import asyncio
import base64
import json
import os
import threading
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist import agent_voice_vision as vision_module
from skydive_assist import live_guidance as live
from skydive_assist.agent_session import NextAction,PolicyBroker,AgentSession
from skydive_assist.command_turn import CommandTurn
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.session import Rejected
from tests import test_agent_session as fixture
from tests import test_agent_voice_session as voice_fixture
from tests.test_final_voice_command import CHUNK
from tests.test_live_guidance import FakeSD,FakeStream,Transport
from tests.test_agent_session import SID


class NativeFixture(fixture.TestNative):
    def __init__(self,clock,foreground):
        super().__init__(clock)
        self.foreground=foreground
        self._closed=False
        self._last=None
        self.privacy_rejected=False
        self.capture_count=0

    def _foreground(self):
        if self._closed or self.privacy_rejected or self.foreground()!=self.identity.hwnd:
            raise Rejected("Fixture privacy/foreground changed.")
        return self.identity.hwnd

    def observe(self):
        self._foreground()
        self.capture_count+=1
        self._last=super().observe()
        self._foreground()
        return self._last


class ScopedVisionGateTests(unittest.TestCase):
    def make(self):
        self.clock=fixture.Clock()
        self.foreground=fixture.IDENTITY.hwnd
        self.lease_ok=True
        self.selection_ok=True
        self.marker=("idle",1)
        target=NativeFixture(self.clock,lambda:self.foreground)
        reviewed=target.observe()
        p=patch.object(vision_module,"AgentNativeTarget",NativeFixture);p.start();self.addCleanup(p.stop)
        gate=vision_module.AgentVoiceVision(((target,reviewed),),authorized=True,
            lease_current=lambda:self.lease_ok,selection_current=lambda:self.selection_ok,
            marker=lambda:self.marker,foreground=lambda:self.foreground,clock=self.clock)
        return gate,target

    def test_one_use_exact_approved_foreground_and_actual_sent_indicator(self):
        gate,target=self.make()
        self.assertFalse(gate.sharing)
        frame=gate.capture()
        self.assertIs(frame,target._last.png)
        self.assertFalse(gate.sharing)
        self.assertTrue(gate.consume(frame))
        self.assertFalse(gate.sharing)  # dispatch proof alone is not send success
        self.assertTrue(gate.note_sent())
        self.assertTrue(gate.sharing)
        self.assertTrue(gate.context_available)
        self.assertFalse(gate.consume(frame))
        self.foreground=999
        self.assertFalse(gate.sharing)
        self.assertFalse(gate.context_available)
        self.clock.now+=2
        before=target.capture_count
        self.assertIsNone(gate.capture())  # no unapproved window capture
        self.assertEqual(target.capture_count,before)
        self.foreground=target.identity.hwnd
        self.assertIsNotNone(gate.capture())

    def test_task_uses_only_existing_broker_observation_no_idle_capture(self):
        gate,target=self.make()
        self.marker=("task",2)
        before=target.capture_count
        self.assertIsNone(gate.capture())
        self.assertEqual(target.capture_count,before)
        # Actual local PolicyBroker independently observes and verifies a
        # legitimate scroll against the fixture native boundary.
        broker=PolicyBroker(AgentSession(target.identity,"Scroll down",1,self.clock()),
                            target,guard_ok=lambda:True,clock=self.clock)
        obs=broker.observe()
        receipt=broker.step(NextAction("scroll",SID,"down",1,"scroll_changed"),obs)
        self.assertTrue(receipt.verified)
        actual=receipt.observation
        self.assertTrue(gate.offer_task(actual,self.marker))
        before=target.capture_count
        self.clock.now+=1
        png=gate.capture()
        self.assertIs(png,actual.png)
        self.assertEqual(target.capture_count,before)
        self.assertTrue(gate.consume(png))
        self.assertTrue(gate.note_sent())
        self.clock.now+=1
        self.assertIsNone(gate.capture())
        self.assertEqual(target.capture_count,before)

    def test_stale_task_or_replaced_native_observation_is_dropped(self):
        gate,target=self.make()
        self.marker=("task",4)
        first=target.observe()
        self.assertTrue(gate.offer_task(first,self.marker))
        target.observe()  # broker state advanced before transfer
        self.assertIsNone(gate.capture())
        self.clock.now+=1
        current=target.observe()
        self.assertTrue(gate.offer_task(current,self.marker))
        self.marker=("task",5)
        before=target.capture_count
        self.assertIsNone(gate.capture())
        self.assertEqual(target.capture_count,before)

    def test_correction_or_focus_race_invalidates_idle_capture_and_ticket(self):
        gate,target=self.make()
        def during_capture(_):
            self.marker=("idle",2)
            gate.invalidate()
        target.before_observe=during_capture
        self.assertIsNone(gate.capture())
        self.clock.now+=1
        target.before_observe=None
        latest=gate.capture()
        self.assertIsNotNone(latest)
        self.marker=("idle",3)
        self.assertFalse(gate.consume(latest))
        self.clock.now+=1
        latest=gate.capture()
        self.foreground=999
        self.assertFalse(gate.consume(latest))

    def test_broker_replaces_observation_during_final_metadata_check(self):
        gate,target=self.make()
        frame=gate.capture()
        original=target._foreground
        def changed():
            result=original()
            target._last=None  # actual broker starts re-observation/dispatch
            return result
        target._foreground=changed
        self.assertFalse(gate.consume(frame))
        self.assertFalse(gate.sharing)

    def test_same_bytes_different_object_or_expired_image_rejected(self):
        gate,target=self.make()
        frame=gate.capture()
        copy=bytes(bytearray(frame))
        self.assertEqual(copy,frame)
        self.assertIsNot(copy,frame)
        self.assertFalse(gate.consume(copy))
        self.clock.now+=2
        frame=gate.capture()
        self.clock.now+=vision_module.MAX_FRAME_AGE+.01
        self.assertFalse(gate.consume(frame))

    def test_stop_during_idle_native_capture_keeps_admission_locked(self):
        gate,target=self.make()
        entered=threading.Event();release=threading.Event();out=[]
        def block(_):
            entered.set()
            if not release.wait(2):
                raise Rejected("fixture timeout")
        target.before_observe=block
        worker=threading.Thread(target=lambda:out.append(gate.capture()),daemon=True)
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            gate.close()
            self.assertFalse(gate.try_begin_action())  # closed scope does not free in-flight native capture
            self.assertFalse(gate.sharing)
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(out,[None])
        self.assertTrue(gate.try_begin_action())
        gate.end_action_start()

    def test_action_admission_prevents_new_idle_observe_before_lease_marker(self):
        gate,target=self.make()
        before=target.capture_count
        self.assertTrue(gate.try_begin_action())
        try:
            self.assertIsNone(gate.capture())
            self.assertEqual(target.capture_count,before)
            self.marker=("task",2)
        finally:
            gate.end_action_start()
        self.assertIsNone(gate.capture())  # task lane owns existing observation, no idle source
        self.assertEqual(target.capture_count,before)

    def test_stop_selection_change_and_privacy_failure_permanently_close(self):
        for reason in ("lease","selection","privacy","deadline"):
            with self.subTest(reason=reason):
                gate,target=self.make()
                frame=gate.capture()
                if reason=="lease":self.lease_ok=False
                elif reason=="selection":self.selection_ok=False
                elif reason=="privacy":target.privacy_rejected=True
                else:self.clock.now+=121
                self.assertFalse(gate.consume(frame))
                self.assertFalse(gate.active)
                self.lease_ok=True;self.selection_ok=True;target.privacy_rejected=False
                self.assertIsNone(gate.capture())

    def test_consent_literal_or_forged_observation_denied(self):
        gate,target=self.make()
        pairs=((target,target._last),)
        options=dict(lease_current=lambda:True,selection_current=lambda:True,
                     marker=lambda:("idle",1),foreground=lambda:self.foreground,clock=self.clock)
        with self.assertRaises(Rejected):
            vision_module.AgentVoiceVision(pairs,authorized=False,**options)
        with self.assertRaises(Rejected):
            vision_module.AgentVoiceVision(((object(),target._last),),authorized=True,**options)
        with self.assertRaises(Rejected):
            vision_module.AgentVoiceVision(((target,replace(target._last,png=b"not-a-png")),),authorized=True,**options)


class ScopedVisionBidiTests(unittest.TestCase):
    def test_opted_in_hold_audio_and_scoped_image_use_same_websocket(self):
        gate=CommandTurn(final_capture=True)
        stop=threading.Event();accepted=[];events=[]
        target=NativeFixture(time.monotonic,lambda:fixture.IDENTITY.hwnd)
        with patch.object(vision_module,"AgentNativeTarget",NativeFixture):
            visual=vision_module.AgentVoiceVision(((target,target.observe()),),authorized=True,
                lease_current=lambda:not stop.is_set(),selection_current=lambda:True,
                marker=lambda:("idle",gate.handsfree_capture_marker[0]),foreground=lambda:fixture.IDENTITY.hwnd)
        class HeldStream(FakeStream):
            def start(self):
                self.started=True
                if self.kind=="input":
                    callback=self.kwargs["callback"]
                    rev=gate.press()
                    for _ in range(25):callback(CHUNK,320,None,SimpleNamespace(input_overflow=False))
                    gate.release(rev)
        class HeldSD(FakeSD):
            def RawInputStream(self,**kw):return HeldStream(self,"input",**kw)
        class Socket(Transport):
            async def recv(self):
                if not self.ack_sent:return await super().recv()
                while not accepted or not any("video" in v.get("realtimeInput",{}) for v in self.sent):
                    await asyncio.sleep(.005)
                stop.set()
                return json.dumps({"serverContent":{"turnComplete":True}})
        sd=HeldSD();ws=Socket(stop,sd)
        def sink(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            accepted.append(dto);return True
        def status(msg):
            events.append(msg)
            if "approved selected-app frame sent." in msg:visual.note_sent()
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch.object(
            live,"_audio_module",return_value=sd),patch.object(live,"_connect",return_value=ws),patch.object(
            live,"transcribe_command_pcm",return_value="What is visible?"):
            live.run_live(live.MODEL,None,stop,status,seconds=3,command_turn=gate,final_command=sink,
                command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,user_event=lambda _:None,
                frame_source=visual.capture,screen_guard=visual.consume,
                allow_paused_frames=True,agent_voice_frames_consent=True)
        setup=ws.sent[0]["setup"]
        self.assertNotIn("tools",setup)
        self.assertTrue(setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        self.assertEqual(setup["realtimeInputConfig"]["turnCoverage"],"TURN_INCLUDES_AUDIO_ACTIVITY_AND_ALL_VIDEO")
        wire=[v["realtimeInput"] for v in ws.sent[1:]]
        self.assertTrue(any("audio" in v for v in wire))
        video=[v["video"] for v in wire if "video" in v]
        self.assertEqual(len(video),1)
        self.assertEqual(video[0]["mimeType"],"image/png")
        self.assertEqual(base64.b64decode(video[0]["data"]),fixture.PNG)
        self.assertEqual(len(accepted),1)
        self.assertTrue(gate.closed)
        self.assertTrue(any("approved selected-app frame sent" in m for m in events))

    def test_missing_consent_and_guard_fail_before_api_or_mic(self):
        for mode in ("absent","no-guard","double","initial"):
            with self.subTest(mode=mode):
                gate=CommandTurn(final_capture=True)
                options=dict(frame_source=lambda:fixture.PNG,screen_guard=lambda _:True,
                    allow_paused_frames=True,agent_voice_frames_consent=mode!="absent",
                    hands_free_frames_consent=mode=="double",command_turn=gate,
                    final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True)
                if mode=="no-guard":options["screen_guard"]=None
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch.object(
                    live,"_connect") as connect,patch.object(live,"_audio_module") as audio:
                    with self.assertRaises(Rejected):
                        live.run_live(live.MODEL,fixture.PNG if mode=="initial" else None,
                            threading.Event(),lambda _:None,seconds=2,**options)
                connect.assert_not_called()
                audio.assert_not_called()


class ScopedVisionControllerTests(unittest.TestCase):
    def test_actual_live_button_explicit_visual_opt_in_or_voice_only(self):
        for opt in (False,True):
            with self.subTest(opt=opt):
                c,panel=voice_fixture.TalkAndActDispatchTests().live_entry_controller()
                target=NativeFixture(time.monotonic,lambda:fixture.IDENTITY.hwnd)
                panel.target=target;panel.frame=target.observe()
                c._review_agent_voice_visual=Mock(return_value=opt)
                with patch("skydive_assist.agent_native.AgentNativeTarget",NativeFixture),patch.object(
                    vision_module,"AgentNativeTarget",NativeFixture),patch.dict(
                    os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch(
                    "skydive_assist.concurrent_controller.run_live") as provider:
                    self.assertTrue(c.live())
                    c.media_worker.join(2)
                c._review_agent_voice_visual.assert_called_once()
                args=provider.call_args.kwargs
                self.assertEqual(args.get("agent_voice_frames_consent",False),opt)
                self.assertEqual(args["seconds"],120 if opt else 300)
                self.assertEqual(callable(args["frame_source"]),opt)
                self.assertEqual(callable(args["screen_guard"]),opt)
                self.assertIsNone(args["task_request"])  # no model task authority
                self.assertIsNone(c.agent_voice_vision)

    def test_actual_controller_lease_start_denied_while_idle_capture_in_flight(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().controller()
        del c._start  # exercise actual concurrent controller, not mock
        c.closing=False;c.media_target=None;c._revoke_screen=Mock()
        target=NativeFixture(time.monotonic,lambda:fixture.IDENTITY.hwnd)
        marker=[("idle",1)]
        with patch.object(vision_module,"AgentNativeTarget",NativeFixture):
            gate=vision_module.AgentVoiceVision(((target,target.observe()),),authorized=True,
                lease_current=lambda:True,selection_current=lambda:True,
                marker=lambda:marker[0],foreground=lambda:fixture.IDENTITY.hwnd)
        c.agent_voice_vision=gate
        entered=threading.Event();release=threading.Event();out=[]
        def block(_):
            entered.set()
            if not release.wait(2):
                raise Rejected("fixture timeout")
        target.before_observe=block
        thread=threading.Thread(target=lambda:out.append(gate.capture()),daemon=True)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            with patch("skydive_assist.desktop_app.DesktopController._start") as base:
                self.assertFalse(c._start("general-agent",Mock(),"acting","fixture","local"))
            base.assert_not_called()
            self.assertFalse(c.coordinator.current(c.action_lease))
        finally:
            release.set();thread.join(2)
        self.assertFalse(thread.is_alive())
        target.before_observe=None
        executed=[]
        def actual(cancel,generation):
            frame=target.observe()
            executed.append(frame)
            return False
        def base_start(_self,kind,work,phase,message,privacy,**kwargs):
            # Even before the worker starts, the admission lock excludes the
            # idle source while the actual action lease has been published.
            self.assertTrue(c.coordinator.current(c.action_lease))
            marker[0]=("task",2)
            self.assertIsNone(gate.capture())
            work(c.action_lease.cancel,c.generation)
            return True
        with patch("skydive_assist.desktop_app.DesktopController._start",base_start):
            self.assertTrue(c._start("general-agent",actual,"acting","fixture","local"))
        self.assertEqual(len(executed),1)
        self.assertIs(target._last,executed[0])

    def test_media_end_retains_draining_barrier_until_observer_finishes(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().controller()
        del c._start
        c.closing=False;c.media_target=None;c._revoke_screen=Mock()
        c._media_busy=Mock(return_value=False)
        c._show_error=Mock()
        c.kind=None
        target=NativeFixture(time.monotonic,lambda:fixture.IDENTITY.hwnd)
        with patch.object(vision_module,"AgentNativeTarget",NativeFixture):
            gate=vision_module.AgentVoiceVision(((target,target.observe()),),authorized=True,
                lease_current=lambda:True,selection_current=lambda:True,
                marker=lambda:("idle",1),foreground=lambda:fixture.IDENTITY.hwnd)
        c.agent_voice_vision=gate
        entered=threading.Event();release=threading.Event();out=[]
        def block(_):
            entered.set()
            if not release.wait(2):
                raise Rejected("fixture timeout")
        target.before_observe=block
        thread=threading.Thread(target=lambda:out.append(gate.capture()),daemon=True)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            c._clear_agent_voice_turns(end=True)
            self.assertIsNone(c.agent_voice_vision)
            self.assertIs(c.agent_voice_vision_draining,gate)
            with patch("skydive_assist.desktop_app.DesktopController._start") as base:
                self.assertFalse(c._start("general-agent",Mock(),"acting","fixture","local"))
            base.assert_not_called()
            with patch("skydive_assist.concurrent_controller.run_live") as provider:
                self.assertFalse(c.live())
            provider.assert_not_called()
        finally:
            release.set();thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(out,[None])
        target.before_observe=None
        with patch("skydive_assist.desktop_app.DesktopController._start",return_value=True) as base:
            self.assertTrue(c._start("general-agent",Mock(),"acting","fixture","local"))
        base.assert_called_once()
        self.assertIsNone(c.agent_voice_vision_draining)

    def test_vision_consent_selection_change_denies_session(self):
        c,panel=voice_fixture.TalkAndActDispatchTests().live_entry_controller()
        target=NativeFixture(time.monotonic,lambda:fixture.IDENTITY.hwnd)
        panel.target=target;panel.frame=target.observe()
        def accept(_pairs):
            panel.frame=target.observe()
            return True
        c._review_agent_voice_visual=Mock(side_effect=accept)
        with patch("skydive_assist.agent_native.AgentNativeTarget",NativeFixture),patch.object(
            vision_module,"AgentNativeTarget",NativeFixture),patch.dict(
            os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True),patch(
            "skydive_assist.concurrent_controller.run_live") as provider:
            self.assertFalse(c.live())
        provider.assert_not_called()


if __name__=="__main__":
    unittest.main()
