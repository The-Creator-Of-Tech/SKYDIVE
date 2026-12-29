"""Pure boundary tests for selected-window vision lifecycle (not native capture proof)."""
from dataclasses import replace
from io import BytesIO
import os
import sys
import threading
import unittest
from unittest.mock import Mock

from PIL import Image

from skydive_assist.desktop_broker import DesktopIdentity, DesktopFrame
from skydive_assist.desktop_native import DesktopTarget
from skydive_assist.session import Rejected
from skydive_assist.vision_session import VisionSession


class VisionSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        identity = DesktopIdentity("chrome", 1, 2, 3, r"C:\Program Files\Google\Chrome\Application\chrome.exe", "test")
        image = BytesIO()
        Image.new("RGB", (2, 2), (1, 2, 3)).save(image, format="PNG")
        self.review = DesktopFrame(identity, "preview", self.now, "state", image.getvalue(), 2, 2)
        # Isolate the controller boundary with a synthetic adapter object.
        # These tests do not exercise or claim actual Windows screen capture.
        self.target = DesktopTarget.__new__(DesktopTarget)
        self.target.identity = identity
        self.target.capture = Mock(side_effect=lambda: replace(
            self.review, revision="frame-" + str(self.now), captured_at=self.now))

    def create(self, **kwargs):
        return VisionSession(self.target, self.review, clock=lambda: self.now, **kwargs)

    def test_fresh_same_scope_at_cadence(self):
        session = self.create()
        first = session.next_frame()
        session.check_delivery(first)
        with self.assertRaises(Rejected):
            session.check_delivery(replace(first, png=first.png))
        self.assertIsNone(session.next_frame())
        self.now += 1
        second = session.next_frame()
        self.assertNotEqual(first.revision, second.revision)
        with self.assertRaises(Rejected):
            session.check_delivery(first)
        session.check_delivery(second)

    def test_changed_content_pauses_without_returning_or_resuming(self):
        session = self.create()
        self.target.capture.side_effect = None
        self.target.capture.return_value = replace(
            self.review, revision="new", verified_url="changed", captured_at=self.now)
        with self.assertRaisesRegex(Rejected, "content changed"):
            session.next_frame()
        self.assertFalse(session.active)
        with self.assertRaises(Rejected):
            session.next_frame()
        self.target.capture.assert_called_once()

    def test_foreground_error_stops_and_clears_delivery(self):
        session = self.create()
        self.target.capture.side_effect = Rejected("Selected application lost foreground.")
        with self.assertRaisesRegex(Rejected, "lost foreground"):
            session.next_frame()
        self.assertFalse(session.active)
        with self.assertRaises(Rejected):
            session.check_delivery(self.review)

    def test_shared_gate_never_queues_behind_native_task(self):
        gate = threading.Lock()
        session = self.create(gate=gate)
        with gate:
            self.assertIsNone(session.next_frame())
            self.target.capture.assert_not_called()
        self.assertIsNotNone(session.next_frame())

    def test_stop_discards_inflight_frame_and_prevents_reentry(self):
        gate = threading.Lock()
        session = self.create(gate=gate)
        entered, finish = threading.Event(), threading.Event()
        def capture():
            entered.set()
            finish.wait(2)
            return replace(self.review, revision="inflight")
        self.target.capture.side_effect = capture
        outcomes = []
        def worker():
            try:
                outcomes.append(session.next_frame())
            except Rejected:
                outcomes.append("stopped")
        thread = threading.Thread(target=worker)
        thread.start()
        self.assertTrue(entered.wait(1))
        try:
            self.assertTrue(session.pending)
            self.assertIsNone(session.next_frame())
            session.stop()
            self.assertFalse(session.active)
            self.assertFalse(gate.acquire(blocking=False))
        finally:
            finish.set()
            thread.join(2)
        self.assertEqual(outcomes, ["stopped"])
        self.assertFalse(session.pending)

    def test_expiry_and_saved_filename_rejection(self):
        session = self.create(ttl_seconds=1)
        self.now += 1
        self.assertFalse(session.active)
        with self.assertRaises(Rejected):
            session.next_frame()
        self.target.capture.assert_not_called()
        review = replace(self.review, saved_path=r"C:\test.txt", captured_at=self.now)
        with self.assertRaises(Rejected):
            VisionSession(self.target, review, clock=lambda: self.now)

    def test_reused_native_frame_and_changed_identity_reject(self):
        session = self.create()
        self.target.capture.side_effect = None
        self.target.capture.return_value = self.review
        with self.assertRaises(Rejected):
            session.next_frame()
        second = self.create()
        self.target.identity = replace(self.target.identity, nonce="different")
        with self.assertRaises(Rejected):
            second.next_frame()
        self.assertFalse(second.active)


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AERO_TEST_VISION_NATIVE") == "1",
                     "Opt-in genuine Windows selected-app observation test")
class NativeVisionTests(unittest.TestCase):
    def test_real_isolated_chrome_fresh_observation(self):
        from skydive_assist.desktop_native import (_chrome_paths, _ISOLATED_CHROME,
                                                  _Foreground, launch_fresh_app)
        from skydive_assist.win32 import set_dpi_awareness
        set_dpi_awareness()
        if not any(os.path.isfile(path) for path in _chrome_paths()):
            self.skipTest("Google Chrome unavailable")
        descriptor = launch_fresh_app("chrome")
        proc, _, _ = _ISOLATED_CHROME[descriptor.pid]
        target = session = None
        try:
            if _Foreground() != descriptor.hwnd:
                self.skipTest("Fresh isolated Chrome did not become foreground")
            target = DesktopTarget(descriptor)
            preview = target.capture()
            self.assertEqual(preview.verified_url, "about:blank")
            session = VisionSession(target, preview, ttl_seconds=20)
            fresh = session.next_frame()
            self.assertNotEqual(fresh.revision, preview.revision)
            self.assertEqual(fresh.identity, preview.identity)
            session.check_delivery(fresh)
            self.assertIsNone(session.next_frame())
            session.stop()
            with self.assertRaises(Rejected):
                session.check_delivery(fresh)
        finally:
            if session:
                session.stop()
            if target:
                target.close()
            # Only exact synthetic process directly launched by this test.
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            _ISOLATED_CHROME.pop(proc.pid, None)
