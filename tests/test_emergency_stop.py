import sys
import unittest
from skydive_assist.emergency_stop import EmergencyHotkey,HOTKEY_DESCRIPTION

class EmergencyStopTests(unittest.TestCase):
    def test_nonwindows_never_claims_registered(self):
        if sys.platform=="win32":
            self.skipTest("Non-Windows boundary")
        hotkey=EmergencyHotkey(lambda:None)
        self.assertFalse(hotkey.start())
        self.assertFalse(hotkey.available)
        hotkey.close()
    @unittest.skipUnless(sys.platform=="win32","Native Windows hotkey registration")
    def test_actual_registration_and_release(self):
        hotkey=EmergencyHotkey(lambda:None)
        if not hotkey.start():
            self.skipTest("Hotkey unavailable in hosted interactive session")
        try:
            self.assertTrue(hotkey.available)
            self.assertEqual(HOTKEY_DESCRIPTION,"Ctrl+Alt+Shift+Esc")
        finally:
            hotkey.close()
        self.assertFalse(hotkey.available)
