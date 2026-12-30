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
