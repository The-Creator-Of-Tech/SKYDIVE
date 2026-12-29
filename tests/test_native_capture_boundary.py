"""Portable boundary tests of exact native-source identity and worker exclusion."""
import os
import threading
import unittest
from unittest.mock import Mock, patch
from skydive_assist import win32 as native
from skydive_assist.session import Frame, Rejected

class NativeCaptureBoundaryTests(unittest.TestCase):
    def test_global_capture_slot_held_until_actual_native_renderer_returns(self):
        one=object.__new__(native.WorkspaceTarget)
        two=object.__new__(native.WorkspaceTarget)
        entered=threading.Event()
        release=threading.Event()
        outcome=[]
        def renderer(target):
            if target is one:
                entered.set()
                release.wait(2)
            return b"known fixture"
        with patch.object(native.WorkspaceTarget,"_capture_client",side_effect=renderer):
            worker=threading.Thread(target=lambda:outcome.append(one.capture()))
            worker.start()
            self.assertTrue(entered.wait(1))
            try:
                with self.assertRaises(Rejected): two.capture()
            finally:
                release.set()
                worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(outcome,[b"known fixture"])
            self.assertEqual(two.capture(),b"known fixture")

    def test_live_source_binds_focus_identity_and_layout(self):
        target=object.__new__(native.WorkspaceTarget)
        target.nonce="selected"
        target._window=Mock(return_value=101)
        old=Frame("selected",b"initial",10,10,("note",),(("note",(0,0,8,8)),))
        new=Frame("selected",b"updated",10,10,("note",),(("note",(0,0,8,8)),))
        target.capture=Mock(return_value=new)
        focus=Mock(return_value=101)
        with patch.object(native,"GetForegroundWindow",focus,create=True), \
             patch.object(native,"GetAncestor",side_effect=lambda hwnd, _:hwnd,create=True), \
             patch.object(native,"IsWindow",return_value=True,create=True), \
             patch.object(native,"owner",return_value=os.getpid()):
            source=target.live_source(old,202)
            self.assertEqual(source(),b"updated")
            target.capture.assert_called_once()
            focus.return_value=303
            with self.assertRaises(Rejected): source()
            target.capture.assert_called_once()
            focus.return_value=202
            target.capture.return_value=Frame("other",b"not approved",10,10,("note",))
            with self.assertRaises(Rejected): source()
            focus.side_effect=[101,303]
            target.capture.return_value=new
            with self.assertRaises(Rejected): source()

    def test_live_source_refuses_different_initial_target(self):
        target=object.__new__(native.WorkspaceTarget)
        target.nonce="correct"
        target._window=Mock(return_value=101)
        frame=Frame("incorrect",b"image",10,10,("note",))
        with patch.object(native,"GetAncestor",return_value=202,create=True), \
             patch.object(native,"IsWindow",return_value=True,create=True), \
             patch.object(native,"owner",return_value=os.getpid()):
            with self.assertRaises(Rejected): target.live_source(frame,202)
