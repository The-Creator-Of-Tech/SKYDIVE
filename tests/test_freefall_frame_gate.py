"""MIT selected-image change gate and owned Win32 capture primitive evidence.

Synthetic portable tests and a real test-owned Windows HWND only: no provider,
external-app eligibility or desktop-task acceptance claim.
"""
import ctypes as C
from dataclasses import replace
from io import BytesIO
import os
import secrets
import sys
import threading
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from skydive_assist.freefall_frame_gate import inspect_fresh, fit_size, MAX_CELL_EDGE
from skydive_assist.session import Rejected
from skydive_assist import vision_session as vision


def png_of(image, metadata=None):
    out = BytesIO()
    options = {}
    if metadata is not None:
        tags = PngImagePlugin.PngInfo()
        tags.add_text("synthetic", metadata)
        options["pnginfo"] = tags
    image.save(out, format="PNG", **options)
    return out.getvalue()


class SelectedFrameGateTests(unittest.TestCase):
    def test_exact_duplicate_only_and_fresh_heartbeat(self):
        image = Image.new("RGBA", (200, 120), (8, 20, 40, 255))
        a, baseline = inspect_fresh(png_of(image), 200, 120, 1.)
        self.assertTrue(a.kept and a.changed)
        self.assertEqual(a.changed_rect, (0, 0, 200, 120))
        duplicate, baseline = inspect_fresh(png_of(image, "different PNG encoding"),
                                            200, 120, 2., baseline)
        self.assertFalse(duplicate.kept or duplicate.changed)
        self.assertIsNone(duplicate.changed_rect)
        heartbeat, baseline = inspect_fresh(png_of(image), 200, 120, 3., baseline)
        self.assertTrue(heartbeat.kept and heartbeat.heartbeat)
        self.assertFalse(heartbeat.changed)
        self.assertEqual((heartbeat.observations, heartbeat.kept_frames), (3, 2))

    def test_tiny_equal_luminance_colour_change_not_suppressed(self):
        # White-grey equality is NOT a proof that coloured pixels are identical.
        image = Image.new("RGB", (800, 600), (255, 0, 0))
        a, baseline = inspect_fresh(png_of(image), 800, 600, 1.)
        image.putpixel((400, 300), (0, 130, 0))
        changed, baseline = inspect_fresh(png_of(image), 800, 600, 1.1, baseline)
        self.assertTrue(changed.changed and changed.kept)
        self.assertIsNotNone(changed.changed_rect)
        x, y, w, h = changed.changed_rect
        self.assertTrue(0 <= x < x+w <= 800 and 0 <= y < y+h <= 600)

    def test_change_bounds_and_resize_for_same_colour(self):
        image = Image.new("RGB", (32, 24), "white")
        _, baseline = inspect_fresh(png_of(image), 32, 24, 1.)
        image.paste("black", (8, 4, 16, 12))
        changed, baseline = inspect_fresh(png_of(image), 32, 24, 2., baseline)
        self.assertEqual(changed.changed_rect, (8, 4, 8, 8))
        large = Image.new("RGB", (4096, 32), "white")
        resized, baseline = inspect_fresh(png_of(large), 4096, 32, 3., baseline)
        self.assertTrue(resized.changed and resized.kept)
        self.assertEqual(resized.changed_rect, (0, 0, 4096, 32))
        self.assertLessEqual(max(baseline.cells_size), MAX_CELL_EDGE)
        self.assertEqual(resized.mode, "exact_pixels")
        self.assertEqual(fit_size(1920, 1080, 960), (960, 540))
        self.assertEqual(fit_size(40, 20, 960), (40, 20))
        with self.assertRaises(ValueError):
            inspect_fresh(png_of(image), 32, 24, 1., baseline)

    def test_large_capture_uses_encoding_only_and_does_not_claim_visual_diff(self):
        image = Image.new("RGB", (1920, 1080), "white")
        first, baseline = inspect_fresh(png_of(image), 1920, 1080, 1.)
        self.assertTrue(first.kept)
        self.assertEqual(first.mode, "exact_encoding_only")
        self.assertIsNone(first.diff_score)
        self.assertIsNone(baseline.pixel_hash)
        self.assertEqual(baseline.cells, b"")
        same, baseline = inspect_fresh(png_of(image), 1920, 1080, 1.1, baseline)
        self.assertFalse(same.kept)
        # New PNG metadata, identical decoded pixels: conservative keep
        # because we deliberately did not decode to establish equality.
        new, baseline = inspect_fresh(png_of(image, "new data"), 1920, 1080, 1.2, baseline)
        self.assertTrue(new.kept and new.changed)
        self.assertEqual(new.mode, "exact_encoding_only")
        self.assertIsNone(new.diff_score)
        self.assertEqual(new.changed_rect, (0, 0, 1920, 1080))

    def test_invalid_size_png_does_not_create_activity(self):
        image = png_of(Image.new("RGB", (8, 8), "red"))
        with self.assertRaises(ValueError):
            inspect_fresh(image, 8, 7, 1.)
        with self.assertRaises(ValueError):
            inspect_fresh(image, 8, 8, float("nan"))


class VisionChangeGateTests(unittest.TestCase):
    def setUp(self):
        # Borrow only the synthetic setup, not its tests.
        from tests.test_vision_session import VisionSessionTests
        fixture = VisionSessionTests()
        fixture.setUp()
        self.fixture = fixture
        self.target, self.review = fixture.target, fixture.review
        self.session = fixture.create(change_gate=True)
        self.addCleanup(self.session.stop)

    def test_duplicate_invalidates_delivery_and_fresh_heartbeat(self):
        first = self.session.next_frame()
        self.session.check_delivery(first)
        self.assertTrue(self.session.activity.changed)
        self.fixture.now += 1
        self.assertIsNone(self.session.next_frame())
        self.assertIsNotNone(self.session.activity)
        self.assertFalse(self.session.activity.kept)
        with self.assertRaises(Rejected):
            self.session.check_delivery(first)
        self.fixture.now += 1
        heartbeat = self.session.next_frame()
        self.assertIsNotNone(heartbeat)
        self.assertIsNot(first, heartbeat)
        self.assertNotEqual(first.revision, heartbeat.revision)
        self.assertTrue(self.session.activity.heartbeat)
        self.session.check_delivery(heartbeat)
        self.assertEqual(self.target.capture.call_count, 3)

    def test_semantic_change_not_sent_even_when_image_is_identical(self):
        self.target.capture.side_effect = None
        self.target.capture.return_value = replace(self.review, revision="changed", state_digest="different")
        with patch.object(vision, "inspect_fresh") as detector:
            with self.assertRaisesRegex(Rejected, "content changed"):
                self.session.next_frame()
            detector.assert_not_called()
        self.assertFalse(self.session.active)
        self.assertIsNone(self.session.activity)

    def test_stop_during_pixel_analysis_discards_result_and_baseline(self):
        entered, finish = threading.Event(), threading.Event()
        original = inspect_fresh
        outcomes = []

        def inspect(*args, **kwargs):
            entered.set()
            finish.wait(2)
            return original(*args, **kwargs)

        def worker():
            try:
                outcomes.append(self.session.next_frame())
            except Rejected:
                outcomes.append("stopped")

        with patch.object(vision, "inspect_fresh", side_effect=inspect):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            self.assertTrue(entered.wait(1))
            try:
                self.session.stop()
                self.assertFalse(self.session.active)
                self.assertIsNone(self.session.activity)
                self.assertIsNone(self.session._baseline)
            finally:
                finish.set()
                thread.join(2)
        self.assertEqual(outcomes, ["stopped"])
        self.assertIsNone(self.session._baseline)
        self.assertIsNone(self.session.activity)


@unittest.skipUnless(sys.platform == "win32", "Actual owned Windows client capture")
class OwnedSelectedCapturePrimitiveTests(unittest.TestCase):
    def test_real_owned_requested_hwnd_changed_pixels_not_replayed(self):
        """PrintWindow on one test-owned synthetic window; no monitor capture."""
        from ctypes import wintypes as W
        from skydive_assist import desktop_native as desktop, native_popup as popup, win32 as native
        native.set_dpi_awareness()
        ready, stop, changed = threading.Event(), threading.Event(), threading.Event()
        fixture = {}
        failures = []
        name = "AeroOwnedCaptureTest_" + secrets.token_hex(8)

        def paint(hdc, hwnd):
            rect = W.RECT()
            if not native.GetClientRect(hwnd, C.byref(rect)):
                raise RuntimeError("CLIENT")
            outer = popup._CreateSolidBrush(0x00FFFFFF)
            inner = popup._CreateSolidBrush(0x000000FF if changed.is_set() else 0x00FF0000)
            try:
                if not outer or not inner or not popup._FillRect(hdc, C.byref(rect), outer):
                    raise RuntimeError("BACKGROUND")
                box = W.RECT(20, 20, 80, 80)
                if not popup._FillRect(hdc, C.byref(box), inner):
                    raise RuntimeError("COLOUR-PATCH")
            finally:
                if outer:
                    native.DeleteObject(outer)
                if inner:
                    native.DeleteObject(inner)

        @native.WNDPROC
        def proc(hwnd, message, wp, lp):
            try:
                if message in (0x0317, 0x0318):  # WM_PRINT / WM_PRINTCLIENT
                    paint(wp, hwnd)
                    return 0
                if message == 0x000F:  # WM_PAINT
                    ps = popup._PAINTSTRUCT()
                    dc = popup._BeginPaint(hwnd, C.byref(ps))
                    if not dc:
                        raise RuntimeError("PAINT")
                    try:
                        paint(dc, hwnd)
                    finally:
                        popup._EndPaint(hwnd, C.byref(ps))
                    return 0
                if message == 0x0014:  # WM_ERASEBKGND
                    return 1
            except Exception:
                failures.append("PAINT")
                return 0
            return popup._DefProc(hwnd, message, wp, lp)

        def own_window():
            hwnd, registered = None, False
            instance = popup._GetModuleHandle(None)
            wc = popup._WNDCLASS(0, proc, 0, 0, instance, None, None, None, None, name)
            try:
                if not popup._RegisterClass(C.byref(wc)):
                    raise RuntimeError("REGISTER")
                registered = True
                hwnd = popup._CreateWindow(0, name, "Synthetic local capture fixture",
                                           0x80000000, 80, 80, 240, 160, None, None, instance, None)
                if not hwnd:
                    raise RuntimeError("CREATE")
                popup._ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
                popup._UpdateWindow(hwnd)
                fixture["hwnd"] = hwnd
                ready.set()
                msg = popup._MSG()
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg), None, 0, 0, 1):
                            break
                        popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except Exception:
                failures.append("FIXTURE")
            finally:
                ready.set()
                if hwnd:
                    popup._ShowWindow(hwnd, 0)
                    popup._DestroyWindow(hwnd)
                if registered:
                    popup._UnregisterClass(name, instance)

        thread = threading.Thread(target=own_window, daemon=True)
        thread.start()
        def close():
            stop.set()
            thread.join(2)
        self.addCleanup(close)
        self.assertTrue(ready.wait(3))
        self.assertFalse(failures)
        hwnd = fixture["hwnd"]
        self.assertTrue(native.IsWindow(hwnd))
        self.assertEqual(native.owner(hwnd), os.getpid())
        geom = desktop._geometry(hwnd)
        width, height = geom[2:]
        first = desktop._capture_png(hwnd, geom, ())
        a, baseline = inspect_fresh(first, width, height, 1.)
        self.assertTrue(a.changed and a.kept)
        same = desktop._capture_png(hwnd, geom, ())
        a, baseline = inspect_fresh(same, width, height, 1.1, baseline)
        self.assertFalse(a.changed or a.kept)
        changed.set()
        second = desktop._capture_png(hwnd, geom, ())
        a, baseline = inspect_fresh(second, width, height, 1.2, baseline)
        self.assertTrue(a.changed and a.kept)
        self.assertEqual(desktop._geometry(hwnd), geom)
        self.assertEqual(native.owner(hwnd), os.getpid())
        with Image.open(BytesIO(first)) as before, Image.open(BytesIO(second)) as after:
            self.assertNotEqual(before.getpixel((30, 30)), after.getpixel((30, 30)))
        self.assertFalse(failures)
