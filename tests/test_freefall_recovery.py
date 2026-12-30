"""Portable policy test; synthetic receipts, not native desktop evidence."""
import unittest
from dataclasses import replace
from hashlib import sha256

from skydive_assist.agent_session import Observation, AgentReceipt, NextAction
from skydive_assist.semantic_window import SemanticWindow
from skydive_assist.freefall_recovery import CycleGuard

IDENTITY = SemanticWindow(100, 200, 300, r"C:\Program Files\Reader\Reader.exe", "Reader")
OTHER = replace(IDENTITY, hwnd=101)
CID = "ui-" + "a" * 24
APPA, APPB = "app-" + "a"*24, "app-" + "b"*24
DOWN = NextAction("scroll", CID, "down", expected="scroll_changed")
UP = replace(DOWN, direction="up")


def observation(state, revision, identity=IDENTITY):
    return Observation(identity, f"{revision:032x}", float(revision),
                       sha256(str(state).encode()).hexdigest(), b"", 0, 0, ())


def receipt(after, action, count, **changes):
    return replace(AgentReceipt(after, action, True, False, False, count, 1.), **changes)


class RecoveryTest(unittest.TestCase):
    def test_cycle_latches(self):
        guard = CycleGuard(7)
        for i in range(1, 5):
            before = observation((i-1)%2, i*2)
            after = observation(i%2, i*2+1)
            result = guard.record(before, receipt(after, DOWN if i%2 else UP, i), epoch=7)
            self.assertEqual(result.review_required, i==4)
        self.assertTrue(guard.record(observation(3, 12), receipt(observation(4, 13), DOWN, 5), epoch=7).review_required)

    def test_repeated_transition(self):
        guard = CycleGuard(7)
        for i in range(1, 4):
            result = guard.record(observation(0, i*2), receipt(observation(1, i*2+1), DOWN, i), epoch=7)
            self.assertEqual(result.review_required, i==3)

    def test_real_semantic_progress_not_blocked(self):
        guard = CycleGuard(7)
        for i in range(1, 9):
            self.assertFalse(guard.record(observation(i, i*2), receipt(observation(i+1, i*2+1), DOWN, i), epoch=7).review_required)
        self.assertEqual(len(guard._history), 4)

    def test_unknown_effect_and_cancel_epoch_fail_closed(self):
        before, after = observation(1, 1), observation(2, 2)
        for g, r, e in (
            (CycleGuard(7), receipt(after, DOWN, 1, verified=False), 7),
            (CycleGuard(7), receipt(after, DOWN, 1, needs_review=True), 7),
            (CycleGuard(7), receipt(after, DOWN, 1), 8),
            (CycleGuard(7), receipt(after, replace(DOWN, text="do another action"), 1), 7),
            (CycleGuard(7), receipt(observation(1, 2), DOWN, 1), 7),
            (CycleGuard(7), receipt(before, DOWN, 1), 7),
            (CycleGuard(7), receipt(after, DOWN, 1, native_dispatched=False), 7),
        ):
            with self.subTest(r=r, e=e):
                self.assertTrue(g.record(before, r, epoch=e).review_required)

    def test_switch_cycle(self):
        guard = CycleGuard(7, (APPA, APPB))
        for i in range(1, 5):
            a, b, x, y = (APPA, APPB, IDENTITY, OTHER) if i%2 else (APPB, APPA, OTHER, IDENTITY)
            result = guard.record(observation(a, i*2, x), receipt(observation(b, i*2+1, y),
                                  NextAction("switch", b, expected="app_switched"), i),
                                  epoch=7, before_app=a, after_app=b)
            self.assertEqual(result.review_required, i==4)

    def test_per_app_revision_can_repeat_across_distinct_grants(self):
        guard = CycleGuard(7, (APPA, APPB))
        before, after = observation(1, 1), observation(2, 1, OTHER)
        result = guard.record(before, receipt(after, NextAction("switch", APPB, expected="app_switched"), 1),
                              epoch=7, before_app=APPA, after_app=APPB)
        self.assertFalse(result.review_required)
        # The identical revision still fails closed within one target.
        self.assertTrue(guard.record(after, receipt(observation(3, 1, OTHER), DOWN, 2),
                                     epoch=7, before_app=APPB, after_app=APPB).review_required)

    def test_app_identity_drift_and_replayed_action_count(self):
        guard = CycleGuard(7)
        before, after = observation(1, 1), observation(2, 2)
        self.assertFalse(guard.record(before, receipt(after, DOWN, 1), epoch=7).review_required)
        self.assertTrue(guard.record(observation(2, 3), receipt(observation(3, 4), DOWN, 1), epoch=7).review_required)
        guard = CycleGuard(7)
        self.assertFalse(guard.record(before, receipt(after, DOWN, 1), epoch=7).review_required)
        self.assertTrue(guard.record(observation(2, 3, OTHER), receipt(observation(3, 4, OTHER), DOWN, 2), epoch=7).review_required)

    def test_verified_completed_and_note_count_gap(self):
        guard = CycleGuard(7)
        self.assertFalse(guard.record(observation(1, 1), receipt(observation(2, 2), DOWN, 2, completed=True), epoch=7).review_required)

    def test_wait_not_native_input(self):
        wait = NextAction("wait", CID, expected="state_changed")
        self.assertFalse(CycleGuard(7).record(observation(1,1),
            receipt(observation(2,2),wait,1,native_dispatched=False),epoch=7).review_required)


if __name__ == "__main__":
    unittest.main()
