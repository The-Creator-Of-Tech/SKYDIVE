"""Deliberate-capture boundary tests; no microphone, Gemini or desktop used."""
import unittest

from skydive_assist.command_turn import CommandTurn, CommandWireEvent, PCM_BYTES

PCM=b"\x01\x00" * (PCM_BYTES//2)


class CommandTurnTests(unittest.TestCase):
    def setup(self):
        self.now=0.0
        return CommandTurn(clock=lambda:self.now)

    def drain(self, gate):
        events=[]
        while True:
            event=gate.next_wire()
            if event is None:
                return events
            events.append(event)
            self.assertIsNone(gate.next_wire())  # no overlap while one is in flight
            self.assertTrue(gate.sent(event))

    def turn(self,gate):
        revision=gate.press()
        self.assertIsNotNone(revision)
        self.assertTrue(gate.blocks_playback())
        gate.capture(PCM)
        self.assertTrue(gate.release(revision))
        self.assertTrue(gate.blocks_playback())
        self.assertEqual([e.kind for e in self.drain(gate)], ["start","audio","end"])
        self.assertFalse(gate.blocks_playback())
        return revision

    @staticmethod
    def fragment(start="0s",end="0.020s",text="Open Chrome"):
        return {"text":text,"startOffset":start,"endOffset":end}

    def test_idle_and_post_release_pcm_not_uploaded(self):
        gate=self.setup()
        gate.capture(PCM)
        self.assertIsNone(gate.next_wire())
        revision=gate.press()
        gate.capture(PCM)
        self.assertFalse(gate.release(revision+1))
        self.assertTrue(gate.release(revision))
        gate.capture(PCM)
        events=self.drain(gate)
        self.assertEqual(events,[CommandWireEvent(revision,"start"),CommandWireEvent(revision,"audio",PCM),CommandWireEvent(revision,"end")])
        gate.capture(PCM)
        self.assertIsNone(gate.next_wire())

    def test_only_sent_released_interval_reviewable_single_use(self):
        gate=self.setup()
        revision=gate.press()
        gate.capture(PCM)
        self.assertIsNone(gate.review_fragment(self.fragment()))  # still held
        gate.release(revision)
        self.assertIsNone(gate.review_fragment(self.fragment()))  # queued not sent
        self.drain(gate)
        for invalid in ({"text":"missing offsets"},self.fragment("0s","2s"),
                        self.fragment("0s","0.0001s"), self.fragment(text="\0evil"),
                        self.fragment("0s","0s"),self.fragment("0.020s","0s")):
            self.assertIsNone(gate.review_fragment(invalid))
        self.assertFalse(gate.claim_proposal(revision))
        self.assertEqual(gate.review_fragment(self.fragment()),revision)
        self.assertFalse(gate.valid_review(revision))
        self.assertTrue(gate.claim_proposal(revision))
        self.assertTrue(gate.valid_review(revision))
        self.assertFalse(gate.claim_proposal(revision))
        self.assertIsNone(gate.review_fragment(self.fragment()))  # later/duplicate input revokes prior review
        self.assertFalse(gate.valid_review(revision))

    def test_delayed_nonoverlapping_fragment_invalidates_claim(self):
        gate=self.setup();revision=gate.press()
        gate.capture(PCM);gate.capture(PCM);gate.release(revision);self.drain(gate)
        self.assertEqual(gate.review_fragment(self.fragment("0s","0.020s","Open")),revision)
        self.assertTrue(gate.claim_proposal(revision));self.assertTrue(gate.valid_review(revision))
        self.assertIsNone(gate.review_fragment(self.fragment("0.020s","0.040s","Wait, don't")))
        self.assertFalse(gate.valid_review(revision));self.assertFalse(gate.claim_proposal(revision))

    def test_early_signal_revokes_claim_without_waiting_for_text(self):
        gate=self.setup();revision=self.turn(gate)
        self.assertEqual(gate.review_fragment(self.fragment()),revision)
        self.assertTrue(gate.claim_proposal(revision));self.assertTrue(gate.valid_review(revision))
        gate.revoke_review()
        self.assertFalse(gate.valid_review(revision));self.assertFalse(gate.claim_proposal(revision))

    def test_next_hold_revokes_old_review_and_audio_offsets(self):
        gate=self.setup();first=self.turn(gate)
        self.assertEqual(gate.review_fragment(self.fragment()),first)
        self.assertTrue(gate.claim_proposal(first))
        second=self.turn(gate)
        self.assertFalse(gate.valid_review(first))
        self.assertFalse(gate.claim_proposal(first))
        self.assertIsNone(gate.review_fragment(self.fragment()))  # late prior input
        self.assertEqual(gate.review_fragment(self.fragment("0.020s","0.040s","Open Notepad")),second)
        self.assertTrue(gate.claim_proposal(second))

    def test_playback_recent_or_racing_capture_rejected(self):
        gate=self.setup();old=self.turn(gate)
        gate.review_fragment(self.fragment());gate.claim_proposal(old)
        gate.note_playback();self.assertIsNone(gate.press())
        self.assertFalse(gate.valid_review(old))
        self.now=.36;revision=gate.press();self.assertIsNotNone(revision)
        gate.note_playback()  # race: actual speaker emitted bytes while held
        self.assertTrue(gate.failed)
        self.assertFalse(gate.release(revision));self.assertIsNone(gate.next_wire())
        self.assertIsNone(gate.review_fragment(self.fragment()))

    def test_capture_limit_and_expired_hold_fail_closed(self):
        gate=self.setup();revision=gate.press()
        self.now=21.0
        self.assertIsNone(gate.next_wire())
        self.assertTrue(gate.failed)
        self.assertFalse(gate.release(revision))
        gate=self.setup();gate.press()
        for _ in range(33):gate.capture(PCM)
        self.assertTrue(gate.failed);self.assertIsNone(gate.next_wire())

    def test_invalid_transport_event_or_close_never_releases_review(self):
        gate=self.setup();revision=gate.press()
        actual=gate.next_wire()
        self.assertFalse(gate.sent(CommandWireEvent(revision,"start")))  # same value, forged instance
        self.assertTrue(gate.failed)
        self.assertFalse(gate.sent(actual))
        gate=self.setup();revision=self.turn(gate)
        gate.review_fragment(self.fragment());gate.claim_proposal(revision)
        gate.close()
        self.assertTrue(gate.closed);self.assertFalse(gate.valid_review(revision))
        self.assertFalse(gate.claim_proposal(revision));self.assertIsNone(gate.press())
        self.assertIsNone(gate.next_wire())

if __name__=='__main__':unittest.main()
