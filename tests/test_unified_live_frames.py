"""Real scoped-ticket gates and unified authority; synthetic native/media boundaries."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tests.test_agent_session import TestNative
from tests import test_control_screen
from skydive_assist.control_session import ControlSession,UnifiedSessionAuthority,ActionEvidence
from skydive_assist.scoped_live_frames import LiveFrameSample,_identity_key
from skydive_assist.unified_live_frames import UnifiedLiveFrames

class B:
    def __init__(self,identity,hosts,focused):self.identity=identity;self.scope=SimpleNamespace(hosts=hosts);self.focused=focused
    def _require_foreground(self):return self.identity.hwnd if self.focused()==self.identity.hwnd else 0
class S(TestNative):
    _known_navigation=True;requires_action_review=False
    def _foreground(self):return self.identity.hwnd if self.focused()==self.identity.hwnd else 0

class UnifiedFramesTests(unittest.TestCase):
    def setup_gate(self,selected_live=True,browser_live=True):
        f=test_control_screen.ControlScreenTests();f.setUp()
        self.now=100.;self.rev=0;self.reads=[];self.marker=(1,"idle",0);self.lease=True;self.idle=True
        self.focused=100
        self.sel=S(lambda:self.now);self.sel.focused=lambda:self.focused
        self.reviewed=self.sel.observe()
        self.browser=B(f.identity,f.hosts,lambda:self.focused);self.obs=f.obs
        self.authority=UnifiedSessionAuthority(authorized=True,ttl_seconds=120,max_commands=20,max_actions=30,allow_live_frames=True,clock=lambda:self.now)
        self.s=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,
            allow_live_frames=selected_live,hands_free_consent=True,authority=self.authority,lane="selected",ttl_seconds=120,max_commands=20,max_actions=30,clock=lambda:self.now)
        self.b=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=f.hosts,allow_provider_frames=True,
            allow_live_frames=browser_live,hands_free_consent=True,authority=self.authority,lane="browser",ttl_seconds=120,max_commands=20,max_actions=30,clock=lambda:self.now)
        self.authority.arm(initial_lane="selected")
        for path,typ in (("skydive_assist.scoped_live_frames.AgentNativeTarget",S),("skydive_assist.scoped_live_frames.PublicBrowserTarget",B)):
            p=patch(path,typ);p.start();self.addCleanup(p.stop)
        def capture():
            lane=self.authority.active_lane;self.reads.append(lane)
            if lane=="selected":return LiveFrameSample(self.sel,self.sel.observe(),self.reviewed)
            if lane=="browser":
                self.rev+=1;return LiveFrameSample(self.browser,replace(self.obs,frame=replace(self.obs.frame,revision=f"frame-{self.rev}",captured_at=self.now)))
            self.fail("Inactive source capture")
        self.capture=capture
        self.gate=UnifiedLiveFrames(self.authority,lease_current=lambda:self.lease,idle_current=lambda:self.idle,
            capture_idle=lambda:self.capture(),target_current=lambda sample:sample.target is (self.sel if self.authority.active_lane=="selected" else self.browser),
            media_marker=lambda:self.marker,clock=lambda:self.now)
        self.addCleanup(self.gate.close)
    def turn(self,text):
        self.turnrev=getattr(self,"turnrev",0)+1
        return self.authority.begin_command(text,self.turnrev,self.turnrev,voice_current=lambda:True)
    def switch(self,lane):
        permit=self.turn("Switch to "+lane+" lane")
        self.authority.finish_switch(permit,source_verified=True,target_verified=True)
        self.focused=self.sel.identity.hwnd if lane=="selected" else self.browser.identity.hwnd
    def verify_browser(self):
        key=_identity_key(self.browser.identity)
        c=self.turn("Open Chrome");p=self.b.authorize(c,"launch","chrome");self.b.claim(p);self.b.finish(p,ActionEvidence("launch","chrome",key,True,url="about:blank",blank=True))
        c=self.turn("Search learn python");p=self.b.authorize(c,"search","chrome",value="learn python",target_verified=True);self.b.claim(p);self.b.finish(p,ActionEvidence("search","chrome",key,True,url=self.obs.url,query="learn python"));self.b.revoke_command()
    def test_switch_consumes_only_active_exact_child_no_old_ticket(self):
        self.setup_gate();a=self.gate.capture();self.assertIsInstance(a,bytes)
        self.switch("browser");self.verify_browser();self.now+=1
        self.assertFalse(self.gate.consume(a));b=self.gate.capture();self.assertIsInstance(b,bytes);self.assertTrue(self.gate.consume(b))
        self.switch("selected");self.now+=1
        c=self.gate.capture();self.assertIsInstance(c,bytes);self.assertFalse(self.gate.consume(b));self.assertTrue(self.gate.consume(c))
        self.assertEqual(self.reads,["selected","browser","selected"]);self.assertEqual(self.gate.counters,(3,2))
    def test_unconsented_inactive_no_capture_or_fallback(self):
        self.setup_gate(selected_live=False);self.assertIsNone(self.gate.capture());self.assertEqual(self.reads,[])
        self.switch("browser");self.verify_browser();self.now+=1;b=self.gate.capture();self.assertTrue(self.gate.consume(b))
        self.switch("selected");self.now+=2;self.assertIsNone(self.gate.capture());self.assertEqual(self.reads,["browser"])
    def test_global_budget_not_reset_when_switching_lanes(self):
        self.setup_gate()
        with patch("skydive_assist.unified_live_frames.MAX_CAPTURES",2),patch("skydive_assist.unified_live_frames.MAX_SENDS",2):
            a=self.gate.capture();self.assertTrue(self.gate.consume(a));self.switch("browser");self.verify_browser();self.now+=1
            b=self.gate.capture();self.assertTrue(self.gate.consume(b));self.switch("selected");self.now+=1
            self.assertIsNone(self.gate.capture());self.assertFalse(self.gate.active);self.assertEqual(self.gate.counters,(2,2))
    def test_voice_marker_and_authority_revocation_before_send(self):
        self.setup_gate();a=self.gate.capture();self.marker=None;self.assertFalse(self.gate.consume(a))
        self.now+=1;self.assertIsNone(self.gate.capture());self.assertEqual(self.reads,["selected"])
        self.marker=(2,"idle",1);self.now+=2;b=self.gate.capture();self.assertIsNotNone(b)
        self.authority.close();self.assertFalse(self.gate.consume(b));self.assertIsNone(self.gate.capture())
    def test_switch_during_capture_returns_no_inactive_old_image(self):
        self.setup_gate();original=self.capture
        def capture():
            frame=original();self.switch("browser");self.gate.invalidate();return frame
        self.capture=capture
        self.assertIsNone(self.gate.capture());self.assertEqual(self.reads,["selected"]);self.assertEqual(self.gate.counters[1],0)
    def test_foreground_mismatch_no_image_and_no_fallback(self):
        self.setup_gate();self.focused=999
        self.assertIsNone(self.gate.capture());self.assertFalse(self.gate.active);self.assertEqual(self.reads,["selected"])

    def test_final_wrapper_rechecks_epoch_after_child_guard_even_if_lane_returns(self):
        self.setup_gate();frame=self.gate.capture();child=self.gate._gate();original=child.consume
        def interrupted(raw):
            self.assertTrue(original(raw));self.switch("browser");self.switch("selected");return True
        with patch.object(child,"consume",side_effect=interrupted):self.assertFalse(self.gate.consume(frame))
        self.assertFalse(self.gate.consume(frame))

    def test_final_wrapper_rechecks_atomic_voice_marker_after_child_guard(self):
        self.setup_gate();frame=self.gate.capture();child=self.gate._gate();original=child.consume
        def interrupted(raw):
            self.assertTrue(original(raw));self.marker=(2,"candidate",1);return True
        with patch.object(child,"consume",side_effect=interrupted):self.assertFalse(self.gate.consume(frame))
        self.assertFalse(self.gate.consume(frame))
