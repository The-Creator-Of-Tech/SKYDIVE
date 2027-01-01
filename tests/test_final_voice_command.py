"""Finite deliberate command boundary. Synthetic audio/provider only."""
import asyncio
import base64
import copy
import io
import json
import os
import struct
import threading
import unittest
import wave
from unittest.mock import Mock, patch
from types import SimpleNamespace
from tests.test_live_guidance import FakeSD, FakeStream, Transport
from skydive_assist import live_guidance as live
from skydive_assist.command_turn import CommandTurn, PCM_BYTES
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL, transcribe_command_pcm
from skydive_assist.live_guidance import _final_commands, FinalVoiceCommand, run_live, MODEL
from skydive_assist.session import Rejected

CHUNK=struct.pack("<h",3000)*(PCM_BYTES//2)
PCM=CHUNK*25
KEY="synthetic-test-secret"
RESPONSE={"candidates":[{"finishReason":"STOP","content":{"role":"model",
            "parts":[{"text":'{"transcript":"Chrome kholo","clear":true}'}]}}]}

def seal(gate, count=25):
    revision=gate.press()
    assert revision is not None
    for _ in range(count):
        gate.capture(CHUNK)
    assert gate.release(revision)
    while (event:=gate.next_wire()) is not None:
        assert gate.sent(event)
    return revision

class FinalGateTests(unittest.TestCase):
    def test_exact_local_sealed_audio_single_use(self):
        gate=CommandTurn(final_capture=True)
        gate.capture(CHUNK)
        revision=gate.press()
        for _ in range(25): gate.capture(CHUNK)
        self.assertIsNone(gate.take_sealed())
        self.assertTrue(gate.release(revision))
        gate.capture(CHUNK)
        self.assertIsNone(gate.take_sealed())
        while (event:=gate.next_wire()) is not None: self.assertTrue(gate.sent(event))
        turn=gate.take_sealed()
        self.assertEqual(turn.pcm,PCM)
        self.assertEqual(turn.revision,revision)
        self.assertIsNone(gate.take_sealed())
        self.assertFalse(gate.valid_final(revision))
        self.assertIsNone(gate.review_fragment({"text":"Chrome kholo","startOffset":"0s","endOffset":"0.5s"}))
        self.assertFalse(gate.claim_proposal(revision))
        self.assertTrue(gate.complete_final(turn,"Chrome kholo"))
        self.assertTrue(gate.valid_final(revision,"Chrome kholo"))
        self.assertFalse(gate.valid_final(revision,"Chrome band karo"))
        self.assertFalse(gate.complete_final(turn,"Different"))
        gate.press()
        self.assertFalse(gate.valid_final(revision))
    def test_only_final_mode_and_minimum_held_duration(self):
        for final,count in ((False,25),(True,1)):
            gate=CommandTurn(final_capture=final);seal(gate,count)
            self.assertIsNone(gate.take_sealed())
    def test_new_hold_close_and_invalid_pcm_revoke(self):
        gate=CommandTurn(final_capture=True)
        revision=seal(gate);turn=gate.take_sealed()
        gate.press()
        self.assertFalse(gate.complete_final(turn,"stale"))
        gate.close()
        self.assertFalse(gate.valid_final(revision))
        gate=CommandTurn(final_capture=True);revision=gate.press()
        gate.capture(b"broken")
        self.assertFalse(gate.release(revision))
        self.assertIsNone(gate.take_sealed())
    def test_playback_race_and_unsent_audio_no_seal(self):
        gate=CommandTurn(final_capture=True)
        revision=gate.press();gate.capture(CHUNK);gate.note_playback()
        self.assertFalse(gate.release(revision));self.assertIsNone(gate.take_sealed())

class CommandASRTests(unittest.TestCase):
    def recognize(self,response=RESPONSE,pcm=PCM,**kwargs):
        transport=Mock(return_value=response)
        options=dict(consent=True,expected_key=KEY,transport=transport)
        options.update(kwargs)
        with patch.dict(os.environ,{"GEMINI_API_KEY":KEY},clear=True):
            value=transcribe_command_pcm(COMMAND_TRANSCRIPT_MODEL,pcm,threading.Event(),**options)
        return value,transport
    def test_exact_finite_audio_only(self):
        transcript,transport=self.recognize()
        self.assertEqual(transcript,"Chrome kholo")
        _,payload,key=transport.call_args.args
        self.assertEqual(key,KEY)
        self.assertEqual(len(payload["contents"]),1)
        parts=payload["contents"][0]["parts"]
        self.assertEqual(list(parts[0]),["inlineData"])
        with wave.open(io.BytesIO(base64.b64decode(parts[0]["inlineData"]["data"])),"rb") as wav:
            self.assertEqual(wav.readframes(8000),PCM)
        self.assertEqual(payload["generationConfig"]["candidateCount"],1)
    def test_no_silence_consent_or_changed_key(self):
        for pcm,options in ((b"\0"*len(PCM),{}),(PCM,{"consent":False}),
                            (PCM,{"expected_key":"different"}),(b"x",{})):
            transport=Mock()
            with self.subTest(options=options,pcm_size=len(pcm)), self.assertRaises(Rejected):
                self.recognize(pcm=pcm,transport=transport,**options)
            transport.assert_not_called()
    def test_strict_terminal_response(self):
        responses=[{}, {"candidates":[{},{}]}]
        for key,value in (("finishReason","MAX_TOKENS"),("finishReason",None),
                          ("safetyRatings",[{"blocked":True}])):
            item=copy.deepcopy(RESPONSE);item["candidates"][0][key]=value;responses.append(item)
        for parts in (
            [{"text":'{"transcript":"Chrome kholo","clear":false}'}],
            [{"functionCall":{"name":"run"}},{"text":"test"}],
            [{"text":"test"},{"text":"test"}],
            [{"text":'{"transcript":"[inaudible]","clear":true}'}],
            [{"text":'{"transcript":"x","clear":true,"clear":true}'}],
            [{"text":'{"transcript":"x","clear":1}'}],
            [{"text":'{"transcript":"x","clear":true}',"thought":True}],
            [{"text":'{"transcript":"x\\u0000","clear":true}'}]):
            item=copy.deepcopy(RESPONSE);item["candidates"][0]["content"]["parts"]=parts;responses.append(item)
        item=copy.deepcopy(RESPONSE);item["promptFeedback"]={"blockReason":"SAFETY"};responses.append(item)
        for response in responses:
            with self.subTest(response=response),self.assertRaises(Rejected):self.recognize(response)
    def test_documented_thought_metadata_never_becomes_a_transcript(self):
        from skydive_assist.remote_dictation import CommandRecognitionRejected
        response=copy.deepcopy(RESPONSE)
        final=response["candidates"][0]["content"]["parts"][0]
        final["thoughtSignature"]="opaque-provider-metadata"
        self.assertEqual(self.recognize(response)[0],"Chrome kholo")
        # A preceding thought can never be interpreted as the user command.
        thought={"text":'{"transcript":"wrong command","clear":true}',"thought":True,"thoughtSignature":"opaque"}
        response["candidates"][0]["content"]["parts"]=[thought,final]
        self.assertEqual(self.recognize(response)[0],"Chrome kholo")
        for parts in ([thought],[final,thought],[final,final],[{"functionCall":{"name":"bad"}},final],
                      [{**final,"thoughtSignature":123}],[{**final,"unexpected":"data"}],
                      [{**final,"thought":True}]):
            response["candidates"][0]["content"]["parts"]=parts
            with self.assertRaises(CommandRecognitionRejected) as err:self.recognize(response)
            self.assertEqual(err.exception.reason,"response_parts")

    def test_fixed_diagnostic_categories_not_raw_provider_input(self):
        from skydive_assist.remote_dictation import CommandRecognitionRejected
        from skydive_assist.providers import ProviderResponseJSONRejected
        secret="RAW-PRIVATE-DO-NOT-DISPLAY"
        def response(text):
            item=copy.deepcopy(RESPONSE);item["candidates"][0]["content"]["parts"]=[{"text":text}];return item
        finish=copy.deepcopy(RESPONSE);finish["candidates"][0]["finishReason"]=secret
        feedback={"promptFeedback":{"blockReason":secret}}
        invalid=response("not JSON "+secret)
        for item,category in (({},"response_shape"),(finish,"finish_reason"),(feedback,"provider_blocked"),(invalid,"response_json"),
            (response('{"transcript":"'+secret+'","clear":false}'),"unclear_speech"),
            (response('{"transcript":"'+secret+'","clear":1}'),"response_schema"),
            (response('{"transcript":"[inaudible]","clear":true}'),"invalid_transcript")):
            with self.subTest(category=category),self.assertRaises(CommandRecognitionRejected) as err:self.recognize(item)
            self.assertEqual(err.exception.reason,category);self.assertNotIn(secret,str(err.exception))
        for exc,category in ((RuntimeError(secret),"transport"),(ProviderResponseJSONRejected(secret),"response_json")):
            transport=Mock(side_effect=exc)
            with self.assertRaises(CommandRecognitionRejected) as err:self.recognize(transport=transport)
            self.assertEqual(err.exception.reason,category);self.assertNotIn(secret,str(err.exception));transport.assert_called_once()

    def test_cancelled_transport_discards_text(self):
        stop=threading.Event()
        def transport(*args):
            stop.set();return RESPONSE
        with patch.dict(os.environ,{"GEMINI_API_KEY":KEY},clear=True),self.assertRaises(Rejected):
            transcribe_command_pcm(COMMAND_TRANSCRIPT_MODEL,PCM,stop,consent=True,transport=transport)

class FinalCommandLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_recognition_status_is_fixed_and_never_hands_off(self):
        from skydive_assist.remote_dictation import CommandRecognitionRejected
        gate=CommandTurn(final_capture=True);seal(gate)
        stop=threading.Event();messages=[];called=[]
        def recognizer(*_a,**_kw):raise CommandRecognitionRejected("unclear_speech")
        def emit(message):messages.append(message);stop.set()
        await asyncio.wait_for(_final_commands(gate,stop,emit,called.append,COMMAND_TRANSCRIPT_MODEL,KEY,recognizer),1)
        self.assertEqual(called,[]);self.assertFalse(gate.valid_final(1))
        self.assertEqual(len(messages),1);self.assertIn("provider reported the spoken audio was unclear",messages[0]);self.assertIn("no task authorized",messages[0])

    async def test_exact_current_once_and_no_bidi_authority(self):
        gate=CommandTurn(final_capture=True);revision=seal(gate)
        stop=threading.Event();called=[]
        def callback(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            called.append(dto);stop.set();return True
        await asyncio.wait_for(_final_commands(gate,stop,lambda _:None,callback,
            COMMAND_TRANSCRIPT_MODEL,KEY,lambda *a,**k:"Chrome kholo"),1)
        self.assertEqual(called,[FinalVoiceCommand(revision,"Chrome kholo")])
    async def test_stale_recognition_not_dispatched(self):
        gate=CommandTurn(final_capture=True);revision=seal(gate)
        stop=threading.Event();started=threading.Event();release=threading.Event();called=[]
        def recognize(*args,**kwargs):
            started.set();release.wait(1);return "old command"
        task=asyncio.create_task(_final_commands(gate,stop,lambda _:None,called.append,
                  COMMAND_TRANSCRIPT_MODEL,KEY,recognize))
        try:
            for _ in range(100):
                if started.is_set():break
                await asyncio.sleep(.01)
            self.assertTrue(started.is_set())
            gate.press();release.set();await asyncio.sleep(.08)
            self.assertEqual(called,[]);self.assertFalse(gate.valid_final(revision))
        finally:
            release.set();stop.set();await asyncio.wait_for(task,1)
    async def test_declined_callback_disposes_result(self):
        gate=CommandTurn(final_capture=True);revision=seal(gate)
        stop=threading.Event()
        def callback(_):stop.set();return False
        await asyncio.wait_for(_final_commands(gate,stop,lambda _:None,callback,
            COMMAND_TRANSCRIPT_MODEL,KEY,lambda *a,**k:"Chrome kholo"),1)
        self.assertFalse(gate.valid_final(revision))

class FinalLiveProfileTests(unittest.TestCase):
    def test_actual_live_capture_callback_transport_and_final_sink(self):
        gate=CommandTurn(final_capture=True)
        stop=threading.Event();accepted=[];events=[]
        class HeldStream(FakeStream):
            def start(self):
                self.started=True
                if self.kind=="input":
                    callback=self.kwargs["callback"]
                    callback(CHUNK,320,None,SimpleNamespace(input_overflow=False))
                    revision=gate.press()
                    for _ in range(25):
                        callback(CHUNK,320,None,SimpleNamespace(input_overflow=False))
                    gate.release(revision)
                    callback(CHUNK,320,None,SimpleNamespace(input_overflow=False))
        class HeldSD(FakeSD):
            def RawInputStream(self,**kw):return HeldStream(self,"input",**kw)
        class LiveSocket(Transport):
            async def recv(self):
                if not self.ack_sent:return await super().recv()
                # Even an unsolicited partial transcription must not enter
                # the final-command authority lane.
                if not self.playback_sent:
                    self.playback_sent=True
                    return json.dumps({"serverContent":{"inputTranscription":{"text":"wrong command"},
                                                        "turnComplete":True}})
                await asyncio.sleep(100)
        sd=HeldSD();ws=LiveSocket(stop,sd)
        recognizer=Mock(return_value="Chrome kholo")
        def sink(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            accepted.append(dto);stop.set();return True
        with patch.dict(os.environ,{"GEMINI_API_KEY":KEY},clear=True), \
                patch.object(live,"_audio_module",return_value=sd), \
                patch.object(live,"_connect",return_value=ws), \
                patch.object(live,"transcribe_command_pcm",recognizer):
            run_live(MODEL,None,stop,events.append,seconds=2,command_turn=gate,
                final_command=sink,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True)
        self.assertEqual(accepted,[FinalVoiceCommand(1,"Chrome kholo")])
        setup=ws.sent[0]["setup"]
        self.assertNotIn("tools",setup);self.assertNotIn("inputAudioTranscription",setup)
        self.assertTrue(setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        wire=[m["realtimeInput"] for m in ws.sent[1:]]
        self.assertEqual(wire[0],{"activityStart":{}})
        self.assertEqual(wire[-1],{"activityEnd":{}})
        self.assertEqual(b"".join(base64.b64decode(item["audio"]["data"]) for item in wire[1:-1]),PCM)
        self.assertEqual(recognizer.call_args.args[1],PCM)
        self.assertEqual(recognizer.call_count,1)
        self.assertTrue(gate.closed)
        self.assertNotIn("Chrome kholo",repr(events))
    def test_wrong_profile_and_no_additional_consent_fail_before_network(self):
        for gate,consent in ((CommandTurn(),True),(CommandTurn(final_capture=True),False)):
            with patch.object(live,"_connect") as connect,self.assertRaises(Rejected):
                run_live(MODEL,None,threading.Event(),lambda _:None,command_turn=gate,
                    final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=consent)
            connect.assert_not_called()


if __name__=="__main__":unittest.main()
