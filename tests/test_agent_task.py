"""Actual task router/planner/broker tests with *synthetic* native boundary."""
import io
import json
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from PIL import Image
from skydive_assist.agent_session import AgentSession, GoalCheck, NextAction
from skydive_assist.agent_task import AppGrant, AgentTaskRouter
from skydive_assist.agent_planner import plan_step
from skydive_assist.agent_runner import run_agent
from skydive_assist.session import Rejected
from tests.test_agent_session import TestNative, SID,TID,EID,IDENTITY
from tests.test_agent_runner import answer

A="app-"+"a"*24
B="app-"+"b"*24
C="app-"+"c"*24

class MultiAppTests(unittest.TestCase):
    def setup_router(self,*,budget=8,goal=None,allow_draft=False):
        first,second=TestNative(time.monotonic),TestNative(time.monotonic)
        second.identity=replace(IDENTITY,hwnd=101,pid=201,creation_time=301,executable=r"C:\Program Files\Second\Second.exe")
        current=[first]; calls=[]; cancel=threading.Event(); at=time.monotonic()
        def activate(old,new,token):
            if token.is_set() or current[0] is not old: return False
            calls.append((old.identity,new.identity));current[0]=new;return True
        grants=(AppGrant(A,first,first.observe(),AgentSession(first.identity,"Review two apps",2,at,max_actions=budget)),
                AppGrant(B,second,second.observe(),AgentSession(second.identity,"Review two apps",2,at,max_actions=budget,goal=goal)))
        router=AgentTaskRouter(grants,start=A,activate=activate,foreground=lambda t:current[0] is t,
                               guard_ok=lambda:True,cancel=cancel,allow_draft=allow_draft)
        return router,grants,current,calls,cancel

    def test_actual_planner_switch_then_different_native_goal(self):
        router,grants,current,calls,cancel=self.setup_router(goal=GoalCheck(TID,"selected",True))
        inputs=[]
        def transport(url,payload,key):
            wire=json.loads(payload["contents"][0]["parts"][0]["text"]);inputs.append(wire)
            if len(inputs)==1:
                return answer("expand",EID,expected="expanded")
            if len(inputs)==2:
                return answer("switch",B,expected="app_switched")
            return answer("select",TID,expected="selected")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-key"}):
            self.assertTrue(run_agent(router,grants[0].reviewed,Mock(),planner=lambda *a,**kw:plan_step(*a,transport=transport,**kw)))
        self.assertEqual([a.kind for a in grants[0].target.executed],["expand"])
        self.assertEqual([a.kind for a in grants[1].target.executed],["select"])
        self.assertEqual(len(calls),1); self.assertIs(current[0],grants[1].target)
        self.assertEqual(inputs[2]["active_app"],B)
        self.assertEqual([x["kind"] for x in inputs[2]["verified_prior_actions"]],["expand","switch"])
        self.assertEqual(inputs[2]["remaining_allowed_steps"],6)
        self.assertFalse(cancel.is_set())  # terminal receipt can be shown

    def test_unapproved_switch_never_activates(self):
        router,grants,current,calls,cancel=self.setup_router()
        with self.assertRaises(Rejected): router.step(NextAction("switch",C,expected="app_switched"),router.observe())
        self.assertEqual(calls,[]); self.assertTrue(cancel.is_set())

    def test_changed_unseen_app_image_fails_before_any_provider_transfer(self):
        router,grants,current,calls,cancel=self.setup_router()
        buf=io.BytesIO();Image.new("RGB",(200,100),"green").save(buf,format="PNG")
        grants[1].target.png=buf.getvalue()
        with self.assertRaises(Rejected): router.step(NextAction("switch",B,expected="app_switched"),router.observe())
        self.assertEqual(len(calls),1) # normal permitted switch occurred, no receipt/second app upload
        self.assertEqual(grants[1].target.executed,[]);self.assertTrue(cancel.is_set())

    def test_global_budget_not_reset_on_app_switch(self):
        router,grants,current,calls,cancel=self.setup_router(budget=2)
        frame=router.step(NextAction("scroll",SID,"down",1,"scroll_changed"),router.observe()).observation
        frame=router.step(NextAction("switch",B,expected="app_switched"),frame).observation
        self.assertEqual(router.remaining_actions,0)
        with self.assertRaises(Rejected): router.step(NextAction("scroll",SID,"down",1,"scroll_changed"),frame)
        self.assertEqual(grants[1].target.executed,[])

    def test_cancel_racing_verified_terminal_delivery_is_not_completion(self):
        router,grants,current,calls,cancel=self.setup_router(goal=GoalCheck(EID,"expanded",True))
        # Redirect to target B then independently achieve goal. Cancel directly
        # at its terminal delivery boundary, not from fake model confirmation.
        def emit(phase,msg,obs):
            if phase=="capturing" and msg.endswith("expand"):
                router.stop()
        replies=iter((NextAction("switch",B,expected="app_switched"),NextAction("expand",EID,expected="expanded")))
        with self.assertRaises(Rejected): run_agent(router,grants[0].reviewed,emit,planner=lambda *a,**kw:next(replies))
        self.assertTrue(cancel.is_set())

    def test_model_switch_rejects_id_not_from_local_app_choice(self):
        router,grants,_,calls,_=self.setup_router()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-key"}),self.assertRaises(Rejected):
            plan_step(router.scope,router.observe(),remote_consent=True,app_choices=router.app_choices,
                      active_app=router.active_grant,transport=lambda *_:answer("switch",C,expected="app_switched"))
        self.assertFalse(calls)

    def test_cross_app_notes_to_local_draft_never_native_payload_or_success(self):
        router,grants,_,calls,_=self.setup_router(allow_draft=True)
        prompts=[]
        def transport(url,payload,key):
            data=json.loads(payload["contents"][0]["parts"][0]["text"]); prompts.append(data)
            if len(prompts)==1:
                return answer("note",text="Unverified observation from first approved app")
            if len(prompts)==2:
                return answer("switch",B,expected="app_switched")
            return answer("draft",text="Review this locally generated draft\nSecond line")
        emit=Mock()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-key"}):
            self.assertFalse(run_agent(router,grants[0].reviewed,emit,planner=lambda *a,**kw:plan_step(*a,transport=transport,**kw)))
        self.assertEqual(len(calls),1)
        self.assertEqual(grants[0].target.executed,[])
        self.assertEqual(grants[1].target.executed,[])
        self.assertEqual(prompts[2]["unverified_working_notes"][0]["trust"],"unverified model working note")
        self.assertEqual(prompts[2]["unverified_working_notes"][0]["app"],A)
        self.assertTrue(any(args[0]=="draft" and "Second line" in args[1] for args,_ in emit.call_args_list))
        self.assertEqual(router.working_notes,()) # no session persistence

    def test_draft_without_separate_local_opt_in_rejected(self):
        router,grants,_,calls,_=self.setup_router()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-key"}),self.assertRaises(Rejected):
            plan_step(router.scope,router.observe(),remote_consent=True,transport=lambda *_:answer("draft",text="write this"))
        self.assertEqual(grants[0].target.executed,[]);self.assertFalse(calls)
