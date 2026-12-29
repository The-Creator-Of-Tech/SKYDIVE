"""Thread-safe stop/late UI result gates; no native app or provider simulated as acceptance."""
import queue
import threading
import time
import unittest
from unittest.mock import Mock
from skydive_assist.desktop_app import DesktopController

class ControllerGates(unittest.TestCase):
    def test_emergency_stop_does_not_wait_for_native_worker(self):
        c=object.__new__(DesktopController)
        c.lock=threading.Lock()
        c.cancel=threading.Event()
        c.broker=Mock()
        c.generation=4
        c.latest=(4,object())
        c.stop_requested=False
        start=time.monotonic()
        c.emergency_stop()
        self.assertLess(time.monotonic()-start,.25)
        self.assertTrue(c.cancel.is_set())
        c.broker.stop.assert_called_once()
        self.assertEqual(c.generation,5)
        self.assertIsNone(c.latest)
        self.assertTrue(c.stop_requested)

    def test_late_old_generation_preview_and_model_messages_are_discarded(self):
        c=object.__new__(DesktopController)
        c.lock=threading.Lock()
        c.cancel=threading.Event()
        c.generation=4
        c.latest=None
        c.events=queue.Queue()
        c._emit(3,"acting","old task",object())
        self.assertTrue(c.events.empty())
        self.assertIsNone(c.latest)
        c.cancel.set()
        c._emit(4,"thinking","cancelled request",object())
        self.assertTrue(c.events.empty())
        self.assertIsNone(c.latest)
