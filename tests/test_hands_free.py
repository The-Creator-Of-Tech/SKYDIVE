"""Synthetic local wake/candidate and provider boundary tests; no real ASR claimed."""
import asyncio
import base64
import json
import os
import struct
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist.command_turn import CommandTurn,PCM_BYTES
from skydive_assist.hands_free import LocalWakeCapture, recognize_wake, strip_wake
from skydive_assist.live_guidance import _local_wake_turns, _final_commands, FinalVoiceCommand, run_live, MODEL
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.session import Rejected
from tests.test_live_guidance import FakeSD, FakeStream, Transport
from skydive_assist import live_guidance as live

QUIET=b"\x00"*PCM_BYTES
SPEECH=struct.pack("<h",3500)*(PCM_BYTES//2)

def candidate(gate):
    capture=LocalWakeCapture(gate)
    for chunk in [QUIET]*40+[SPEECH]*35+[QUIET]*100:
        capture.feed(chunk)
    return capture

class WakeGateTests(unittest.TestCase):
    def test_local_candidate_no_wire_until_verified_complete(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(gate)
        revision=cap.take_onset();item=cap.take_candidate()
        self.assertIsNotNone(item);self.assertEqual(item.revision,revision)
        self.assertIsNone(gate.next_wire());self.assertIsNone(gate.take_sealed())
        self.assertTrue(gate.confirm_handsfree_candidate(revision,item.pcm,"cloudy"))
        events=[]
        while (event:=gate.next_wire()) is not None:
            events.append(event);self.assertTrue(gate.sent(event))
        self.assertEqual(events[0].kind,"start");self.assertEqual(events[-1].kind,"end")
        self.assertEqual(b"".join(e.pcm for e in events if e.kind=="audio"),item.pcm)
        sealed=gate.take_sealed();self.assertEqual(sealed.wake,"cloudy")
        self.assertEqual(sealed.pcm,item.pcm)
        self.assertFalse(gate.valid_final(revision))
    def test_silence_no_candidate_and_pause_revoke(self):
        gate=CommandTurn(final_capture=True,hands_free=True);cap=LocalWakeCapture(gate)
        for _ in range(150):cap.feed(QUIET)
        self.assertIsNone(cap.take_candidate());self.assertIsNone(gate.next_wire())
        cap=candidate(gate);item=cap.take_candidate()
        self.assertTrue(gate.set_hands_free_paused(True));self.assertTrue(gate.hands_free_paused)
        self.assertFalse(gate.confirm_handsfree_candidate(item.revision,item.pcm,"aero"))
        self.assertIsNone(gate.next_wire())
        self.assertTrue(gate.set_hands_free_paused(False))
        self.assertFalse(gate.hands_free_paused)
    def test_pause_during_queued_upload_closes_and_no_new_wire(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(gate);item=cap.take_candidate()
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        self.assertIsNotNone(gate.next_wire())
        self.assertTrue(gate.set_hands_free_paused(True))
        self.assertTrue(gate.closed);self.assertIsNone(gate.next_wire())
    def test_playback_quiet_and_new_onset_revoke_old(self):
        clock=[0.]
        gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True)
        cap=candidate(gate);item=cap.take_candidate()
        gate.confirm_handsfree_candidate(item.revision,item.pcm,"aero")
        while (evt:=gate.next_wire()) is not None:gate.sent(evt)
        sealed=gate.take_sealed();gate.complete_final(sealed,"Chrome kholo")
        self.assertTrue(gate.reserve_playback(revision=item.revision))
        self.assertIsNone(candidate(gate).take_candidate())
        clock[0]=1.
        newest=candidate(gate).take_candidate()
        self.assertGreater(newest.revision,item.revision)
        self.assertFalse(gate.valid_final(item.revision))
    def test_uninterrupted_overlong_speech_never_rearms_mid_utterance(self):
        for frames in (600,900,1200):
            with self.subTest(frames=frames):
                gate=CommandTurn(final_capture=True,hands_free=True)
                cap=LocalWakeCapture(gate)
                for _ in range(40):cap.feed(QUIET)
                for _ in range(frames):cap.feed(SPEECH)
                for _ in range(150):cap.feed(QUIET)
                self.assertIsNone(cap.take_candidate())
                self.assertIsNone(gate.next_wire())
                # The sustained speech only started one VAD epoch; its
                # uninterrupted continuation never looked like a new wake.
                self.assertEqual(gate.handsfree_generation,1)
                for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
                item=cap.take_candidate()
                self.assertIsNotNone(item)
                self.assertEqual(item.revision,2)
    def test_brief_quiet_gap_after_truncation_does_not_rearm(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=LocalWakeCapture(gate)
        for chunk in [QUIET]*40+[SPEECH]*900+[QUIET]*24+[SPEECH]*40+[QUIET]*150:
            cap.feed(chunk)
        self.assertIsNone(cap.take_candidate())
        self.assertEqual(gate.handsfree_generation,1)
    def test_startup_does_not_capture_continuing_speech(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=LocalWakeCapture(gate)
        for chunk in [SPEECH]*100+[QUIET]*24+[SPEECH]*70+[QUIET]*150:
            cap.feed(chunk)
        self.assertIsNone(cap.take_candidate());self.assertEqual(gate.handsfree_generation,0)
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        self.assertIsNotNone(cap.take_candidate())
    def test_pause_and_resume_require_new_physical_quiet_not_just_clock(self):
        clock=[0.]
        gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True)
        cap=LocalWakeCapture(gate)
        for chunk in [QUIET]*40+[SPEECH]*35:cap.feed(chunk)
        self.assertIsNotNone(cap.take_onset())
        self.assertTrue(gate.set_hands_free_paused(True))
        for chunk in [SPEECH]*40:cap.feed(chunk)
        self.assertTrue(gate.set_hands_free_paused(False))
        clock[0]=1.
        for chunk in [SPEECH]*70+[QUIET]*150:cap.feed(chunk)
        self.assertIsNone(cap.take_candidate())
        self.assertIsNone(gate.next_wire())
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        self.assertIsNotNone(cap.take_candidate())
    def test_quiet_while_paused_or_blocked_is_not_new_physical_boundary(self):
        clock=[0.]
        gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True)
        cap=LocalWakeCapture(gate)
        gate.set_hands_free_paused(True)
        for _ in range(100):cap.feed(QUIET)
        gate.set_hands_free_paused(False)
        clock[0]=1.
        for chunk in [SPEECH]*100+[QUIET]*150:cap.feed(chunk)
        self.assertIsNone(cap.take_candidate())
        self.assertIsNone(gate.next_wire())
    def test_missed_playback_between_callbacks_requires_new_physical_quiet(self):
        clock=[0.]
        gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True)
        cap=candidate(gate);item=cap.take_candidate()
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=gate.next_wire()) is not None:gate.sent(evt)
        sealed=gate.take_sealed();gate.complete_final(sealed,"Chrome kholo")
        self.assertTrue(gate.reserve_playback(revision=item.revision))
        # No further mic callback until after playback and quiet-time guard
        # completed. Clock elapsed but there was no *observed* physical quiet.
        clock[0]=1.
        for chunk in [SPEECH]*100+[QUIET]*150:cap.feed(chunk)
        self.assertIsNone(cap.take_candidate());self.assertIsNone(gate.next_wire())
        self.assertEqual(gate.handsfree_generation,item.revision)
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        next_item=cap.take_candidate()
        self.assertIsNotNone(next_item);self.assertEqual(next_item.revision,item.revision+1)
    def test_missed_draining_transition_requires_new_quiet_even_without_playback(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(gate);item=cap.take_candidate()
        self.assertTrue(gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=gate.next_wire()) is not None:gate.sent(evt)
        sealed=gate.take_sealed();gate.complete_final(sealed,"Chrome kholo")
        # No mic callback occurred while upload was blocked.
        for chunk in [SPEECH]*100+[QUIET]*150:cap.feed(chunk)
        self.assertIsNone(cap.take_candidate())
        for chunk in [SPEECH]*35+[QUIET]*100:cap.feed(chunk)
        self.assertIsNotNone(cap.take_candidate())
    def test_only_exact_wake_prefix(self):
        self.assertEqual(strip_wake("Cloudy, Chrome kholo","cloudy"),"Chrome kholo")
        self.assertEqual(strip_wake("Aero ruko, Java search karo","aero"),"ruko, Java search karo")
        self.assertEqual(strip_wake("Cloudy. Search Python tutorials","cloudy"),"Search Python tutorials")
        for text in ("not Cloudy open Chrome","Cloudy","Cloudy.","Cloudy. ...","Cloudy, ?","Cloudyish open","Aero open","Cloudy.search tutorials","Search Python tutorials"):
            self.assertIsNone(strip_wake(text,"cloudy"))
    def test_offline_vosk_requires_first_high_confidence_word(self):
        for words,expected in (
            ([{"word":"cloudy","start":.1,"conf":.98}],"cloudy"),
            ([{"word":"aero","start":.1,"conf":.98}],"aero"),
            ([{"word":"cloudy","start":.1,"conf":.4}],None),
            ([{"word":"cloudy","start":1.1,"conf":.99}],None),
            ([{"word":"hey","start":.1,"conf":.98},{"word":"cloudy","start":.4,"conf":.98}],None),
            ([],None)):
            recognizer=Mock();recognizer.AcceptWaveform.return_value=False
            recognizer.FinalResult.return_value=json.dumps({"result":words})
            vosk=SimpleNamespace(KaldiRecognizer=Mock(return_value=recognizer))
            with patch.dict("sys.modules",{"vosk":vosk}):
                self.assertEqual(recognize_wake(object(),SPEECH*35,threading.Event()),expected)
            recognizer.SetWords.assert_called_once_with(True)

class WakeWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_unaddressed_no_egress_and_only_onset(self):
        gate=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(gate);stop=threading.Event();events=[]
        worker=asyncio.create_task(_local_wake_turns(cap,gate,stop,object(),events.append,lambda _:None,
                                      lambda *args:None))
        try:
            await asyncio.sleep(.1)
            self.assertEqual([e.kind for e in events],["onset"])
            self.assertIsNone(gate.next_wire())
        finally:
            stop.set();await asyncio.wait_for(worker,1)
    async def test_unary_wake_mismatch_drop_and_match_exact(self):
        for text,expected in (("Aero open Chrome",None),("open Chrome",None),("Cloudy open Chrome","open Chrome"),("Cloudy. Search Python tutorials","Search Python tutorials")):
            gate=CommandTurn(final_capture=True,hands_free=True)
            cap=candidate(gate);item=cap.take_candidate()
            gate.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy")
            while (evt:=gate.next_wire()) is not None:gate.sent(evt)
            stop=threading.Event();got=[];messages=[]
            def sink(dto):
                got.append(dto);return True
            task=asyncio.create_task(_final_commands(gate,stop,messages.append,sink,
                COMMAND_TRANSCRIPT_MODEL,"fake",lambda *a,**k:text))
            try:
                await asyncio.sleep(.1)
                self.assertEqual(got,[] if expected is None else [FinalVoiceCommand(item.revision,expected)])
                self.assertEqual(gate.valid_final(item.revision,expected),expected is not None)
                if expected is None:
                    self.assertTrue(any("exact leading wake word plus a command" in msg and "no task authorized" in msg for msg in messages))
                    self.assertNotIn(text," ".join(messages))
            finally:
                stop.set();await asyncio.wait_for(task,1)

class WakeLiveTransportTests(unittest.TestCase):
    def test_actual_synthetic_microphone_to_offline_match_to_final_sink(self):
        gate=CommandTurn(final_capture=True,hands_free=True);stop=threading.Event()
        accepted=[];events=[];user=[]
        class WakeStream(FakeStream):
            def start(self):
                self.started=True
                if self.kind=="input":
                    callback=self.kwargs["callback"]
                    for chunk in [QUIET]*40+[SPEECH]*35+[QUIET]*100:
                        callback(chunk,320,None,SimpleNamespace(input_overflow=False))
        class WakeSD(FakeSD):
            def RawInputStream(self,**kw):return WakeStream(self,"input",**kw)
        class LiveSocket(Transport):
            async def recv(self):
                if not self.ack_sent:return await super().recv()
                await asyncio.sleep(100)
        sd=WakeSD();ws=LiveSocket(stop,sd)
        offline=Mock(return_value="cloudy")
        asr=Mock(return_value="Cloudy, Chrome kholo")
        def sink(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            accepted.append(dto);stop.set();return True
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test-only"},clear=True), \
                patch.object(live,"_audio_module",return_value=sd), \
                patch.object(live,"_connect",return_value=ws), \
                patch.object(live,"_load_local_wake",return_value=object()), \
                patch.object(live,"recognize_wake",offline), \
                patch.object(live,"transcribe_command_pcm",asr):
            run_live(MODEL,None,stop,events.append,seconds=2,command_turn=gate,
                final_command=sink,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                hands_free_model="test-only",hands_free_consent=True,user_event=user.append)
        self.assertEqual(accepted,[FinalVoiceCommand(1,"Chrome kholo")])
        self.assertTrue(any(e.kind=="onset" for e in user))
        wire=[m["realtimeInput"] for m in ws.sent[1:]]
        self.assertEqual(wire[0],{"activityStart":{}});self.assertEqual(wire[-1],{"activityEnd":{}})
        sent=b"".join(base64.b64decode(item["audio"]["data"]) for item in wire[1:-1])
        self.assertEqual(sent,offline.call_args.args[1])
        self.assertEqual(sent,asr.call_args.args[1])
        self.assertNotIn("tools",ws.sent[0]["setup"])
    def test_wrong_consent_fails_before_load_or_network(self):
        with patch.object(live,"_load_local_wake") as load,patch.object(live,"_connect") as connect:
            with self.assertRaises(Rejected):
                run_live(MODEL,None,threading.Event(),lambda _:None,
                    command_turn=CommandTurn(final_capture=True,hands_free=True),
                    final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,
                    final_consent=True,hands_free_model="test",hands_free_consent=False,user_event=lambda _:None)
            load.assert_not_called();connect.assert_not_called()


class ActualVoskWindowsAcousticTests(unittest.TestCase):
    """Real installed SAPI memory speech -> production VAD -> real native Vosk.

    The fixed test phrases are generated locally in RAM. No microphone,
    speaker playback, network, cloud recognition or desktop action is used.
    The opt-in CI environment supplies a verified public model directory.
    """
    @unittest.skipUnless(os.name=="nt" and bool(os.environ.get("AERO_TEST_HANDS_FREE_VOSK_MODEL")),
                         "Opt-in actual Windows Vosk/SAPI acoustic test with verified model.")
    def test_actual_sapi_vosk_addressed_and_unaddressed(self):
        self._actual_acoustic((("Cloudy open Chrome","cloudy"),("Open Chrome",None)),recognize_wake)

    @unittest.skipUnless(os.name=="nt" and bool(os.environ.get("AERO_TEST_HANDS_FREE_VOSK_MODEL")),
                         "Opt-in actual Windows Vosk/SAPI read-only reply acoustic test.")
    def test_actual_sapi_vosk_readonly_followup(self):
        from skydive_assist.hands_free import recognize_follow_up
        self._actual_acoustic((("What is visible","what is visible"),("Open Chrome",None)),recognize_follow_up)

    def _actual_acoustic(self,phrases,matcher):
        import time
        import comtypes
        from comtypes.client import CreateObject
        from skydive_assist.hands_free import load_wake_model
        from skydive_assist.local_receipt_speech import _select_voice

        model=load_wake_model(os.environ["AERO_TEST_HANDS_FREE_VOSK_MODEL"])
        stop=threading.Event()
        # Use the documented direct 16 kHz 16-bit mono SAPI memory format
        # (SAFT16kHz16BitMono=18) matching the actual microphone pipeline.
        # No system audio endpoint is ever assigned or opened.
        comtypes.CoInitializeEx(2)
        voice=None
        try:
            voice=CreateObject("SAPI.SpVoice",dynamic=True)
            _select_voice(voice,"en")
            for text,expected in phrases:
                with self.subTest(phrase=text):
                    stream=CreateObject("SAPI.SpMemoryStream",dynamic=True)
                    stream.Format.Type=18
                    voice.AllowAudioOutputFormatChangesOnNextSet=False
                    voice.AudioOutputStream=stream
                    self.assertEqual(int(stream.Format.Type),18)
                    pending=False
                    try:
                        pending=True
                        voice.Speak(text,1|2|16)  # async, purge, literal text
                        deadline=time.monotonic()+10.
                        while time.monotonic()<deadline:
                            if voice.WaitUntilDone(50):
                                pending=False
                                break
                        self.assertFalse(pending,"Actual SAPI memory synthesis timed out.")
                        self.assertEqual(int(voice.Status.LastHResult),0)
                        self.assertEqual(int(stream.Format.Type),18)
                        raw=stream.GetData()
                        pcm=bytes(raw)
                        self.assertEqual(len(pcm)%2,0)
                        self.assertTrue(16000<=len(pcm)<16000*2*10 and any(pcm),
                                        "Actual SAPI returned no valid bounded speech PCM.")
                        self.assertNotIn(pcm[:4],(b"RIFF",b"RIFX",b"RF64",b"WAVE"))
                        self.assertNotEqual(pcm[8:12],b"WAVE")
                        # Run production local VAD on actual synthesized
                        # wave data as exact 20 ms PCM blocks, with the same
                        # normal room-silence lead/tail expected from a mic.
                        gate=CommandTurn(final_capture=True,hands_free=True)
                        capture=LocalWakeCapture(gate)
                        for chunk in [QUIET]*40+[pcm[i:i+PCM_BYTES].ljust(PCM_BYTES,b"\x00")
                            for i in range(0,len(pcm),PCM_BYTES)]+[QUIET]*150:
                            capture.feed(chunk)
                        item=capture.take_candidate()
                        self.assertIsNotNone(item,"Actual speech did not form a finite local VAD candidate.")
                        self.assertIsNone(gate.next_wire(),"No candidate may upload before offline recognition.")
                        actual=matcher(model,item.pcm,stop)
                        self.assertEqual(actual,expected,
                                         "Actual Vosk did not recognize/reject the exact expected acoustic phrase.")
                    finally:
                        if pending:
                            try:voice.Speak("",1|2|16)
                            except Exception:pass
                        stream=None
        finally:
            voice=None
            comtypes.CoUninitialize()
