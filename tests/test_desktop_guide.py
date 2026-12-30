"""Boundary tests plus optional actual selected Windows Chrome point marker."""
from dataclasses import replace
import ctypes as C
import secrets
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
from skydive_assist import native_popup as popup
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

    def test_label_clipped_to_exact_client_and_cannot_be_silently_omitted(self):
        geom = (-200, -100, 160, 100)
        for point in ((0,0), (1,0), (0,1), (1,1), (0.5,0.5)):
            placement = guide._placement(geom, point, "Approved label")
            self.assertIsNotNone(placement.label)
            l,t,r,b = placement.bounds
            self.assertTrue(-200 <= l < r <= -40 and -100 <= t < b <= 0)
            lx,ly,rx,by = placement.label
            self.assertTrue(l <= lx < rx <= r and t <= ly < by <= b)
        with self.assertRaises(Rejected):
            guide._placement((0,0,20,20),(0.5,0.5),"Too small")
        with self.assertRaises(Rejected):
            guide._placement((0,0,300,300),(0.5,0.5),"x"*61)
        with self.assertRaises(Rejected):
            guide._placement((0,0,300,300),(0.5,0.5),"unsafe\x00label")

    def test_popup_shared_show_rejects_focus_style_or_geometry_failure(self):
        bounds=(1,2,30,40)
        with patch.object(popup,"_SetWindowPos",return_value=True,create=True) as pos, patch.object(
                native,"HWND",side_effect=lambda x:x,create=True), patch.object(
                native,"IsWindowVisible",return_value=True,create=True), patch.object(
                popup,"_rect",return_value=bounds), patch.object(
                popup,"_GetWindowLong",return_value=popup.EX_STYLES,create=True) as style, patch.object(
                native,"GetForegroundWindow",return_value=9,create=True) as focus:
            popup._show_verified_topmost(5,bounds,9)
            pos.assert_called_once_with(5,-1,1,2,29,38,popup.SWP_NOACTIVATE|popup.SWP_SHOWWINDOW)
            style.return_value=0
            with self.assertRaisesRegex(Rejected,"GUIDE-SHOW-READBACK"):
                popup._show_verified_topmost(5,bounds,9)
            style.return_value=popup.EX_STYLES
            focus.return_value=10
            with self.assertRaisesRegex(Rejected,"GUIDE-SHOW-READBACK"):
                popup._show_verified_topmost(5,bounds,9)
            pos.return_value=False
            with self.assertRaisesRegex(Rejected,"GUIDE-SHOW-API"):
                popup._show_verified_topmost(5,bounds,9)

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


@unittest.skipUnless(sys.platform == "win32", "Native popup primitives require Windows")
class NativePopupPrimitiveTests(unittest.TestCase):
    def test_real_popup_primitive_label_hit_test_styles_and_nonactivation(self):
        """Actual owned native HWND; not external app/task or parity proof."""
        import tkinter as tk
        root = tk.Tk()
        root.geometry("320x220+80+80")
        root.update()
        self.addCleanup(root.destroy)
        placement = popup._placement((100, 100, 360, 280), (.5,.5), "Reviewed label")
        state = {"painted": False, "paint_failed": False}
        @native.WNDPROC
        def proc(hwnd,msg,wp,lp):
            if msg == 0x0084:
                return -1
            if msg == 0x0021:
                return 3
            if msg == 0x0014:
                return 1
            if msg == 0x000f:
                try:
                    popup._paint(hwnd, placement, "Reviewed label")
                    state["painted"] = True
                except Exception:
                    state["paint_failed"] = True
                return 0
            return popup._DefProc(hwnd,msg,wp,lp)
        name = "AeroPopupPrimitiveTest_" + secrets.token_hex(8)
        instance = popup._GetModuleHandle(None)
        klass = popup._WNDCLASS(0,proc,0,0,instance,None,None,None,None,name)
        self.assertTrue(popup._RegisterClass(C.byref(klass)))
        hwnd = None
        try:
            l,t,r,b = placement.bounds
            foreground = native.GetForegroundWindow()
            hwnd = popup._CreateWindow(popup.EX_STYLES,name,"Aero reviewed guide",
                                       0x80000000,l,t,r-l,b-t,None,None,instance,None)
            self.assertTrue(hwnd)
            self.assertTrue(popup._Layered(hwnd,popup.TRANSPARENT_KEY,255,1))
            popup._show_verified_topmost(hwnd, placement.bounds, foreground)
            self.assertTrue(native.IsWindowVisible(hwnd))
            self.assertEqual(popup._rect(hwnd),placement.bounds)
            self.assertEqual(popup._GetWindowLong(hwnd,-20)&popup.EX_STYLES,popup.EX_STYLES)
            popup._InvalidateRect(hwnd,None,True)
            popup._UpdateWindow(hwnd)
            self.assertTrue(state["painted"] and not state["paint_failed"])
            self.assertTrue(popup._hit_transparent(hwnd,placement.center))
            self.assertEqual(native.GetForegroundWindow(),foreground)
        finally:
            if hwnd:
                popup._ShowWindow(hwnd,0)
                popup._DestroyWindow(hwnd)
            popup._UnregisterClass(name,instance)
        self.assertFalse(native.IsWindow(hwnd))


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
            marker = guide.DesktopGuide(root.winfo_id(), target, frame, action, cancel=cancelled, label=action.text)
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
                                                                 point, action.text).bounds)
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
