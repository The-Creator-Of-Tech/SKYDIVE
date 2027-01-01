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
    def run_script(self,broker,review,replies,emit=None,plan_review=lambda *a:True):
        prompts=[]
        replies=iter(replies)
        def transport(url,payload,key):
            prompts.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return next(replies)
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-only"}):
            result=run_agent(broker,review,emit or Mock(),planner=lambda *a,**kw:plan_step(
                *a,transport=transport,**kw),structured_plan=True,plan_review=plan_review)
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


    def test_ordered_unknown_option_needs_exact_local_review_before_toggle(self):
        from skydive_assist.agent_session import AgentControl
        cid="ui-"+"9"*24
        for approved in (False,True):
            with self.subTest(approved=approved):
                target=fixture.TestNative(time.monotonic)
                target.requires_action_review=True
                target.controls=(AgentControl(cid,"checkbox","Show ruler",(0,0,80,30),("toggle",),toggled=False),)
                scope=AgentSession(target.identity,"Enable the ruler in this ordinary app",1,time.monotonic(),
                    allowed_ops=("toggle",),review_all_actions=True)
                consent=Mock(return_value=approved)
                broker=PolicyBroker(scope,target,guard_ok=lambda:True,approval=consent)
                replies=[answer([stage("selected","toggle","checkbox","Show ruler")],"toggle",cid)]
                if approved:
                    result,_=self.run_script(broker,target.observe(),replies)
                    self.assertFalse(result)
                    self.assertTrue(target.controls[0].toggled)
                    self.assertEqual([a.kind for a in target.executed],["toggle"])
                else:
                    with self.assertRaises(Rejected):
                        self.run_script(broker,target.observe(),replies)
                    self.assertFalse(target.controls[0].toggled)
                    self.assertFalse(target.executed)
                consent.assert_called_once()
                self.assertEqual(consent.call_args.args[0].control.name,"Show ruler")
                self.assertFalse(consent.call_args.args[0].control.toggled)


    def test_explicit_negative_or_exclusion_stops_before_model_and_native(self):
        for objective in ("Do not expand the section. Leave it unchanged.","Don't expand this tab.",
                          "Never change the section.","Expand another, not this one.",
                          "Without changing anything, inspect it.","Leave it untouched.",
                          "Expand mat karo", "is section ko expand nahi karna", "इसे मत खोलो", "इसे नहीं बदलना"):
            with self.subTest(objective=objective):
                target=fixture.TestNative(time.monotonic)
                scope=AgentSession(target.identity,objective,1,time.monotonic())
                broker=PolicyBroker(scope,target,guard_ok=lambda:True)
                planner=Mock()
                with self.assertRaisesRegex(Rejected,"Explicit negative or unchanged"):
                    run_agent(broker,target.observe(),Mock(),planner=planner,structured_plan=True,plan_review=lambda *a:True)
                planner.assert_not_called()
                self.assertEqual(target.executed,[])

    def test_inferred_plan_requires_review_decline_or_missing_callback_sends_no_action(self):
        for callback in (None,Mock(return_value=False)):
            with self.subTest(callback=callback):
                target=fixture.TestNative(time.monotonic)
                broker=PolicyBroker(AgentSession(target.identity,"Make this easier to navigate",1,time.monotonic()),
                                    target,guard_ok=lambda:True)
                replies=[answer([stage("selected","expand","tree-item")],"expand",fixture.EID)]
                with self.assertRaisesRegex(Rejected,"not locally approved"):
                    self.run_script(broker,target.observe(),replies,plan_review=callback)
                self.assertFalse(target.executed)
                if callback is not None:
                    callback.assert_called_once()

    def test_direct_routine_scroll_needs_no_extra_plan_review(self):
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Scroll down",1,time.monotonic()),target,guard_ok=lambda:True)
        result,_=self.run_script(broker,target.observe(),[answer([stage("selected","scroll","document",direction="down")],
                                  "scroll",fixture.SID,"down")],plan_review=None)
        self.assertFalse(result)
        self.assertEqual([a.kind for a in target.executed],["scroll"])


    def test_unbound_qualifier_and_cross_role_scroll_ambiguity_require_review(self):
        for objective,extra in (("Scroll down in sidebar",False),
                                ("Scroll down only inside the advanced options pane",False),
                                ("When modal opens scroll down",False),("Scroll down 3 pages",False),
                                ("Scroll down",True)):
            with self.subTest(objective=objective):
                target=fixture.TestNative(time.monotonic)
                if extra:
                    from skydive_assist.agent_session import AgentControl
                    target.controls+=(AgentControl("ui-"+"8"*24,"list","Settings list",(10,10,100,80),("scroll",),scroll_vertical=20.),)
                broker=PolicyBroker(AgentSession(target.identity,objective,1,time.monotonic()),target,guard_ok=lambda:True)
                replies=[answer([stage("selected","scroll","document",direction="down")],"scroll",fixture.SID,"down")]
                with self.assertRaisesRegex(Rejected,"not locally approved"):
                    self.run_script(broker,target.observe(),replies,plan_review=None)
                self.assertFalse(target.executed)

    def test_named_scroll_exact_qualifier_and_unique_control_can_be_routine(self):
        target=fixture.TestNative(time.monotonic)
        target.controls=tuple(replace(c,name="sidebar") if c.id==fixture.SID else c for c in target.controls)
        broker=PolicyBroker(AgentSession(target.identity,"Please scroll down in sidebar",1,time.monotonic()),target,guard_ok=lambda:True)
        result,_=self.run_script(broker,target.observe(),[answer([stage("selected","scroll","document",label="sidebar",direction="down")],
                                 "scroll",fixture.SID,"down")],plan_review=None)
        self.assertFalse(result)
        self.assertEqual([a.kind for a in target.executed],["scroll"])

    def test_changed_app_during_plan_review_stops_before_dispatch(self):
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Make navigation easier",1,time.monotonic()),target,guard_ok=lambda:True)
        def review(*args):
            target.controls=tuple(replace(c,expanded=True) if c.id==fixture.EID else c for c in target.controls)
            return True
        with self.assertRaisesRegex(Rejected,"App changed during local plan review"):
            self.run_script(broker,target.observe(),[answer([stage("selected","expand","tree-item")],"expand",fixture.EID)],
                            plan_review=review)
        self.assertFalse(target.executed)

    def test_invalid_plan_shape_and_operation_are_rejected(self):
        for item in [{"app_id":"selected","kind":"shell","role":"","label":"","direction":""},
                     {"app_id":"selected","kind":"scroll","role":"document","label":"","direction":"arbitrary"},
                     {"app_id":"selected","kind":"switch","role":"button","label":"launch","direction":""}]:
            with self.subTest(item=item),self.assertRaises(Rejected):
                decode_stages([item])
