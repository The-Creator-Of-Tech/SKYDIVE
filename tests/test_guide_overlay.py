"""Portable boundary tests and genuine Windows popup integration tests."""
import ctypes as C
from ctypes import wintypes as W
import math
import sys
import time
import unittest

from skydive_assist import guide_overlay as guide
from skydive_assist import win32 as native
from skydive_assist.session import Rejected


class PlacementTests(unittest.TestCase):
    def assert_inside(self, placement, client):
        left, top, right, bottom = placement.bounds
        self.assertTrue(client[0] <= left < right <= client[2])
        self.assertTrue(client[1] <= top < bottom <= client[3])
        self.assertTrue(left <= placement.center[0] < right)
        self.assertTrue(top <= placement.center[1] < bottom)
        self.assertLessEqual(right - left, guide.MAX_LABEL_WIDTH + 2 * guide.RADIUS + 8)
        self.assertLessEqual(bottom - top, 2 * guide.RADIUS + 8 + guide.LABEL_HEIGHT + 2)

    def test_mapping_and_clipping_all_edges_and_negative_origin(self):
        client = (-650, -20, -110, 390)
        for point, expected in [
            ((0, 0), (-650, -20)), ((1, 1), (-111, 389)),
            ((0, 1), (-650, 389)), ((1, 0), (-111, -20)),
            ((0.5, 0.5), (-380, 184)),
        ]:
            with self.subTest(point=point):
                # Midpoint rounding adheres to Python round and the preview.
                placement = guide._placement(client, point, "Count")
                self.assertEqual(placement.center, expected)
                self.assert_inside(placement, client)
                if placement.label:
                    a, b, c, d = placement.label
                    self.assertTrue(placement.bounds[0] <= a < c <= placement.bounds[2])
                    self.assertTrue(placement.bounds[1] <= b < d <= placement.bounds[3])

    def test_reject_invalid_points_and_labels(self):
        client = (0, 0, 400, 300)
        for point in [(math.nan, 0), (0, math.inf), (-1, 1), (1.01, 0),
                      (True, 0), (0,), (0, 1, 0), ("0", 1), [0, 1]]:
            with self.subTest(point=point), self.assertRaises(Rejected):
                guide._placement(client, point, "")
        for label in ["x" * 61, "hi\n", "\x1b", None]:
            with self.subTest(label=label), self.assertRaises(Rejected):
                guide._placement(client, (0.5, 0.5), label)

    def test_reject_or_clip_small_or_huge_app_bounds(self):
        with self.assertRaises(Rejected):
            guide._placement((0, 0, 5, 5), (0, 0), "")
        with self.assertRaises(Rejected):
            guide._placement((0, 0, 1700, 1200), (0, 0), "")
        placement = guide._placement((0, 0, 16, 16), (0.99, 0.99), "small")
        self.assert_inside(placement, (0, 0, 16, 16))
        self.assertIsNone(placement.label)

    def test_topmost_and_nonactivating_styles_required_at_creation(self):
        # Verify the native style contract includes topmost in addition to
        # the non-input layered popup flags; native tests separately read
        # the actual HWND style using GetWindowLongW on Windows.
        self.assertEqual(guide.EX_STYLES & 0x080800A8, 0x080800A8)
        self.assertTrue(guide.EX_STYLES & guide.WS_EX_TOPMOST)

    def test_reject_non_owned_adapter(self):
        # No native HWND/geometry is inspected for arbitrary target objects.
        with self.assertRaises(Rejected):
            guide.GuideOverlay(object(), object())

    def test_native_popup_never_attempted_on_non_windows(self):
        if sys.platform == "win32":
            self.skipTest("Specific to non-Windows hosts")
        with self.assertRaises(Rejected):
            guide.GuideOverlay(object(), object())


@unittest.skipUnless(sys.platform == "win32", "Requires actual Windows native popup")
class NativeGuideTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        native.set_dpi_awareness()
        self.root = tk.Tk()
        self.root.geometry("110x75+700+80")
        self.root.update()
        self.addCleanup(self.root.destroy)
        self.target = native.WorkspaceTarget()
        self.addCleanup(self.target.close)
        self.window = self.target._window()
        self.overlay = guide.GuideOverlay(self.root, self.target)
        self.addCleanup(self.overlay.close)
        # Test-owned fixture only; product never calls SetForegroundWindow.
        set_foreground = native.bind(native.u, "SetForegroundWindow", W.BOOL, native.HWND)
        set_foreground(self.window)
        self.root.update()
        time.sleep(0.05)
        self.assertIn(native.GetForegroundWindow(), (self.window, self.overlay.controller),
                      "Native test desktop must focus its fixture or console")

    def wait_hidden(self, timeout=1.0):
        deadline = time.monotonic() + timeout
        while self.overlay.visible and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.025)
        self.assertFalse(self.overlay.visible)

    def test_real_worker_layered_failure_reports_fixed_stage_and_cleans_up(self):
        from unittest.mock import patch
        with patch.object(guide,"_Layered",return_value=False):
            with self.assertRaisesRegex(Rejected,"Stage: LAYERED"):
                self.overlay.show((0.52,0.70))
        self.wait_hidden()
        self.assertFalse(self.overlay.visible)
        self.assertFalse(guide._OVERLAY_SLOT.locked())

    def test_actual_styles_position_transparency_and_no_activation(self):
        before = native.GetForegroundWindow()
        client = guide._client_bounds(self.window)
        point = (0.52, 0.70)
        self.overlay.show(point, "Count")
        self.assertTrue(self.overlay.visible)
        hwnd = self.overlay._hwnd
        self.assertTrue(native.IsWindow(hwnd))
        self.assertEqual(guide._rect(hwnd), guide._placement(client, point, "Count").bounds)
        ex_style = guide._GetWindowLong(hwnd, -20)
        self.assertEqual(ex_style & guide.EX_STYLES, guide.EX_STYLES)
        self.assertTrue(ex_style & 0x00000008)  # WS_EX_TOPMOST
        get_layered = native.bind(native.u, "GetLayeredWindowAttributes", W.BOOL,
                                  native.HWND, C.POINTER(W.DWORD),
                                  C.POINTER(W.BYTE), C.POINTER(W.DWORD))
        color, alpha, flags = W.DWORD(), W.BYTE(), W.DWORD()
        self.assertTrue(get_layered(hwnd, C.byref(color), C.byref(alpha), C.byref(flags)))
        self.assertEqual(color.value, guide.TRANSPARENT_KEY)
        self.assertTrue(flags.value & 1)  # LWA_COLORKEY
        self.assertEqual(native.GetForegroundWindow(), before)
        # Directly inspect hit-test result of our own marker, no mouse action.
        hit = C.c_ssize_t(native.send(hwnd, 0x0084, 0, 0)).value
        self.assertEqual(hit, -1)  # HTTRANSPARENT
        self.overlay.hide()
        self.wait_hidden()
        self.assertFalse(native.IsWindow(hwnd))
        self.assertEqual(self.target.state(), {"note": "", "count": 0})

    def test_real_popup_hides_on_focus_leaving_approved_windows(self):
        import tkinter as tk
        other = tk.Toplevel(self.root)
        other.title("Aero unrelated test window")
        other.geometry("105x70+720+200")
        other.withdraw()
        self.root.update()
        self.addCleanup(other.destroy)
        # Focus the test controller first, so its own later Toplevel can
        # receive native focus without spoofing any OS foreground input.
        self.root.focus_force()
        self.root.update()
        set_foreground = native.bind(native.u, "SetForegroundWindow", W.BOOL, native.HWND)
        set_foreground(self.overlay.controller)
        self.assertEqual(native.GetForegroundWindow(), self.overlay.controller)
        self.overlay.show((0.52, 0.70))
        self.assertTrue(self.overlay.visible)
        other.deiconify()
        other.focus_force()
        self.root.update()
        other_hwnd = native.GetAncestor(other.winfo_id(), 2)
        set_foreground(other_hwnd)
        self.assertEqual(native.GetForegroundWindow(), other_hwnd)
        self.assertNotIn(other_hwnd, (self.window, self.overlay.controller))
        self.wait_hidden()

    def test_covered_point_rejected_on_actual_z_order(self):
        import tkinter as tk
        client = guide._client_bounds(self.window)
        point = (0.52, 0.70)
        placement = guide._placement(client, point, "")
        left, top, right, bottom = placement.bounds
        cover = tk.Toplevel(self.root)
        cover.title("Aero unrelated test cover")
        cover.geometry("100x100")
        self.root.update()
        self.addCleanup(cover.destroy)
        cover_hwnd = native.GetAncestor(cover.winfo_id(), 2)
        self.assertTrue(guide._SetWindowPos(cover_hwnd, native.HWND(-1), left, top,
                                           right-left+10, bottom-top+10,
                                           guide.SWP_NOACTIVATE | guide.SWP_SHOWWINDOW))
        self.assertTrue(native.IsWindowVisible(cover_hwnd))
        self.assertTrue(guide._intersects(guide._rect(cover_hwnd), placement.bounds))
        with self.assertRaisesRegex(Rejected, "covered"):
            guide._clear_z_order(self.window, placement.bounds)
        self.assertFalse(self.overlay.visible)

    def test_real_popup_hides_on_target_layout_change(self):
        self.overlay.show((0.52, 0.70))
        self.assertTrue(self.overlay.visible)
        old_rect = guide._rect(self.window)
        # Controlled fixture reposition; no global mouse or input.
        self.assertTrue(guide._SetWindowPos(
            self.window, None, old_rect[0] + 25, old_rect[1] + 25,
            0, 0, guide.SWP_NOACTIVATE | 0x0001 | 0x0004))
        self.wait_hidden()
        self.assertFalse(self.overlay.visible)

    def test_real_popup_expires_and_close_is_final(self):
        started = time.monotonic()
        self.overlay.show((0.25, 0.50))
        self.assertTrue(self.overlay.visible)
        self.wait_hidden(timeout=5.0)
        self.assertLessEqual(time.monotonic() - started, 5.4)
        self.overlay.close()
        with self.assertRaises(Rejected):
            self.overlay.show((0.5, 0.5))

    def test_real_popup_hides_when_selected_window_closed(self):
        self.overlay.show((0.25, 0.50))
        self.assertTrue(self.overlay.visible)
        self.target.close()
        self.wait_hidden()


if __name__ == "__main__":
    unittest.main()
