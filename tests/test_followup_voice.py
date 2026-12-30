"""Exact bounded read-only wake-free reply; synthetic mic/ASR unless noted."""
import asyncio
import json
import os
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from skydive_assist.command_turn import CommandTurn,canonical_follow_up
from skydive_assist.hands_free import LocalWakeCapture,recognize_follow_up
from skydive_assist import live_guidance as live
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.session import Rejected
from tests.test_hands_free import QUIET,SPEECH,candidate
from tests.test_live_guidance import FakeSD,FakeStream,Transport

def drain(gate):
    events=[]
    while (event:=gate.next_wire()) is not None:
        events.append(event)
        assert gate.sent(event)
    return events

def prepared(clock=lambda:0.,*,opt=True):
    gate=CommandTurn(clock=clock,final_capture=True,hands_free=True,follow_up=opt)
    cap=candidate(gate);item=cap.take_candidate()
    assert gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy")
    drain(gate)
    assert gate.complete_final(gate.take_sealed(),"Chrome kholo")
    return gate,cap,item.revision

def reply(gate,cap,revision):
    assert gate.arm_follow_up(revision,10.)
    assert gate.follow_up_deadline is None
    for _ in range(25):cap.feed(QUIET)
    assert gate.follow_up_deadline is not None
    assert gate.acknowledge_follow_up_visible(revision,gate.follow_up_deadline)
    assert not gate.follow_up_post_ack_ready
    for _ in range(25):cap.feed(QUIET)
    assert gate.follow_up_post_ack_ready
    for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
    item=cap.take_candidate()
    assert item is not None and item.was_follow_up
    return item

class ReplyGateTests(unittest.TestCase):
    def test_one_slot_after_addressed_final_fresh_quiet_exact_readonly_no_chain(self):
        gate,cap,revision=prepared()
        item=reply(gate,cap,revision)
        self.assertIsNone(gate.follow_up_deadline)
        self.assertTrue(gate.pending_follow_up_candidate(item.revision))
        self.assertIsNone(gate.next_wire())
        self.assertFalse(gate.confirm_handsfree_candidate(item.revision,item.pcm,None,local_intent="open chrome"))
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,None,local_intent="explain this page"))
        drain(gate);sealed=gate.take_sealed()
        self.assertEqual(sealed.follow_up_intent,"explain this page")
        self.assertFalse(gate.complete_final(sealed,"explain this screen"))
        self.assertTrue(gate.complete_final(sealed,"Explain this page."))
        self.assertTrue(gate.valid_follow_up(item.revision,"Explain this page.","explain this page"))
        self.assertFalse(gate.valid_follow_up(item.revision,"Explain this page.","describe this page"))
        self.assertFalse(gate.arm_follow_up(item.revision,10.))
    def test_physically_ready_but_not_rendered_slot_cannot_accept_wakeless(self):
        gate,cap,revision=prepared()
        self.assertTrue(gate.arm_follow_up(revision,10.))
        for _ in range(25):cap.feed(QUIET)
        self.assertEqual(gate.follow_up_deadline,10.)
        self.assertFalse(gate.acknowledge_follow_up_visible(revision+1,10.))
        self.assertFalse(gate.acknowledge_follow_up_visible(revision,9.))
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        item=cap.take_candidate()
        self.assertIsNotNone(item);self.assertFalse(item.was_follow_up)
        self.assertFalse(gate.confirm_handsfree_candidate(item.revision,item.pcm,None,local_intent="what is visible"))
        self.assertIsNone(gate.next_wire())
        self.assertIsNone(gate.follow_up_deadline)
    def test_pre_ack_speech_debounce_cannot_cross_visible_ack_boundary(self):
        for before in (1,2,3,4):
            with self.subTest(pre_ack_speech_blocks=before):
                gate,cap,revision=prepared()
                self.assertTrue(gate.arm_follow_up(revision,10.))
                for _ in range(25):cap.feed(QUIET)
                old_ack=gate.follow_up_ack_marker
                for _ in range(before):cap.feed(SPEECH)
                self.assertTrue(gate.acknowledge_follow_up_visible(revision,10.))
                self.assertFalse(gate.follow_up_post_ack_ready)
                self.assertFalse(gate.mark_follow_up_post_ack_quiet(gate.handsfree_capture_marker,old_ack))
                for _ in range(60):cap.feed(SPEECH)
                self.assertIsNone(cap.take_candidate())
                self.assertIsNone(gate.next_wire())
                for _ in range(24):cap.feed(QUIET)
                self.assertFalse(gate.follow_up_post_ack_ready)
                cap.feed(QUIET)
                self.assertTrue(gate.follow_up_post_ack_ready)
                for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
                fresh=cap.take_candidate()
                self.assertIsNotNone(fresh);self.assertTrue(fresh.was_follow_up)
    def test_ui_ack_polling_is_idempotent_and_does_not_reset_post_ack_quiet(self):
        gate,cap,revision=prepared()
        self.assertTrue(gate.arm_follow_up(revision,10.))
        for _ in range(25):cap.feed(QUIET)
        self.assertTrue(gate.acknowledge_follow_up_visible(revision,10.))
        epoch=gate.follow_up_ack_marker
        for _ in range(25):
            self.assertTrue(gate.acknowledge_follow_up_visible(revision,10.))
            self.assertEqual(gate.follow_up_ack_marker,epoch)
            cap.feed(QUIET)
        self.assertTrue(gate.follow_up_post_ack_ready)
        self.assertTrue(gate.acknowledge_follow_up_visible(revision,10.))
        self.assertTrue(gate.follow_up_post_ack_ready)
    def test_no_optin_no_prior_addressed_or_repeat_cancelled_offer(self):
        gate,cap,revision=prepared(opt=False)
        self.assertFalse(gate.arm_follow_up(revision,10.))
        gate=CommandTurn(final_capture=True,hands_free=True,follow_up=True)
        self.assertFalse(gate.arm_follow_up(0,10.))
        gate,cap,revision=prepared()
        self.assertTrue(gate.arm_follow_up(revision,10.))
        gate.cancel_follow_up()
        self.assertFalse(gate.arm_follow_up(revision,10.))
    def test_pending_waits_after_actual_playback_open_playback_cancels(self):
        clock=[0.];gate,cap,revision=prepared(lambda:clock[0])
        self.assertTrue(gate.arm_follow_up(revision,10.))
        self.assertTrue(gate.reserve_playback(revision=revision))
        self.assertIsNone(gate.follow_up_deadline)
        clock[0]=1.
        for _ in range(24):cap.feed(QUIET)
        self.assertIsNone(gate.follow_up_deadline)
        cap.feed(QUIET)
        self.assertEqual(gate.follow_up_deadline,10.)
        self.assertTrue(gate.reserve_playback(revision=revision))
        self.assertIsNone(gate.follow_up_deadline)
        clock[0]=2.
        for _ in range(40):cap.feed(QUIET)
        self.assertIsNone(gate.follow_up_deadline)
    def test_expiry_rejects_candidate_and_mid_wire_no_late_egress(self):
        clock=[0.];gate,cap,revision=prepared(lambda:clock[0])
        item=reply(gate,cap,revision)
        clock[0]=11.
        self.assertFalse(gate.confirm_handsfree_candidate(item.revision,item.pcm,None,local_intent="what do you see"))
        self.assertIsNone(gate.next_wire())
        # Existing explicitly addressed wake remains possible (not a reply).
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        self.assertIsNotNone(gate.next_wire())
        clock[0]=0.;gate,cap,revision=prepared(lambda:clock[0])
        item=reply(gate,cap,revision)
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,None,local_intent="what do you see"))
        wire=gate.next_wire();self.assertTrue(gate.wire_current(wire))
        clock[0]=11.
        self.assertFalse(gate.wire_current(wire));self.assertTrue(gate.closed)
        self.assertIsNone(gate.next_wire())
    def test_reply_scope_cancel_preserves_accepted_addressed_wake(self):
        gate,cap,revision=prepared();item=reply(gate,cap,revision)
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,"aero"))
        gate.cancel_follow_up()
        self.assertFalse(gate.closed)
        self.assertEqual(gate.next_wire().kind,"start")
    def test_full_local_match_requires_every_word_confidence_and_exact_text(self):
        for phrase,confidence,expected in (("explain this page",.99,"explain this page"),
               ("explain this page",.6,None),("open Chrome",.99,None),("explain this page and open chrome",.99,None)):
            words=[{"word":word.lower(),"conf":confidence,"start":i*.1,"end":(i+1)*.1}
                   for i,word in enumerate(phrase.split())]
            recognizer=Mock();recognizer.AcceptWaveform.return_value=False
            recognizer.FinalResult.return_value=json.dumps({"text":phrase.lower(),"result":words})
            with patch.dict("sys.modules",{"vosk":SimpleNamespace(KaldiRecognizer=Mock(return_value=recognizer))}):
                self.assertEqual(recognize_follow_up(object(),SPEECH*50,threading.Event()),expected)
        self.assertIsNone(canonical_follow_up("explain this page and save"))
        self.assertIsNone(canonical_follow_up("quote explain this page"))

class CustomLocalModelTreeTests(unittest.TestCase):
    def test_ordinary_local_tree_allowed_and_links_rejected_before_vosk(self):
        from skydive_assist.hands_free import _validate_local_model_tree
        with TemporaryDirectory() as root:
            path=Path(root)/"model"
            (path/"am").mkdir(parents=True)
            (path/"am"/"final.mdl").write_bytes(b"synthetic")
            _validate_local_model_tree(path)
            outside=Path(root)/"outside";outside.write_bytes(b"not model")
            try:(path/"linked").symlink_to(outside)
            except (OSError,NotImplementedError):self.skipTest("Symlinks unavailable")
            with self.assertRaises(Rejected):_validate_local_model_tree(path)
            alias=Path(root)/"alias"
            alias.symlink_to(path,target_is_directory=True)
            with self.assertRaises(Rejected):_validate_local_model_tree(alias)


class ReplyLiveTests(unittest.TestCase):
    def run_case(self,local_intent,provider_reply,expected):
        gate=CommandTurn(final_capture=True,hands_free=True,follow_up=True);stop=threading.Event()
        commands=[];events=[]
        def feed(sd,reply_revision=None):
            stream=next(x for x in sd.streams if x.kind=="input")
            for chunk in [QUIET]*40:
                stream.kwargs["callback"](chunk,320,None,SimpleNamespace(input_overflow=False))
            if reply_revision is not None:
                self.assertTrue(gate.acknowledge_follow_up_visible(reply_revision,gate.follow_up_deadline))
                for _ in range(25):
                    stream.kwargs["callback"](QUIET,320,None,SimpleNamespace(input_overflow=False))
                self.assertTrue(gate.follow_up_post_ack_ready)
            for chunk in [SPEECH]*35+[QUIET]*100:
                stream.kwargs["callback"](chunk,320,None,SimpleNamespace(input_overflow=False))
        class VoiceStream(FakeStream):
            def start(self):
                self.started=True
                if self.kind=="input":feed(self.sd)
        class VoiceSD(FakeSD):
            def RawInputStream(self,**kw):return VoiceStream(self,"input",**kw)
        class Socket(Transport):
            async def recv(self):
                if not self.ack_sent:return await super().recv()
                await asyncio.sleep(100)
        sd=VoiceSD();ws=Socket(stop,sd)
        def sink(dto):
            commands.append(dto)
            if len(commands)==1:
                self.assertTrue(gate.arm_follow_up(dto.revision,live.time.monotonic()+10.))
                feed(sd,dto.revision)
            else:
                self.assertTrue(gate.valid_follow_up(dto.revision,dto.transcript,dto.local_intent))
                stop.set()
            return True
        def user(event):
            events.append(event)
            if event.kind=="followup_rejected":stop.set()
        recognizer=Mock(side_effect=["cloudy",None])
        offline=Mock(return_value=local_intent)
        asr=Mock(side_effect=["Cloudy Chrome kholo",provider_reply])
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test"},clear=True), \
                patch.object(live,"_audio_module",return_value=sd), \
                patch.object(live,"_connect",return_value=ws), \
                patch.object(live,"_load_local_wake",return_value=object()), \
                patch.object(live,"recognize_wake",recognizer), \
                patch.object(live,"recognize_follow_up",offline), \
                patch.object(live,"transcribe_command_pcm",asr):
            live.run_live(live.MODEL,None,stop,lambda _:None,seconds=2,command_turn=gate,
                final_command=sink,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                hands_free_model="test",hands_free_consent=True,follow_up_consent=True,user_event=user)
        self.assertEqual(commands[0],live.FinalVoiceCommand(1,"Chrome kholo"))
        self.assertEqual(len(commands),2 if expected else 1)
        self.assertTrue(any(event.kind=="onset" and event.follow_up_candidate for event in events))
        self.assertEqual(sum(event.kind=="onset" and not event.follow_up_candidate for event in events),1)
        self.assertEqual(asr.call_count,1 if local_intent is None else 2)
        video_or_audio_starts=sum("activityStart" in p.get("realtimeInput",{}) for p in ws.sent)
        self.assertEqual(video_or_audio_starts,1 if local_intent is None else 2)
        if expected:
            self.assertEqual(commands[1],live.FinalVoiceCommand(2,provider_reply,True,local_intent))
        else:self.assertTrue(any(event.kind=="followup_rejected" for event in events))
    def test_actual_synthetic_same_session_readonly_reply(self):
        self.run_case("explain this page","Explain this page.",True)
    def test_unmatched_ambient_never_uploads_reply(self):
        self.run_case(None,"never",False)
    def test_provider_mismatch_never_dispatches_reply(self):
        self.run_case("explain this page","Open Chrome",False)
    def test_missing_extra_consent_rejects_before_network(self):
        with patch.object(live,"_connect") as connect,self.assertRaises(Rejected):
            live.run_live(live.MODEL,None,threading.Event(),lambda _:None,
                command_turn=CommandTurn(final_capture=True,hands_free=True,follow_up=True),
                final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                hands_free_model="test",hands_free_consent=True,user_event=lambda _:None)
        connect.assert_not_called()
