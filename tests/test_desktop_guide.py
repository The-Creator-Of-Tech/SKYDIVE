"""Boundary tests plus optional actual selected Windows Chrome point marker."""
from dataclasses import replace
from io import BytesIO
import os
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from skydive_assist import desktop_guide as guide
from skydive_assist import desktop_native as adapter
from skydive_assist import guide_overlay as popup
from skydive_assist import win32 as native
from skydive_assist.desktop_broker import DesktopAction, DesktopIdentity, DesktopFrame, DesktopAffordance
from skydive_assist.session import Rejected


def approved_frame():
    image = BytesIO()
    Image.new("RGB", (160, 100), "white").save(image, format="PNG")
    identity = DesktopIdentity("chrome", 12, 13, 14, r"C:\Program Files\Chrome.exe", "nonce")
    return DesktopFrame(identity, "approved-revision", time.monotonic(), "native-digest",
                        image.getvalue(), 160, 100,
                        (DesktopAffordance("chrome_address", (0, 0, 159, 30)),),
                        verified_url="about:blank")


class GuideBoundaryTests(unittest.TestCase):
    def test_guide_must_match_verified_identity_point_and_affordance(self):
        frame = approved_frame()
        action = DesktopAction("guide", "chrome_address", "Address field", (0.5, 0.1))
        self.assertEqual(guide._guide_point(frame, action, frame.identity, time.monotonic()),
                         (0.5, 0.1))
        for invalid in (
            DesktopAction("click", "chrome_address", "Click", (0.5,0.1)),
            DesktopAction("guide", "different", "Point", (0.5,0.1)),
            DesktopAction("guide", "chrome_address", "Outside", (0.5,0.9)),
            DesktopAction("guide", "chrome_address", "Invalid", (True,0.1)),
            DesktopAction("guide", "chrome_address", "No point"),
            DesktopAction("guide", "chrome_address", "x"*601, (0.5,0.1)),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(Rejected):
                guide._guide_point(frame, invalid, frame.identity, time.monotonic())
        with self.assertRaises(Rejected):
            guide._guide_point(frame, action, replace(frame.identity, hwnd=70),
                               time.monotonic())
        with self.assertRaises(Rejected):
            guide._guide_point(frame, action, frame.identity, frame.captured_at+11)

    def test_general_client_clipping_at_extreme_points_and_negative_origin(self):
        geom = (-1920, -120, 1920, 1080)
        for point in ((0,0), (1,0), (0,1), (1,1), (0.5,0.5)):
            with self.subTest(point=point):
                placement = guide._placement(geom, point)
                l,t,r,b = placement.bounds
                self.assertTrue(-1920 <= l < r <= 0 and -120 <= t < b <= 960)
                self.assertLessEqual(r-l, 2*popup.RADIUS+7)
                self.assertLessEqual(b-t, 2*popup.RADIUS+7)
                self.assertIsNone(placement.label)
        with self.assertRaises(Rejected):
            guide._placement((0,0,4000,4000), (0.5,0.5))
        with self.assertRaises(Rejected):
            guide._placement((0,0,160,100), (-1,0))

    def test_metadata_checker_detects_change_and_releases_single_slot(self):
        frame = approved_frame()
        instance = guide.DesktopGuide.__new__(guide.DesktopGuide)
        instance.target = Mock()
        instance.target.identity = frame.identity
        instance.identity = frame.identity
        instance.cancel = threading.Event()
        instance._closed = False
        instance._stop = threading.Event()
        instance._checker_stop = threading.Event()
        instance._checker_ok = threading.Event()
        instance._lock = threading.Lock()
        instance._last_check = 0.0
        geometry = (10, 20, frame.width, frame.height)
        self.assertTrue(guide._CHECK_SLOT.acquire(blocking=False))
        with patch.object(guide, "_semantic_now", return_value=(geometry, "changed")):
            instance._check_worker(geometry, frame.state_digest)
        self.assertTrue(instance._stop.is_set())
        self.assertFalse(instance._checker_ok.is_set())
        self.assertFalse(guide._CHECK_SLOT.locked())

    @unittest.skipIf(sys.platform == "win32", "Non-Windows boundary test")
    def test_no_native_marker_on_non_windows(self):
        frame = approved_frame()
        with self.assertRaises(Rejected):
            guide.DesktopGuide(1, object(), frame,
                               DesktopAction("guide", "chrome_address", "Point", (0.5,0.1)))


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AERO_TEST_DESKTOP_NATIVE") == "1",
                     "Opt-in genuine selected-app Windows native guide")
class NativeGuideTest(unittest.TestCase):
    def test_actual_chrome_marker_styles_position_focus_and_cancel(self):
        import tkinter as tk
        native.set_dpi_awareness()
        if not any(os.path.isfile(path) for path in adapter._chrome_paths()):
            self.skipTest("Native Google Chrome executable unavailable")
        root = tk.Tk()
        root.withdraw()
        root.update()
        self.addCleanup(root.destroy)
        descriptor = adapter.launch_fresh_app("chrome")
        proc, _, profile = adapter._ISOLATED_CHROME[descriptor.pid]
        target = None
        marker = None
        cancelled = threading.Event()
        try:
            if adapter._Foreground() != descriptor.hwnd:
                self.skipTest("Fresh isolated Chrome did not become foreground")
            target = adapter.DesktopTarget(descriptor)
            frame = target.capture()
            region = next(a for a in frame.affordances if a.id == "chrome_address")
            l, t, r, b = region.bounds
            point = ((l+r-1)/2/(frame.width-1), (t+b-1)/2/(frame.height-1))
            action = DesktopAction("guide", region.id, "Address bar", point)
            marker = guide.DesktopGuide(root.winfo_id(), target, frame, action, cancel=cancelled)
            foreground = native.GetForegroundWindow()
            marker.show()
            self.assertTrue(marker.visible)
            self.assertTrue(marker._verified_hit_transparent)  # actual own-HWND WM_NCHITTEST returned -1
            self.assertEqual(native.GetForegroundWindow(), foreground)
            hwnd = marker._hwnd
            self.assertTrue(native.IsWindow(hwnd))
            self.assertEqual(popup._GetWindowLong(hwnd, -20) & popup.EX_STYLES,
                             popup.EX_STYLES)
            self.assertEqual(popup._rect(hwnd), guide._placement(adapter._geometry(descriptor.hwnd),
                                                                 point).bounds)
            cancelled.set()
            deadline = time.monotonic()+1
            while marker.visible and time.monotonic() < deadline:
                time.sleep(0.025)
            self.assertFalse(marker.visible)
            self.assertFalse(native.IsWindow(hwnd))
            self.assertEqual(native.GetForegroundWindow(), foreground)
        finally:
            cancelled.set()
            if marker:
                marker.close()
            if target:
                target.close()
            # Only this test's exact isolated Chrome process.
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            adapter._ISOLATED_CHROME.pop(proc.pid, None)


if __name__ == "__main__":
    unittest.main()
