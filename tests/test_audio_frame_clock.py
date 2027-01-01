"""Actual bounded microphone frame processing; synthetic PortAudio timestamps.

No microphone, speaker, model, network or acoustic echo quality is claimed.
"""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock,patch
import unittest

from skydive_assist.audio_frame_clock import SingleMicFrameClock,InputTimingError,FRAME_BYTES,FRAME_SAMPLES,is_verified_mme_input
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

    def test_actual_mme_input_only_metadata_pattern_receipt_only(self):
        # Owner laptop exact PortAudio MME trace: paired 320-frame callbacks,
        # zero currentTime and alternating 0/.020 ADC offsets; no samples used.
        self.clock=SingleMicFrameClock(lambda:self.now[0],verified_mme_input=True)
        for index in range(124):
            if index:self.now[0]+=.000030 if index%2 else .039982
            frame=self.ingest(.020 if index%2 else 0.,0.)
            self.assertEqual(frame.sequence,index+1)
            self.assertIsNone(frame.adc_started_at);self.assertFalse(self.clock.timestamp_available)
            self.assertEqual(self.clock.queued_pcm(frame),PCM)
        self.now[0]+=.501
        with self.assertRaises(InputTimingError):self.clock.queued_pcm(frame)

    def test_partial_clock_is_not_a_general_or_midstream_fallback(self):
        self.ingest(0.,0.)
        with self.assertRaises(InputTimingError):self.ingest(.020,0.)
        for invalid in (timing(1.,0.),timing(.04,0.),timing(.01,0.),timing(-.02,0.),timing(float('nan'),0.),timing(.02,.04)):
            with self.subTest(invalid=invalid):
                self.clock=SingleMicFrameClock(lambda:self.now[0],verified_mme_input=True)
                self.ingest(0.,0.);self.now[0]+=.02
                with self.assertRaises(InputTimingError):self.clock.ingest(PCM,320,invalid)
        for adc in (-.02,1.,.04,.01):
            self.clock=SingleMicFrameClock(lambda:self.now[0],verified_mme_input=True)
            with self.assertRaises(InputTimingError):self.ingest(adc,0.)
        # PortAudio's time origin is not guaranteed positive. A known clock
        # outside the measured MME unavailable profile retains the original
        # elapsed-age/order/freshness checks, not a new absolute-origin veto.
        for adc,current in ((-.02,0.),(-1.,-.96)):
            self.clock=SingleMicFrameClock(lambda:self.now[0]);first=self.ingest(adc,current)
            self.assertTrue(self.clock.timestamp_available);self.assertIsNotNone(first.adc_started_at)
            self.now[0]+=.020;self.ingest(adc+.020,current+.020)
        self.clock=SingleMicFrameClock(lambda:self.now[0])
        with self.assertRaises(InputTimingError):self.ingest(0.,-.01)  # future ADC remains rejected
        self.clock=SingleMicFrameClock(lambda:self.now[0],verified_mme_input=True)
        frame=self.ingest(.0200000001,0.)
        self.assertIsNone(frame.adc_started_at)
        self.clock=SingleMicFrameClock(lambda:self.now[0],verified_mme_input=True)
        self.ingest(1.,1.04);self.now[0]+=.02
        with self.assertRaises(InputTimingError):self.ingest(.02,0.)

    def test_mme_profile_requires_exact_opened_windows_input(self):
        sd=Mock();sd.query_devices.return_value={"index":4,"hostapi":0,"max_input_channels":2}
        sd.query_hostapis.return_value={"name":"MME"}
        stream=SimpleNamespace(device=4,channels=1,blocksize=320,samplerate=16000.)
        self.assertTrue(is_verified_mme_input(sd,stream,platform="win32"))
        sd.query_devices.assert_called_once_with(4,kind="input");sd.query_hostapis.assert_called_once_with(0)
        self.assertFalse(is_verified_mme_input(sd,stream,platform="linux"))
        for incorrect in ({"name":"Windows WASAPI"},{"name":"Windows DirectSound"},{"name":"MME other"}):
            sd.query_hostapis.return_value=incorrect
            self.assertFalse(is_verified_mme_input(sd,stream,platform="win32"))
        sd.query_hostapis.return_value={"name":"MME"};stream.device=True
        self.assertFalse(is_verified_mme_input(sd,stream,platform="win32"))

    def test_actual_audio_binds_mme_profile_before_native_callback(self):
        class MME(test_live_guidance.FakeSD):
            def RawInputStream(self,**kwargs):
                stream=super().RawInputStream(**kwargs)
                stream.device=4;stream.channels=1;stream.blocksize=320;stream.samplerate=16000.
                return stream
            def query_devices(self,index,kind):return {"index":index,"hostapi":0,"max_input_channels":2}
            def query_hostapis(self,index):return {"name":"MME"}
        audio=live._Audio(MME(),threading.Event())
        with patch("skydive_assist.audio_frame_clock.sys.platform","win32"):
            audio.open()
        try:
            # FakeStream's first zero-time callback starts the unknown clock.
            audio._mic_callback(PCM,320,timing(.020,0.),SimpleNamespace(input_overflow=False))
            self.assertFalse(audio.failed.is_set());self.assertFalse(audio._mic_clock.timestamp_available)
            self.assertEqual(audio.mic.qsize(),2)
            audio._mic_callback(PCM,320,timing(.02,.04),SimpleNamespace(input_overflow=False))
            self.assertTrue(audio.failed.is_set());self.assertEqual(audio.failure,"microphone_timing")
        finally:audio.close()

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
