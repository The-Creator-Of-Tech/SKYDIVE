"""Scalar RMS from actual PCM; portable bounds/expiry tests."""
import struct
import unittest

from skydive_assist.audio_meter import AudioMeter, MAX_METER_BYTES, pcm_level


class PcmMeterTests(unittest.TestCase):
    def test_actual_little_endian_pcm_normalization_and_malformed_input(self):
        pcm = struct.pack("<hhhh", 16384, -16384, 16384, -16384)
        self.assertEqual(pcm_level(pcm), .5)
        self.assertEqual(pcm_level(memoryview(pcm)), .5)
        self.assertEqual(pcm_level(struct.pack("<h", -32768)), 1.0)
        self.assertEqual(pcm_level(b"\x00" * 8), 0.0)
        for invalid in (None, "PCM", b"", b"\x01", memoryview(pcm)[::2]):
            self.assertEqual(pcm_level(invalid), 0.0)

    def test_meter_caps_sample_work_at_fresh_tail(self):
        tail = struct.pack("<h", 8192) * (MAX_METER_BYTES // 2)
        older = struct.pack("<h", 32767) * (MAX_METER_BYTES // 2)
        self.assertEqual(pcm_level(older + tail), .25)

    def test_readings_are_real_fresh_source_specific_and_closing_erases(self):
        now = [0.0]
        meter = AudioMeter(lambda: now[0])
        audio = struct.pack("<h", 8192)
        meter.observe("unknown", audio)
        self.assertEqual(meter.reading(), ("idle", 0.0))
        meter.observe("mic", audio)
        self.assertEqual(meter.reading(), ("listening", .25))
        meter.observe("speaker", struct.pack("<h", 16384))
        self.assertEqual(meter.reading(), ("speaking", .5))
        now[0] = .3
        self.assertEqual(meter.reading(), ("idle", 0.0))
        meter.observe("mic", audio)
        meter.close()
        meter.observe("speaker", audio)
        self.assertEqual(meter.reading(), ("idle", 0.0))
        self.assertEqual(meter.samples, {})

    def test_poll_does_not_create_new_snapshot_or_freshen_old_callback(self):
        now=[0.]
        meter=AudioMeter(lambda:now[0])
        meter.observe("mic",struct.pack("<h",8192))
        one=meter.reading_sample()
        self.assertEqual(one[:2],("listening",.25))
        now[0]=.1
        self.assertEqual(meter.reading_sample(),one)
        self.assertEqual(one[2].sampled_at,0.)
        for invalid in (None,b"",b"\0"):
            meter.observe("mic",invalid)
            self.assertEqual(meter.reading_sample(),one)
        meter.observe("mic",struct.pack("<h",8192)) # same RMS is a new callback
        two=meter.reading_sample()
        self.assertNotEqual(two[2],one[2])
        self.assertEqual(two[2].sequence,one[2].sequence+1)
        now[0]=.4
        self.assertEqual(meter.reading_sample(),("idle",0.,None))
