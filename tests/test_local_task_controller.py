"""Actual local controller/runner/broker routing; simulated UI/native test boundary only."""
import threading
import time
import queue
import unittest
from unittest.mock import Mock,patch
from skydive_assist.desktop_app import DesktopController
from skydive_assist.session import Rejected
from tests.test_desktop_broker import FakeTarget,PATH

class LocalTaskControllerTests(unittest.TestCase):
    def controller(self):
        c=object.__new__(DesktopController)
        c.target=None
        c.preview_frame=None
        c.retained_receipt=None
        c.lock=threading.Lock()
        c.generation=1
        c.stop_requested=False
        c.events=queue.Queue()
        c._busy=Mock(return_value=False)
        c.hotkey=Mock(available=True)
        c._dialog_parent=Mock()
        c._choose_local_task_target=Mock(return_value=Mock(label="Microsoft Notepad (PID 200)"))
        c._display=Mock()
        c._detach=Mock()
        c._foreground=Mock()
        c._manual_takeover=Mock()
        c._bind_broker=Mock(return_value=True)
        c._emit=Mock()
        c._start=Mock(side_effect=lambda kind,fn,phase,msg,privacy,**kw:(fn(threading.Event(),1),True)[1])
        return c
    def test_no_prior_target_or_preview_single_consent_real_broker_verified_receipt(self):
        c=self.controller()
        target=FakeTarget("notepad",time.monotonic)
        target.close=Mock()
        guard=Mock(available=True,pending=False)
        guard.start.return_value=True
        with patch("skydive_assist.desktop_app.filedialog.asksaveasfilename",return_value=PATH), \
             patch("skydive_assist.desktop_app._selected_path",return_value=PATH), \
             patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True) as agree, \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=target), \
             patch("skydive_assist.desktop_app.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.desktop_runner.plan") as remote:
            self.assertTrue(c.native_check())
        agree.assert_called_once()
        self.assertEqual([a.kind for a in target.issued],["replace_text","save_as"])
        self.assertEqual(target.saved_path,PATH)
        self.assertTrue(target.saved_sha256)
        self.assertTrue(any("diagnostic PASSED" in call.args[2] for call in c._emit.call_args_list))
        remote.assert_not_called()
        target.close.assert_called_once()
    def test_actual_broker_retained_draft_then_independent_save_followup(self):
        c=self.controller()
        target=FakeTarget("notepad",time.monotonic)
        target.close=Mock()
        guard=Mock(available=True,pending=False)
        guard.start.return_value=True
        with patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=target), \
             patch("skydive_assist.desktop_app.ManualActivityGuard",return_value=guard):
            self.assertTrue(c._review_local_exact("notepad","hello"))
        _,kind,data=c.events.get_nowait()
        self.assertEqual(kind,"verified_context")
        retained,receipt=data
        self.assertIs(retained,target)
        self.assertTrue(receipt.completed)
        self.assertEqual(receipt.action.kind,"replace_text")
        target.close.assert_not_called()
        c.target=retained
        c.retained_receipt=receipt
        with patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.desktop_app.filedialog.asksaveasfilename",return_value=PATH), \
             patch("skydive_assist.desktop_app._selected_path",return_value=PATH), \
             patch("skydive_assist.desktop_app.ManualActivityGuard",return_value=guard):
            self.assertTrue(c._review_retained_save())
        self.assertEqual([item.kind for item in target.issued],["replace_text","save_as"])
        self.assertIsNone(c.retained_receipt)
        target.close.assert_called_once()
    def test_declined_scope_never_starts_worker(self):
        c=self.controller()
        with patch("skydive_assist.desktop_app.filedialog.asksaveasfilename",return_value=PATH), \
             patch("skydive_assist.desktop_app._selected_path",return_value=PATH), \
             patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=False):
            self.assertFalse(c.native_check())
        c._start.assert_not_called()
    def test_capture_failure_keeps_native_stage_and_no_dispatch(self):
        c=self.controller()
        target=Mock()
        target.identity.app="notepad"
        target.capture.side_effect=Rejected("NP-EDITOR-FIND: no eligible editor")
        guard=Mock(available=True,pending=False)
        guard.start.return_value=True
        with patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=target), \
             patch("skydive_assist.desktop_app.ManualActivityGuard",return_value=guard):
            with self.assertRaisesRegex(Rejected,"LOCAL-CAPTURE: NP-EDITOR-FIND"):
                c._review_local_exact("notepad","hello")
        c._bind_broker.assert_not_called()
        target.close.assert_called_once()
    def test_explicit_typed_open_and_literal_routes_same_exact_scope(self):
        c=self.controller()
        c._review_local_exact=Mock(return_value=True)
        self.assertTrue(c.submit("open notepad and type hello world"))
        c._review_local_exact.assert_called_once_with("notepad","hello world")
    def test_explicit_local_scope_does_not_recheck_media_lease_during_native_work(self):
        c=self.controller()
        c._start=Mock(return_value=True)
        consent_guard=Mock(side_effect=[True,True,False])
        with patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True):
            self.assertTrue(c._review_local_exact("notepad","hello",consent_guard=consent_guard))
        self.assertEqual(consent_guard.call_count,2)
        c._start.assert_called_once()
    def test_voice_scope_changed_before_confirmation_prevents_worker(self):
        c=self.controller()
        with patch("skydive_assist.desktop_app.messagebox.askyesno",return_value=True):
            self.assertFalse(c._review_local_exact("notepad","hello",consent_guard=Mock(side_effect=[True,False])))
        c._start.assert_not_called()
