"""The local interaction path over the real policy broker; native boundary faked."""
from dataclasses import replace
import threading
import time
import unittest
from unittest.mock import patch

from skydive_assist.agent_session import AgentSession
from skydive_assist.control_session import ControlSession
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.local_interaction import parse_routine, resolve_routine
from skydive_assist.session import Rejected
from tests.test_agent_session import SID, TID, BID
from tests.test_control_structural import NativeBoundary


class LocalInteractionTests(unittest.TestCase):
    def setUp(self):
        p = patch("skydive_assist.control_structural.AgentNativeTarget", NativeBoundary)
        p.start()
        self.addCleanup(p.stop)
        self.scope = ControlSession(authorized=True, approved_apps=(), approved_hosts=(),
                                    allow_provider_frames=True, selected_structural=True,
                                    max_actions=8)
        self.target = NativeBoundary(time.monotonic)
        self.target.controls = tuple(replace(c, name="Home") if c.id == TID else c
                                     for c in self.target.controls)
        self.runner = StructuralControlRunner(self.scope, self.target, self.target.observe())

    def execute(self, text, rev=1):
        command = self.scope.begin_command(text,rev,rev,voice_current=lambda:True)
        return self.runner.run(command, threading.Event(), foreground=lambda *a:None,
                               guard_ok=lambda:True, bind_broker=lambda b:True, emit=lambda *a:None)

    def test_fresh_scroll_and_named_tab_then_followup(self):
        a = self.execute("Scroll down", 1)
        b = self.execute("Click Home tab", 2)
        c = self.execute("Scroll up", 3)
        self.assertEqual(a.verified_actions, ("scroll",))
        self.assertEqual(b.verified_actions, ("select",))
        self.assertEqual(c.verified_actions, ("scroll",))
        self.assertEqual([x.control_id for x in self.target.executed], [SID,TID,SID])
        self.assertEqual(self.scope.remaining_actions,5)

    def test_hinglish_parser(self):
        for text, direction in (("neeche scroll karo","down"),("scroll upar","up"),("ab scroll right","right")):
            with self.subTest(text=text):
                self.assertEqual(parse_routine(text).direction,direction)
        self.assertEqual(parse_routine("Home tab kholo").label, "home")

    def test_ambiguous_scroll_no_input(self):
        duplicate = replace(self.target.controls[0], id="ui-"+("f"*24), name="Another pane")
        self.target.controls += (duplicate,)
        self.runner.reviewed = self.target.observe()
        with self.assertRaisesRegex(Rejected, "No unique"):
            self.execute("scroll down")
        self.assertEqual(self.target.executed,[])

    def test_wrong_label_no_input_then_next_deliberate_command(self):
        with self.assertRaises(Rejected):
            self.execute("click missing tab")
        self.assertEqual(self.target.executed,[])
        self.assertEqual(self.scope.remaining_actions,8)
        self.assertEqual(self.execute("Scroll down",2).verified_actions,("scroll",))
        self.assertEqual(len(self.target.executed),1)

    def test_ambiguous_preflight_allows_exact_followup_not_blanket_input(self):
        duplicate = replace(self.target.controls[0], id="ui-"+("f"*24), name="Another pane")
        self.target.controls += (duplicate,)
        self.runner.reviewed = self.target.observe()
        with self.assertRaisesRegex(Rejected,"No unique"):
            self.execute("scroll down",1)
        self.assertEqual(self.target.executed,[])
        self.assertEqual(self.scope.remaining_actions,8)
        result=self.execute("scroll Another pane down",2)
        self.assertEqual(result.verified_actions,("scroll",))
        self.assertEqual([x.control_id for x in self.target.executed],[duplicate.id])

    def test_new_state_after_preflight_still_revokes_native_lane(self):
        old=self.runner.reviewed
        self.target.controls=tuple(replace(c,scroll_vertical=40.) if c.id==SID else c
                                   for c in self.target.controls)
        with self.assertRaises(Rejected):
            self.execute("scroll down",1)
        self.assertEqual(self.target.executed,[])
        self.assertIs(self.runner.reviewed,old)
        with self.assertRaises(Rejected):
            self.execute("scroll down",2)
        self.assertEqual(self.target.executed,[])

    def test_no_unsafe_click_or_compound(self):
        for text in ("click this", "scroll down and click send", "don't scroll down",
                     "how to scroll down?", "click Delete button", "minimize everything",
                     "click first tab"):
            with self.subTest(text=text):
                self.assertIsNone(parse_routine(text))
        self.assertEqual(self.target.executed, [])

    def test_reference_needs_observed_focus_or_pointer(self):
        frame=self.target.observe()
        session=AgentSession(frame.identity,"Scroll this down",1,time.monotonic(),allowed_ops=("scroll",))
        intent=parse_routine("scroll this down")
        self.assertTrue(intent.reference)
        with self.assertRaises(Rejected):
            resolve_routine(intent,session,frame)
        self.assertEqual(self.target.executed,[])

    def test_expiry_or_cancel_no_input(self):
        command=self.scope.begin_command("Scroll down",1,1,voice_current=lambda:True)
        self.scope.revoke_command()
        with self.assertRaises(Rejected):
            self.runner.run(command,threading.Event(),foreground=lambda *_:None,
                            guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
        self.assertEqual(self.target.executed,[])

