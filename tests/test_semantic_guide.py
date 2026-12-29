"""Portable marker scope tests and opt-in actual selected fresh Paint marker."""
from dataclasses import replace
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from skydive_assist import semantic_guide as guide, semantic_window as semantic
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist import native_popup as popup, win32 as native
from skydive_assist.session import Rejected
from tests.test_semantic_guidance import frame, CID


class SemanticGuideTests(unittest.TestCase):
    def test_local_control_center_no_arbitrary_point(self):
        f=frame()
        e=SemanticExplanation("Next",CID)
        point=guide._guide_point(f,e,f.identity,time.monotonic())
        self.assertEqual(point,((10+50-1)/2/199,(10+30-1)/2/99))
        for invalid in (SemanticExplanation("Next",None),SemanticExplanation("Other","ui-"+"d"*24),
                        SemanticExplanation("x"*601,CID)):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                guide._guide_point(f,invalid,f.identity,time.monotonic())
        with self.assertRaises(Rejected):
            guide._guide_point(f,e,replace(f.identity,hwnd=20),time.monotonic())

    def test_marker_metadata_checker_changed_state_stops_and_releases_slot(self):
        f=frame(); marker=guide.SemanticGuide.__new__(guide.SemanticGuide)
        marker.frame=f
        marker.target=Mock()
        marker.target.identity=f.identity
        marker.target.verify_frame.side_effect=Rejected("actual control state changed")
        marker.identity=f.identity
        marker.cancel=threading.Event()
        marker._stop=threading.Event()
        marker._closed=False
        marker._checker_stop=threading.Event()
        marker._checker_ok=threading.Event()
        marker._lock=threading.Lock()
        marker._last_check=0.
        self.assertTrue(guide._CHECK_SLOT.acquire(blocking=False))
        marker._check_worker((0,0,200,100),f.state_digest)
        self.assertTrue(marker._stop.is_set())
        self.assertFalse(marker._checker_ok.is_set())
        self.assertFalse(guide._CHECK_SLOT.locked())
        marker.target.verify_frame.assert_called_once_with(f)
        marker.target.capture.assert_not_called()

    @unittest.skipIf(sys.platform=="win32","Non-Windows boundary")
    def test_nonwindows_marker_is_not_simulated(self):
        f=frame()
        with self.assertRaises(Rejected):
            guide.SemanticGuide(1,object(),f,SemanticExplanation("Next",CID))


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_SEMANTIC_NATIVE")=="1",
                     "Opt-in actual selected ordinary Paint marker on Windows")
class NativeSemanticGuideTests(unittest.TestCase):
    def test_actual_fresh_paint_semantic_marker(self):
        import tkinter as tk
        native.set_dpi_awareness()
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
        root=tk.Tk();root.withdraw();root.update();self.addCleanup(root.destroy)
        started=time.time_ns()//100+116444736000000000
        proc=subprocess.Popen([exe],executable=exe,shell=False,cwd=os.path.dirname(exe),
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        target=marker=None
        stop=threading.Event()
        try:
            deadline=time.monotonic()+12
            descriptor=None
            while time.monotonic()<deadline:
                choices=[item for item in semantic.list_semantic_windows()
                         if "paint" in item.label.casefold() and item.creation_time>=started
                         and native.GetForegroundWindow()==item.hwnd]
                if len(choices)==1:
                    descriptor=choices[0];break
                time.sleep(.15)
            if descriptor is None:
                self.skipTest("No verified new compatible Paint window on hosted desktop")
            target=semantic.SemanticWindowTarget(descriptor)
            f=target.capture()
            self.assertTrue(f.controls)
            # Centrally located actual observed visible control; no model or
            # arbitrary point. Text is synthetic and explicitly test-owned.
            control=min(f.controls,key=lambda c:abs((c.bounds[0]+c.bounds[2])/2-f.width/2)
                        +abs((c.bounds[1]+c.bounds[3])/2-f.height/2))
            e=SemanticExplanation("Reviewed control",control.id)
            marker=guide.SemanticGuide(root.winfo_id(),target,f,e,cancel=stop,label=e.text)
            foreground=native.GetForegroundWindow()
            marker.show()
            self.assertTrue(marker.visible and marker._verified_hit_transparent)
            hwnd=marker._hwnd
            self.assertEqual(native.GetForegroundWindow(),foreground)
            self.assertEqual(popup._GetWindowLong(hwnd,-20)&popup.EX_STYLES,popup.EX_STYLES)
            self.assertEqual(popup._rect(hwnd),guide._placement(semantic.adapter._geometry(descriptor.hwnd),
                                                              marker.point,e.text).bounds)
            stop.set()
            deadline=time.monotonic()+1
            while marker.visible and time.monotonic()<deadline:
                time.sleep(.025)
            self.assertFalse(marker.visible)
        finally:
            stop.set()
            if marker: marker.close()
            if target: target.close()
            if proc.poll() is None:
                proc.terminate();proc.wait(timeout=5)


if __name__=="__main__":
    unittest.main()
