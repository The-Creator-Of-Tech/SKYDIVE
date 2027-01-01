"""Boundary tests and opt-in genuine Windows Chrome / Notepad operations."""
from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from skydive_assist import desktop_native as adapter

from skydive_assist.desktop_broker import DesktopAction, _valid_public_search_url
from skydive_assist.desktop_native import (DesktopWindow, DesktopTarget, _new_path,
    _notepad_text, _search_url, _verify_actual_save, list_desktop_windows, launch_fresh_app)
from skydive_assist.session import Rejected
from skydive_assist.win32 import set_dpi_awareness


class DesktopNativeBoundaryTests(unittest.TestCase):
    def test_verified_chromium_client_capture_uses_full_content_without_desktop_fallback(self):
        import ctypes as C
        from contextlib import ExitStack
        class FakeBIH(C.Structure):
            _fields_=[(f"f{i}", C.c_int) for i in range(11)]
        # 2x2 BGRX fixture; only two pixels differ. This is not native capture.
        raw=bytes((0,0,0,0,255,255,255,0,0,0,0,0,255,255,255,0))
        with ExitStack() as stack:
            def stub(name, **kw):return stack.enter_context(patch.object(adapter.native,name,create=True,**kw))
            for name in ("GetDC","CreateCompatibleDC","CreateCompatibleBitmap","SelectObject"):
                stub(name,return_value=1)
            print_window=stub("PrintWindow",return_value=True)
            stack.enter_context(patch.object(adapter.native,"BIH",FakeBIH,create=True))
            def dib(_hdc,_bmp,_start,_height,buffer,*_):
                C.memmove(buffer,raw,len(raw));return 2
            read=stub("GetDIBits",side_effect=dib)
            for name in ("DeleteObject","DeleteDC","ReleaseDC"):
                stub(name,return_value=True)
            with patch.object(adapter.native,"BitBlt",create=True) as desktop:
                self.assertTrue(adapter._capture_png(11,(0,0,2,2),((0,0,2,2),),chromium_full_content=True).startswith(b"\x89PNG"))
                print_window.assert_called_once_with(11,1,3)
                print_window.reset_mock()
                adapter._capture_png(11,(0,0,2,2),())
                print_window.assert_called_once_with(11,1,1)
                read.side_effect=lambda *_:2
                with self.assertRaisesRegex(Rejected,"blank"):
                    adapter._capture_png(11,(0,0,2,2),(),chromium_full_content=True)
                print_window.return_value=False
                with self.assertRaisesRegex(Rejected,"unsupported"):
                    adapter._capture_png(11,(0,0,2,2),(),chromium_full_content=True)
                desktop.assert_not_called()

    def test_ctypes_binding_wrappers_do_not_overwrite_existing_prototypes(self):
        import ctypes as C
        from ctypes import wintypes as W
        from skydive_assist import win32 as win
        if sys.platform == "win32":
            class OtherRect(C.Structure):
                _fields_ = W.RECT._fields_
            original = win.GetClientRect.argtypes
            left = win.bind(win.u,"GetClientRect",W.BOOL,W.HWND,C.POINTER(W.RECT))
            right = win.bind(win.u,"GetClientRect",W.BOOL,W.HWND,C.POINTER(OtherRect))
            self.assertEqual(win.GetClientRect.argtypes,original)
            self.assertEqual(left.argtypes,(W.HWND,C.POINTER(W.RECT)))
            self.assertEqual(right.argtypes,(W.HWND,C.POINTER(OtherRect)))
        else:
            dll=C.CDLL(None)
            left=win.bind(dll,"strlen",C.c_size_t,C.c_char_p)
            right=win.bind(dll,"strlen",C.c_size_t,C.c_void_p)
            self.assertEqual(left.argtypes,(C.c_char_p,))
            self.assertEqual(right.argtypes,(C.c_void_p,))
            self.assertEqual(left(b"abc"),3)
        self.assertIsNot(left,right)

    def test_uia_point_uses_exact_generated_layout_and_rejects_wrong_abi(self):
        import ctypes as C
        class Correct(C.Structure):
            _fields_=[("x",C.c_int32),("y",C.c_int32)]
        class Wrong(C.Structure):
            _fields_=[("x",C.c_uint32),("y",C.c_uint32)]
        spec=SimpleNamespace(name="ElementFromPoint",argtypes=(Correct,C.c_void_p))
        module=SimpleNamespace(IUIAutomation=SimpleNamespace(_methods_=[spec]))
        uia=Mock()
        adapter._uia_element_from_point(uia,module,-12,42)
        point=uia.ElementFromPoint.call_args.args[0]
        self.assertIs(type(point),Correct)
        self.assertEqual((point.x,point.y),(-12,42))
        spec.argtypes=(Wrong,C.c_void_p)
        with self.assertRaisesRegex(Rejected,"DESKTOP-UIA-POINT-ABI"):
            adapter._uia_element_from_point(uia,module,12,42)
        spec.argtypes=(Correct,C.c_void_p)
        with self.assertRaisesRegex(Rejected,"DESKTOP-UIA-POINT-ABI"):
            adapter._uia_element_from_point(uia,module,2**31,42)
        self.assertEqual(uia.ElementFromPoint.call_count,1)

    def test_search_only_fixed_public_google_url(self):
        query = "Windows Notepad & syntax?"
        url = _search_url(query)
        self.assertTrue(_valid_public_search_url(url, query))
        self.assertTrue(url.startswith("https://www.google.com/search?q="))
        self.assertFalse(_valid_public_search_url("https://other.example/search?q=" + query, query))
        with self.assertRaises(Rejected):
            _search_url("bad\nquery")
        with self.assertRaises(Rejected):
            _search_url("x" * 257)

    def test_immutable_descriptor_and_plain_literal(self):
        desc = DesktopWindow("notepad", 1, 2, 3, "C:\\Notepad.exe", "Notepad")
        self.assertIn("Notepad", desc.label)
        with self.assertRaises(FrozenInstanceError):
            desc.pid = 4
        self.assertEqual(_notepad_text("one\r\ntwo"), "one\ntwo")
        with self.assertRaises(Rejected):
            _notepad_text("bad\x00text")

    def test_native_output_verification_is_read_only_and_no_overwrite(self):
        # Real filesystem readback only; this does not simulate a Notepad save.
        with TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "native.txt"
            selected, parents = _new_path(str(path))
            self.assertEqual(selected, path)
            self.assertFalse(path.exists())
            with self.assertRaises(Rejected):
                _verify_actual_save(path, "one\ntwo", parents)
            self.assertFalse(path.exists(), "Verification must never export or create a file")
            original = b"one\r\ntwo"
            path.write_bytes(original)
            self.assertEqual(_verify_actual_save(path, "one\ntwo", parents), sha256(original).hexdigest())
            with self.assertRaises(Rejected):
                _new_path(str(path))
            with self.assertRaises(Rejected):
                _verify_actual_save(path, "different", parents)
            self.assertEqual(path.read_bytes(), original)

    def test_cancelled_launch_does_not_touch_windows_or_start_process(self):
        cancel = threading.Event()
        cancel.set()
        with patch.object(adapter.native, "ensure_windows") as windows, patch.object(
                adapter.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(Rejected, "launch stopped"):
                launch_fresh_app("chrome", cancel)
            windows.assert_not_called()
            popen.assert_not_called()

    def test_elevated_chrome_caller_rejected_before_profile_or_process(self):
        with patch.object(adapter.native,"ensure_windows"), patch.object(adapter,"_default_desktop"), patch.object(
                adapter.checks,"_GetCurrentProcess",return_value=99,create=True), patch.object(
                adapter.checks,"_check_token",side_effect=Rejected("Elevated applications are not supported.")) as token, patch.object(
                adapter.tempfile,"mkdtemp") as profile, patch.object(adapter.subprocess,"Popen") as popen, patch.object(
                adapter,"_chrome_paths") as paths:
            with self.assertRaisesRegex(Rejected,"CHROME-LAUNCH-TOKEN"):
                launch_fresh_app("chrome")
            token.assert_called_once_with(99)
            paths.assert_not_called()
            profile.assert_not_called()
            popen.assert_not_called()

    def test_cancelled_notepad_launch_never_opens_app(self):
        cancel=threading.Event()
        cancel.set()
        with patch.object(adapter.native, "ensure_windows") as windows, patch.object(
                adapter.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(Rejected, "launch stopped"):
                launch_fresh_app("notepad", cancel)
            windows.assert_not_called()
            popen.assert_not_called()

    def test_notepad_launch_never_inspects_preexisting_windows(self):
        descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad")
        with patch.object(adapter.checks, "_visible_roots", return_value=[(10, 20), (11, 22)], create=True), patch.object(
                adapter.checks, "_class", return_value="Notepad", create=True) as cls, patch.object(
                adapter, "_describe", return_value=descriptor) as describe:
            self.assertEqual(adapter._new_notepad_candidate({(10, 20)}, 100), descriptor)
            cls.assert_called_once_with(11)
            describe.assert_called_once_with(11, app="notepad")
            self.assertIsNone(adapter._new_notepad_candidate({(10, 20)}, 101))

    def test_notepad_restored_tabs_rejected_before_editor_or_text_access(self):
        descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad")
        def run(work, cancel):
            return work(Mock(), Mock(), lambda: False)
        with patch.object(adapter, "_run_uia", side_effect=run), patch.object(
                adapter, "_default_desktop"), patch.object(adapter, "_Foreground", return_value=11, create=True), patch.object(
                adapter, "_describe", return_value=descriptor), patch.object(adapter, "_geometry", return_value=(0,0,800,600)), patch.object(
                adapter, "_root", return_value=Mock()), patch.object(adapter, "_elements", return_value=[Mock(),Mock()]), patch.object(
                adapter, "_visible_elements") as editors, patch.object(adapter, "_editor_readback") as readback, patch.object(
                adapter, "_capture_png") as capture:
            with self.assertRaisesRegex(Rejected, "restored tabs"):
                adapter._prove_new_notepad_blank(descriptor, None)
            editors.assert_not_called()
            readback.assert_not_called()
            capture.assert_not_called()


    def test_modern_untitled_accessibility_name_and_blank_launch_proof(self):
        descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad")
        def run(work, cancel):
            return work(Mock(), Mock(), lambda: False)
        tab = SimpleNamespace(CurrentName="Untitled. Unmodified.", CurrentProcessId=22, CurrentIsOffscreen=False)
        editor = Mock()
        document = Mock()
        document.CompareEndpoints.return_value = 0
        pattern = SimpleNamespace(DocumentRange=document)
        with patch.object(adapter, "_run_uia", side_effect=run), patch.object(
                adapter, "_default_desktop"), patch.object(adapter, "_Foreground", return_value=11, create=True), patch.object(
                adapter, "_describe", return_value=descriptor), patch.object(adapter, "_geometry", return_value=(0,0,800,600)), patch.object(
                adapter, "_root", return_value=Mock()), patch.object(adapter, "_elements", return_value=[tab]), patch.object(
                adapter, "_runtime", return_value=(7,8)), patch.object(adapter, "_element_safe"), patch.object(
                adapter, "_notepad_editor_candidates", return_value=(editor, (0,0,800,600), None)) as candidates, patch.object(
                adapter, "_text_pattern", return_value=pattern), patch.object(adapter, "_editor_readback") as readback, patch.object(
                adapter, "_capture_png") as capture:
            self.assertEqual(adapter._prove_new_notepad_blank(descriptor, None), descriptor)
            document.CompareEndpoints.assert_called_once_with(0, document, 1)
            document.CompareEndpoints.return_value = 1
            with self.assertRaisesRegex(Rejected, "blank document could not be proved"):
                adapter._prove_new_notepad_blank(descriptor, None)
            document.CompareEndpoints.return_value = 0
            for label in ("Untitled. Modified.", "Untitled. Unmodified. suffix",
                          "Report.txt. Unmodified.", "untitled. unmodified."):
                with self.subTest(label=label):
                    candidates.reset_mock()
                    tab.CurrentName = label
                    with self.assertRaisesRegex(Rejected, "not a fresh untitled window"):
                        adapter._prove_new_notepad_blank(descriptor, None)
                    candidates.assert_not_called()
            readback.assert_not_called()
            capture.assert_not_called()

    def test_selected_modern_untitled_accessibility_name(self):
        target = Mock()
        target.identity = SimpleNamespace(app="notepad", pid=22)
        target._initial = True
        target._require_foreground.return_value = 11
        tab = SimpleNamespace(CurrentName="Untitled. Unmodified.")
        target._tab.return_value = (tab, (7,8))
        observation, edit = Mock(), Mock()
        target._notepad_state.return_value = (observation, edit)
        with patch.object(adapter, "_geometry", return_value=(0,0,800,600)), patch.object(adapter, "_root", return_value=Mock()):
            self.assertEqual(DesktopTarget._observe(target, Mock(), Mock()), (observation, edit, tab))
            target._notepad_state.assert_called_once()
            for label in ("Untitled. Modified.", "Untitled. Unmodified. suffix", "Report.txt. Unmodified."):
                with self.subTest(label=label):
                    target._notepad_state.reset_mock()
                    tab.CurrentName = label
                    with self.assertRaisesRegex(Rejected, "NP-TAB"):
                        DesktopTarget._observe(target, Mock(), Mock())
                    target._notepad_state.assert_not_called()
            # A recognized UIA name still never bypasses blank/document verification.
            tab.CurrentName = "Untitled. Unmodified."
            target._notepad_state.side_effect = Rejected("NP-EDITOR-STATE")
            with self.assertRaisesRegex(Rejected, "NP-EDITOR-STATE"):
                DesktopTarget._observe(target, Mock(), Mock())

    def test_two_new_verified_notepad_roots_remain_ambiguous(self):
        first = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad")
        second = DesktopWindow("notepad", 12, 22, 100, r"C:\Notepad.exe", "Notepad")
        with patch.object(adapter.checks, "_visible_roots", return_value=[(11,22), (12,22)], create=True), patch.object(
                adapter.checks, "_class", return_value="Notepad", create=True), patch.object(
                adapter, "_describe", side_effect=[first, second]):
            with self.assertRaisesRegex(Rejected, "Multiple new Notepad windows"):
                adapter._new_notepad_candidate(set(), 100)

    def test_notepad_launch_rechecks_inventory_before_return(self):
        descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad")
        for final in (descriptor, None, Rejected("Multiple new Notepad windows appeared.")):
            with self.subTest(final=final), patch.object(adapter, "_root_snapshot", return_value=set()), patch.object(
                    adapter.checks, "_system_directory", return_value=r"C:\Windows\System32", create=True), patch.object(
                    adapter.os.path, "isfile", return_value=True), patch.object(adapter, "_default_desktop"), patch.object(
                    adapter.subprocess, "Popen"), patch.object(adapter, "_Foreground", return_value=11, create=True), patch.object(
                    adapter, "_new_notepad_candidate", side_effect=[descriptor, final]) as inventory, patch.object(
                    adapter, "_prove_new_notepad_blank", return_value=descriptor):
                if final == descriptor:
                    self.assertEqual(adapter._launch_notepad(None, lambda: None), descriptor)
                else:
                    with self.assertRaisesRegex(Rejected, "inventory changed|Multiple new Notepad windows"):
                        adapter._launch_notepad(None, lambda: None)
                self.assertEqual(inventory.call_count, 2)


    def test_save_dialog_modern_direct_owner_and_transition(self):
        from contextlib import ExitStack
        target = object.__new__(DesktopTarget)
        target.descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad", "pkg")
        target.identity = SimpleNamespace(hwnd=11, pid=22)
        uia, dialog = Mock(), Mock()
        # Model Windows metadata; no OS windows, COM, input or file save.
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, create=True, **kwargs))
            stub(adapter, "_default_desktop")
            stub(adapter.native, "IsWindow", return_value=True)
            stub(adapter.native, "IsWindowVisible", return_value=True)
            stub(adapter.native, "IsIconic", return_value=False)
            stub(adapter.checks, "_IsHung", return_value=False)
            owner_pid = stub(adapter.checks, "_owner_pid", side_effect=lambda w: 22 if w in (11,33,44) else 99)
            owner = stub(adapter.checks, "_GetWindow", side_effect=lambda w, flag: 11 if w in (33,44) else 0)
            stub(adapter, "_Ancestor", side_effect=lambda w, flag: w)  # direct owner, different GA_ROOTOWNER
            stub(adapter.checks, "_class", side_effect=lambda w: "Notepad" if w == 11 else "#32770")
            stub(adapter.checks, "_IsEnabled", side_effect=lambda w: w != 11)
            title = stub(adapter, "_title", return_value="Save as")
            roots = stub(adapter.checks, "_visible_roots", return_value=[(11,22)])
            fg = stub(adapter, "_Foreground", return_value=11)
            stub(adapter.checks, "_process_metadata", return_value=(100, target.descriptor.executable))
            stub(adapter, "_notepad_package", return_value="pkg")
            root = stub(adapter, "_root", return_value=dialog)
            self.assertIsNone(target._save_dialog(uia, 11, pending=True))
            root.assert_not_called()
            fg.return_value = 33  # verified direct owner foreground, not yet in inventory
            self.assertIsNone(target._save_dialog(uia, 11, pending=True))
            root.assert_not_called()
            with self.assertRaisesRegex(Rejected, "dialog is missing"):
                target._save_dialog(uia, 11)
            roots.return_value = [(11,22),(33,22)]
            self.assertEqual(target._save_dialog(uia, 11, pending=True), (33,dialog))
            root.assert_called_once_with(uia, 33, 22)
            title.return_value = "Save As"
            self.assertEqual(target._save_dialog(uia, 11), (33,dialog))
            fg.return_value = 11
            self.assertIsNone(target._save_dialog(uia, 11, pending=True))

    def test_save_dialog_rejects_unrelated_nested_duplicate_and_changed_process(self):
        from contextlib import ExitStack
        target = object.__new__(DesktopTarget)
        target.descriptor = DesktopWindow("notepad", 11, 22, 100, r"C:\Notepad.exe", "Notepad", "pkg")
        target.identity = SimpleNamespace(hwnd=11, pid=22)
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, create=True, **kwargs))
            stub(adapter, "_default_desktop")
            stub(adapter.native, "IsWindow", return_value=True)
            stub(adapter.native, "IsWindowVisible", return_value=True)
            stub(adapter.native, "IsIconic", return_value=False)
            stub(adapter.checks, "_IsHung", return_value=False)
            pid = stub(adapter.checks, "_owner_pid", side_effect=lambda w: 22 if w in (11,33,44) else 99)
            owner = stub(adapter.checks, "_GetWindow", side_effect=lambda w, flag: 11 if w in (33,44) else 0)
            ancestor = stub(adapter, "_Ancestor", side_effect=lambda w, flag: w)
            stub(adapter.checks, "_class", side_effect=lambda w: "Notepad" if w == 11 else "#32770")
            enabled = stub(adapter.checks, "_IsEnabled", side_effect=lambda w: w != 11)
            title = stub(adapter, "_title", return_value="Save as")
            roots = stub(adapter.checks, "_visible_roots", return_value=[(11,22)])
            fg = stub(adapter, "_Foreground", return_value=99)
            metadata = stub(adapter.checks, "_process_metadata", return_value=(100, target.descriptor.executable))
            stub(adapter, "_notepad_package", return_value="pkg")
            root = stub(adapter, "_root")
            with self.assertRaises(Rejected):
                target._save_dialog(Mock(), 11, pending=True)
            title.assert_not_called()
            fg.return_value = 33
            roots.return_value = [(11,22),(33,22),(44,22)]
            with self.assertRaisesRegex(Rejected, "unexpected popup"):
                target._save_dialog(Mock(), 11, pending=True)
            roots.return_value = [(11,22),(33,22)]
            owner.side_effect = lambda w, flag: 55 if w == 33 else 0
            ancestor.side_effect = lambda w, flag: 11 if w == 33 and flag == 3 else w
            with self.assertRaisesRegex(Rejected, "unverified"):
                target._save_dialog(Mock(), 11, pending=True)
            owner.side_effect = lambda w, flag: 11 if w == 33 else 0
            title.return_value = "Save as (unrelated)"
            with self.assertRaisesRegex(Rejected, "unverified"):
                target._save_dialog(Mock(), 11, pending=True)
            title.return_value = "Save as"
            pid.side_effect = lambda w: 22 if w == 11 else 99
            with self.assertRaisesRegex(Rejected, "unverified"):
                target._save_dialog(Mock(), 11, pending=True)
            pid.side_effect = lambda w: 22
            enabled.side_effect = lambda w: True
            with self.assertRaisesRegex(Rejected, "unverified"):
                target._save_dialog(Mock(), 11)
            enabled.side_effect = lambda w: w != 11
            metadata.return_value = (101, target.descriptor.executable)
            with self.assertRaisesRegex(Rejected, "process identity changed"):
                target._save_dialog(Mock(), 11)
            root.assert_not_called()

    def test_observed_filename_autocomplete_allowed_only_while_exact_edit_focused(self):
        from contextlib import ExitStack
        target=object.__new__(DesktopTarget)
        target.descriptor=DesktopWindow("notepad",11,22,100,r"C:\Notepad.exe","Notepad","pkg")
        target.identity=SimpleNamespace(hwnd=11,pid=22)
        with ExitStack() as stack:
            def stub(obj,name,**kw):return stack.enter_context(patch.object(obj,name,create=True,**kw))
            stub(adapter,"_default_desktop")
            stub(adapter.native,"IsWindow",return_value=True)
            stub(adapter.native,"IsWindowVisible",return_value=True)
            stub(adapter.native,"IsIconic",return_value=False)
            stub(adapter.checks,"_IsHung",return_value=False)
            pid=stub(adapter.checks,"_owner_pid",return_value=22)
            owner=stub(adapter.checks,"_GetWindow",side_effect=lambda w,f:{33:11,44:33}.get(w,0))
            ancestor=stub(adapter,"_Ancestor",side_effect=lambda w,f:11 if f==3 and w in (33,44) else w)
            cls=stub(adapter.checks,"_class",side_effect=lambda w:{11:"Notepad",33:"#32770",44:"Auto-Suggest Dropdown",55:"Edit"}.get(w))
            stub(adapter.checks,"_IsEnabled",side_effect=lambda w:w!=11)
            stub(adapter,"_title",return_value="Save as")
            roots=stub(adapter.checks,"_visible_roots",return_value=[(11,22),(33,22),(44,22)])
            fg=stub(adapter,"_Foreground",return_value=33)
            stub(adapter.checks,"_process_metadata",return_value=(100,target.descriptor.executable))
            stub(adapter,"_notepad_package",return_value="pkg")
            dialog=Mock();stub(adapter,"_root",return_value=dialog)
            style=stub(adapter,"_GetWindowLong",return_value=0x8C)
            focus=stub(adapter,"_save_native_focus",return_value=55)
            edit_id=stub(adapter,"_GetDlgCtrlID",return_value=1001)
            self.assertEqual(target._save_dialog(Mock(),11,filename_input=True),(33,dialog))
            focus.assert_called_once_with(33,22)
            # Ordinary verification is intentionally strict, including the
            # path immediately before Save Invoke and the post-Tab readback.
            with self.assertRaisesRegex(Rejected,"unexpected popup"):
                target._save_dialog(Mock(),11)
            with self.assertRaises(Rejected):target._save_dialog(Mock(),11,pending=True,filename_input=True)
            for scenario in ("foreign pid","wrong owner","wrong rootowner","wrong class","wrong style","foreground popup","wrong focus","extra popup"):
                with self.subTest(scenario=scenario):
                    pid.return_value=22
                    owner.side_effect=lambda w,f:{33:11,44:33}.get(w,0)
                    ancestor.side_effect=lambda w,f:11 if f==3 and w in (33,44) else w
                    cls.side_effect=lambda w:{11:"Notepad",33:"#32770",44:"Auto-Suggest Dropdown",55:"Edit"}.get(w)
                    roots.return_value=[(11,22),(33,22),(44,22)]
                    style.return_value=0x8C;fg.return_value=33;edit_id.return_value=1001
                    if scenario=="foreign pid":roots.return_value=[(11,22),(33,22),(44,99)]
                    elif scenario=="wrong owner":owner.side_effect=lambda w,f:11 if w==33 else 0
                    elif scenario=="wrong rootowner":ancestor.side_effect=lambda w,f:w
                    elif scenario=="wrong class":cls.side_effect=lambda w:{11:"Notepad",33:"#32770",44:"Other",55:"Edit"}.get(w)
                    elif scenario=="wrong style":style.return_value=0x80
                    elif scenario=="foreground popup":fg.return_value=44
                    elif scenario=="wrong focus":edit_id.return_value=1002
                    elif scenario=="extra popup":roots.return_value.append((66,22));ancestor.side_effect=lambda w,f:11 if f==3 and w in (33,44,66) else w
                    with self.assertRaises(Rejected):target._save_dialog(Mock(),11,filename_input=True)

    def test_save_wait_cancellation_stops_before_any_dialog_input(self):
        target = Mock()
        target.identity = SimpleNamespace(hwnd=11, pid=22)
        target._expected_text = "approved"
        target._saved_path = ""
        observation = SimpleNamespace(text="approved")
        target._require_running.side_effect = [None, Rejected("Desktop action stopped.")]
        target._save_dialog.return_value = None
        with patch.object(adapter, "_new_path", return_value=(Path("fixture.txt"), ())), patch.object(
                adapter, "_keyboard", return_value=Mock()), patch.object(adapter.time, "sleep"), patch.object(
                adapter, "_visible_elements") as elements, patch.object(adapter, "_value") as value:
            with self.assertRaisesRegex(Rejected, "Desktop action stopped"):
                DesktopTarget._save_as(target, Mock(), Mock(), observation, Mock(), "fixture.txt", lambda: False)
            target._send.assert_called_once()  # only initial Save As chord
            target._save_dialog.assert_called_once_with(unittest.mock.ANY, 11, pending=True)
            elements.assert_not_called()
            value.assert_not_called()


    def test_save_as_rejects_stale_uia_echo_before_save_invocation(self):
        target = object.__new__(DesktopTarget)
        target.identity = SimpleNamespace(hwnd=11, pid=22)
        target._expected_text, target._saved_path = "approved", ""
        approved = Path("approved.txt")
        field, button, value, invoke = Mock(), Mock(), Mock(), Mock()
        value.CurrentValue = str(approved)  # stale UIA success, native text is different
        button.GetCurrentPattern.return_value.QueryInterface.return_value = invoke
        target._focus_editor = Mock()
        target._send = Mock()
        target._require_running = Mock()
        target._save_dialog = Mock(return_value=(33,Mock()))
        target._save_controls = Mock(return_value=(field,button,44))
        target._commit_save_filename = Mock(return_value=55)
        with patch.object(adapter, "_new_path", return_value=(approved, ())), patch.object(
                adapter, "_keyboard", return_value=Mock()), patch.object(adapter, "_runtime", return_value=(1,2)), patch.object(
                adapter, "_save_native_focus", return_value=55), patch.object(
                adapter, "_save_filename_text", return_value="unapproved-default.txt"), patch.object(
                adapter, "_value", return_value=value) as uia_value:
            with self.assertRaisesRegex(Rejected, "Actual committed filename"):
                target._save_as(Mock(), Mock(), SimpleNamespace(text="approved"), Mock(), str(approved), lambda: False)
            invoke.Invoke.assert_not_called()
            button.GetCurrentPattern.assert_not_called()
            uia_value.assert_not_called()
            target._send.assert_called_once()  # only open modal

    def test_save_filename_physical_selection_entry_and_focus_commit(self):
        target = object.__new__(DesktopTarget)
        target.identity = SimpleNamespace(pid=22)
        target._require_running = Mock()
        target._focused = Mock()
        target._save_controls = Mock(return_value=(Mock(),Mock(),44))
        state = {"text":"default.txt", "selection":(11,11), "focus":44, "sent":[]}
        approved = "C:\\fixture\\approved.txt"
        def keyboard(vk=0, scan=0, flags=0):
            return (vk,scan,flags)
        def send(events, cancelled, guard):
            guard()
            state["sent"].append(events)
            if events[0][0] == 0x11:
                state["selection"] = (0,len(state["text"]))
            elif events[0][0] == 0x09:
                state["focus"] = 55
            else:
                typed = "".join(chr(scan) for vk,scan,flags in events if flags == 4)
                start,end = state["selection"]
                state["text"] = state["text"][:start] + typed + state["text"][end:]
                units = start + len(typed)
                state["selection"] = (units,units)
        target._send = Mock(side_effect=send)
        with patch.object(adapter, "_keyboard", side_effect=keyboard), patch.object(
                adapter, "_save_native_focus", side_effect=lambda *_: state["focus"]), patch.object(
                adapter, "_save_filename_selection", side_effect=lambda *_: state["selection"]), patch.object(
                adapter, "_save_filename_text", side_effect=lambda *_: state["text"]), patch.object(adapter, "_modifiers_released"):
            self.assertEqual(target._commit_save_filename(Mock(),33,(1,),(2,),44,approved,lambda:False),55)
            self.assertEqual(state["text"], approved)
            self.assertEqual(state["sent"][-1],[(0x09,0,0),(0x09,0,2)])
            self.assertEqual(target._require_committed_filename(Mock(),33,(1,),(2,),44,55,approved),
                             target._save_controls.return_value[:2])
            state["text"] = "default.txt"
            with self.assertRaisesRegex(Rejected, "Actual committed filename"):
                target._require_committed_filename(Mock(),33,(1,),(2,),44,55,approved)

    def test_native_filename_identity_rejects_unrelated_or_unbound_edit(self):
        from contextlib import ExitStack
        field = SimpleNamespace(CurrentProcessId=22, CurrentIsOffscreen=False, CurrentIsEnabled=True,
                                CurrentIsPassword=False, CurrentNativeWindowHandle=44, CurrentAutomationId="1001")
        with ExitStack() as stack:
            def stub(obj,name,**kwargs):
                return stack.enter_context(patch.object(obj,name,create=True,**kwargs))
            stub(adapter.native,"IsWindow",return_value=True)
            stub(adapter.native,"IsWindowVisible",return_value=True)
            owner = stub(adapter.checks,"_owner_pid",return_value=22)
            stub(adapter,"_Ancestor",return_value=33)
            stub(adapter.checks,"_class",return_value="Edit")
            control = stub(adapter,"_GetDlgCtrlID",return_value=1001)
            stub(adapter.checks,"_IsEnabled",return_value=True)
            self.assertEqual(adapter._save_filename_handle(field,22,33),44)
            owner.return_value = 99
            with self.assertRaisesRegex(Rejected,"Native filename Edit identity"):
                adapter._save_filename_handle(field,22,33)
            owner.return_value = 22
            control.return_value = 1002
            with self.assertRaisesRegex(Rejected,"Native filename Edit identity"):
                adapter._save_filename_handle(field,22,33)


    def test_save_filename_nonfocused_native_control_never_gets_input(self):
        target = object.__new__(DesktopTarget)
        target.identity = SimpleNamespace(pid=22)
        target._require_running = Mock()
        target._save_controls = Mock(return_value=(Mock(),Mock(),44))
        target._send = Mock()
        with patch.object(adapter,"_save_native_focus",return_value=55), patch.object(
                adapter,"_save_filename_text") as readback:
            with self.assertRaisesRegex(Rejected,"lost keyboard focus"):
                target._commit_save_filename(Mock(),33,(1,),(2,),44,"approved.txt",lambda:False)
            target._send.assert_not_called()
            readback.assert_not_called()

    def test_native_editor_readback_fallback_requires_verified_handle(self):
        edit=Mock()
        with patch.object(adapter, "_verified_editor_handle", return_value=123), patch.object(
                adapter, "_text_pattern", side_effect=RuntimeError("private provider error")), patch.object(
                adapter.native.WorkspaceTarget, "_text", return_value="literal") as native_text:
            self.assertEqual(adapter._editor_readback(edit,None,7,8), "literal")
            native_text.assert_called_once_with(123)
        with patch.object(adapter, "_verified_editor_handle", return_value=None), patch.object(
                adapter, "_text_pattern", side_effect=RuntimeError("private provider error")), patch.object(
                adapter.native.WorkspaceTarget, "_text") as native_text:
            with self.assertRaisesRegex(Rejected, "NP-EDITOR-READ") as exc:
                adapter._editor_readback(edit,None,7,8)
            self.assertNotIn("private", str(exc.exception))
            native_text.assert_not_called()

    def test_ambiguous_editor_metadata_rejects_before_any_read(self):
        first, second = Mock(), Mock()
        with patch.object(adapter, "_visible_elements", side_effect=[[first],[second]]), patch.object(
                adapter, "_element_safe"), patch.object(adapter, "_runtime", side_effect=[(1,),(2,)]), patch.object(
                adapter, "_bounds", return_value=(0,0,800,600)), patch.object(
                adapter, "_verified_editor_handle", side_effect=[123,None]), patch.object(
                adapter, "_editor_readback") as readback:
            with self.assertRaisesRegex(Rejected, "NP-EDITOR-AMBIGUOUS"):
                adapter._notepad_editor_candidates(None,None,(0,0,800,600),7,8)
            readback.assert_not_called()

    def test_editor_stage_does_not_expose_provider_exception(self):
        with patch.object(adapter, "_visible_elements", side_effect=RuntimeError("private raw data")):
            with self.assertRaisesRegex(Rejected, "NP-EDITOR-ENUM") as exc:
                adapter._notepad_editor_candidates(None,None,(0,0,800,600),7,8)
            self.assertNotIn("private", str(exc.exception))

    def test_owned_launch_diagnostics_exclude_unrelated_roots(self):
        with patch.object(adapter.checks, "_visible_roots", return_value=[(10, 20), (11, 21)], create=True), patch.object(
                adapter.checks, "_class", return_value=adapter._CHROME_CLASS, create=True) as cls, patch.object(
                adapter, "_describe", side_effect=Rejected("Elevated applications are not supported.")) as describe:
            candidates, reasons = adapter._owned_chrome_candidates(20)
            self.assertEqual(candidates, ())
            self.assertEqual(reasons, ("Elevated applications are not supported.",))
            cls.assert_called_once_with(10)
            describe.assert_called_once_with(10, app="chrome")
        with patch.object(adapter.checks, "_visible_roots", return_value=[(10, 21)], create=True), patch.object(
                adapter, "_describe") as describe:
            candidates, reasons = adapter._owned_chrome_candidates(20)
            self.assertEqual(candidates, ())
            self.assertIn("No visible root", reasons[0])
            describe.assert_not_called()

    def test_absolute_motion_with_negative_virtual_origin(self):
        # Pure mapping boundary; not evidence of actual native mouse motion.
        desktop = (-1920, -100, 3840, 1200)
        point = adapter._absolute_point(-1920, -100, desktop)
        self.assertEqual(point, (8, 27))
        self.assertEqual(adapter._absolute_point(1919, 1099, desktop), (65527, 65508))
        with self.assertRaises(Rejected):
            adapter._absolute_point(1920, 0, desktop)
        with self.assertRaises(Rejected):
            adapter._absolute_point(0, 0, (0, 0, 0, 0))

    def test_observation_rejects_background_before_reading_app(self):
        target = DesktopTarget.__new__(DesktopTarget)
        target.identity = SimpleNamespace(hwnd=17)
        target._window = Mock()
        with patch.object(adapter, "_Foreground", return_value=18, create=True):
            with self.assertRaisesRegex(Rejected, "lost foreground"):
                target._observe(None, None)
        target._window.assert_not_called()

    def test_value_pattern_never_overwrites_late_manual_text(self):
        target = DesktopTarget.__new__(DesktopTarget)
        target.identity = SimpleNamespace(hwnd=17, pid=18)
        target._expected_text = target._saved_path = ""
        target._focus_editor = Mock()
        target._guard_edit = Mock()
        target._require_running = Mock()
        target._require_foreground = Mock()
        edit, value = Mock(), Mock()
        edit.GetCurrentPropertyValue.return_value = True
        with patch.object(adapter, "_value", return_value=value), patch.object(
                adapter, "_editor_readback", return_value="user's manual edit"):
            with self.assertRaisesRegex(Rejected, "no longer blank"):
                target._replace_text(None, None, SimpleNamespace(text=""), edit, "approved", lambda: False)
        value.SetValue.assert_not_called()
        target._require_foreground.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "Non-Windows boundary")
    def test_non_windows_has_no_desktop_target(self):
        self.assertEqual(list_desktop_windows(), ())
        with self.assertRaises(Rejected):
            DesktopTarget(None)


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AERO_TEST_DESKTOP_NATIVE") == "1",
                     "Opt-in genuine hosted Windows desktop integration")
class NativeDesktopTests(unittest.TestCase):
    @staticmethod
    def _wait_new(app, started):
        from skydive_assist.desktop_native import _Foreground
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            found = [item for item in list_desktop_windows()
                     if item.application == app and item.creation_time >= started]
            if len(found) == 1:
                if _Foreground() != found[0].hwnd:
                    raise Rejected("Fresh test app did not become foreground")
                return found[0]
            time.sleep(0.15)
        return None

    @unittest.skipUnless(os.environ.get("AERO_TEST_NOTEPAD_LAUNCH") == "1",
                         "Opt-in genuine modern Notepad launch on compatible Windows")
    def test_real_explicit_new_notepad_launch(self):
        set_dpi_awareness()
        # Do not deliberately activate a person's existing document in a
        # test; this flag is reserved for a disposable Windows test profile.
        if any(item.application == "notepad" for item in list_desktop_windows()):
            self.skipTest("Existing Notepad window present; no launch in this test")
        descriptor = launch_fresh_app("notepad")
        target = DesktopTarget(descriptor)
        try:
            self.assertEqual(descriptor.application, "notepad")
            initial = target.capture()
            self.assertEqual(initial.verified_text, "")
        finally:
            target.close()  # detach; do not close an external document

    def test_real_notepad_literal_draft_and_native_save_as(self):
        set_dpi_awareness()
        from skydive_assist.read_only_window import _system_directory
        if any(item.application == "notepad" for item in list_desktop_windows()):
            self.skipTest("Existing Notepad window present; never operate pre-existing user content")
        exe = os.path.join(_system_directory(), "notepad.exe")
        if not os.path.isfile(exe):
            self.skipTest("Modern Notepad launcher unavailable")
        started = time.time_ns() // 100 + 116444736000000000
        subprocess.Popen([exe], executable=exe, shell=False, cwd=os.path.dirname(exe),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        descriptor = self._wait_new("notepad", started)
        if descriptor is None:
            self.skipTest("No newly created verified modern Notepad window on this hosted desktop")
        target = DesktopTarget(descriptor)
        self.addCleanup(target.close)
        initial = target.capture()
        self.assertEqual(initial.verified_text, "")
        text = "Aero real native document\nVerified second line"
        target.execute(DesktopAction("replace_text", "notepad_edit", text), initial, threading.Event())
        draft = target.capture()
        self.assertEqual(draft.verified_text, text)
        with TemporaryDirectory() as directory:
            output = Path(directory).resolve() / "native-notepad.txt"
            target.execute(DesktopAction("save_as", "notepad_save", str(output)), draft, threading.Event())
            complete = target.capture()
            actual = output.read_bytes()
            self.assertIn(actual, {text.encode("utf-8"), text.replace("\n", "\r\n").encode("utf-8")})
            self.assertTrue(complete.settled)
            self.assertEqual(complete.saved_path, str(output))
            self.assertEqual(complete.saved_sha256, sha256(actual).hexdigest())
            self.assertEqual(complete.verified_text, text)
        target.close()
        with self.assertRaises(Rejected):
            target.capture()

    def test_real_chrome_public_search(self):
        set_dpi_awareness()
        from skydive_assist.desktop_native import _chrome_paths, _ISOLATED_CHROME, _Foreground
        if not any(os.path.isfile(path) for path in _chrome_paths()):
            self.skipTest("Google Chrome executable unavailable on hosted desktop")
        descriptor = launch_fresh_app("chrome")
        proc, _, profile = _ISOLATED_CHROME[descriptor.pid]
        target = None
        try:
            self.assertEqual(descriptor.pid, proc.pid)
            if _Foreground() != descriptor.hwnd:
                self.skipTest("Fresh isolated Chrome did not become foreground on the hosted desktop")
            target = DesktopTarget(descriptor)
            first = target.capture()
            self.assertEqual(first.verified_url, "about:blank")
            query = "Microsoft Windows Notepad official documentation"
            target.execute(DesktopAction("search", "chrome_address", query), first, threading.Event())
            answer = target.capture()
            self.assertTrue(answer.settled)
            self.assertTrue(_valid_public_search_url(answer.verified_url, query))
        finally:
            if target:
                target.close()
            # Only exact synthetic browser Popen, never discovered apps.
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            _ISOLATED_CHROME.pop(proc.pid, None)

    def test_real_scoped_public_organic_second_result(self):
        """Actual independent organic grouping, not a generic visible link index."""
        from skydive_assist.public_browser import PublicBrowserScope,launch_public_browser
        from skydive_assist.manual_activity import ManualActivityGuard
        from skydive_assist.desktop_native import _ISOLATED_CHROME,_Foreground
        set_dpi_awareness()
        cancel=threading.Event()
        target=launch_public_browser(PublicBrowserScope(("www.google.com","docs.python.org"),max_actions=2,ttl_seconds=90),cancel)
        proc,_,_=_ISOLATED_CHROME[target.identity.pid];guard=ManualActivityGuard(cancel.set)
        try:
            self.assertEqual(_Foreground(),target.identity.hwnd)
            self.assertTrue(guard.start(),"Actual manual-activity guard unavailable")
            first=target.observe(cancel)
            results=target.search("site:docs.python.org python tutorial",first,cancel,guard_ok=lambda:guard.available)
            second=target.rank_evidence(results,2)
            self.assertIsNotNone(second,"Actual Chrome UIA did not prove the first two contiguous organic result groups; ordinal not accepted.")
            self.assertEqual(second.ordinal,2)
            self.assertNotEqual(results.ranked_results[0].group_id,second.group_id)
            destination=target.open_ranked_link(2,second.group_id,second.link_id,results,cancel,guard_ok=lambda:guard.available)
            self.assertTrue(destination.frame.settled)
            self.assertEqual(destination.url,second.url)
            self.assertFalse(cancel.is_set())
        finally:
            guard.close();target.close()
            if proc.poll() is None:
                proc.terminate();proc.wait(timeout=5)
            _ISOLATED_CHROME.pop(proc.pid,None)

    def test_real_scoped_public_browser_result_and_corrected_search(self):
        """Actual isolated app navigation, never a mocked effect or known URL injection.

        The selected tutorial destination must be exposed by the actual
        current visible UIA document. A real manual-activity guard remains
        armed throughout; unsupported Chrome/token/UIA is a failure, not
        a successful fallback or simulated result.
        """
        from skydive_assist.public_browser import PublicBrowserScope, launch_public_browser, is_unique_safe_visible_title
        from skydive_assist.manual_activity import ManualActivityGuard
        from skydive_assist.desktop_native import _chrome_paths, _ISOLATED_CHROME, _Foreground
        set_dpi_awareness()
        if not any(os.path.isfile(path) for path in _chrome_paths()):
            self.skipTest("Google Chrome executable unavailable on hosted desktop")
        cancel = threading.Event()
        target = launch_public_browser(PublicBrowserScope(("www.google.com", "docs.python.org", "dev.java"),
                                                          max_actions=4, ttl_seconds=90), cancel)
        proc, _, _ = _ISOLATED_CHROME[target.identity.pid]
        guard = ManualActivityGuard(cancel.set)
        try:
            self.assertEqual(_Foreground(), target.identity.hwnd, "Fresh isolated scoped browser is not foreground")
            self.assertTrue(guard.start(), "Actual manual-activity guard unavailable")
            first = target.observe(cancel)
            self.assertEqual(first.url, "about:blank")
            results = target.search("site:docs.python.org Python tutorial introduction", first, cancel,
                                    guard_ok=lambda: guard.available)
            self.assertTrue(results.frame.settled)
            self.assertTrue(_valid_public_search_url(results.url, "site:docs.python.org Python tutorial introduction"))
            offered = [link for link in results.links if link.allowed and link.url.startswith("https://docs.python.org/")
                       and is_unique_safe_visible_title(results,target.scope.hosts,link.label)]
            self.assertTrue(offered, "Actual visible document exposes no approved Python documentation result URL")
            selected = offered[0]
            # No pre-programmed destination; the ID is derived from the
            # actual observed semantic link, not the search phrase.
            article = target.open_link(selected.id, results, cancel, guard_ok=lambda: guard.available)
            self.assertEqual(article.url, selected.url)
            self.assertTrue(article.frame.settled)
            self.assertTrue(article.visible_text, "Actual visible article exposes no static text")
            returned=target.return_to_previous(results.url,article,cancel,guard_ok=lambda:guard.available)
            self.assertEqual(returned.url,results.url,"Exact earlier verified public result page must be re-observed")
            self.assertTrue(returned.frame.settled)
            corrected_query = "site:dev.java Java tutorial variables"
            corrected = target.search(corrected_query, returned, cancel, guard_ok=lambda: guard.available)
            self.assertTrue(_valid_public_search_url(corrected.url, corrected_query))
            self.assertTrue(corrected.frame.settled)
            self.assertFalse(cancel.is_set(), "Human takeover/unknown input unexpectedly canceled")
        finally:
            guard.close()
            target.close()
            # Only exact test-owned isolated process, not user/discovered apps.
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            _ISOLATED_CHROME.pop(proc.pid, None)
