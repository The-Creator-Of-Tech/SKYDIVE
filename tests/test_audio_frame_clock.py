"""Actual bounded microphone frame processing; synthetic PortAudio timestamps.

No microphone, speaker, model, network or acoustic echo quality is claimed.
"""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

from skydive_assist.audio_frame_clock import SingleMicFrameClock,InputTimingError,FRAME_BYTES,FRAME_SAMPLES
from skydive_assist.command_turn import CommandTurn,PLAYBACK_QUIET_SECONDS
from skydive_assist import live_guidance as live
from tests import test_live_guidance

PCM=bytes([1,2])*(FRAME_BYTES//2)

def timing(adc,current):return SimpleNamespace(inputBufferAdcTime=adc,currentTime=current)


class AudioClockTests(unittest.TestCase):
    def setUp(self):self.now=[10.0];self.clock=SingleMicFrameClock(lambda:self.now[0])
    def ingest(self,adc,current):return self.clock.ingest(PCM,FRAME_SAMPLES,timing(adc,current))

    def test_bounded_frame_stream_real_bytes_and_monotonic_time(self):
        first=self.ingest(1.0,1.04)
        self.now[0]+=.020
        second=self.ingest(1.020,1.060)
        self.assertEqual((first.sequence,second.sequence),(1,2))
        self.assertTrue(self.clock.timestamp_available);self.assertAlmostEqual(first.adc_started_at,9.960)
        self.assertAlmostEqual(second.adc_started_at,9.980)
        self.assertEqual(self.clock.queued_pcm(second),PCM)
        self.assertNotIn(repr(PCM),repr(second))

    def test_malformed_duplicate_stale_gap_and_lost_device_clock(self):
        for kind in ("duplicate","backward","lost_timestamp","nan","gap","future","stale","receipt_gap","offset_jump"):
            with self.subTest(kind=kind):
                self.setUp();self.ingest(1.,1.04);self.now[0]+=.020
                cases={"duplicate":timing(1.,1.06),"backward":timing(.99,1.06),"lost_timestamp":timing(0.,0.),
                       "nan":timing(float('nan'),1.06),"gap":timing(1.04,1.08),"future":timing(1.08,1.06),
                       "stale":timing(1.02,2.)}
                if kind=="receipt_gap":self.now[0]+=.6;sample=timing(1.02,1.06)
                elif kind=="offset_jump":self.now[0]+=.2;sample=timing(1.02,1.06)
                else:sample=cases[kind]
                with self.assertRaises(InputTimingError):self.clock.ingest(PCM,FRAME_SAMPLES,sample)
        for data,frames in ((PCM[:-2],FRAME_SAMPLES),(PCM,319),(PCM,True)):
            with self.assertRaises(InputTimingError):self.clock.ingest(data,frames,None)

    def test_missing_driver_clock_explicitly_unverified_still_bounded(self):
        first=self.clock.ingest(PCM,FRAME_SAMPLES,timing(0.,0.));self.assertFalse(self.clock.timestamp_available)
        self.assertIsNone(first.adc_started_at);self.assertEqual(self.clock.queued_pcm(first),PCM)
        self.now[0]+=.501
        with self.assertRaises(InputTimingError):self.clock.queued_pcm(first)

    def test_pre_hold_samples_never_enters_actual_command_wire(self):
        clock=[5.];gate=CommandTurn(clock=lambda:clock[0],final_capture=True)
        revision=gate.press();self.assertIsNotNone(revision)
        gate.capture(PCM,captured_at=4.999)  # delayed ADC block began before exact intent
        clock[0]+=.04;gate.capture(PCM,captured_at=5.02)
        self.assertTrue(gate.release(revision))
        delivered=[]
        while (event:=gate.next_wire()) is not None:
            delivered.append(event.kind);gate.sent(event)
        self.assertEqual(delivered,["start","audio","end"])

    def test_playback_late_arrival_not_new_handsfree_quiet(self):
        clock=[0.];gate=CommandTurn(clock=lambda:clock[0],final_capture=True,hands_free=True)
        gate.note_playback();clock[0]=PLAYBACK_QUIET_SECONDS+.05
        self.assertTrue(gate.handsfree_capture_ready())
        self.assertFalse(gate.handsfree_capture_ready(PLAYBACK_QUIET_SECONDS-.001))
        self.assertTrue(gate.handsfree_capture_ready(PLAYBACK_QUIET_SECONDS+.01))

    def test_bad_callback_revokes_inflight_deliberate_voice_and_closes_capture(self):
        stop=threading.Event();gate=CommandTurn();audio=live._Audio(test_live_guidance.FakeSD(),stop,command_turn=gate)
        audio._mic_clock=self.clock;gate.press()
        audio._mic_callback(PCM,320,timing(1.,1.04),SimpleNamespace(input_overflow=False))
        self.now[0]+=.02
        audio._mic_callback(PCM,320,timing(1.,1.06),SimpleNamespace(input_overflow=False))
        self.assertTrue(audio.failed.is_set());self.assertEqual(audio.failure,"microphone_timing")
        self.assertTrue(gate.closed);self.assertIsNone(gate.next_wire())
        audio.close()

    def test_stale_queued_pcm_never_reaches_actual_async_sender(self):
        stop=threading.Event();audio=live._Audio(test_live_guidance.FakeSD(),stop)
        audio._mic_clock=self.clock;audio._mic_callback(PCM,320,timing(1.,1.04),SimpleNamespace(input_overflow=False))
        self.now[0]+=.51
        class NoNetwork:
            async def send(self,*_a,**_kw):raise AssertionError("No stale PCM transfer")
        progress=SimpleNamespace(sent_pcm=False)
        with self.assertRaises(live.LiveFailure) as raised:
            asyncio.run(live._microphone(NoNetwork(),audio,stop,progress,lambda *_:None))
        self.assertEqual(raised.exception.category,"microphone_timing");self.assertFalse(progress.sent_pcm);audio.close()

    def test_one_sounddevice_capture_and_one_playback_stream(self):
        stop=threading.Event();sd=test_live_guidance.FakeSD();audio=live._Audio(sd,stop)
        audio.open()
        try:
            self.assertEqual([stream.kind for stream in sd.streams],["output","input"])
            self.assertEqual(audio._mic_clock.queued_pcm(audio.mic.get_nowait()),test_live_guidance.MIC)
            self.assertTrue(audio.mic.empty())
        finally:audio.close()
