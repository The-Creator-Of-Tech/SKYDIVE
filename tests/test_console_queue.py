"""Portable regression for late worker dispatch; no GUI or provider is simulated as product output."""
import queue
import threading
import unittest
from unittest.mock import Mock
from skydive_assist.session import RequestEpoch, Action

try:
    from skydive_assist.__main__ import Console
except ImportError:
    Console=None

@unittest.skipIf(Console is None,"Tk unavailable for console dispatch unit test")
class ConsoleQueueTests(unittest.TestCase):
    def setUp(self):
        self.console=object.__new__(Console)
        c=self.console
        c.closed=False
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
