"""Regression of Stop while an authorization dialog is awaiting Yes.

Actual controller generation/stop and start gates; mock native UI/provider
boundaries only. No simulated physical acceptance claims.
"""
import threading
import unittest
from unittest.mock import Mock,patch
from skydive_assist.desktop_app import DesktopController
from skydive_assist.concurrent_controller import ConcurrentDesktopController
from tests import test_local_task_controller
from tests import test_live_controller
from tests import test_concurrent_controller
from tests import test_semantic_panel
from tests.test_semantic_guidance import frame,CID
from skydive_assist.semantic_guidance import SemanticExplanation


def arm(c):
    c.closing=False
    c.cancel=threading.Event()
    c.broker=None
    c.latest=None
    c.pending_guide=None
    c.bar=Mock()
    c._start=DesktopController._start.__get__(c)
    return c


class StopModalTests(unittest.TestCase):
    def test_stop_during_exact_task_yes_does_not_start(self):
        c=arm(test_local_task_controller.LocalTaskControllerTests().controller())
        def consent(*a,**kw):
            c.emergency_stop()
            return True
        with patch("skydive_assist.desktop_app.messagebox.askyesno",side_effect=consent), \
             patch("skydive_assist.desktop_native.DesktopTarget") as target:
            self.assertFalse(c._review_local_exact("notepad","hello"))
        target.assert_not_called()
        c._detach.assert_not_called()
        self.assertTrue(c.cancel.is_set())
        self.assertEqual(c.generation,2)

    def test_stop_during_launch_yes_blocks_both_app_launches(self):
        for app in ("notepad","chrome"):
            c=arm(test_local_task_controller.LocalTaskControllerTests().controller())
            def consent(*a,**kw):
                c.emergency_stop()
                return True
            with patch("skydive_assist.desktop_app.messagebox.askyesno",side_effect=consent), \
                 patch("skydive_assist.desktop_native.launch_fresh_app") as launch:
                self.assertFalse(getattr(c,"_confirm_launch_"+app)())
            launch.assert_not_called()

    def test_stale_atomic_start_even_when_stop_status_consumed(self):
        c=arm(test_local_task_controller.LocalTaskControllerTests().controller())
        review=c._review_generation()
        c.emergency_stop()
        # UI poll can consume stop_requested while OS modal is still open.
        c.stop_requested=False
        worker=Mock()
        self.assertFalse(c._start("exact-task",worker,"acting","test","local",review_generation=review))
        worker.assert_not_called()
        # Fresh review explicitly starts only a new generation.
        self.assertTrue(c._start("exact-task",worker,"acting","test","local",review_generation=c._review_generation()))
        c.worker.join(1)
        worker.assert_called_once()

    def test_stop_during_audio_only_live_modal_blocks_media(self):
        c=arm(test_live_controller.LiveControllerTests().controller())
        def choice(*a,**kw):
            c.emergency_stop()
            return ("audio",30)
        c._choose_live_mode.side_effect=choice
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-unit-key"}), \
             patch("skydive_assist.desktop_app.run_live") as live:
            self.assertFalse(c.live())
        live.assert_not_called()

    def test_stop_during_concurrent_live_transcript_modal_blocks_media(self):
        c=test_concurrent_controller.LiveModeTests().controller("audio")
        c.cancel=threading.Event()
        c.broker=None
        c.latest=None
        def consent(*a,**kw):
            c.emergency_stop()
            return True
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-unit-key"}), \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",side_effect=consent), \
             patch("skydive_assist.concurrent_controller.run_live") as live:
            self.assertFalse(c.live())
        live.assert_not_called()
        self.assertIsNone(c.media_worker)

    def test_stop_during_retained_save_modal_no_new_native_dispatch(self):
        from skydive_assist.desktop_broker import DesktopBroker,TaskAuthorization,DesktopAction
        from tests.test_desktop_broker import FakeTarget,PATH
        import time
        c=arm(test_local_task_controller.LocalTaskControllerTests().controller())
        target=FakeTarget("notepad",time.monotonic)
        target.close=Mock()
        auth=TaskAuthorization(target.identity,"notepad_draft",draft_text="hello")
        broker=DesktopBroker(auth,target)
        receipt=broker.step(DesktopAction("replace_text","notepad_edit",text="hello"),broker.observe())
        c.target,c.retained_receipt=target,receipt
        def consent(*a,**kw):
            c.emergency_stop()
            return True
        with patch("skydive_assist.desktop_app.filedialog.asksaveasfilename",return_value=PATH), \
             patch("skydive_assist.desktop_app._selected_path",return_value=PATH), \
             patch("skydive_assist.desktop_app.messagebox.askyesno",side_effect=consent):
            self.assertFalse(c._review_retained_save())
        self.assertEqual([x.kind for x in target.issued],["replace_text"])

    def test_stop_during_semantic_capture_share_and_marker(self):
        for method in ("capture","ask","show_marker"):
            fixture=test_semantic_panel.SemanticPanelBoundaryTests()
            fixture.setUp()
            p=fixture.panel
            p.target,p.frame=fixture.target,fixture.frame
            p.explanation=SemanticExplanation("Next",CID)
            def consent(*a,**kw):
                p.controller.cancel.set()
                p.controller.generation+=1
                return True
            with patch("skydive_assist.semantic_panel.messagebox.askyesno",side_effect=consent):
                self.assertFalse(getattr(p,method)())
            p.controller._start.assert_not_called()
