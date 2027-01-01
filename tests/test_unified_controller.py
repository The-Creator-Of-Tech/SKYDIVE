"""Actual controller consent entry over synthetic UI/native review boundaries."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from dataclasses import replace

from tests.test_control_structural import NativeBoundary
from skydive_assist.concurrent_controller import ConcurrentDesktopController

class UnifiedControllerConsentTests(unittest.TestCase):
    def test_primary_start_missing_key_exposes_diagnostic_before_consent_or_media(self):
        c=object.__new__(ConcurrentDesktopController)
        c.control_session=None;c.control_runner=None;c.closing=False;c.agent_panel=None
        c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
        c._show_error=Mock();c.live=Mock();c.stop=Mock()
        with patch("skydive_assist.concurrent_controller.get_session_key",return_value=""),patch(
            "skydive_assist.control_session_ui.review_standard_control_session") as review,patch(
            "skydive_assist.control_session_ui.review_control_session") as advanced:
            self.assertFalse(c.start_session())
        review.assert_not_called();advanced.assert_not_called();c.live.assert_not_called();c.stop.assert_not_called()
        self.assertIsNone(c.control_session);self.assertIsNone(c.control_runner)
        self.assertIn("LIVE-KEY",c._show_error.call_args.args[0]);self.assertIn("No microphone or network",c._show_error.call_args.args[0])

    def test_primary_start_uses_one_standard_review_then_existing_native_lane(self):
        from skydive_assist.control_session_ui import standard_control_choices
        for accept in (False,True):
            c=object.__new__(ConcurrentDesktopController)
            c.control_session=None;c.control_runner=None;c.closing=False;c.agent_panel=None
            c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
            c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
            c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
            c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
            with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}),patch(
                "skydive_assist.control_session_ui.review_standard_control_session",
                return_value=standard_control_choices() if accept else None) as review,patch(
                "skydive_assist.control_session_ui.review_control_session") as advanced:
                self.assertEqual(c.start_session(),accept)
            review.assert_called_once_with(None,selected_structural_label=None)
            advanced.assert_not_called()
            if not accept:
                self.assertIsNone(c.control_session)
                c.live.assert_not_called()
            else:
                self.assertEqual(c.control_session.browser_engine,"edge")
                self.assertEqual(c.control_session.approved_hosts,("www.google.com",))
                self.assertIsNone(c.control_session.output_path)
                c.live.assert_called_once_with(control=True)
                c.control_runner.close()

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
    def test_composite_selected_set_export_consent_binds_exact_alias_subset(self):
        from hashlib import sha256
        from skydive_assist.workspace_output import WorkspaceEvidence
        root=r"C:\Users\Fixture\Selected"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)])
        backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        targets=[]
        for i in range(3):
            target=NativeBoundary(time.monotonic)
            target.identity=replace(target.identity,hwnd=100+i,pid=200+i,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
            target._window=lambda t=target:t.identity.hwnd
            targets.append(target)
        c=object.__new__(ConcurrentDesktopController)
        c.control_session=None;c.control_runner=None;c.closing=False
        c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
        c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
        c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
        c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
        panel=SimpleNamespace(closed=False,target=targets[-1],frame=targets[-1].observe(),pinned=[(t,t.observe()) for t in targets[:-1]],
            _clear_preview=Mock(),_pin_label=Mock(),status=Mock());c.agent_panel=panel
        choices=SimpleNamespace(applications=("chrome",),domains=("www.google.com",),output_path=None,output_folder=root,
            allow_provider_frames=True,allow_provider_speech=True,ttl_seconds=60,max_commands=8,max_actions=8,
            selected_structural=True,selected_structural_pair=False,selected_structural_set=True,
            selected_structural_direct_save=True,selected_structural_export_aliases=("pinned window 1","current window"),
            allow_local_receipt_speech=False,unified_control=True,unified_selected_frames=True,unified_browser_frames=True)
        def review(*_a,**kw):
            self.assertEqual(kw["pinned_structural_labels"],tuple(t.identity.label for t in targets[:-1]))
            return choices
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}), patch("skydive_assist.agent_native.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_session_ui.review_control_session",side_effect=review), patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend), patch("skydive_assist.document_workflow._selected_path",side_effect=lambda p:p), patch("skydive_assist.document_workflow._parent_snapshot",return_value=("synthetic parent",)):
            self.assertTrue(c.control_toggle())
        selected=c.control_session.active_scope
        self.assertEqual(selected.selected_summary_aliases,("pinned window 1","current window"))
        self.assertEqual(tuple(g.identity for g in selected.selected_targets),tuple(t.identity for t in targets))
        self.assertTrue(selected.selected_structural_direct_save)
        self.assertIsNone(panel.target);self.assertEqual(panel.pinned,[])
        self.assertIsNone(c.control_runner.browser_runner.direct_output)
        self.assertEqual(c.control_runner.selected_runner.direct_output.identity_key,selected.workspace_identity)
        c.live.assert_called_once_with(control=True);c.control_runner.close()
