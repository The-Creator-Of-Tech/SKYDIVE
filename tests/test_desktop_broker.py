"""Policy/epoch/lifecycle tests. Native hardware is tested by native adapter tests."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import threading
import unittest
from urllib.parse import quote_plus

from PIL import Image

from skydive_assist import desktop_broker as d
from skydive_assist.session import Rejected


def image():
    out = BytesIO()
    Image.new("RGB", (100, 100), "white").save(out, format="PNG")
    return out.getvalue()


PNG = image()
QUERY = "public weather research"
DRAFT = "Synthetic draft\nsecond line"
PATH = r"C:\Users\Tester\Documents\approved.txt"


def identity(app="chrome"):
    return d.DesktopIdentity(app, 100, 200, 12345,
                             "C:\\Program Files\\" + app + ".exe", "approved-window")


class Clock:
    def __init__(self):
        self.now = 1.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeTarget:
    """Simulates native receipts only for testing the broker, never a product adapter."""
    def __init__(self, app, clock):
        self.identity = identity(app)
        self.clock = clock
        self.count = 0
        self.captures = 0
        self.issued = []
        self.before_capture = None
        self.on_execute = None
        self.saved_path = ""
        self.saved_sha256 = ""
        self.verified_text = ""
        self.verified_url = "about:blank" if app == "chrome" else ""
        self.settled = False
        self.state_suffix = ""
        self.fail_hash = False
        self.fail_verify = False

    def capture(self):
        self.captures += 1
        if self.before_capture:
            self.before_capture(self)
        app = self.identity.app
        if app == "chrome":
            affordances = ((d.DesktopAffordance("chrome_results", (0, 20, 100, 100)),)
                           if self.settled else
                           (d.DesktopAffordance("chrome_address", (0, 0, 99, 20)),))
        else:
            affordances = (d.DesktopAffordance("notepad_edit", (5, 5, 95, 90)),)
            if self.verified_text and not self.saved_path:
                affordances += (d.DesktopAffordance("notepad_save", (5, 90, 95, 99)),)
        digest = sha256(repr((self.identity, affordances, self.saved_path,
                              self.saved_sha256, self.verified_url,
                              self.verified_text, self.settled,
                              self.state_suffix)).encode()).hexdigest()
        return d.DesktopFrame(self.identity, f"rev-{self.captures}", self.clock(),
                              digest, PNG, 100, 100, affordances, self.settled,
                              self.verified_text, self.verified_url, self.saved_path,
                              self.saved_sha256)

    def execute(self, action, frame, cancel):
        if cancel.is_set():
            raise Rejected("fake adapter cancel")
        self.issued.append(action)
        self.count += 1
        if self.on_execute:
            self.on_execute(self, action, cancel)
        if cancel.is_set():
            raise Rejected("fake adapter cancel")
        if action.kind == "search":
            self.verified_url = "https://www.google.com/search?q=" + quote_plus(action.text)
            self.settled = not self.fail_verify
        if action.kind == "replace_text":
            self.verified_text = "" if self.fail_verify else action.text
        if action.kind == "save_as":
            self.saved_path = action.text
            self.saved_sha256 = "0"*64 if self.fail_hash else sha256(
                self.verified_text.encode("utf-8")).hexdigest()
            self.settled = not self.fail_verify


def broker(app="chrome", *, save=PATH, max_actions=12, ttl_seconds=120):
    clock = Clock()
    target = FakeTarget(app, clock)
    if app == "chrome":
        auth = d.TaskAuthorization(target.identity, "chrome_search", query=QUERY,
                                    max_actions=max_actions, ttl_seconds=ttl_seconds)
    else:
        auth = d.TaskAuthorization(target.identity, "notepad_draft",
                                    draft_text=DRAFT, save_path=save,
                                    max_actions=max_actions, ttl_seconds=ttl_seconds)
    return d.DesktopBroker(auth, target, clock), target, clock


class DesktopBrokerTests(unittest.TestCase):
    def test_real_backend_receipt_requires_verified_exact_public_search(self):
        b, t, _ = broker()
        obs = b.observe()
        receipt = b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
        self.assertTrue(receipt.completed)
        self.assertTrue(b.completed)
        self.assertEqual(receipt.action_count, 1)
        self.assertTrue(d._valid_public_search_url(receipt.frame.verified_url, QUERY))
        self.assertEqual(t.count, 1)
        done = b.step(d.DesktopAction("done", "", "Visible result verified."), receipt.frame)
        self.assertTrue(done.completed)
        self.assertEqual(t.count, 1)
        with self.assertRaises(Rejected):
            b.observe()

    def test_two_verified_notepad_operations_and_save_hash(self):
        b, t, _ = broker("notepad")
        first = b.step(d.DesktopAction("replace_text", "notepad_edit", DRAFT), b.observe())
        self.assertFalse(first.completed)
        self.assertEqual(first.frame.verified_text, DRAFT)
        final = b.step(d.DesktopAction("save_as", "notepad_save"), first.frame)
        self.assertTrue(final.completed)
        self.assertEqual(final.action_count, 2)
        self.assertEqual(final.frame.saved_path, PATH)
        self.assertEqual(final.frame.saved_sha256, sha256(DRAFT.encode()).hexdigest())
        self.assertEqual(final.action.text, "")
        self.assertEqual(t.issued[-1].text, PATH)  # native-only, from user authorization
        self.assertEqual(t.count, 2)

    def test_notepad_without_save_verifies_only_draft(self):
        b, t, _ = broker("notepad", save=None)
        receipt = b.step(d.DesktopAction("replace_text", "notepad_edit", DRAFT), b.observe())
        self.assertTrue(receipt.completed)
        self.assertEqual(receipt.frame.saved_path, "")
        self.assertEqual(t.count, 1)

    def test_unverified_actual_result_halts_and_does_not_claim_completion(self):
        for app in ("chrome", "notepad"):
            with self.subTest(app=app):
                b, t, _ = broker(app)
                t.fail_verify = True
                action = (d.DesktopAction("search", "chrome_address", QUERY)
                          if app == "chrome" else
                          d.DesktopAction("replace_text", "notepad_edit", DRAFT))
                with self.assertRaises(Rejected):
                    b.step(action, b.observe())
                self.assertFalse(b.completed)
                self.assertTrue(b.cancel.is_set())
                self.assertEqual(t.count, 1)

    def test_save_missing_or_wrong_hash_never_reports_complete(self):
        b, t, _ = broker("notepad")
        before = b.step(d.DesktopAction("replace_text", "notepad_edit", DRAFT), b.observe())
        t.fail_hash = True
        with self.assertRaisesRegex(Rejected, "bytes were not verified"):
            b.step(d.DesktopAction("save_as", "notepad_save"), before.frame)
        self.assertFalse(b.completed)
        self.assertTrue(b.cancel.is_set())

    def test_blocks_untrusted_model_actions_and_altered_data(self):
        for action in (
            d.DesktopAction("shell", "chrome_address", "calc.exe"),
            d.DesktopAction("click", "chrome_address"),
            d.DesktopAction("search", "chrome_address", "different query"),
            d.DesktopAction("search", "other_app", QUERY),
            d.DesktopAction("search", "chrome_address", QUERY, (0.5, 0.9)),
            d.DesktopAction("search", "chrome_address", QUERY, (True, 0.1)),
            d.DesktopAction("done", "", "fake complete"),
        ):
            with self.subTest(action=action):
                b, t, _ = broker()
                with self.assertRaises(Rejected):
                    b.step(action, b.observe())
                self.assertEqual(t.count, 0)
                self.assertTrue(b.cancel.is_set())

    def test_guide_is_read_only_and_bound_to_affordance(self):
        b, t, _ = broker()
        receipt = b.step(d.DesktopAction("guide", "chrome_address", "The address bar.",
                                          (0.3, 0.1)), b.observe())
        self.assertFalse(receipt.completed)
        self.assertEqual(t.count, 0)
        self.assertEqual(receipt.action_count, 0)
        done = b.step(d.DesktopAction("search", "chrome_address", QUERY), receipt.frame)
        self.assertTrue(done.completed)

    def test_save_requires_approved_path_and_actual_prior_draft(self):
        for invalid_path in (r"C:\Users\Tester\..\private.txt",
                             r"\\server\share\out.txt", "out.txt", r"C:\test.exe",
                             r"C:\CON.txt", r"C:\test.txt:stream"):
            b, t, _ = broker("notepad", save=None)
            auth = replace(b.authorization, save_path=invalid_path)
            with self.assertRaises(Rejected):
                d.DesktopBroker(auth, t)
        b, t, _ = broker("notepad")
        with self.assertRaises(Rejected):
            b.step(d.DesktopAction("save_as", "notepad_save"), b.observe())
        self.assertEqual(t.count, 0)

    def test_save_path_never_accepted_from_model_even_if_it_matches(self):
        for model_path in (PATH, r"C:\Users\Tester\other.txt"):
            b, t, _ = broker("notepad")
            before = b.step(d.DesktopAction("replace_text", "notepad_edit", DRAFT), b.observe())
            with self.assertRaisesRegex(Rejected, "approved new local"):
                b.step(d.DesktopAction("save_as", "notepad_save", model_path), before.frame)
            self.assertEqual(t.count, 1)
            self.assertTrue(b.cancel.is_set())

    def test_fresh_recapture_detects_changed_state_and_limits_stale_retries(self):
        b, t, _ = broker()
        for i in range(3):
            obs = b.observe()
            t.state_suffix = str(i+1)
            with self.assertRaisesRegex(Rejected, "state changed"):
                b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
            self.assertEqual(t.count, 0)
        self.assertTrue(b.cancel.is_set())

    def test_observation_is_one_time_and_stale_revisions_never_dispatch(self):
        b, t, _ = broker()
        prior = b.observe()
        current = b.observe()
        self.assertNotEqual(prior.revision, current.revision)
        with self.assertRaisesRegex(Rejected, "observation changed"):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), prior)
        self.assertEqual(t.count, 0)

    def test_preview_cadence_and_semantic_change_invalidates_old_proposal(self):
        b, t, clock = broker()
        original = b.observe()
        self.assertIsNone(b.preview())
        clock.advance(1)
        preview = b.preview()
        self.assertNotEqual(preview.revision, original.revision)
        self.assertIsNone(b.preview())
        # Same state local preview does not replace original authorization.
        t.state_suffix = "changed"
        clock.advance(1)
        b.preview()
        t.state_suffix = ""  # even returning to old state does not restore approval
        with self.assertRaisesRegex(Rejected, "observation changed"):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), original)
        self.assertEqual(t.count, 0)

    def test_stop_during_recapture_cancels_before_dispatch_and_lane_not_queued(self):
        b, t, _ = broker()
        obs = b.observe()
        entered, release = threading.Event(), threading.Event()
        outcome = []

        def block(_):
            entered.set()
            release.wait(2)

        def work():
            try:
                outcome.append(b.step(d.DesktopAction("search", "chrome_address", QUERY), obs))
            except Rejected as reject:
                outcome.append(str(reject))

        t.before_capture = block
        worker = threading.Thread(target=work)
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaisesRegex(Rejected, "No operation was queued"):
                b.preview()
            b.stop()
            self.assertTrue(b.cancel.is_set())
            self.assertEqual(t.count, 0)
        finally:
            release.set()
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertIn("stopped", outcome[0].lower())
        self.assertEqual(t.count, 0)

    def test_takeover_during_inflight_native_action_never_continues(self):
        b, t, _ = broker()
        obs = b.observe()
        t.on_execute = lambda target, action, cancel: b.takeover()
        with self.assertRaises(Rejected):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
        self.assertFalse(b.completed)
        self.assertTrue(b.cancel.is_set())
        self.assertEqual(t.count, 1)  # already entered native executor
        with self.assertRaises(Rejected):
            b.observe()
        self.assertEqual(t.count, 1)

    def test_expired_task_and_frame(self):
        b, t, clock = broker(ttl_seconds=3)
        obs = b.observe()
        clock.advance(4)
        with self.assertRaisesRegex(Rejected, "time limit"):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
        self.assertEqual(t.count, 0)
        b, t, clock = broker()
        obs = b.observe()
        clock.advance(d.MAX_FRAME_AGE+1)
        with self.assertRaisesRegex(Rejected, "observation changed"):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
        self.assertEqual(t.count, 0)

    def test_focus_identity_change_stops_before_native_operation(self):
        b, t, _ = broker()
        obs = b.observe()
        t.identity = replace(t.identity, hwnd=999)
        with self.assertRaisesRegex(Rejected, "identity changed"):
            b.step(d.DesktopAction("search", "chrome_address", QUERY), obs)
        self.assertEqual(t.count, 0)

    def test_url_verification_is_exact_origin_path_and_query(self):
        approved = "https://www.google.com/search?q=" + quote_plus(QUERY)
        self.assertTrue(d._valid_public_search_url(approved, QUERY))
        for url in (
            approved.replace("https", "http", 1),
            approved.replace("www.google.com", "www.google.com.evil.test"),
            approved.replace("/search", "/other"),
            approved + "&q=another",
            approved.replace("www.google.com", "user@www.google.com"),
        ):
            self.assertFalse(d._valid_public_search_url(url, QUERY))


if __name__ == "__main__":
    unittest.main()
