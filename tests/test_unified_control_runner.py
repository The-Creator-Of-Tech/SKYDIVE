"""Actual authority and child orchestration; native desktop/provider doubles."""
from dataclasses import replace
from hashlib import sha256
import os
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image
from io import BytesIO

from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_session import ControlSession, UnifiedSessionAuthority, SelectedTargetGrant
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist.session import Rejected
from skydive_assist.unified_control_runner import UnifiedControlRunner
from tests.test_control_runner import FakeBrowser
from tests.test_control_structural import NativeBoundary


class UnifiedRunnerTests(unittest.TestCase):
    def setup_runner(self,output=None,*,browser_live=False,selected_live=False):
        self.cancel=threading.Event()
        self.fg=[100];self.switches=[];self.requests=[];self.rev=0
        self.target=NativeBoundary(time.monotonic)
        self.target.identity=replace(self.target.identity, executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        self.target._window=lambda:self.target.identity.hwnd
        def selected_fg():
            if self.fg[0]!=self.target.identity.hwnd:raise Rejected("Not foreground")
            return self.fg[0]
        self.target._foreground=selected_fg
        self.fake=FakeBrowser()
        def browser_fg():
            if self.fg[0]!=self.fake.identity.hwnd:raise Rejected("Not foreground")
            return self.fg[0]
        self.fake._require_foreground=browser_fg
        self.fake.observe_live=lambda c:self.fake.observe(c)
        self.reviewed=self.target.observe()
        live=browser_live or selected_live
        limits=dict(max_commands=20,max_actions=30,ttl_seconds=120 if live else 600)
        self.authority=UnifiedSessionAuthority(authorized=True,allow_live_frames=live,**limits)
        self.browser_scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,authority=self.authority,lane="browser",allow_live_frames=browser_live,hands_free_consent=live,**limits)
        kwargs={}
        if output is not None:
            kwargs=dict(selected_structural_direct_save=True,output_folder=output.root,workspace_identity=output.identity_key,
                        selected_summary_source=SelectedTargetGrant("current window",self.target.identity,self.reviewed.state_digest,sha256(self.reviewed.png).hexdigest()))
        self.selected_scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,authority=self.authority,lane="selected",allow_live_frames=selected_live,hands_free_consent=live,**limits,**kwargs)
        def explain(frame,objective,**opts):
            self.assertTrue(opts["guard_ok"]());self.requests.append(objective)
            return SemanticExplanation("Reviewed content • अभ्यास",None)
        def switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(old.identity.hwnd,self.fg[0]);self.switches.append((old.identity.hwnd,new.identity.hwnd));self.fg[0]=new.identity.hwnd;return True
        self.browser_runner=ControlRunner(self.browser_scope,switch_foreground=switch,planner=lambda *_a,**_kw:self.fail("Unexpected browser planner"))
        with patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary):
            self.selected_runner=StructuralControlRunner(self.selected_scope,self.target,self.reviewed,explainer=explain,direct_output=output,planner=lambda *_a,**_kw:self.fail("Unexpected structural planner"))
        self.authority.arm(initial_lane="selected")
        self.runner=UnifiedControlRunner(self.authority,self.browser_runner,self.selected_runner,switch_foreground=switch)
        self.addCleanup(self.runner.close)

    def turn(self,text):
        self.rev+=1
        cmd=self.authority.begin_command(text,self.rev,self.rev,voice_current=lambda:True)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.fake):
            result=self.runner.run(cmd,self.cancel,foreground=lambda *_:self.fail("Unexpected focus fallback"),guard_ok=lambda:True,bind_broker=lambda _:self.fail("Unexpected input broker"),emit=lambda *_:None)
        self.authority.revoke_command()
        return result

    def test_empty_lane_then_real_child_search_and_exact_return(self):
        self.setup_runner();self.assertEqual(self.turn("Switch to browser lane").verified_actions,())
        self.assertEqual(self.switches,[]);self.assertEqual(self.fg,[100]);self.assertIsNone(self.browser_runner.browser)
        result=self.turn("Open Chrome");self.assertEqual(result.verified_actions,("launch",));self.assertEqual(self.fg,[101])
        result=self.turn("Search networking tutorials");self.assertEqual(result.verified_actions,("search",))
        self.assertEqual(self.turn("Switch to selected lane").verified_actions,("switch",));self.assertEqual(self.fg,[100])
        self.assertEqual(self.turn("Explain this screen").summary,"Reviewed content • अभ्यास")
        self.assertEqual(self.turn("Switch to browser lane").verified_actions,("switch",));self.assertEqual(self.fg,[101])
        self.assertEqual(self.switches,[(100,101),(101,100),(100,101)])
        self.assertEqual(self.fake.calls,[("search","networking tutorials")]);self.assertEqual(self.requests,["Explain this screen"])
        self.assertIsNone(self.runner.capture_idle_live_frame(self.cancel));self.assertFalse(self.runner.reply_offer_target_current(None))

    def test_actual_runner_idle_capture_only_active_opted_exact_target(self):
        self.setup_runner(browser_live=True,selected_live=True)
        a=self.runner.capture_idle_live_frame(self.cancel)
        self.assertIs(a.target,self.target);self.assertTrue(self.runner.live_frame_target_current(a))
        self.turn("Switch to browser lane")
        self.assertFalse(self.runner.live_frame_target_current(a));self.assertIsNone(self.runner.capture_idle_live_frame(self.cancel))
        self.turn("Open Chrome");self.turn("Search networking tutorials")
        b=self.runner.capture_idle_live_frame(self.cancel)
        self.assertIs(b.target,self.fake);self.assertTrue(self.runner.live_frame_target_current(b))
        self.turn("Switch to selected lane")
        self.assertFalse(self.runner.live_frame_target_current(b))
        self.assertIs(self.runner.capture_idle_live_frame(self.cancel).target,self.target)
        self.runner._native_lane.acquire()
        try:self.assertIsNone(self.runner.capture_idle_live_frame(self.cancel))
        finally:self.runner._native_lane.release()

    def test_unconsented_selected_lane_runner_never_captures_or_falls_back(self):
        self.setup_runner(browser_live=True)
        self.target.before_observe=lambda *_:self.fail("Unconsented selected idle capture")
        self.assertIsNone(self.runner.capture_idle_live_frame(self.cancel))
        self.target.before_observe=None
        self.turn("Switch to browser lane");self.turn("Open Chrome");self.turn("Search networking tutorials")
        self.fg[0]=999
        self.assertIsNone(self.runner.capture_idle_live_frame(self.cancel))

    def test_empty_browser_roundtrip_no_activation(self):
        self.setup_runner();self.turn("Switch to browser lane")
        self.assertEqual(self.turn("Switch to selected lane").verified_actions,());self.assertEqual(self.switches,[])

    def test_third_window_refuses_before_switch(self):
        self.setup_runner();self.fg[0]=999
        with self.assertRaises(Rejected):self.turn("Switch to browser lane")
        self.assertEqual(self.switches,[]);self.assertEqual(self.authority.remaining_seconds,0)

    def test_drift_destination_never_allows_following_provider(self):
        self.setup_runner();self.turn("Switch to browser lane");self.turn("Open Chrome")
        img=BytesIO();Image.new("RGB",(200,100),"black").save(img,format="PNG");self.target.png=img.getvalue()
        with self.assertRaises(Rejected):self.turn("Switch to selected lane")
        self.assertEqual(self.requests,[]);self.assertEqual(self.authority.remaining_seconds,0)

    def test_cancelled_permit_never_activates(self):
        self.setup_runner();self.cancel.set()
        with self.assertRaises(Rejected):self.turn("Switch to browser lane")
        self.assertEqual(self.switches,[]);self.assertEqual(self.authority.remaining_seconds,0)

    def test_retained_browser_state_changed_while_inactive(self):
        self.setup_runner();self.turn("Switch to browser lane");self.turn("Open Chrome");self.turn("Switch to selected lane")
        self.fake.url="https://www.google.com/search?q=unapproved"
        with self.assertRaises(Rejected):self.turn("Switch to browser lane")
        self.assertEqual(self.authority.remaining_seconds,0);self.assertEqual(self.fake.calls,[])

    def _summary_interleaving(self,output):
        self.setup_runner(output)
        self.turn("Summarize this visible content")
        self.assertEqual(self.authority.remaining_actions,29)
        self.assertEqual(self.turn("Switch to browser lane").verified_actions,())
        self.assertEqual(self.turn("Open Chrome").verified_actions,("launch",))
        self.assertEqual(self.turn("Search networking tutorials").verified_actions,("search",))
        self.assertEqual(self.turn("Switch to selected lane").verified_actions,("switch",))
        self.assertEqual(self.authority.remaining_actions,25)
        self.assertEqual(self.selected_scope.summary_text,"Reviewed content • अभ्यास")
        self.assertIsNone(self.browser_scope.summary_text)
        result=self.turn("Save summary directly as notes.txt")
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("direct_save",))
        self.assertEqual(self.authority.remaining_actions,24);self.assertEqual(self.authority.remaining_commands,14)
        self.assertEqual(self.switches,[(100,101),(101,100)])
        self.assertEqual(self.requests,["Summarize this visible content"])
        self.assertEqual(self.fake.calls,[("search","networking tutorials")])

    def test_synthetic_output_summary_browser_interleave(self):
        from unittest.mock import Mock
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        from skydive_assist.workspace_output import WorkspaceEvidence
        root=r"C:\Users\Fixture\Unified"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)])
        backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):
            output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close)
        self._summary_interleaving(output)
        self.assertEqual(backend.create_text.call_args.args,(("notes.txt",),"Reviewed content • अभ्यास"))
        self.assertEqual(backend.create_text.call_count,1)

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_real_ntfs_selected_summary_browser_interleave(self):
        """Real exclusive create/readback; selected frame, provider and focus are synthetic."""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        tmp=TemporaryDirectory(prefix="AeroUnifiedSummary");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._summary_interleaving(output)
        self.assertEqual((folder/"notes.txt").read_bytes(),"Reviewed content • अभ्यास".encode())
