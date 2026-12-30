"""Portable policy/orchestration evidence, synthetic native and planner only."""
from io import BytesIO
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

from tests.test_agent_session import TestNative, SID, TID
from dataclasses import replace
from skydive_assist.agent_session import NextAction
from skydive_assist.control_session import ControlSession
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.session import Rejected
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist.semantic_window import SemanticFrame


class NativeBoundary(TestNative):
    _known_navigation = True
    requires_action_review = False
    def _foreground(self): return self.identity.hwnd
    def close(self): pass
    def capture(self):
        obs=self.observe();return SemanticFrame(obs.identity,obs.revision,obs.captured_at,obs.state_digest,obs.png,obs.width,obs.height,())
    def verify_frame(self,frame):
        if self.png!=frame.png: raise Rejected("Changed synthetic frame")


class StructuralTests(unittest.TestCase):
    def setUp(self):
        self.patch = patch("skydive_assist.control_structural.AgentNativeTarget", NativeBoundary)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.scope = ControlSession(authorized=True,approved_apps=(),approved_hosts=(),
                                    allow_provider_frames=True,selected_structural=True,
                                    max_actions=4)
        self.target = NativeBoundary(time.monotonic)
        self.calls = []
        self.reviewed = self.target.observe()
        self.scroll = NextAction("scroll",SID,"down",1,"scroll_changed")

    def run_command(self, runner, text, revision=1):
        command = self.scope.begin_command(text,revision,revision,voice_current=lambda:True)
        return runner.run(command,threading.Event(),foreground=lambda *a:None,
                          guard_ok=lambda:True,bind_broker=lambda b:True,emit=lambda *a:None)

    def test_verified_transition_retained_for_next_deliberate_command(self):
        def planner(*a,**kw):
            self.calls.append(1)
            return self.scroll if len(self.calls)%2 else NextAction("done","",text="Review")
        runner=StructuralControlRunner(self.scope,self.target,self.reviewed,planner=planner)
        first=self.run_command(runner,"Scroll down")
        second=self.run_command(runner,"Scroll down",2)
        self.assertEqual(first.verified_actions,("scroll",))
        self.assertEqual(second.verified_actions,("scroll",))
        self.assertEqual(self.scope.remaining_actions,2)
        self.assertIn("review",second.message)
        self.assertEqual(len(self.target.executed),2)

    def test_changed_pixels_no_provider_or_input(self):
        runner=StructuralControlRunner(self.scope,self.target,self.reviewed,planner=lambda *a,**kw:self.calls.append(1))
        image=BytesIO(); Image.new("RGB",(200,100),"black").save(image,format="PNG")
        self.target.png=image.getvalue()
        with self.assertRaises(Rejected): self.run_command(runner,"Scroll down")
        self.assertEqual(self.calls,[]); self.assertEqual(self.target.executed,[])

    def test_model_cannot_choose_other_action_or_command_becomes_stale(self):
        for stale in (False, True):
            with self.subTest(stale=stale):
                self.setUp() if stale else None
                def planner(*a,**kw):
                    if stale: self.scope.revoke_command()
                    return self.scroll if stale else NextAction("click",SID)
                runner=StructuralControlRunner(self.scope,self.target,self.reviewed,planner=planner)
                with self.assertRaises(Rejected): self.run_command(runner,"Scroll down")
                self.assertEqual(self.target.executed,[])

    def test_grant_cannot_be_mixed_or_downgraded(self):
        with self.assertRaises(Rejected): ControlSession(authorized=True,selected_structural=True,allow_provider_frames=True)
        with self.assertRaises(Rejected): ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True)
        with self.assertRaises(Rejected): ControlSession(authorized=True,approved_apps=(),approved_hosts=())
        self.target.requires_action_review=True
        with self.assertRaises(Rejected): StructuralControlRunner(self.scope,self.target,self.reviewed)

    def test_readonly_selected_app_explanation_no_native_action(self):
        def explain(frame,objective,**kw):
            self.assertTrue(kw["guard_ok"]());self.assertTrue(kw["remote_consent"])
            self.calls.append(objective)
            return SemanticExplanation('Visible controls only.',None)
        runner=StructuralControlRunner(self.scope,self.target,self.reviewed,explainer=explain,planner=lambda *a,**kw:self.fail("Structural planner invoked"))
        result=self.run_command(runner,"Bro, meri screen dekho")
        self.assertEqual(result.summary,'Visible controls only.');self.assertEqual(result.source,'Selected app')
        self.assertEqual(result.verified_actions,());self.assertEqual(self.target.executed,[])
        self.assertIsNone(self.scope.summary_text)
    def test_readonly_changed_preview_never_transfers(self):
        runner=StructuralControlRunner(self.scope,self.target,self.reviewed,explainer=lambda *a,**kw:self.fail("Unapproved frame transfer"))
        image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");self.target.png=image.getvalue()
        with self.assertRaises(Rejected):self.run_command(runner,"What is visible?")
        self.assertEqual(self.target.executed,[])

    def test_exact_named_visible_tab_uses_broker_single_id_and_verified_goal(self):
        self.target.controls=tuple(replace(c,name="Home") if c.id==TID else c for c in self.target.controls)
        reviewed=self.target.observe()
        def planner(session,frame,**kwargs):
            self.assertEqual(session.allowed_ops,("select",));self.assertEqual(session.allowed_control_ids,(TID,))
            return NextAction("select",TID,expected="selected")
        runner=StructuralControlRunner(self.scope,self.target,reviewed,planner=planner)
        result=self.run_command(runner,"Select Home tab")
        self.assertEqual(result.verified_actions,("select",));self.assertIn("independently verified",result.message)
        self.assertEqual(len(self.target.executed),1);self.assertTrue(next(c for c in self.target.controls if c.id==TID).selected)
    def test_unlabeled_or_wrong_named_tab_never_dispatches(self):
        runner=StructuralControlRunner(self.scope,self.target,self.reviewed,planner=lambda *a,**kw:self.fail("No verified named tab"))
        with self.assertRaises(Rejected):self.run_command(runner,"Select Home tab")
        self.assertEqual(self.target.executed,[])


class StructuralPairTests(unittest.TestCase):
    """Connected pair owner + real semantic policy; synthetic native/provider boundaries."""
    def setUp(self):
        from hashlib import sha256
        from skydive_assist.control_session import SelectedTargetGrant
        from skydive_assist.control_structural_pair import StructuralControlPairRunner
        self.patch=patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary)
        self.patch.start();self.addCleanup(self.patch.stop)
        self.pinned=NativeBoundary(time.monotonic);self.active=NativeBoundary(time.monotonic)
        self.pinned.identity=replace(self.pinned.identity,hwnd=101,pid=201,executable=r"C:\Windows\System32\mspaint.exe",window_class="MSPaintApp")
        self.active.identity=replace(self.active.identity,hwnd=102,pid=202,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        self.focused=self.active.identity.hwnd;self.switches=[];self.plans=[]
        for t in (self.pinned,self.active):
            t._foreground=lambda:self.focused
            t._window=lambda t=t:t.identity.hwnd
        pair=(("pinned window",self.pinned,self.pinned.observe()),("current window",self.active,self.active.observe()))
        self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_targets=tuple(SelectedTargetGrant(a,t.identity,f.state_digest,sha256(f.png).hexdigest()) for a,t,f in pair),
            active_selected_alias="current window",max_actions=8)
        def switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(self.focused,old.identity.hwnd)
            self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focused=new.identity.hwnd
            return True
        def planner(session,frame,**kw):
            self.assertTrue(kw["guard_ok"]());self.assertEqual(frame.identity.hwnd,self.focused)
            self.plans.append(frame.identity.hwnd)
            return NextAction("scroll",SID,"down",1,"scroll_changed") if len(self.plans)%2 else NextAction("done","",text="Review")
        self.runner=StructuralControlPairRunner(self.scope,(pair[0][1],pair[0][2]),(pair[1][1],pair[1][2]),switch_foreground=switch,planner=planner)
        self.addCleanup(self.runner.close)
    def run_command(self,text,rev):
        c=self.scope.begin_command(text,rev,rev,voice_current=lambda:True)
        return self.runner.run(c,threading.Event(),foreground=lambda *_:self.fail("Pair cannot use arbitrary foreground activation"),
            guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *a:None)
    def test_switch_and_reusable_scroll_on_both_exact_windows(self):
        self.assertEqual(self.run_command("Switch to pinned window",1).verified_actions,("switch",))
        self.assertEqual(self.plans,[])
        self.assertEqual(self.run_command("Scroll down",2).verified_actions,("scroll",))
        self.assertEqual(self.run_command("Switch to current window",3).verified_actions,("switch",))
        self.assertEqual(self.run_command("Scroll down",4).verified_actions,("scroll",))
        self.assertEqual(self.run_command("Switch to pinned window",5).verified_actions,("switch",))
        self.assertEqual(self.run_command("Scroll down",6).verified_actions,("scroll",))
        self.assertEqual(self.switches,[(102,101),(101,102),(102,101)])
        self.assertEqual(len(self.pinned.executed),2);self.assertEqual(len(self.active.executed),1)
        self.assertEqual(self.scope.remaining_actions,2)
    def test_destination_state_drift_no_provider_input_and_rearm(self):
        image=BytesIO(); Image.new("RGB",(200,100),"black").save(image,format="PNG");self.pinned.png=image.getvalue()
        with self.assertRaisesRegex(Rejected,"reached foreground"):self.run_command("Switch to pinned window",1)
        self.assertEqual(self.focused,101);self.assertEqual(self.plans,[])
        with self.assertRaises(Rejected):self.run_command("Scroll down",2)
        self.assertEqual(self.pinned.executed,[])
    def test_unrelated_foreground_never_activated_or_observed(self):
        self.focused=999
        with self.assertRaises(Rejected):self.run_command("Switch to pinned window",1)
        self.assertEqual(self.switches,[]);self.assertEqual(self.plans,[])

    def test_actual_controller_arms_only_exact_reviewed_pair_and_rejects_changed_pin(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        for changed in (False,True):
            with self.subTest(changed=changed):
                c=object.__new__(ConcurrentDesktopController)
                c.control_session=None;c.control_runner=None;c.closing=False
                c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
                c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
                c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
                c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
                panel=SimpleNamespace(closed=False,target=self.active,frame=self.active.observe(),
                    pinned=[(self.pinned,self.pinned.observe())],_pin_label=Mock(),_clear_preview=Mock(),status=Mock())
                c.agent_panel=panel
                choices=SimpleNamespace(applications=(),domains=(),output_path=None,output_folder=None,
                    allow_provider_frames=True,allow_provider_speech=True,ttl_seconds=60,max_commands=8,max_actions=8,
                    selected_structural=True,selected_structural_pair=True,allow_local_receipt_speech=False)
                def review(parent,**opts):
                    self.assertIn("selected_structural_label",opts);self.assertIn("pinned_structural_label",opts)
                    if changed:panel.pinned=[(self.pinned,self.pinned.observe())]
                    return choices
                with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}), \
                     patch("skydive_assist.agent_native.AgentNativeTarget",NativeBoundary), \
                     patch("skydive_assist.control_session_ui.review_control_session",side_effect=review):
                    self.assertEqual(c.control_toggle(),not changed)
                if changed:
                    self.assertIsNone(c.control_runner);c.live.assert_not_called()
                    self.assertEqual(len(panel.pinned),1);self.assertIs(panel.target,self.active)
                else:
                    self.assertEqual(len(c.control_session.selected_targets),2)
                    self.assertEqual(panel.pinned,[]);self.assertIsNone(panel.target);c.live.assert_called_once_with(control=True)
                    c.control_runner.close()


class StructuralWindowSetTests(unittest.TestCase):
    """Four exact reviewed windows, real pair/store policy, synthetic native boundaries."""
    def setUp(self):
        from hashlib import sha256
        from skydive_assist.control_session import SelectedTargetGrant
        from skydive_assist.control_structural_pair import StructuralControlPairRunner
        p=patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary);p.start();self.addCleanup(p.stop)
        aliases=("pinned window 1","pinned window 2","pinned window 3","current window")
        self.targets={};entries=[];self.focused=104;self.plans=[];self.switches=[]
        for i,alias in enumerate(aliases,1):
            t=NativeBoundary(time.monotonic)
            t.identity=replace(t.identity,hwnd=100+i,pid=200+i,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
            t._foreground=lambda:self.focused;t._window=lambda t=t:t.identity.hwnd
            frame=t.observe();self.targets[alias]=t;entries.append((alias,t,frame))
        self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_targets=tuple(SelectedTargetGrant(a,t.identity,f.state_digest,sha256(f.png).hexdigest()) for a,t,f in entries),
            active_selected_alias="current window",max_actions=12,max_commands=15)
        def switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(self.focused,old.identity.hwnd)
            self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focused=new.identity.hwnd
            return True
        def planner(session,frame,**kwargs):
            self.assertEqual(frame.identity.hwnd,self.focused);self.assertTrue(kwargs["guard_ok"]())
            self.plans.append(frame.identity.hwnd)
            return NextAction("scroll",SID,"down",1,"scroll_changed") if len(self.plans)%2 else NextAction("done","",text="Review")
        pins=tuple((t,f) for _,t,f in entries[:3]);current=(entries[-1][1],entries[-1][2])
        self.runner=StructuralControlPairRunner(self.scope,pins[0],current,additional_pins=pins[1:],switch_foreground=switch,planner=planner)
        self.addCleanup(self.runner.close)
    def run_command(self,text,rev):
        c=self.scope.begin_command(text,rev,rev,voice_current=lambda:True)
        return self.runner.run(c,threading.Event(),foreground=lambda *_:self.fail("Set cannot activate arbitrary focus"),
            guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *a:None)
    def test_four_windows_keep_stable_state_and_one_budget(self):
        for rev,alias in enumerate(("pinned window 3","pinned window 1","pinned window 2","current window","pinned window 3"),1):
            self.assertEqual(self.run_command("Switch to "+alias,2*rev-1).verified_actions,("switch",))
            self.assertEqual(self.scope.active_selected_alias,alias)
            self.assertEqual(self.run_command("Scroll down",2*rev).verified_actions,("scroll",))
        self.assertEqual(self.switches,[(104,103),(103,101),(101,102),(102,104),(104,103)])
        self.assertEqual(self.plans,[103,103,101,101,102,102,104,104,103,103])
        self.assertEqual(self.scope.remaining_actions,2)
        self.assertEqual([len(self.targets[a].executed) for a in self.targets],[1,1,2,1])
    def test_unqualified_or_unknown_number_does_not_select_by_guess(self):
        for i,text in enumerate(("Switch to pinned window","Switch to pinned window 4","Switch to pinned window 2 and 3","Open app"),1):
            with self.subTest(text=text),self.assertRaises(Rejected):self.run_command(text,i)
        self.assertEqual(self.switches,[]);self.assertEqual(self.plans,[])
    def test_controller_numbered_set_order_and_modal_change(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        for changed in (False,True):
            with self.subTest(changed=changed):
                c=object.__new__(ConcurrentDesktopController)
                c.control_session=None;c.control_runner=None;c.closing=False
                c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
                c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
                c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
                c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
                current=self.targets["current window"]
                pins=[(self.targets[f"pinned window {i}"],self.targets[f"pinned window {i}"].observe()) for i in range(1,4)]
                panel=SimpleNamespace(closed=False,target=current,frame=current.observe(),pinned=pins[:],
                    _pin_label=Mock(),_clear_preview=Mock(),status=Mock());c.agent_panel=panel
                choices=SimpleNamespace(applications=(),domains=(),output_path=None,output_folder=None,
                    allow_provider_frames=True,allow_provider_speech=True,ttl_seconds=60,max_commands=8,max_actions=8,
                    selected_structural=True,selected_structural_pair=False,selected_structural_set=True,allow_local_receipt_speech=False)
                def review(parent,**opts):
                    self.assertEqual(opts["pinned_structural_labels"],tuple(t.identity.label for t,_ in pins))
                    self.assertNotIn("pinned_structural_label",opts)
                    if changed:panel.pinned.reverse()
                    return choices
                with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}), patch("skydive_assist.agent_native.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_session_ui.review_control_session",side_effect=review):
                    self.assertEqual(c.control_toggle(),not changed)
                if changed:
                    self.assertIsNone(c.control_runner);c.live.assert_not_called();self.assertEqual(len(panel.pinned),3)
                else:
                    expected=tuple(t.identity for t,_ in pins)+(current.identity,)
                    self.assertEqual(tuple(g.identity for g in c.control_session.selected_targets),expected)
                    self.assertEqual(panel.pinned,[]);self.assertIsNone(panel.target);c.live.assert_called_once_with(control=True)
                    c.control_runner.close()


@unittest.skipUnless(__import__('sys').platform=="win32","Actual native Windows selected-summary file boundary")
class ActualWindowsSelectedSummaryExportTests(unittest.TestCase):
    """Actual pinned NTFS output through structural runner; semantic/provider source synthetic."""
    def run_case(self,variant):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from skydive_assist.control_session import SelectedTargetGrant
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        temp=TemporaryDirectory(prefix="AeroSelectedSummary");self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        target=NativeBoundary(time.monotonic)
        target.identity=replace(target.identity,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        target._window=lambda:target.identity.hwnd
        reviewed=target.observe()
        scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,
            allow_provider_frames=True,selected_structural_direct_save=True,output_folder=str(folder),
            workspace_identity=output.identity_key,selected_summary_source=SelectedTargetGrant("current window",target.identity,reviewed.state_digest,sha256(reviewed.png).hexdigest()))
        summary="Reviewed visible content • अभ्यास\nBonjour 😀"
        requests=[];cancel=threading.Event()
        def explain(frame,objective,**opts):
            self.assertTrue(opts["guard_ok"]());self.assertEqual(frame.identity,target.identity)
            requests.append(objective);return SemanticExplanation(summary,None)
        with patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary):
            runner=StructuralControlRunner(scope,target,reviewed,direct_output=output,explainer=explain,
                planner=lambda *_a,**_kw:self.fail("Export mode cannot run structural planner"))
        self.addCleanup(runner.close)
        def run(text,rev):
            cmd=scope.begin_command(text,rev,rev,voice_current=lambda:True)
            return runner.run(cmd,cancel,foreground=lambda *_:self.fail("No activation authorized"),
                guard_ok=lambda:True,bind_broker=lambda _:self.fail("No editor or input authorized"),emit=lambda *a:None)
        output_file=folder/"visible notes.txt"
        run("Explain this screen",1);self.assertIsNone(scope.summary_text)
        with self.assertRaises(Rejected):run("Save summary directly as visible notes.txt",2)
        self.assertFalse(output_file.exists())
        result=run("Summarize this visible content",3)
        self.assertEqual(result.summary,summary);self.assertEqual(scope.summary_text,summary)
        if variant=="existing":output_file.write_bytes(b"preserve")
        if variant=="drift":
            image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");target.png=image.getvalue()
        if variant=="cancel":cancel.set()
        if variant=="success":
            saved=run("Save summary directly as visible notes.txt",4)
            self.assertEqual(saved.verified_actions,("direct_save",));self.assertTrue(saved.saved)
            self.assertEqual(output_file.read_bytes(),summary.encode("utf-8"))
            with self.assertRaises(Rejected):run("Save summary directly as another.txt",5)
            self.assertFalse((folder/"another.txt").exists())
        else:
            with self.assertRaises(Rejected):run("Save summary directly as visible notes.txt",4)
            self.assertNotIn("direct_save",[r.kind for r in scope.receipts])
            if variant=="existing":self.assertEqual(output_file.read_bytes(),b"preserve")
            else:self.assertFalse(output_file.exists())
        self.assertEqual(requests,["Explain this screen","Summarize this visible content"])
        self.assertEqual(target.executed,[]);runner.close()
    def test_real_native_selected_summary_new_utf8_file(self):self.run_case("success")
    def test_real_native_selected_summary_existing_never_overwritten(self):self.run_case("existing")
    def test_real_native_selected_summary_changed_source_no_file(self):self.run_case("drift")
    def test_real_native_selected_summary_pre_cancel_no_file(self):self.run_case("cancel")


class SelectedSummaryExportRunnerTests(unittest.TestCase):
    """Connected local guard/receipt path; synthetic native file and provider boundary."""
    def setUp(self):
        from hashlib import sha256
        from unittest.mock import Mock
        from skydive_assist.control_session import SelectedTargetGrant
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        from skydive_assist.workspace_output import WorkspaceEvidence
        root=r"C:\Users\Fixture\Selected"
        self.backend=Mock(root_path=root,_chain=[(123,(7,42),root)])
        self.backend.check.return_value=True
        self.backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        factory=patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=self.backend);factory.start();self.addCleanup(factory.stop)
        output=DirectSummaryOutput(root,confirmed=True);self.addCleanup(output.close)
        self.target=NativeBoundary(time.monotonic)
        self.target.identity=replace(self.target.identity,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        self.target._window=lambda:self.target.identity.hwnd
        frame=self.target.observe();self.summary="Visible reviewed summary • अभ्यास"
        self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,
            selected_structural_direct_save=True,output_folder=root,workspace_identity=output.identity_key,
            selected_summary_source=SelectedTargetGrant("current window",self.target.identity,frame.state_digest,sha256(frame.png).hexdigest()))
        self.plans=[]
        def explain(frame,objective,**kwargs):
            self.assertTrue(kwargs["guard_ok"]());self.plans.append(objective);return SemanticExplanation(self.summary,None)
        with patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary):
            self.runner=StructuralControlRunner(self.scope,self.target,frame,direct_output=output,explainer=explain,
                planner=lambda *_a,**_kw:self.fail("No selected export structural planner"))
        self.addCleanup(self.runner.close)
    def run_command(self,text,rev):
        c=self.scope.begin_command(text,rev,rev,voice_current=lambda:True)
        return self.runner.run(c,threading.Event(),foreground=lambda *_:self.fail("No activation"),
            guard_ok=lambda:True,bind_broker=lambda _:self.fail("No editor/input"),emit=lambda *a:None)
    def test_explicit_summary_saved_once_without_provider_or_editor_fallback(self):
        self.run_command("Explain this screen",1);self.assertIsNone(self.scope.summary_text)
        with self.assertRaises(Rejected):self.run_command("Save summary directly as notes.txt",2)
        self.run_command("Summarize this visible content",3)
        result=self.run_command("Save summary directly as notes.txt",4)
        self.assertEqual(result.verified_actions,("direct_save",));self.assertTrue(result.saved)
        self.assertEqual(self.backend.create_text.call_args.args,(("notes.txt",),self.summary))
        self.assertEqual(self.plans,["Explain this screen","Summarize this visible content"])
        with self.assertRaises(Rejected):self.run_command("Save summary directly as another.txt",5)
        self.assertEqual(self.backend.create_text.call_count,1)
    def test_changed_source_after_dispatch_yields_uncertainty_not_receipt(self):
        from hashlib import sha256
        from skydive_assist.workspace_output import WorkspaceEvidence
        self.run_command("Summarize this visible content",1)
        def native(parts,text,**kwargs):
            image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");self.target.png=image.getvalue()
            return WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        self.backend.create_text.side_effect=native
        with self.assertRaisesRegex(Rejected,"may have been created"):self.run_command("Save summary directly as notes.txt",2)
        self.assertNotIn("direct_save",[r.kind for r in self.scope.receipts])
        with self.assertRaises(Rejected):self.run_command("Save summary directly as notes.txt",3)
        self.assertEqual(self.backend.create_text.call_count,1)
    def test_stale_source_before_save_no_dispatch(self):
        self.run_command("Summarize this visible content",1)
        image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");self.target.png=image.getvalue()
        with self.assertRaises(Rejected):self.run_command("Save summary directly as notes.txt",2)
        self.backend.create_text.assert_not_called();self.assertIsNone(self.scope.summary_text)
    def test_actual_controller_entry_binds_exact_reviewed_source_and_folder(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        c=object.__new__(ConcurrentDesktopController)
        c.control_session=None;c.control_runner=None;c.closing=False
        c.hotkey=SimpleNamespace(available=True);c._busy=lambda:False;c._media_busy=lambda:False
        c._review_generation=lambda:1;c._review_valid=lambda _:True;c._dialog_parent=lambda:None
        c._display=Mock();c._close_control=Mock();c._close_scoped_frames=Mock();c._drop_control_reply=Mock()
        c._cancel_local_receipt=Mock();c.live=Mock(return_value=True);c._compose=Mock()
        frame=self.target.observe()
        panel=SimpleNamespace(closed=False,target=self.target,frame=frame,pinned=[],_clear_preview=Mock(),status=Mock())
        c.agent_panel=panel
        choices=SimpleNamespace(applications=(),domains=(),output_path=None,output_folder=self.backend.root_path,
            allow_provider_frames=True,allow_provider_speech=True,ttl_seconds=60,max_commands=8,max_actions=8,
            selected_structural=True,selected_structural_pair=False,selected_structural_set=False,
            selected_structural_direct_save=True,allow_local_receipt_speech=False)
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic"}), patch("skydive_assist.agent_native.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary), patch("skydive_assist.control_session_ui.review_control_session",return_value=choices), patch("skydive_assist.document_workflow._selected_path",side_effect=lambda p:p), patch("skydive_assist.document_workflow._parent_snapshot",return_value=("synthetic pinned parent",)):
            self.assertTrue(c.control_toggle())
        self.assertTrue(c.control_session.selected_structural_direct_save)
        self.assertIs(c.control_runner.target,self.target);self.assertIsNone(panel.target)
        self.assertEqual(c.control_runner.direct_output.identity_key,c.control_session.workspace_identity)
        self.assertEqual(c.control_session.output_folder,self.backend.root_path)
        c.live.assert_called_once_with(control=True);c.control_runner.close()


class LaterCaptureTickTests(unittest.TestCase):
    def test_equal_clock_waits_for_actual_strictly_later_tick_and_stops_on_cancel(self):
        from skydive_assist.control_structural import _await_later_capture_tick
        values=iter((10.,10.,10.0156));seen=[]
        _await_later_capture_tick(10.,threading.Event(),lambda:True,clock=lambda:(seen.append(1),next(values))[1])
        self.assertEqual(len(seen),3)
        cancel=threading.Event();cancel.set()
        with self.assertRaises(Rejected):_await_later_capture_tick(10.,cancel,lambda:True,clock=lambda:11.)
        with self.assertRaises(Rejected):_await_later_capture_tick(10.,threading.Event(),lambda:False,clock=lambda:11.)
    def test_no_later_tick_never_fabricates_a_timestamp(self):
        from skydive_assist.control_structural import _await_later_capture_tick
        from unittest.mock import Mock
        cancel=Mock();cancel.is_set.return_value=False;cancel.wait.return_value=False
        with self.assertRaisesRegex(Rejected,"later selected source capture"):
            _await_later_capture_tick(10.,cancel,lambda:True,clock=lambda:10.)
        self.assertEqual(cancel.wait.call_count,21)
