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
