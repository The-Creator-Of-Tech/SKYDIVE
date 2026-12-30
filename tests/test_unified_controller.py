"""Actual controller consent entry over synthetic UI/native review boundaries."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from dataclasses import replace

from tests.test_control_structural import NativeBoundary
from skydive_assist.concurrent_controller import ConcurrentDesktopController

class UnifiedControllerConsentTests(unittest.TestCase):
    def case(self,*,changed=False,missing_consent=False):
        target=NativeBoundary(time.monotonic)
        target.identity=replace(target.identity,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        target._window=lambda:target.identity.hwnd
        frame=target.observe()
        c=object.__new__(ConcurrentDesktopController)
        c.control_session=None;c.control_runner=None;c.closing=False
        c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
        c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
        c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
        c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
        panel=SimpleNamespace(closed=False,target=target,frame=frame,pinned=[],_clear_preview=Mock(),status=Mock())
        c.agent_panel=panel
        choices=SimpleNamespace(applications=("chrome",),domains=("www.google.com",),output_path=None,output_folder=None,
            allow_provider_frames=True,allow_provider_speech=True,ttl_seconds=60,max_commands=8,max_actions=8,
            selected_structural=True,selected_structural_pair=False,selected_structural_set=False,
            selected_structural_direct_save=False,allow_local_receipt_speech=False,unified_control=True,
            unified_selected_frames=not missing_consent,unified_browser_frames=True)
        def review(*_a,**kw):
            self.assertEqual(kw["selected_structural_label"],target.identity.label)
            if changed:panel.frame=target.observe()
            return choices
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}), patch("skydive_assist.agent_native.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_session_ui.review_control_session",side_effect=review):
            self.assertEqual(c.control_toggle(),not(changed or missing_consent))
        if changed or missing_consent:
            self.assertIsNone(c.control_runner);c.live.assert_not_called();self.assertIs(panel.target,target)
        else:
            self.assertEqual(c.control_session.active_lane,"selected")
            self.assertEqual(c.control_session.remaining_actions,8)
            self.assertIsNone(panel.target);c.live.assert_called_once_with(control=True)
            c.control_runner.close()
    def test_real_entry_arms_exact_two_grants(self):self.case()
    def test_changed_preview_not_transferred(self):self.case(changed=True)
    def test_missing_separate_frame_consent_refused(self):self.case(missing_consent=True)
