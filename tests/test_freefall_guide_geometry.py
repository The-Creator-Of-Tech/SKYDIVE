"""MIT geometry adaptation and opt-in actual renderer-owned HWND evidence.

These tests do not claim an external application or model/provider task ran.
"""
import ctypes as C
import secrets
import sys
import unittest

from skydive_assist import native_popup as popup, win32 as native
from skydive_assist.freefall_guide_geometry import scoped_guide_arrow


class ScopedFreefallGuideTests(unittest.TestCase):
    def test_direct_port_golden_arrow_and_complete_scope(self):
        client = (100, 100, 360, 280)
        placement = popup._placement(client, (.5, .5), "Reviewed label")
        a = placement.arrow
        self.assertIsNotNone(a)
        self.assertEqual(a.start, (122, 118))
        self.assertEqual(a.tip, (206, 174))
        self.assertEqual(a.head, ((192, 172), (199, 162)))
        self.assertEqual(a.bounds, (119, 115, 210, 178))
        self.assertEqual(placement.bounds, (119, 115, 339, 236))
        self.assertFalse(popup._intersects(a.bounds, placement.label))

    def test_arrow_search_uses_alternate_corner_not_unsafe_fallback(self):
        a = scoped_guide_arrow((0, 0, 800, 600), (110, 200), 18, (1, 230, 219, 252))
        self.assertIsNotNone(a)
        self.assertGreater(a.start[0], 110)
        # Even a valid ring cannot justify an arrow outside a small app.
        self.assertIsNone(popup._placement((-200, -100, -40, 0),
                                           (.5, .5), "Reviewed label").arrow)
        # An occlusive label excludes any ambiguous arrow path.
        self.assertIsNone(scoped_guide_arrow((0, 0, 400, 300), (200, 150),
                                            18, (0, 0, 400, 300)))

    def test_negative_origins_every_painted_arrow_point_and_clip(self):
        client = (-1920, -130, 0, 950)
        present = 0
        for x in (0, .05, .5, .9, 1):
            for y in (0, .05, .5, .9, 1):
                placement = popup._placement(client, (x, y), "Reviewed label")
                l, t, r, b = placement.bounds
                self.assertTrue(client[0] <= l < r <= client[2])
                self.assertTrue(client[1] <= t < b <= client[3])
                a = placement.arrow
                if a is None:
                    continue
                present += 1
                self.assertFalse(popup._intersects(a.bounds, placement.label))
                for px, py in (a.start, a.tip, *a.head):
                    self.assertTrue(a.bounds[0] + 3 <= px < a.bounds[2] - 3)
                    self.assertTrue(a.bounds[1] + 3 <= py < a.bounds[3] - 3)
        self.assertGreater(present, 0)

    def test_original_unlabelled_marker_stays_small_and_geometry_rejects_malformed(self):
        plain = popup._placement((0, 0, 800, 600), (.5, .5))
        self.assertIsNone(plain.arrow)
        self.assertLessEqual(plain.bounds[2] - plain.bounds[0], 2 * popup.RADIUS + 7)
        self.assertIsNone(scoped_guide_arrow((0, 0, 1, 1), (True, 0), 18, (0, 0, 1, 1)))
        self.assertIsNone(scoped_guide_arrow((0, 0, 800, 600), (400, 300), 18, None))
        self.assertIsNone(scoped_guide_arrow((0, 0, 800, 600), (400, 300), 18, (1, 2, 5, 601)))
        self.assertIsNone(scoped_guide_arrow((0, 0, 800, 600), (400, 300), -1, (1, 2, 5, 6)))


@unittest.skipUnless(sys.platform == "win32", "Actual Windows-owned popup renderer")
class OwnedFreefallGuidePopupTests(unittest.TestCase):
    def test_actual_owned_arrow_paint_transparent_hit_and_no_activation(self):
        # Real own HWND; no external capture, selection or desktop input.
        import tkinter as tk
        root = tk.Tk()
        root.geometry("360x280+80+80")
        root.update()
        self.addCleanup(root.destroy)
        placement = popup._placement((100, 100, 360, 280), (.5, .5), "Reviewed label")
        self.assertIsNotNone(placement.arrow)
        state = {"painted": False, "paint_failed": False}

        @native.WNDPROC
        def proc(hwnd, msg, wp, lp):
            if msg == 0x0084:
                return -1
            if msg == 0x0021:
                return 3
            if msg == 0x0014:
                return 1
            if msg == 0x000F:
                try:
                    popup._paint(hwnd, placement, "Reviewed label")
                    state["painted"] = True
                except Exception:
                    state["paint_failed"] = True
                return 0
            return popup._DefProc(hwnd, msg, wp, lp)

        name = "AeroFreefallArrowTest_" + secrets.token_hex(8)
        instance = popup._GetModuleHandle(None)
        klass = popup._WNDCLASS(0, proc, 0, 0, instance, None, None, None, None, name)
        self.assertTrue(popup._RegisterClass(C.byref(klass)))
        hwnd = None
        try:
            l, t, r, b = placement.bounds
            foreground = native.GetForegroundWindow()
            hwnd = popup._CreateWindow(popup.EX_STYLES, name, "Aero scoped guide arrow",
                                       0x80000000, l, t, r-l, b-t, None, None, instance, None)
            self.assertTrue(hwnd)
            self.assertTrue(popup._Layered(hwnd, popup.TRANSPARENT_KEY, 255, 1))
            popup._show_verified_topmost(hwnd, placement.bounds, foreground)
            popup._InvalidateRect(hwnd, None, True)
            popup._UpdateWindow(hwnd)
            self.assertTrue(state["painted"] and not state["paint_failed"])
            self.assertTrue(native.IsWindowVisible(hwnd))
            self.assertEqual(popup._rect(hwnd), placement.bounds)
            self.assertEqual(popup._GetWindowLong(hwnd, -20) & popup.EX_STYLES, popup.EX_STYLES)
            self.assertTrue(popup._hit_transparent(hwnd, placement.center))
            self.assertTrue(popup._hit_transparent(hwnd, placement.arrow.start))
            self.assertTrue(popup._hit_transparent(hwnd, placement.arrow.tip))
            self.assertEqual(native.GetForegroundWindow(), foreground)
        finally:
            if hwnd:
                popup._ShowWindow(hwnd, 0)
                popup._DestroyWindow(hwnd)
            popup._UnregisterClass(name, instance)
        self.assertFalse(native.IsWindow(hwnd))
