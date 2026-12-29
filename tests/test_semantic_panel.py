"""Controller-level privacy boundaries; test-only native/UI/HTTP adapters."""
from dataclasses import replace
import queue
import threading
import time
import unittest
from unittest.mock import Mock,patch

from skydive_assist.semantic_panel import SemanticPanel
from skydive_assist.semantic_guidance import SemanticExplanation
from tests.test_semantic_guidance import frame,CID


class SemanticPanelBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.frame=frame()
        self.panel=object.__new__(SemanticPanel)
        p=self.panel
        p.controller=Mock()
        p.controller.generation=1
        p.controller._review_generation.side_effect=lambda:p.controller.generation
        p.controller._review_valid.side_effect=lambda gen:gen==p.controller.generation and not p.controller.cancel.is_set()
        p.controller.cancel=threading.Event()
        p.controller._busy.return_value=False
        p.closed=False
        p.events=queue.Queue()
        p.event_lock=threading.Lock()
        p.target=p.frame=p.explanation=p.image=None
        p.preview_dialogs=[]
        p.options=(self.frame.identity,)
        p.choices=Mock()
        p.choices.curselection.return_value=(0,)
        p.window=Mock()
        p.status=p.answer=p.controls=p.marker_button=p.ask_button=p.full_button=p.preview=Mock()
        p.question=Mock()
        p.question.get.return_value="Show next control"
        def run(kind,fn,*args,**kw):
            p.controller.generation+=1
            fn(p.controller.cancel,p.controller.generation)
            return True
        p.controller._start.side_effect=run
        self.target=Mock()
        self.target.identity=self.frame.identity
        self.target.capture.return_value=self.frame
        self.target._window.return_value=self.frame.identity.hwnd

    def test_local_decline_neither_capture_nor_provider(self):
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=False), \
             patch("skydive_assist.semantic_window.SemanticWindowTarget") as native:
            self.assertFalse(self.panel.capture())
        native.assert_not_called()
        self.panel.controller._start.assert_not_called()

    def test_local_capture_queues_exact_frame_without_provider(self):
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.semantic_window.SemanticWindowTarget",return_value=self.target), \
             patch("skydive_assist.semantic_guidance.explain_semantic") as provider:
            self.assertTrue(self.panel.capture())
        provider.assert_not_called()
        self.target.capture.assert_called_once()
        self.assertEqual(self.panel.events.get_nowait(),(2,"frame",(self.target,self.frame)))
        self.target.close.assert_not_called()

    def test_stale_or_declined_remote_review_never_requests(self):
        p=self.panel
        p.target=self.target
        p.frame=replace(self.frame,captured_at=time.monotonic()-31)
        with patch("skydive_assist.semantic_panel.messagebox.askyesno") as consent:
            self.assertFalse(p.ask())
            consent.assert_not_called()
        p.frame=self.frame
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=False):
            self.assertFalse(p.ask())
        p.controller._start.assert_not_called()

    def test_exact_reviewed_remote_frame_and_verification(self):
        p=self.panel
        p.target,p.frame=self.target,self.frame
        expected=SemanticExplanation("Next",CID)
        def provider(frame_arg,objective,*,remote_consent,guard_ok):
            self.assertIs(frame_arg,self.frame)
            self.assertEqual(objective,"Show next control")
            self.assertTrue(remote_consent)
            self.assertTrue(guard_ok())
            return expected
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.win32.GetForegroundWindow",create=True,return_value=self.frame.identity.hwnd), \
             patch("skydive_assist.semantic_guidance.explain_semantic",side_effect=provider):
            self.assertTrue(p.ask())
        self.assertEqual(self.target.verify_frame.call_count,2)
        self.target.capture.assert_not_called()
        self.assertEqual(p.events.get_nowait(),(2,"explanation",expected))

    def test_stopped_pending_result_not_published(self):
        p=self.panel
        p.target,p.frame=self.target,self.frame
        def provider(*args,**kwargs):
            p.controller.cancel.set()
            return SemanticExplanation("Next",CID)
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.win32.GetForegroundWindow",create=True,return_value=self.frame.identity.hwnd), \
             patch("skydive_assist.semantic_guidance.explain_semantic",side_effect=provider):
            self.assertTrue(p.ask())
        self.assertTrue(p.events.empty())
        self.assertFalse(p._publish(2,"explanation",SemanticExplanation("Next",CID)))

    def test_stop_invalidates_target_frame_and_full_preview(self):
        p=self.panel
        p.target,p.frame=self.target,self.frame
        dlg=Mock()
        p.preview_dialogs=[dlg]
        p.invalidate_scope()
        self.target.close.assert_called_once()
        dlg.destroy.assert_called_once()
        self.assertIsNone(p.frame)
        self.assertFalse(p.ask())

    def test_unknown_or_unapproved_marker_no_native_start(self):
        p=self.panel
        p.target,p.frame=self.target,self.frame
        p.explanation=SemanticExplanation("Unknown","ui-"+"d"*24)
        self.assertFalse(p.show_marker())
        p.explanation=SemanticExplanation("Next",CID)
        with patch("skydive_assist.semantic_panel.messagebox.askyesno",return_value=False):
            self.assertFalse(p.show_marker())
        p.controller._start.assert_not_called()
