"""Actual runner/broker/planner integration; synthetic native/provider boundaries."""
from dataclasses import replace
import json
import time
import unittest
from unittest.mock import Mock, patch

from skydive_assist.agent_planner import plan_step
from skydive_assist.agent_runner import run_agent
from skydive_assist.agent_session import AgentSession, PolicyBroker
from skydive_assist.session import Rejected
from tests import test_agent_session as fixture
from tests.test_agent_plan import answer, stage

STAGES = [
    stage("selected","expand","tree-item","Sections"),
    stage("selected","select","tab-item","Overview"),
    stage("selected","scroll","document","Content",direction="down"),
]


class FastPathTests(unittest.TestCase):
    def target(self):
        target = fixture.TestNative(time.monotonic)
        target.controls = tuple(replace(c,name=label) for c,label in zip(
            target.controls,("Content","Overview","Sections","Unknown effect")))
        return target

    def execute(self, target, replies, *, fast_path=True, consent=True, emit=None, approval=None,
                scope_changes=None):
        settings = dict(scope_changes or {})
        scope=AgentSession(target.identity,"Open Sections, choose Overview and scroll Content",7,
                           time.monotonic(),**settings)
        broker=PolicyBroker(scope,target,guard_ok=lambda:True,approval=approval)
        prompts=[]
        replies=iter(replies)
        reviews=[]
        def transport(url,payload,key):
            prompts.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return next(replies)
        def review(scope,stages,frame):
            reviews.append(stages)
            return consent
        self.prompts, self.reviews, self.broker = prompts,reviews,broker
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-only"}):
            completed=run_agent(broker,target.observe(),emit or Mock(),
                planner=lambda *args,**kwargs:plan_step(*args,transport=transport,**kwargs),
                structured_plan=True,plan_review=review,fast_path=fast_path)
        return completed

    def test_provider_call_reduction_same_verified_native_sequence(self):
        results=[]
        for fast in (False,True):
            target=self.target()
            replies=[answer(STAGES,"expand",fixture.EID),
                     answer(STAGES[1:],"select",fixture.TID),
                     answer(STAGES[2:],"scroll",fixture.SID,"down")]
            self.assertFalse(self.execute(target,replies,fast_path=fast))
            self.assertEqual(len(self.reviews),1)
            results.append((len(self.prompts),tuple(target.executed),target.controls))
        self.assertEqual([x[0] for x in results],[3,1])
        self.assertEqual(results[0][1:],results[1][1:])
        self.assertEqual([a.kind for a in results[1][1]],["expand","select","scroll"])

    def test_ambiguous_or_already_satisfied_control_requires_new_model_call(self):
        for state in ("ambiguous","satisfied","different_id"):
            target=self.target()
            def mutate(t,a,cancel):
                # Apply the first actual verified effect, but introduce a
                # change to exact subsequent target in the fresh receipt.
                controls=list(t.controls)
                controls[2]=replace(controls[2],expanded=True)
                if state=="ambiguous":
                    controls.append(replace(controls[1],id="ui-"+"a"*23+"0"))
                elif state=="satisfied":
                    controls[1]=replace(controls[1],selected=True)
                else:
                    controls[1]=replace(controls[1],id="ui-"+"a"*23+"0")
                t.controls=tuple(controls)
            target.on_execute=mutate
            replies=[answer(STAGES,"expand",fixture.EID),answer(STAGES[1:],"done",text="Review visible state")]
            self.assertFalse(self.execute(target,replies))
            self.assertEqual(len(self.prompts),2,state)
            self.assertEqual([a.kind for a in target.executed],["expand"],state)

    def test_fresh_native_reobservation_prevents_stale_fast_dispatch(self):
        target=self.target()
        def emit(kind,message,frame):
            if kind=="thinking" and "previously approved routine" in message:
                # Fresh broker observation must invalidate the old receipt
                # before the next proposed native action.
                target.controls=(target.controls[0],replace(target.controls[1],selected=True),
                                 *target.controls[2:])
        self.assertFalse(self.execute(target,[answer(STAGES,"expand",fixture.EID),
            answer(STAGES[1:],"done",text="Review visible state")],emit=emit))
        self.assertEqual(len(self.prompts),2)
        self.assertEqual([a.kind for a in target.executed],["expand"])
        self.assertIn("observation_changed",str(self.prompts[-1]))

    def test_declined_plan_never_dispatches(self):
        target=self.target()
        with self.assertRaises(Rejected):
            self.execute(target,[answer(STAGES,"expand",fixture.EID)],consent=False)
        self.assertEqual(len(self.prompts),1)
        self.assertEqual(target.executed,[])

    def test_stop_after_first_verified_effect_prevents_fast_stage(self):
        target=self.target()
        def emit(kind,message,frame):
            if kind=="capturing" and "independently verified: expand" in message:
                self.broker.stop()
        with self.assertRaises(Rejected):
            self.execute(target,[answer(STAGES,"expand",fixture.EID)],emit=emit)
        self.assertEqual(len(self.prompts),1)
        self.assertEqual([a.kind for a in target.executed],["expand"])

    def test_unfamiliar_app_review_all_never_fast(self):
        target=self.target()
        target.requires_action_review=True
        approval=Mock(return_value=True)
        self.assertFalse(self.execute(target,[answer(STAGES,"expand",fixture.EID),
                    answer(STAGES[1:],"select",fixture.TID),
                    answer(STAGES[2:],"scroll",fixture.SID,"down")],approval=approval,
                    scope_changes={"review_all_actions":True}))
        self.assertEqual(len(self.prompts),3)
        self.assertEqual(approval.call_count,3)


if __name__=="__main__":
    unittest.main()
