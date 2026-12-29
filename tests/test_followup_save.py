"""Policy and deterministic runner tests for a local follow-up Save As.

The FakeTarget is only a test-boundary adapter. No native desktop or provider
is involved in these tests; native capture/typing/Save As need Windows tests.
"""
from dataclasses import replace
from hashlib import sha256
import threading
import unittest
import weakref
from unittest.mock import patch

from skydive_assist import desktop_broker as d
from skydive_assist.desktop_runner import run_exact_scoped_task
from skydive_assist.session import Rejected
from tests.test_desktop_broker import DRAFT, PATH, FakeTarget, broker


class FollowupSaveTests(unittest.TestCase):
    def draft(self):
        b, target, clock = broker("notepad", save=None)
        approved_preview = b.observe()
        receipt = run_exact_scoped_task(b, approved_preview, lambda *a: None)
        self.assertIs(type(receipt), d.DesktopReceipt)
        self.assertTrue(receipt.completed)
        self.assertEqual(receipt.action_count, 1)
        self.assertEqual(receipt.action, d.DesktopAction("replace_text", "notepad_edit", DRAFT))
        self.assertEqual(receipt.frame.verified_text, DRAFT)
        self.assertEqual(receipt.frame.saved_path, "")
        self.assertTrue(b.cancel.is_set())
        return receipt, target, clock

    def authorization(self, target, **changes):
        auth = d.TaskAuthorization(target.identity, "notepad_save_draft",
                                   draft_text=DRAFT, save_path=PATH,
                                   max_actions=1)
        return replace(auth, **changes)

    def followup(self, receipt, target, clock, **changes):
        return d.DesktopBroker(self.authorization(target, **changes),
                               target, clock, prior_receipt=receipt)

    def test_one_verified_followup_save_no_planner_or_second_replace(self):
        receipt, target, clock = self.draft()
        clock.advance(50)  # historical receipt is not a fresh input observation
        b = self.followup(receipt, target, clock)
        preview = b.observe()
        self.assertNotEqual(preview.revision, receipt.frame.revision)
        events = []
        with patch("skydive_assist.desktop_runner.plan") as planner:
            final = run_exact_scoped_task(b, preview, lambda *event: events.append(event))
        planner.assert_not_called()
        self.assertEqual(final.frame.saved_sha256, sha256(DRAFT.encode()).hexdigest())
        self.assertEqual(final.frame.saved_path, PATH)
        self.assertTrue(final.completed)
        self.assertTrue(b.completed)
        self.assertTrue(b.cancel.is_set())
        self.assertEqual(final.action_count, 1)
        self.assertEqual(final.action, d.DesktopAction("save_as", "notepad_save"))
        self.assertEqual([a.kind for a in target.issued], ["replace_text", "save_as"])
        self.assertEqual(target.issued[-1].text, PATH)  # only adapter receives path
        self.assertIn(final.frame.saved_sha256, events[-1][1])

    def test_missing_forged_and_wrong_target_receipts_are_rejected(self):
        receipt, target, clock = self.draft()
        with self.assertRaises(Rejected):
            d.DesktopBroker(self.authorization(target), target, clock)
        copy = replace(receipt)
        self.assertEqual(copy, receipt)
        self.assertIsNot(copy, receipt)
        with self.assertRaises(Rejected):
            self.followup(copy, target, clock)
        other = FakeTarget("notepad", clock)
        self.assertEqual(other.identity, target.identity)
        with self.assertRaises(Rejected):
            self.followup(receipt, other, clock)
        malformed = replace(receipt, frame=replace(receipt.frame, verified_text=None))
        with self.assertRaises(Rejected):
            self.followup(malformed, target, clock)
        # Invalid requests do not consume the actual receipt.
        self.followup(receipt, target, clock)

    def test_simultaneous_followup_brokers_cannot_both_claim_receipt(self):
        receipt, target, clock = self.draft()
        gate = threading.Barrier(2)
        outcomes = []
        def construct():
            gate.wait()
            try:
                outcomes.append(self.followup(receipt, target, clock))
            except Rejected:
                outcomes.append(None)
        workers = [threading.Thread(target=construct) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(outcomes), 2)
        self.assertEqual(sum(item is not None for item in outcomes), 1)
        self.assertEqual(target.count, 1)

    def test_receipt_provenance_does_not_retain_document_or_target(self):
        receipt, target, clock = self.draft()
        receipt_id = id(receipt)
        receipt_ref = weakref.ref(receipt)
        self.assertIn(receipt_id, d._DRAFT_RECEIPTS)
        del receipt
        self.assertIsNone(receipt_ref())
        self.assertNotIn(receipt_id, d._DRAFT_RECEIPTS)

    def test_mismatched_text_identity_or_bad_path_authorization_is_rejected(self):
        receipt, target, clock = self.draft()
        original_identity = target.identity
        target.identity = replace(original_identity, nonce="different-target")
        with self.assertRaises(Rejected):
            self.followup(receipt, target, clock)
        target.identity = original_identity
        for changes in ({"draft_text": "Different text"}, {"query": "unexpected"},
                        {"save_path": r"C:\Users\Tester\Documents\wrong.exe"},
                        {"save_path": None}, {"max_actions": 2}):
            with self.subTest(changes=changes), self.assertRaises(Rejected):
                self.followup(receipt, target, clock, **changes)
        self.followup(receipt, target, clock)

    def test_completed_receipt_cannot_be_reused_even_after_cancellation(self):
        receipt, target, clock = self.draft()
        b = self.followup(receipt, target, clock)
        b.stop()
        with self.assertRaises(Rejected):
            b.observe()
        with self.assertRaises(Rejected):
            self.followup(receipt, target, clock)
        self.assertEqual(target.count, 1)

    def test_prior_two_step_saved_receipt_does_not_authorize_followup(self):
        b, target, clock = broker("notepad")
        receipt = run_exact_scoped_task(b, target.capture(), lambda *a: None)
        self.assertTrue(receipt.completed)
        self.assertEqual(receipt.action_count, 2)
        self.assertTrue(receipt.frame.saved_path)
        with self.assertRaises(Rejected):
            self.followup(receipt, target, clock)

    def test_changed_unsaved_text_saved_state_and_replayed_observation_block(self):
        for changed in ("text", "saved", "revision"):
            with self.subTest(changed=changed):
                receipt, target, clock = self.draft()
                b = self.followup(receipt, target, clock)
                if changed == "text":
                    target.verified_text += " edited"
                elif changed == "saved":
                    target.saved_path = PATH
                else:
                    target.capture = lambda: receipt.frame
                with self.assertRaises(Rejected):
                    b.observe()
                self.assertTrue(b.cancel.is_set())
                self.assertEqual(target.count, 1)

    def test_followup_blocks_non_save_action_and_model_path(self):
        for action in (d.DesktopAction("replace_text", "notepad_edit", DRAFT),
                       d.DesktopAction("guide", "notepad_edit", "suggestion"),
                       d.DesktopAction("done", "", "pretend verified"),
                       d.DesktopAction("save_as", "notepad_save", PATH),
                       d.DesktopAction("save_as", "notepad_save", "", (0.1, 0.95))):
            with self.subTest(action=action):
                receipt, target, clock = self.draft()
                b = self.followup(receipt, target, clock)
                frame = b.observe()
                with self.assertRaises(Rejected):
                    b.step(action, frame)
                self.assertEqual(target.count, 1)
                self.assertTrue(b.cancel.is_set())

    def test_cancellation_or_manual_edit_before_dispatch_never_saves(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                receipt, target, clock = self.draft()
                b = self.followup(receipt, target, clock)
                events = []
                def emit(*event):
                    events.append(event)
                    if event[0] == "acting":
                        if cancel:
                            b.stop()
                        else:
                            target.verified_text = "different draft"
                with self.assertRaises(Rejected):
                    run_exact_scoped_task(b, target.capture(), emit)
                self.assertTrue(b.cancel.is_set())
                self.assertEqual(target.count, 1)
                self.assertFalse(any(e[0] == "idle" for e in events))

    def test_wrong_saved_hash_does_not_claim_completion(self):
        receipt, target, clock = self.draft()
        b = self.followup(receipt, target, clock)
        target.fail_hash = True
        events = []
        with self.assertRaises(Rejected):
            run_exact_scoped_task(b, target.capture(), lambda *event: events.append(event))
        self.assertFalse(b.completed)
        self.assertTrue(b.cancel.is_set())
        self.assertFalse(any(e[0] == "idle" for e in events))


if __name__ == "__main__":
    unittest.main()
