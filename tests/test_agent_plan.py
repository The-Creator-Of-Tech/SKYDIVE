"""Ordered provider plan + real local router/broker; synthetic transport and native fixtures."""
import json
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch
from skydive_assist.agent_planner import plan_step
from skydive_assist.agent_runner import run_agent
from skydive_assist.agent_session import AgentSession, PolicyBroker, GoalCheck, NextAction, EXPECTED
from skydive_assist.agent_plan import decode_stages
from skydive_assist.session import Rejected
from tests import test_agent_session as fixture
from tests import test_agent_task as multi

def stage(app,kind,role="",label="",direction=""):
    return dict(app_id=app,kind=kind,role=role,label=label,direction=direction)

def answer(stages,kind,cid="",direction="",text=""):
    expected=EXPECTED.get(kind,"app_switched" if kind=="switch" else "")
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(
        dict(remaining_plan=stages,action=dict(kind=kind,control_id=cid,direction=direction,
             amount=1,expected=expected,text=text)))}]}}]}

class OrderedAgentPlanTests(unittest.TestCase):
    def run_script(self,broker,review,replies,emit=None):
        prompts=[]
        replies=iter(replies)
        def transport(url,payload,key):
            prompts.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return next(replies)
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-only"}):
            result=run_agent(broker,review,emit or Mock(),planner=lambda *a,**kw:plan_step(
                *a,transport=transport,**kw),structured_plan=True)
        return result,prompts

    def test_multi_app_plan_reobserves_and_verifies_without_manual_goal(self):
        router,grants,current,calls,cancel=multi.MultiAppTests().setup_router()
        stages=[stage(multi.A,"expand","tree-item"),stage(multi.B,"switch"),stage(multi.B,"select","tab-item")]
        emit=Mock()
        result,prompts=self.run_script(router,grants[0].reviewed,[
            answer(stages,"expand",fixture.EID),
            answer(stages[1:],"switch",multi.B),
            answer(stages[2:],"select",fixture.TID)],emit)
        # Local proof covers actual plan effects; no model-defined global goal claim.
        self.assertFalse(result)
        self.assertEqual([a.kind for a in grants[0].target.executed],["expand"])
        self.assertEqual([a.kind for a in grants[1].target.executed],["select"])
        self.assertEqual(len(calls),1)
        self.assertEqual(prompts[1]["ordered_plan_state"]["pending"],stages[1:])
        self.assertEqual(prompts[2]["ordered_plan_state"]["verified_stage_count"],2)
        self.assertEqual(prompts[2]["active_app"],multi.B)
        self.assertEqual([x["kind"] for x in prompts[2]["verified_prior_actions"]],["expand","switch"])
        self.assertTrue(any("All 3 planned operations independently verified" in x.args[1] for x in emit.call_args_list))

    def test_replan_can_insert_prerequisite_but_not_delete_obligation(self):
        router,grants,_,_,_=multi.MultiAppTests().setup_router()
        stages=[stage(multi.B,"switch"),stage(multi.B,"select","tab-item")]
        amended=[stage(multi.B,"scroll","document",direction="down"),stages[1]]
        result,prompts=self.run_script(router,grants[0].reviewed,[
            answer(stages,"switch",multi.B),answer(amended,"scroll",fixture.SID,"down"),
            answer(stages[1:],"select",fixture.TID)])
        self.assertFalse(result)
        self.assertEqual([a.kind for a in grants[1].target.executed],["scroll","select"])
        self.assertEqual(prompts[2]["ordered_plan_state"]["pending"],stages[1:])

    def test_pending_stages_cannot_be_silently_replaced_or_dropped(self):
        router,grants,_,calls,_=multi.MultiAppTests().setup_router()
        stages=[stage(multi.A,"expand","tree-item"),stage(multi.B,"switch"),stage(multi.B,"select","tab-item")]
        with self.assertRaisesRegex(Rejected,"replace or discard"):
            self.run_script(router,grants[0].reviewed,[answer(stages,"expand",fixture.EID),
                answer([stage(multi.A,"select","tab-item")],"select",fixture.TID)])
        self.assertEqual([a.kind for a in grants[0].target.executed],["expand"])
        self.assertEqual(grants[1].target.executed,[])
        self.assertEqual(calls,[])

    def test_unapproved_future_app_rejected_before_first_dispatch(self):
        router,grants,_,calls,_=multi.MultiAppTests().setup_router()
        stages=[stage(multi.A,"expand","tree-item"),stage(multi.C,"switch")]
        with self.assertRaisesRegex(Rejected,"Unapproved planned app"):
            self.run_script(router,grants[0].reviewed,[answer(stages,"expand",fixture.EID)])
        self.assertEqual(grants[0].target.executed,[])
        self.assertEqual(calls,[])

    def test_ambiguous_current_control_never_dispatches(self):
        target=fixture.TestNative(time.monotonic)
        target.controls=target.controls+(replace(target.controls[2],id="ui-"+"f"*24),)
        broker=PolicyBroker(AgentSession(target.identity,"Expand the section",1,time.monotonic()),target,guard_ok=lambda:True)
        with self.assertRaisesRegex(Rejected,"ambiguous"):
            self.run_script(broker,target.observe(),[answer([stage("selected","expand","tree-item")],"expand",fixture.EID)])
        self.assertEqual(target.executed,[])

    def test_stop_during_structured_provider_request_never_dispatches(self):
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Expand the section",1,time.monotonic()),target,guard_ok=lambda:True)
        def transport(*args):
            broker.stop()
            return answer([stage("selected","expand","tree-item")],"expand",fixture.EID)
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
            run_agent(broker,target.observe(),Mock(),planner=lambda *a,**kw:plan_step(
                *a,transport=transport,**kw),structured_plan=True)
        self.assertEqual(target.executed,[])

    def test_explicit_independent_goal_still_completes(self):
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Expand the section",1,time.monotonic(),
            goal=GoalCheck(fixture.EID,"expanded",True)),target,guard_ok=lambda:True)
        result,_=self.run_script(broker,target.observe(),[answer([stage("selected","expand","tree-item")],"expand",fixture.EID)])
        self.assertTrue(result)
        self.assertTrue(broker.completed)

    def test_invalid_plan_shape_and_operation_are_rejected(self):
        for item in [{"app_id":"selected","kind":"shell","role":"","label":"","direction":""},
                     {"app_id":"selected","kind":"scroll","role":"document","label":"","direction":"arbitrary"},
                     {"app_id":"selected","kind":"switch","role":"button","label":"launch","direction":""}]:
            with self.subTest(item=item),self.assertRaises(Rejected):
                decode_stages([item])
