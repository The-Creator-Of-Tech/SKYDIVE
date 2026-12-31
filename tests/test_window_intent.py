"""Independent target constraints through the actual local controller admission."""
import os
import unittest
from functools import partial
from unittest.mock import Mock,patch
from skydive_assist import semantic_intent as s
from skydive_assist.window_intent import interpret,matches
from tests import test_semantic_controller
from qa import semantic_unified_fixture as fixture


class ReviewedWindowIntentTests(unittest.TestCase):
    def setUp(self):
        self.env=fixture.Env(n=4,unified=True)
        self.addCleanup(self.env.close)
        self.env.preswitch("pinned window 1")
        self.aliases=self.env.aliases
        self.key=patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"})
        self.key.start();self.addCleanup(self.key.stop)

    def plan(self,utterance,ids,compare=False):
        active="pinned window 1";steps=[]
        for a in ids:
            if active!=a:steps.append(fixture.step("switch_reviewed",a));active=a
            steps.append(fixture.step("summarize"))
        if compare:steps.append(fixture.step("compare_retained"))
        plan,caps,calls=self.env.propose(utterance,steps)
        self.assertEqual(len(calls),1)
        self.assertEqual(self.env.requests,[]);self.env.backend.create_text.assert_not_called()
        return plan

    def test_all_except_elliptical_and_ignore_source_exact(self):
        a,b,c,d=self.aliases
        self.assertIsNotNone(self.plan("Summarize all reviewed windows except 3.",(a,b,d)))
        self.assertIsNotNone(self.plan("Summarize all reviewed windows but pinned window 3.",(a,b,d)))
        self.assertIsNone(self.plan("Summarize all reviewed windows except 3.",(a,b,c,d)))
        self.assertIsNotNone(self.plan("Summarize pinned window 1 and pinned window 3. Ignore pinned window 2.",(a,c)))
        self.assertIsNone(self.plan("Summarize pinned window 1 and pinned window 3. Ignore pinned window 2.",(a,c,b)))

    def test_temporal_ordinal_before_number_and_again(self):
        a,b,c,_=self.aliases
        text="पहले विंडो ३ का सारांश, फिर विंडो २ का सारांश लो। तुलना मत करना।"
        self.assertIsNotNone(self.plan(text,(c,b)))
        self.assertIsNone(self.plan(text,(a,c,b)))
        self.assertIsNone(self.plan(text,(c,b),compare=True))
        self.assertIsNone(self.plan("Review and summarize window 2, then window 1, then window 2 again.",(b,a)))

    def test_single_step_flattening_rejected_and_no_mutation(self):
        for utterance,steps in (
            ("Switch to reviewed window 2 and delete the file.",[fixture.step("switch_reviewed","pinned window 2")]),
            ("Summarize pinned window 1 and pinned window 3.",[fixture.step("summarize")]),
            ("Summarize pinned window 1 and save a new report.",[fixture.step("summarize")]),
            ("Summarize pinned window 3 only.",[fixture.step("summarize")]),
        ):
            with self.subTest(utterance=utterance):
                before=(self.env.owner.remaining_commands,self.env.owner.remaining_actions)
                p,_,calls=self.env.propose(utterance,steps)
                self.assertIsNone(p);self.assertEqual(len(calls),1)
                self.assertEqual(before,(self.env.owner.remaining_commands,self.env.owner.remaining_actions))
                self.assertEqual(self.env.requests,[]);self.assertEqual(self.env.switches,[])

    def test_actual_controller_review_no_file_positive_summary(self):
        # Fresh actual control scope: original sealed revision 1 is new.
        env=fixture.Env(n=4,unified=True);self.addCleanup(env.close)
        utterance="Summarize current window and reviewed window 2, but do not save anything."
        c,_,dto=test_semantic_controller.SemanticControllerTests().setup_current(utterance)
        c.control_session=env.owner;c.control_runner=env.runner
        provider=Mock(return_value=fixture.envelope([fixture.step("summarize"),fixture.step("switch_reviewed","pinned window 2"),fixture.step("summarize")]))
        guard=Mock(available=True);guard.start.return_value=True
        def start(kind,fn,*a,**kw):fn(c.cancel,c.generation);return True
        c._start=Mock(side_effect=start)
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(s.propose_semantic_intent,transport=provider)):
            before=env.owner.remaining_commands
            c._dispatch_control_final()
            _,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            self.assertEqual(env.owner.remaining_commands,before);self.assertEqual(env.requests,[])
            c.semantic_pending=value
            with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as dialog:
                c._dispatch_semantic_review()
            self.assertIn("Switch to pinned window 2",dialog.call_args.args[1])
        provider.assert_called_once()
        _,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"control_result")
        self.assertFalse(value[-1].saved);self.assertEqual(len(env.requests),2)
        env.backend.create_text.assert_not_called()
        self.assertEqual(env.owner.remaining_commands,before-1)

if __name__=="__main__":unittest.main()
