"""Exact task runner uses the actual broker; fake adapter is test-only hardware boundary."""
import unittest
from unittest.mock import patch

from skydive_assist.desktop_runner import run_exact_scoped_task
from skydive_assist.desktop_broker import DesktopReceipt
from skydive_assist.session import Rejected
from tests.test_desktop_broker import broker, DRAFT, PATH, QUERY


class ExactTaskRunnerTests(unittest.TestCase):
    def execute(self, b, target, events, **kwargs):
        preview = target.capture()
        with patch("skydive_assist.desktop_runner.plan") as planner:
            result = run_exact_scoped_task(b, preview, lambda *event: events.append(event), **kwargs)
        planner.assert_not_called()
        return result

    def test_actual_broker_exact_search_receipt_without_remote_planner(self):
        b, t, _ = broker()
        events = []
        result = self.execute(b, t, events)
        self.assertIs(type(result), DesktopReceipt)
        self.assertTrue(result.completed)
        self.assertEqual(t.count, 1)
        self.assertEqual(t.issued[0].text, QUERY)
        self.assertEqual(events[-1][0], "idle")
        self.assertIn("Native Chrome search verified", events[-1][1])
        self.assertTrue(b.cancel.is_set())

    def test_actual_broker_verified_draft_unsaved(self):
        b, t, _ = broker("notepad", save=None)
        events = []
        result = self.execute(b, t, events)
        self.assertTrue(result.completed)
        self.assertEqual(t.count, 1)
        self.assertEqual(result.frame.verified_text, DRAFT)
        self.assertEqual(result.frame.saved_path, "")
        self.assertIn("unsaved", events[-1][1])

    def test_actual_broker_new_save_path_and_digest_verified(self):
        b, t, _ = broker("notepad")
        events = []
        result = self.execute(b, t, events)
        self.assertTrue(result.completed)
        self.assertEqual(result.action_count, 2)
        self.assertEqual(t.issued[-1].text, PATH)
        self.assertEqual(result.frame.saved_path, PATH)
        self.assertTrue(result.frame.saved_sha256)
        self.assertIn(result.frame.saved_sha256, events[-1][1])
        self.assertTrue(b.cancel.is_set())

    def test_changed_preview_prevents_all_native_dispatch(self):
        b, t, _ = broker("notepad")
        preview = t.capture()
        t.state_suffix = "changed"
        with self.assertRaises(Rejected):
            run_exact_scoped_task(b, preview, lambda *event: None)
        self.assertEqual(t.count, 0)
        self.assertTrue(b.cancel.is_set())

    def test_stale_between_observation_and_dispatch_never_retries(self):
        b, t, _ = broker()
        preview = t.capture()
        def changed(*event):
            if event[0] == "acting":
                t.state_suffix = "changed after observation"
        with self.assertRaises(Rejected):
            run_exact_scoped_task(b, preview, changed)
        self.assertEqual(t.count, 0)
        self.assertTrue(b.cancel.is_set())

    def test_stop_or_guard_loss_between_verified_draft_and_save(self):
        for stop in (False, True):
            with self.subTest(stop=stop):
                b, t, _ = broker("notepad")
                preview = t.capture()
                events, healthy = [], [True]
                def emit(*event):
                    events.append(event)
                    if event[0] == "acting" and "Save As" in event[1]:
                        if stop:
                            b.stop()
                        else:
                            healthy[0] = False
                with self.assertRaises(Rejected):
                    run_exact_scoped_task(b, preview, emit, guard_ok=lambda: healthy[0])
                self.assertEqual(t.count, 1)
                self.assertFalse(any(e[0] == "idle" for e in events))
                self.assertTrue(b.cancel.is_set())

    def test_bad_readback_or_saved_digest_never_claims_completed(self):
        for case in ("draft", "save", "search"):
            with self.subTest(case=case):
                b, t, _ = broker("chrome" if case == "search" else "notepad")
                if case == "save":
                    t.fail_hash = True
                else:
                    t.fail_verify = True
                events = []
                with self.assertRaises(Rejected):
                    self.execute(b, t, events)
                self.assertFalse(any(event[0] == "idle" for event in events))
                self.assertFalse(b.completed)
                self.assertTrue(b.cancel.is_set())


if __name__ == "__main__":
    unittest.main()
