"""Portable regression for late worker dispatch; no GUI or provider is simulated as product output."""
import queue
import threading
import unittest
from unittest.mock import Mock
from skydive_assist.session import RequestEpoch, Action

try:
    from skydive_assist.legacy_console import Console
except ImportError:
    Console=None

@unittest.skipIf(Console is None,"Tk unavailable for console dispatch unit test")
class ConsoleQueueTests(unittest.TestCase):
    def setUp(self):
        self.console=object.__new__(Console)
        c=self.console
        c.closed=False
        c.worker=None
        c.worker_cancel_pending=False
        c.root=Mock()
        c.results=queue.Queue()
        c.cancel=threading.Event()
        c.task_epoch=RequestEpoch()
        c.revision="r"
        c.session=Mock(generation=4)
        c.publish=Mock()
        c.prompt=Mock()
        c.report=Mock()
    def test_older_plan_cannot_replace_newer_same_capture_request(self):
        c=self.console
        old=c.task_epoch.invalidate()
        current=c.task_epoch.invalidate()
        c.results.put(("plan",old,"r",4,Action("click","reset")))
        c.results.put(("plan",current,"r",4,Action("click","count")))
        c.poll()
        c.publish.assert_called_once_with(Action("click","count"),"r",4)
    def test_late_voice_cannot_replace_text_after_offline_redirection(self):
        c=self.console
        old=c.task_epoch.invalidate()
        c.task_epoch.invalidate()  # offline request has no async worker
        c.results.put(("voice",old,"r",4,"old transcript"))
        c.poll()
        c.prompt.set.assert_not_called()
    def test_cancelled_result_is_never_displayed(self):
        c=self.console
        epoch=c.task_epoch.invalidate()
        c.cancel.set()
        c.results.put(("plan",epoch,"r",4,Action("click","count")))
        c.poll()
        c.publish.assert_not_called()

@unittest.skipIf(Console is None,"Tk unavailable for console dispatch unit test")
class LiveUIBoundaryTests(unittest.TestCase):
    def setUp(self):
        from skydive_assist.win32 import WorkspaceTarget
        from skydive_assist.session import Frame
        self.console=object.__new__(Console)
        c=self.console
        c.worker=None
        c.worker_kind=None
        c.worker_cancel_pending=False
        c.mic=Mock()
        c.mic.get.return_value=True
        c.target=object.__new__(WorkspaceTarget)
        c.frame=Frame("selected",b"png",12,12,("note",))
        c.session=Mock(generation=5)
        c.task_epoch=RequestEpoch()
        c.cancel=threading.Event()
        c.results=queue.Queue()
        c.revision="r"
        c.report=Mock()
        c.clear=Mock(side_effect=lambda:setattr(c,"revision",None))
    def test_live_declined_does_not_start_media_or_pause(self):
        from unittest.mock import patch
        c=self.console
        with patch("skydive_assist.legacy_console.messagebox.askyesno",return_value=False), \
             patch("skydive_assist.legacy_console.run_live") as live:
            c.start_live()
        live.assert_not_called()
        c.session.pause.assert_not_called()
        self.assertIsNone(c.worker)
    def test_live_approval_revokes_actions_before_worker(self):
        from unittest.mock import patch
        c=self.console
        old_cancel=c.cancel
        with patch("skydive_assist.legacy_console.messagebox.askyesno",return_value=True), \
             patch("skydive_assist.legacy_console.run_live") as live:
            c.start_live()
            c.worker.join(timeout=2)
            live.assert_called_once()
            args=live.call_args.args
            self.assertEqual(args[0],"gemini-live-1")
            self.assertEqual(args[1],b"png")
            self.assertIs(args[2],c.cancel)
        c.session.pause.assert_called_once()
        c.clear.assert_called_once()
        self.assertTrue(old_cancel.is_set())


    def test_active_live_blocks_resume_target_change_and_file_dialogs(self):
        from unittest.mock import patch
        c=self.console
        c.worker=Mock()
        c.worker.is_alive.return_value=True
        c.worker_kind="live"
        with patch("skydive_assist.legacy_console.messagebox.askyesno") as confirm, \
             patch("skydive_assist.legacy_console.filedialog.askopenfilename") as open_dialog, \
             patch("skydive_assist.legacy_console.filedialog.asksaveasfilename") as save_dialog:
            c.resume()
            c.select()
            c.select_notepad()
            c.select_guidance()
            c.open_text()
            c.save_text()
        c.session.resume.assert_not_called()
        c.session.stop.assert_not_called()
        confirm.assert_not_called()
        open_dialog.assert_not_called()
        save_dialog.assert_not_called()
        self.assertFalse(c.cancel.is_set())
        self.assertIn("Live voice",c.report.call_args.args[0])

    def test_stop_indicator_waits_for_live_worker_cleanup(self):
        c=self.console
        c.worker=Mock()
        c.worker.is_alive.return_value=True
        c.worker_kind="live"
        c.closed=False
        c.root=Mock()
        c.stop()
        self.assertTrue(c.cancel.is_set())
        self.assertTrue(c.worker_cancel_pending)
        self.assertIn("Waiting for audio worker cleanup",c.report.call_args.args[0])
        c.worker.is_alive.return_value=False
        c.poll()
        self.assertFalse(c.worker_cancel_pending)
        self.assertIsNone(c.worker)
        self.assertIn("worker has closed",c.report.call_args.args[0])


    def test_dynamic_screen_decline_never_constructs_source(self):
        from unittest.mock import patch
        c=self.console
        c.stream_screen=Mock()
        c.stream_screen.get.return_value=True
        c.target.live_source=Mock()
        with patch("skydive_assist.legacy_console.messagebox.askyesno",return_value=False), \
             patch("skydive_assist.legacy_console.run_live") as live:
            c.start_live()
        c.target.live_source.assert_not_called()
        live.assert_not_called()
    def test_outstanding_callback_blocks_capture_and_new_live(self):
        from unittest.mock import patch
        c=self.console
        with patch("skydive_assist.legacy_console.capture_callback_pending",return_value=True), \
             patch("skydive_assist.legacy_console.run_live") as live:
            c.capture()
            c.start_live()
        c.session.capture.assert_not_called()
        live.assert_not_called()
        self.assertIn("still completing",c.report.call_args.args[0])
