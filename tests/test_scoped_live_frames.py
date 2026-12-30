"""Portable local ticket tests: real validation/PNG, synthetic native boundaries."""
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
import test_control_screen
from test_agent_session import TestNative
from skydive_assist.control_session import ControlSession, ActionEvidence
from skydive_assist.scoped_live_frames import LiveFrameSample, ScopedLiveFrames, _identity_key
from skydive_assist.session import Rejected


class BrowserBoundary:
    def __init__(self,identity,hosts):
        self.identity=identity
        self.scope=SimpleNamespace(hosts=hosts)
        self.foreground=True
    def _require_foreground(self):
        return self.identity.hwnd if self.foreground else 0


class SelectedBoundary(TestNative):
    _known_navigation=True
    requires_action_review=False
    def _foreground(self):
        return self.identity.hwnd


class ScopedFramesTests(unittest.TestCase):
    def setUp(self):
        sample=test_control_screen.ControlScreenTests();sample.setUp()
        self.now=100.
        self.active=True;self.idle=True;self.owned=True
        self.scope=ControlSession(authorized=True,approved_hosts=sample.hosts,
                                  allow_provider_frames=True,allow_live_frames=True,hands_free_consent=True,
                                  clock=lambda:self.now)
        self.browser=BrowserBoundary(sample.identity,sample.hosts)
        self.obs=sample.obs
        self.rev=0
        self.reads=0
        self.override=None
        p=patch("skydive_assist.scoped_live_frames.PublicBrowserTarget",BrowserBoundary)
        p.start();self.addCleanup(p.stop)
        self._verify_browser()
        self.gate=self.make_gate()

    def _verify_browser(self):
        key=_identity_key(self.browser.identity)
        cmd=self.scope.begin_command("Open Chrome",1,1,voice_current=lambda:True)
        p=self.scope.authorize(cmd,"launch","chrome");self.scope.claim(p)
        self.scope.finish(p,ActionEvidence("launch","chrome",key,True,url="about:blank",blank=True))
        cmd=self.scope.begin_command("Search learn python",2,2,voice_current=lambda:True)
        p=self.scope.authorize(cmd,"search","chrome",value="learn python",target_verified=True);self.scope.claim(p)
        self.scope.finish(p,ActionEvidence("search","chrome",key,True,url=self.obs.url,query="learn python"))
        self.scope.revoke_command()

    def capture_idle(self):
        self.reads+=1
        self.rev+=1
        frame=replace(self.obs.frame,revision=f"frame-{self.rev}",captured_at=self.now)
        answer=LiveFrameSample(self.browser,replace(self.obs,frame=frame))
        return self.override(answer) if self.override else answer

    def make_gate(self,**kw):
        args=dict(lease_current=lambda:self.active,idle_current=lambda:self.idle,
                  capture_idle=self.capture_idle,target_current=lambda s:self.owned and s.target is self.browser,
                  clock=lambda:self.now)
        args.update(kw)
        return ScopedLiveFrames(self.scope,**args)

    def test_unique_one_use_bytes_and_actual_fresh_duplicate_heartbeat(self):
        a=self.gate.capture()
        self.assertIsInstance(a,bytes)
        self.assertEqual(a,self.obs.frame.png)
        self.assertFalse(self.gate.consume(memoryview(a).tobytes()))
        self.assertTrue(self.gate.consume(a))
        self.assertFalse(self.gate.consume(a))
        self.assertIsNone(self.gate.capture())  # rate limit
        self.now+=1.0
        self.assertIsNone(self.gate.capture())  # exact duplicate, not heartbeat yet
        self.now+=1.0
        b=self.gate.capture()
        self.assertEqual(a,b);self.assertIsNot(a,b)
        self.assertTrue(self.gate.activity.heartbeat)
        self.assertFalse(self.gate.consume(a))
        self.assertTrue(self.gate.consume(b))
        self.assertEqual(self.gate.counters,(3,2))

    def test_new_command_and_revocation_after_capture_or_during_capture(self):
        a=self.gate.capture();self.assertIsNotNone(a)
        self.scope.begin_command("Search new topic",3,3,voice_current=lambda:True)
        self.assertFalse(self.gate.consume(a))
        self.now+=1
        self.assertIsNone(self.gate.capture())
        self.scope.revoke_command()
        self.override=lambda sample:(self.gate.invalidate() or sample)
        self.now+=1
        self.assertIsNone(self.gate.capture())

    def test_actual_idle_and_foreground_ownership_at_delivery(self):
        for key in ("idle","active","owned","foreground"):
            with self.subTest(key=key):
                self.now+=1;self.idle=self.active=self.owned=self.browser.foreground=True
                frame=self.gate.capture()
                self.assertIsNotNone(frame)
                if key=="foreground":self.browser.foreground=False
                else:setattr(self,key,False)
                self.assertFalse(self.gate.consume(frame))
                self.assertFalse(self.gate.consume(frame))

    def test_stale_reused_revision_invalid_png_or_private_page_never_delivered(self):
        cases=(lambda x:replace(x,observation=replace(x.observation,frame=replace(x.observation.frame,captured_at=self.now-1.01))),
               lambda x:replace(x,observation=replace(x.observation,frame=replace(x.observation.frame,png=b"not a PNG"))),
               lambda x:replace(x,observation=replace(x.observation,frame=replace(x.observation.frame,saved_path="private.txt"))),
               lambda x:replace(x,observation=replace(x.observation,frame=replace(x.observation.frame,verified_url="https://example.net/private"))))
        for case in cases:
            self.gate=self.make_gate();self.override=case;self.now+=1
            self.assertIsNone(self.gate.capture());self.assertFalse(self.gate.active)
        self.gate=self.make_gate()
        self.override=lambda x:replace(x,observation=replace(x.observation,frame=replace(x.observation.frame,revision="same")))
        self.now+=1;a=self.gate.capture();self.assertTrue(self.gate.consume(a))
        self.now+=2;self.assertIsNone(self.gate.capture())

    def test_expiry_stop_and_capture_budget(self):
        a=self.gate.capture();self.now+=1.01
        self.assertFalse(self.gate.consume(a))
        self.now+=1;b=self.gate.capture();self.gate.close();self.assertFalse(self.gate.consume(b))
        self.assertIsNone(self.gate.capture())
        self.gate=self.make_gate()
        with patch("skydive_assist.scoped_live_frames.MAX_CAPTURES",2):
            self.now+=1;self.assertIsNotNone(self.gate.capture())
            self.now+=1;self.assertIsNotNone(self.gate.capture())
            self.now+=1;self.assertIsNone(self.gate.capture())
            self.assertFalse(self.gate.active)

    def test_separate_consent_and_scope_epoch(self):
        with self.assertRaises(Rejected):ControlSession(authorized=True,allow_provider_frames=True,allow_live_frames=True)
        with self.assertRaises(Rejected):ControlSession(authorized=True,allow_live_frames=True,hands_free_consent=True)
        self.scope=ControlSession(authorized=True,allow_provider_frames=True,hands_free_consent=True,clock=lambda:self.now)
        with self.assertRaises(Rejected):self.make_gate()
        self.assertIsNone(self.scope.idle_frame_epoch())

    def test_selected_app_requires_exact_retained_reviewed_pixels(self):
        s=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,
                         allow_provider_frames=True,allow_live_frames=True,hands_free_consent=True,clock=lambda:self.now)
        t=SelectedBoundary(lambda:self.now)
        reviewed=t.observe()
        with patch("skydive_assist.scoped_live_frames.AgentNativeTarget",SelectedBoundary):
            g=ScopedLiveFrames(s,lease_current=lambda:True,idle_current=lambda:True,
                               capture_idle=lambda:LiveFrameSample(t,t.observe(),reviewed),target_current=lambda sample:sample.target is t,
                               clock=lambda:self.now)
            a=g.capture();self.assertTrue(g.consume(a))
            image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");t.png=image.getvalue()
            self.now+=2;self.assertIsNone(g.capture())


    def test_atomic_wake_onset_without_async_controller_event_revokes_ticket(self):
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.hands_free import LocalWakeCapture
        from tests.test_hands_free import QUIET,SPEECH
        voice=CommandTurn(final_capture=True,hands_free=True)
        def marker():
            value=voice.handsfree_capture_marker
            return value if value[1]=="idle" else None
        self.gate=self.make_gate(media_marker=marker)
        old=self.gate.capture();self.assertIsNotNone(old)
        capture=LocalWakeCapture(voice)
        for chunk in [QUIET]*40+[SPEECH]*35:capture.feed(chunk)
        self.assertEqual(voice.handsfree_capture_marker[1],"candidate")
        self.assertFalse(self.gate.consume(old))
        self.now+=1
        self.assertIsNone(self.gate.capture())
