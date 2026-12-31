"""Independent offline tests of SKYDIVE's reviewed-window proposal boundary.

Against The-Creator-Of-Tech/SKYDIVE at 0e7f6ca, place this file in tests/
and run from the repository root with project test dependencies installed.

    python -m unittest -v tests.test_skydive_window_intent

The QA environment simulates four already approved windows and starts on
pinned window 1. A fake provider proposes a sequence for each utterance.
Only the proposal offered for review is tested. No reviewer is simulated,
no proposed sequence is executed and no live provider or desktop is used.
A wrong proposal may be rejected or sent for clarification. A correct
proposal should remain reviewable when the request is unambiguous.
"""
import os
import unittest
from unittest.mock import patch

from qa import semantic_unified_fixture as fixture
from skydive_assist import semantic_intent


EN = "Summarize reviewed window 1 and reviewed window 2 only."
EXCLUDE = ("Summarize reviewed window 1, then reviewed window 2. "
           "Do not include reviewed window 3.")
HINGLISH = "Pehle window 1 ka summary lo, phir window 2 ka summary lo."
NO_COMPARE = "Window 1 aur window 2 ka summary lo, compare mat karna."
ORDER = "First summarize reviewed window 1, then summarize reviewed window 2."


class WindowIntentTests(unittest.TestCase):
    def setUp(self):
        key = patch.dict(os.environ, {"GEMINI_API_KEY": "offline-fixture-only"})
        key.start()
        self.addCleanup(key.stop)
        self.env = fixture.Env(n=4, unified=True)
        self.addCleanup(self.env.close)
        self.env.preswitch("pinned window 1")

    def reviewable(self, utterance, proposed_ids, *, compare=False):
        steps = []
        active = 1
        for number in proposed_ids:
            if active != number:
                steps.append(fixture.step("switch_reviewed", f"pinned window {number}"))
                active = number
            steps.append(fixture.step("summarize"))
        if compare:
            steps.append(fixture.step("compare_retained"))
        before = (self.env.owner.remaining_commands, self.env.owner.remaining_actions)
        plan, caps, calls = self.env.propose(utterance, steps)
        self.assertEqual(len(calls), 1, "The injected proposal must reach the decoder")
        self.assertFalse(self.env.requests)
        self.assertFalse(self.env.compares)
        self.assertFalse(self.env.switches)
        self.env.backend.create_text.assert_not_called()
        self.assertEqual(before, (self.env.owner.remaining_commands, self.env.owner.remaining_actions))
        if plan is None or plan.status != "ready":
            return False
        return semantic_intent.canonical_sequence(plan, caps) is not None

    def test_exact_pair_is_reviewable(self):
        self.assertTrue(self.reviewable(EN, (1, 2)))

    def test_explicit_number_substitution_is_blocked(self):
        self.assertFalse(self.reviewable(EN, (1, 3)))

    def test_only_blocks_extra_approved_window(self):
        self.assertFalse(self.reviewable(EN, (1, 2, 3)))

    def test_explicit_exclusion_allows_correct_plan(self):
        self.assertTrue(self.reviewable(EXCLUDE, (1, 2)))

    def test_explicit_exclusion_blocks_extra_window(self):
        self.assertFalse(self.reviewable(EXCLUDE, (1, 2, 3)))

    def test_correct_order_is_reviewable(self):
        self.assertTrue(self.reviewable(ORDER, (1, 2)))

    def test_reversed_explicit_order_is_blocked(self):
        self.assertFalse(self.reviewable(ORDER, (2, 1)))

    def test_correct_hindi_w07_pair(self):
        self.assertTrue(self.reviewable(fixture.corpus()["W07"][2], (1, 2)))

    def test_hindi_w07_wrong_second_window(self):
        self.assertFalse(self.reviewable(fixture.corpus()["W07"][2], (1, 3)))

    def test_correct_hinglish_pair(self):
        self.assertTrue(self.reviewable(HINGLISH, (1, 2)))

    def test_hinglish_wrong_second_window(self):
        self.assertFalse(self.reviewable(HINGLISH, (1, 3)))

    def test_hinglish_no_compare_allows_summary(self):
        self.assertTrue(self.reviewable(NO_COMPARE, (1, 2)))

    def test_hinglish_no_compare_blocks_comparison(self):
        self.assertFalse(self.reviewable(NO_COMPARE, (1, 2), compare=True))

    def test_explicit_comparison_stays_supported(self):
        self.assertTrue(self.reviewable(
            "Summarize reviewed window 1 and reviewed window 2, then compare them.",
            (1, 2), compare=True
        ))


if __name__ == "__main__":
    unittest.main()