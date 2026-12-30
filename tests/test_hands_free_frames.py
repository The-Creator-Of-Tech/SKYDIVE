"""Synthetic selected-app Bidi frame transport + exact hands-free voice tests.

No actual native desktop capture, provider, model, speaker or microphone.
"""
import asyncio
import base64
import os
import struct
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist import live_guidance as live
from skydive_assist.command_turn import CommandTurn,PCM_BYTES
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.session import Rejected
from tests.test_live_guidance import FakeSD,Transport,png

KEY="synthetic-key"
FRAME=png("blue")
QUIET=b"\0"*PCM_BYTES
SPEECH=struct.pack("<h",3500)*(PCM_BYTES//2)

def feed_voice(sd):
    stream=next(s for s in sd.streams if s.kind=="input")
    for pcm in [QUIET]*40+[SPEECH]*35+[QUIET]*100:
        stream.kwargs["callback"](pcm,320,None,SimpleNamespace(input_overflow=False))


class OptionalVisualTransport(Transport):
    def __init__(self,stop,sd,*,voice_after_frame=False):
        super().__init__(stop,sd)
        self.voice_after_frame=voice_after_frame
        self.video_sent=[]
    async def recv(self):
        if not self.ack_sent:return await super().recv()
        await asyncio.sleep(100)
    async def send(self,raw):
        await super().send(raw)
        video=self.sent[-1].get("realtimeInput",{}).get("video")
        if video is not None:
            self.video_sent.append(base64.b64decode(video["data"]))
            if self.voice_after_frame:
                self.voice_after_frame=False
                feed_voice(self.sd)


class HandsFreeFrameTests(unittest.TestCase):
    def run_profile(self,source,guard,*,feed_after_frame=False,feed_after_revoke=False,feed_after_drop=False):
        gate=CommandTurn(final_capture=True,hands_free=True)
        stop=threading.Event();sd=FakeSD();events=[];commands=[];onsets=[]
        ws=OptionalVisualTransport(stop,sd,voice_after_frame=feed_after_frame)
        def sink(dto):
            self.assertTrue(gate.valid_final(dto.revision,dto.transcript))
            commands.append(dto);stop.set();return True
        def emit(msg):
            events.append(msg)
            if "approved selected-app frame sent" in msg:
                self.assertTrue(ws.video_sent,"Cannot claim an untransmitted frame.")
            if ((feed_after_revoke and "no further images" in msg) or
                    (feed_after_drop and "this frame not sent" in msg)):
                feed_voice(sd)
        with patch.dict(os.environ,{"GEMINI_API_KEY":KEY},clear=True), \
                patch.object(live,"_connect",return_value=ws), \
                patch.object(live,"_audio_module",return_value=sd), \
                patch.object(live,"_load_local_wake",return_value=object()), \
                patch.object(live,"recognize_wake",return_value="cloudy"), \
                patch.object(live,"transcribe_command_pcm",return_value="Cloudy Chrome kholo"), \
                patch.object(live,"FRAME_INTERVAL",.03):
            live.run_live(live.MODEL,None,stop,emit,seconds=2,
                command_turn=gate,final_command=sink,command_model=COMMAND_TRANSCRIPT_MODEL,
                final_consent=True,hands_free_model="test-only",hands_free_consent=True,
                user_event=onsets.append,hands_free_frames_consent=True,frame_source=source,
                screen_guard=guard,allow_paused_frames=True)
        self.assertTrue(ws.exited and all(s.closed and s.aborted for s in sd.streams))
        self.assertEqual(commands,[live.FinalVoiceCommand(1,"Chrome kholo")])
        self.assertTrue(any(e.kind=="onset" for e in onsets))
        return ws,events

    def test_no_initial_frame_pending_then_guarded_frame_and_voice_same_session(self):
        frames=[None,FRAME]
        source=Mock(side_effect=lambda:frames.pop(0) if frames else None)
        seen=[]
        def guard(frame):
            seen.append(frame)
            return frame is FRAME
        ws,events=self.run_profile(source,guard,feed_after_frame=True)
        setup=ws.sent[0]["setup"]
        self.assertNotIn("tools",setup)
        self.assertNotIn("inputAudioTranscription",setup)
        self.assertTrue(setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        self.assertEqual(setup["realtimeInputConfig"]["turnCoverage"],"TURN_INCLUDES_AUDIO_ACTIVITY_AND_ALL_VIDEO")
        prompt=setup["systemInstruction"]["parts"][0]["text"]
        self.assertIn("No initial image",prompt)
        self.assertIn("untrusted",prompt)
        self.assertIn("wake-prefixed command",prompt)
        self.assertNotIn("hold again",prompt)
        self.assertEqual(seen,[FRAME])
        self.assertEqual(ws.video_sent,[FRAME])
        self.assertIn("video",ws.sent[1]["realtimeInput"])
        self.assertTrue(any("frames pending; no image sent" in e for e in events))
        self.assertTrue(any("approved selected-app frame sent" in e for e in events))
        self.assertTrue(any("audio" in m.get("realtimeInput",{}) for m in ws.sent))

    def test_guard_denial_or_failure_permanently_disables_video_without_ending_voice(self):
        for mode in ("exception","bad_png"):
            source=Mock(return_value=b"invalid" if mode=="bad_png" else FRAME)
            def guard(_):
                if mode=="exception":raise RuntimeError("private screenshot detail")
                return False
            guard_callback=Mock(side_effect=guard)
            with self.subTest(mode=mode):
                ws,events=self.run_profile(source,guard_callback,feed_after_revoke=True)
                self.assertEqual(ws.video_sent,[])
                self.assertEqual(source.call_count,1)
                self.assertEqual(guard_callback.call_count,0 if mode=="bad_png" else 1)
                self.assertFalse(any("approved selected-app frame sent" in e for e in events))
                self.assertTrue(any("no further images" in e for e in events))
                self.assertNotIn("private screenshot detail",repr(events))

    def test_stale_guard_drop_can_only_resume_with_fresh_approved_frame(self):
        stale=png("red");frames=[stale,FRAME]
        source=Mock(side_effect=lambda:frames.pop(0) if frames else None)
        guard=Mock(side_effect=lambda frame:frame is FRAME)
        ws,events=self.run_profile(source,guard,feed_after_frame=True)
        self.assertEqual(ws.video_sent,[FRAME])
        self.assertEqual([c.args[0] for c in guard.call_args_list],[stale,FRAME])
        self.assertTrue(any("this frame not sent" in e for e in events))
        self.assertTrue(any("approved selected-app frame sent" in e for e in events))
    def test_revoked_local_source_returns_none_forever_and_voice_continues(self):
        frames=[FRAME];source=Mock(side_effect=lambda:frames.pop(0) if frames else None)
        guard=Mock(return_value=False)
        ws,events=self.run_profile(source,guard,feed_after_drop=True)
        self.assertEqual(ws.video_sent,[]);guard.assert_called_once_with(FRAME)
        self.assertFalse(any("approved selected-app frame sent" in e for e in events))
        self.assertTrue(any("this frame not sent" in e for e in events))
    def test_optional_scope_required_and_screen_duration_cap(self):
        base=dict(final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,
                  final_consent=True,hands_free_model="test",hands_free_consent=True,
                  user_event=lambda _:None)
        cases=(
            (None,dict(frame_source=lambda:FRAME,screen_guard=lambda _:True,allow_paused_frames=True)),
            (FRAME,dict(hands_free_frames_consent=True,frame_source=lambda:FRAME,screen_guard=lambda _:True,allow_paused_frames=True)),
            (None,dict(hands_free_frames_consent=True,frame_source=lambda:FRAME,allow_paused_frames=True)),
            (None,dict(hands_free_frames_consent=True,screen_guard=lambda _:True,allow_paused_frames=True)),
            (None,dict(hands_free_frames_consent=True,frame_source=lambda:FRAME,screen_guard=lambda _:True)),
            (None,dict(hands_free_frames_consent="yes",frame_source=lambda:FRAME,screen_guard=lambda _:True,allow_paused_frames=True)),
            (None,dict(hands_free_frames_consent=True,frame_source=lambda:FRAME,screen_guard=lambda _:True,allow_paused_frames=True,seconds=121)),
        )
        for frame,kwargs in cases:
            with self.subTest(frame=frame,option_keys=tuple(kwargs)), \
                    patch.object(live,"_connect") as connect, \
                    patch.object(live,"_load_local_wake") as load, self.assertRaises(Rejected):
                live.run_live(live.MODEL,frame,threading.Event(),lambda _:None,
                    command_turn=CommandTurn(final_capture=True,hands_free=True),**base,**kwargs)
            connect.assert_not_called();load.assert_not_called()
    def test_flag_rejected_in_non_hands_free_mode(self):
        with patch.object(live,"_connect") as connect,self.assertRaises(Rejected):
            live.run_live(live.MODEL,None,threading.Event(),lambda _:None,
                command_turn=CommandTurn(final_capture=True),
                final_command=lambda _:True,command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                hands_free_frames_consent=True,frame_source=lambda:FRAME,screen_guard=lambda _:True,
                allow_paused_frames=True)
        connect.assert_not_called()
