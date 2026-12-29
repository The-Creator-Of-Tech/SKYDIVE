import sys
import unittest
from unittest.mock import Mock
from skydive_assist.manual_activity import ManualActivityGuard

class ManualActivityTests(unittest.TestCase):
    def test_only_physical_flag_signals_once_without_event_content(self):
        signal=Mock()
        guard=ManualActivityGuard(signal)
        guard._physical(0x10,0x10)
        guard._physical(0x01,0x01)
        signal.assert_not_called()
        guard._physical(0,0x10)
        guard._physical(0,0x01)
        signal.assert_called_once_with()
        guard.close()
    @unittest.skipUnless(sys.platform=="win32","Native hook registration on Windows")
    def test_actual_passive_hook_register_and_unregister(self):
        guard=ManualActivityGuard(lambda:None)
        try:
            self.assertTrue(guard.start(),"Manual-activity guard did not register")
            self.assertTrue(guard.available)
        finally:
            guard.close()
        self.assertFalse(guard.available)
