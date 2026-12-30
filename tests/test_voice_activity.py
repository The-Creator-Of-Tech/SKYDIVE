"""Exercise actual vendored Freefall algorithms with synthetic PCM, not ASR."""
import struct
import unittest

from skydive_assist.voice_activity import (LocalVoiceActivity, append_review_fragment,
                                           has_review_words, is_stop_only)
from skydive_assist.vendor_freefall_audio.vad import EnergyVAD, rms_dbfs

SILENT=bytes(640)
LOUD=struct.pack('<h',6000)*320


class LocalVoiceTests(unittest.TestCase):
    def test_actual_vendored_energy_vad_onset_and_adaptive_end(self):
        vad=EnergyVAD(rate=16000,hangover_per_s_ms=800,max_hangover_ms=2500)
        self.assertLess(rms_dbfs(SILENT),-100)
        self.assertGreater(rms_dbfs(LOUD),-45)
        for _ in range(20): self.assertEqual(vad.feed(SILENT,emit_speech=False),[])
        for _ in range(4): self.assertEqual(vad.feed(LOUD,emit_speech=False),[])
        self.assertEqual([e.kind for e in vad.feed(LOUD,emit_speech=False)],["start"])
        # Adaptive hangover for the actual utterance; a final end occurs once.
        events=[]
        for _ in range(150): events.extend(vad.feed(SILENT,emit_speech=False))
        self.assertEqual([e.kind for e in events],["end"])

    def test_revocation_latch_has_no_pcm_or_text_output_and_rearms(self):
        v=LocalVoiceActivity()
        for _ in range(4): v.feed(LOUD)
        self.assertFalse(v.take_onset())
        v.feed(LOUD)
        self.assertIs(v.take_onset(),True);self.assertIs(v.take_onset(),False)
        for _ in range(150): v.feed(SILENT)
        for _ in range(5): v.feed(LOUD)
        self.assertTrue(v.take_onset())
        v.close()
        self.assertIsNone(v._vad) # raw upstream buffer discarded
        for _ in range(5): v.feed(LOUD)
        self.assertFalse(v.take_onset())

    def test_actual_playback_suppresses_local_heuristic_not_provider(self):
        now=[0.0];v=LocalVoiceActivity(clock=lambda:now[0])
        for _ in range(4): v.feed(LOUD)
        v.playback()
        self.assertIsNone(v._vad)
        for _ in range(12): v.feed(LOUD)
        self.assertFalse(v.take_onset())
        now[0]=.39
        for _ in range(12): v.feed(LOUD)
        self.assertFalse(v.take_onset())
        now[0]=.41
        for _ in range(4): v.feed(LOUD)
        self.assertFalse(v.take_onset())
        v.feed(LOUD)
        self.assertTrue(v.take_onset())

    def test_malformed_frame_never_becomes_activity(self):
        v=LocalVoiceActivity()
        for data in (b'',b'\x01',b'\x00'*642,bytearray(640)):
            with self.assertRaises(ValueError):v.feed(data)
        self.assertFalse(v.take_onset())

    def test_whole_stop_only_rejects_task_directives_not_other_words(self):
        for text in ('stop','Stop please','(clears throat) Stop.','रुको','बंद करो','Ruko!','bas karo bro'):
            self.assertTrue(is_stop_only(text),text)
        for text in ('stop the timer','open Notepad','ruko Java search karo','write (stop now)'):
            self.assertFalse(is_stop_only(text),text)

    def test_fragment_buffer_preserves_upstream_raw_piece_spacing_and_bounds(self):
        current=append_review_fragment('','Open Note')
        current=append_review_fragment(current,'pad')
        current=append_review_fragment(current,' and type (2024)')
        self.assertEqual(current,'Open Notepad and type (2024)')
        self.assertEqual(append_review_fragment(current,current+' sales'),current+' sales')
        self.assertIsNone(append_review_fragment('x'*998,'more'))
        self.assertFalse(has_review_words('[BLANK_AUDIO]'));self.assertFalse(has_review_words('(coughing)'))
        self.assertTrue(has_review_words('search (2024) revenue'))


if __name__=='__main__':unittest.main()
