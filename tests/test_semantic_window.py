"""Pure trust-boundary tests plus opt-in genuine hosted selected Paint preview."""
from dataclasses import FrozenInstanceError
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from skydive_assist import semantic_window as semantic
from skydive_assist.session import Rejected


class Element:
    def __init__(self, number, kind, name="", *, password=False, pid=2, offscreen=False):
        self.number = number
        self.CurrentControlType = kind
        self.CurrentProcessId = pid
        self.CurrentIsPassword = password
        self.CurrentNativeWindowHandle = 0
        self.CurrentIsOffscreen = offscreen
        self.CurrentIsEnabled = True
        self.name = name
        self.children = []
        self.name_reads = 0

    def GetRuntimeId(self):
        return (self.number,)

    @property
    def CurrentName(self):
        self.name_reads += 1
        if self.CurrentControlType not in semantic._LABEL_TYPES:
            raise AssertionError("document/value-like names must not be read")
        return self.name


class Walker:
    def __init__(self, root):
        self.parents = {}
        def visit(elem):
            for child in elem.children:
                self.parents[child] = elem
                visit(child)
        visit(root)

    def GetFirstChildElement(self, element):
        return element.children[0] if element.children else None

    def GetNextSiblingElement(self, element):
        siblings = self.parents[element].children
        index = siblings.index(element) + 1
        return siblings[index] if index < len(siblings) else None


class SemanticBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.identity = semantic.SemanticWindow(1, 2, 3, r"C:\Program Files\Vendor\app.exe", "Example")
        self.geometry = (0, 0, 800, 600)
        self.root = Element(1, 50032)
        self.button = Element(2, 50000, "Open")
        self.document = Element(3, 50030, "private document name")
        self.root.children = [self.button, self.document]

    def walk(self, root=None):
        root = root or self.root
        uia = Mock()
        uia.RawViewWalker = Walker(root)
        with patch.object(semantic.adapter, "_bounds", return_value=(1,2,20,30)):
            return semantic._walk_semantics(uia, root, self.identity, self.geometry, lambda: None)

    def test_install_path_and_sensitive_app_boundary(self):
        system = r"C:\Windows\System32"
        for path in (r"C:\Program Files\Vendor\office.exe", r"C:\Windows\System32\mspaint.exe"):
            self.assertTrue(semantic._allowed_executable(path, system))
        for path in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files\Aero\AeroWorkbench.exe",
                     r"C:\Program Files\Vendor\PasswordManager.exe",
                     r"C:\Windows\System32\cmd.exe",
                     r"C:\Users\Somebody\Downloads\app.exe",
                     r"D:\Program Files\Vendor\app.exe",
                     r"\\host\share\app.exe"):
            self.assertFalse(semantic._allowed_executable(path, system), path)

    def test_descriptor_label_immutable_without_path_or_title(self):
        self.assertEqual(self.identity.label, "app.exe (PID 2)")
        with self.assertRaises(FrozenInstanceError):
            self.identity.pid = 7

    def test_metadata_contains_no_document_name_or_value(self):
        digest, controls = self.walk()
        self.assertEqual(len(digest), 64)
        self.assertEqual([c.control_type for c in controls], ["button", "document"])
        self.assertEqual(controls[0].name, "Open")
        self.assertEqual(controls[1].name, "")
        self.assertEqual(self.document.name_reads, 0)
        self.assertEqual(self.root.name_reads, 0)
        self.assertEqual(self.button.name_reads, 1)

    def test_password_even_offscreen_rejects(self):
        self.root.children.append(Element(4,50004,password=True,offscreen=True))
        with self.assertRaisesRegex(Rejected,"password"):
            self.walk()

    def test_com_null_child_requires_explicit_supported_zero(self):
        # ctypes exposes a returned NULL c_void_p as None. Microsoft UIA
        # documents zero for a child without an HWND, not an unknown window.
        from ctypes import c_void_p
        self.button.CurrentNativeWindowHandle = c_void_p(0).value
        self.assertIsNone(self.button.CurrentNativeWindowHandle)
        self.button.GetCurrentPropertyValueEx = Mock(return_value=0)
        before, controls = self.walk()
        self.button.GetCurrentPropertyValueEx.assert_called_once_with(30020, True)
        self.assertEqual(controls[0].name, "Open")
        self.button.CurrentNativeWindowHandle = 0
        after, controls = self.walk()
        self.assertEqual(before, after)

    def test_null_child_unknown_default_or_nonzero_rejects(self):
        for value in (None, False, True, "0", object(), -1, 27):
            with self.subTest(value=value):
                self.button.CurrentNativeWindowHandle = None
                self.button.GetCurrentPropertyValueEx = Mock(return_value=value)
                self.button.name_reads = 0
                with self.assertRaisesRegex(Rejected,"metadata was unavailable"):
                    self.walk()
                self.button.GetCurrentPropertyValueEx.assert_called_once_with(30020, True)
                self.assertEqual(self.button.name_reads, 0)
        self.button.GetCurrentPropertyValueEx = Mock(side_effect=RuntimeError("provider inaccessible"))
        with self.assertRaisesRegex(Rejected,"metadata was unavailable"):
            self.walk()

    def test_root_null_is_never_normalized(self):
        self.root.CurrentNativeWindowHandle = None
        self.root.GetCurrentPropertyValueEx = Mock(return_value=0)
        with self.assertRaisesRegex(Rejected,"metadata was unavailable"):
            self.walk()
        self.root.GetCurrentPropertyValueEx.assert_not_called()

    def test_null_handle_race_or_invalid_native_handle_fails(self):
        self.button.CurrentNativeWindowHandle = None
        def changed(*args):
            self.button.CurrentNativeWindowHandle = 77
            return 0
        self.button.GetCurrentPropertyValueEx = Mock(side_effect=changed)
        with self.assertRaisesRegex(Rejected,"metadata was unavailable"):
            self.walk()
        for invalid in (False, -1, "0", 0.0):
            self.button.CurrentNativeWindowHandle = invalid
            self.button.GetCurrentPropertyValueEx.reset_mock()
            with self.assertRaisesRegex(Rejected,"metadata was unavailable"):
                self.walk()
            self.button.GetCurrentPropertyValueEx.assert_not_called()

    def test_handle_change_is_part_of_reviewed_metadata_digest(self):
        before,_ = self.walk()
        self.button.CurrentNativeWindowHandle=88
        with patch.object(semantic.adapter.native,"IsWindow",return_value=True,create=True), patch.object(
                semantic.checks,"_owner_pid",return_value=self.identity.pid),patch.object(
                semantic.adapter,"_Ancestor",return_value=self.identity.hwnd,create=True):
            after,_ = self.walk()
        self.assertNotEqual(before,after)

    def test_unknown_password_property_rejects(self):
        self.document.CurrentIsPassword = None
        with self.assertRaisesRegex(Rejected,"property was unavailable"):
            self.walk()

    def test_cross_process_rejects_before_name(self):
        foreign = Element(4,50000,"Other app",pid=99)
        self.root.children.append(foreign)
        with self.assertRaisesRegex(Rejected,"process boundary"):
            self.walk()
        self.assertEqual(foreign.name_reads, 0)

    def test_foreign_native_window_rejected(self):
        self.button.CurrentNativeWindowHandle = 88
        with patch.object(semantic.adapter.native,"IsWindow",return_value=True,create=True), patch.object(
                semantic.checks,"_owner_pid",return_value=999):
            with self.assertRaisesRegex(Rejected,"native window boundary"):
                self.walk()

    def test_sensitive_action_label_rejected(self):
        self.button.name = "Sign in to account"
        with self.assertRaisesRegex(Rejected,"potentially sensitive"):
            self.walk()

    def test_node_bound_fails_closed_no_partial_result(self):
        with patch.object(semantic,"MAX_NODES",2):
            with self.assertRaisesRegex(Rejected,"safe bound"):
                self.walk()

    def test_depth_bound_fails_closed(self):
        self.button.children = [self.document]
        self.root.children = [self.button]
        with patch.object(semantic,"MAX_DEPTH",1):
            with self.assertRaisesRegex(Rejected,"safe bound"):
                self.walk()

    def test_state_digest_changes_for_visible_label_or_hidden_structure(self):
        first,_ = self.walk()
        self.button.name = "Close"
        second,_ = self.walk()
        self.assertNotEqual(first,second)
        self.root.children.append(Element(4,50030,offscreen=True))
        third,_ = self.walk()
        self.assertNotEqual(second,third)

    def test_capture_observation_failure_never_reads_pixels(self):
        target=semantic.SemanticWindowTarget.__new__(semantic.SemanticWindowTarget)
        target.identity=self.identity
        target._closed=False
        target._last=None
        target._observe=Mock(side_effect=Rejected("password"))
        def run(work, **kwargs): return work(None,None,lambda:False)
        with patch.object(semantic.adapter,"_run_uia",side_effect=run),patch.object(
                semantic.adapter,"_capture_png") as png:
            with self.assertRaises(Rejected):
                target.capture()
            png.assert_not_called()

    def test_verify_frame_metadata_only_and_changed_digest_rejects(self):
        target=semantic.SemanticWindowTarget.__new__(semantic.SemanticWindowTarget)
        target.identity=self.identity; target._closed=False
        digest, controls=self.walk()
        frame=semantic.SemanticFrame(self.identity,"rev",time.monotonic(),digest,b"synthetic",800,600,controls)
        target._last=frame
        target._observe=Mock(return_value=(self.geometry,digest,controls))
        target._foreground=Mock(return_value=1)
        def run(work, **kwargs): return work(None,None,lambda:False)
        with patch.object(semantic.adapter,"_run_uia",side_effect=run),patch.object(
                semantic.adapter,"_capture_png") as png:
            target.verify_frame(frame)
            self.assertIs(target._last,frame)
            target._observe.return_value=(self.geometry,"changed",controls)
            with self.assertRaisesRegex(Rejected,"changed"):
                target.verify_frame(frame)
            self.assertIsNone(target._last)
            png.assert_not_called()

    @unittest.skipIf(sys.platform=="win32","Non-Windows boundary")
    def test_non_windows_no_selection(self):
        self.assertEqual(semantic.list_semantic_windows(),())


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_SEMANTIC_NATIVE")=="1"
                     and os.environ.get("GITHUB_ACTIONS")=="true"
                     and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted",
                     "Opt-in genuine disposable hosted Windows selected-app preview")
class SemanticNativeTests(unittest.TestCase):
    def test_real_fresh_paint_preview_read_only(self):
        from skydive_assist import win32 as native
        native.set_dpi_awareness()
        # Hosted runner default elevated token may be incompatible. Never
        # weaken product guards or operate an existing document.
        try:
            semantic.checks._check_token(semantic.checks._GetCurrentProcess())
            semantic.adapter._default_desktop()
        except Rejected:
            self.skipTest("Hosted ordinary desktop/token prerequisites unavailable")
        if any("paint" in item.label.casefold() for item in semantic.list_semantic_windows()):
            self.skipTest("Existing Paint window; no test launch")
        exe=os.path.join(semantic.checks._system_directory(),"mspaint.exe")
        if not os.path.isfile(exe):
            self.skipTest("Windows Paint launcher unavailable")
        started=time.time_ns()//100+116444736000000000
        proc=subprocess.Popen([exe],executable=exe,shell=False,cwd=os.path.dirname(exe),
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        target=None
        try:
            deadline=time.monotonic()+12
            descriptor=None
            while time.monotonic()<deadline:
                choices=[item for item in semantic.list_semantic_windows() if "paint" in item.label.casefold()
                         and item.creation_time>=started and semantic.adapter._Foreground()==item.hwnd]
                if len(choices)==1:
                    descriptor=choices[0];break
                time.sleep(.15)
            if descriptor is None:
                self.skipTest("No verified new compatible Paint window on hosted desktop")
            target=semantic.SemanticWindowTarget(descriptor)
            frame=target.capture()
            self.assertTrue(frame.png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertTrue(frame.controls)
            target.verify_frame(frame)
        finally:
            if target: target.close()
            # Only exact synthetic launcher Popen; never terminate discovered
            # app windows or an externally existing user document.
            if proc.poll() is None:
                proc.terminate();proc.wait(timeout=5)
