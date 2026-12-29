"""Pure boundary regressions and opt-in genuine classic GUI capture tests."""
from dataclasses import FrozenInstanceError
import io
import ctypes as C
import os
import subprocess
import sys
import time
import unittest

from PIL import Image
from skydive_assist.read_only_window import (
    GuidanceWindow, ReadOnlyWindowTarget, list_guidance_windows,
    _allowed_identity, _system_application_path,
)
from skydive_assist.session import Action, Rejected, Session
from skydive_assist.win32 import set_dpi_awareness


class ReadOnlyWindowBoundaryTests(unittest.TestCase):
    def test_exact_metadata_identity(self):
        root = r"C:\Windows\System32"
        self.assertTrue(_allowed_identity("MSPaintApp", "Untitled - Paint", root+r"\mspaint.exe", root))
        self.assertTrue(_allowed_identity("CalcFrame", "Calculator", root+r"\CALC.EXE", root))
        self.assertFalse(_allowed_identity("MSPaintApp", "Private photo - Paint", root+r"\mspaint.exe", root))
        self.assertFalse(_allowed_identity("MSPaintApp", "Untitled - Paint", r"C:\Temp\mspaint.exe", root))
        self.assertFalse(_allowed_identity("ApplicationFrameWindow", "Calculator", root+r"\calc.exe", root))
        self.assertFalse(_allowed_identity("CalcFrame", "Calculator", root+r"\other.exe", root))

    def test_selection_descriptor_is_immutable_and_metadata_only(self):
        descriptor = GuidanceWindow(1, 2, 3, "Classic Calculator", "Calculator", "CalcFrame",
                                    r"C:\Windows\System32\calc.exe")
        with self.assertRaises(FrozenInstanceError):
            descriptor.title = "private"
        self.assertFalse(hasattr(descriptor, "png"))
        self.assertIn("Calculator", descriptor.label)

    def test_write_methods_unconditionally_fail_even_without_runtime(self):
        # Pure boundary test, not desktop simulation. Methods must reject
        # arguments before inspecting any process or window.
        target = object.__new__(ReadOnlyWindowTarget)
        with self.assertRaises(Rejected):
            target.execute(Action("click", "count"), None)
        with self.assertRaises(Rejected):
            target.import_note_by_user("do not write")
        with self.assertRaises(Rejected):
            target._control("note")
        self.assertEqual(target.control_names, ())

    @unittest.skipIf(sys.platform == "win32", "Non-Windows boundary")
    def test_non_windows_has_no_guidance_targets(self):
        self.assertEqual(list_guidance_windows(), [])
        with self.assertRaises(Rejected):
            ReadOnlyWindowTarget(None)


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AERO_TEST_READ_ONLY_WINDOW") == "1",
                     "Opt-in Windows graphical CI (AERO_TEST_READ_ONLY_WINDOW=1) required")
class NativeReadOnlyWindowTests(unittest.TestCase):
    def _capture_owned_test_app(self, window_class):
        set_dpi_awareness()
        path = _system_application_path(window_class)
        if not os.path.isfile(path):
            self.skipTest("Classic system executable unavailable")
        # Launch a new synthetic benign window. Never select arbitrary already
        # opened apps in CI. A modern process handoff cannot pass this PID test.
        proc = subprocess.Popen([path], executable=path, shell=False,
                                cwd=os.path.dirname(path), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={k: v for k, v in os.environ.items()
                                     if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                                                      "USERPROFILE", "APPDATA", "LOCALAPPDATA"}})
        self.addCleanup(self._cleanup_test_process, proc)
        deadline = time.monotonic() + 6
        descriptor = None
        while time.monotonic() < deadline:
            owned = [d for d in list_guidance_windows() if d.pid == proc.pid and d.window_class == window_class]
            if len(owned) == 1:
                descriptor = owned[0]
                break
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        if descriptor is None:
            # An observed classic UI plus a verifier failure is not a native
            # success. Distinguish explicit policy/environment exclusions from
            # unexpected identity machinery failures. Only inspect this test's
            # exact launched PID, never another user's window title.
            from skydive_assist.read_only_window import (
                _ALLOWED, _GetWindowText, _class, _describe, _visible_roots,
            )
            roots = _visible_roots()
            for hwnd, pid in roots:
                if pid != proc.pid or _class(hwnd) != window_class:
                    continue
                title = C.create_unicode_buffer(128)
                _GetWindowText(hwnd, title, len(title))
                if title.value != _ALLOWED[window_class][1]:
                    continue
                try:
                    verified = _describe(hwnd, pid, roots)
                except Rejected as exc:
                    reason = str(exc)
                    exclusions = {
                        "Elevated applications are not supported.",
                        "Higher-integrity applications are not supported.",
                        "Executable is not the expected Windows system application.",
                        "Hidden, minimized, unresponsive, disabled or ambiguous window.",
                        "Window visibility could not be verified.",
                    }
                    if reason in exclusions:
                        self.skipTest("Classic window excluded by policy/environment: " + reason)
                    self.fail("Observed compatible-looking classic UI but verifier failed: " + reason)
                else:
                    self.assertEqual(verified.pid, proc.pid)
                    self.skipTest("Compatible classic app was ambiguous or selection changed")
            self.skipTest("No classic fixed-title UI owned by the launched PID (modern/packaged or unsupported environment)")
        target = ReadOnlyWindowTarget(descriptor)
        self.addCleanup(target.close)
        session = Session()
        session.select(target)
        frame, revision, generation = session.capture()
        with Image.open(io.BytesIO(frame.png)) as image:
            self.assertEqual(image.size, (frame.width, frame.height))
            image.verify()
        self.assertEqual(frame.controls, ())
        self.assertEqual(frame.regions, ())
        with self.assertRaises(Rejected):
            session.propose(Action("type", "note", "Do not execute"), revision, generation)
        with self.assertRaises(Rejected):
            target.execute(Action("click", "count"), frame)
        with self.assertRaises(Rejected):
            target.import_note_by_user("Do not import")
        target.close()
        self.assertIsNone(proc.poll(), "Detaching must never stop an external guided app")
        with self.assertRaises(Rejected):
            target.capture()

    @staticmethod
    def _cleanup_test_process(proc):
        # This exact Popen handle belongs to the synthetic test invocation;
        # never discover or terminate another process, including handoff apps.
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=4)

    def test_capture_real_classic_paint(self):
        self._capture_owned_test_app("MSPaintApp")

    def test_capture_real_classic_calculator(self):
        self._capture_owned_test_app("CalcFrame")
