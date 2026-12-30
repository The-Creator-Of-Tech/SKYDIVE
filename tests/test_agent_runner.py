"""Real dynamic planner/runner/broker with test-only transport/native boundary."""
import json
import time
import unittest
from unittest.mock import Mock,patch
from skydive_assist.agent_planner import plan_step
from skydive_assist.agent_runner import run_agent
from skydive_assist.agent_session import AgentSession,PolicyBroker,GoalCheck,NextAction
from skydive_assist.session import Rejected
from tests import test_agent_session as fixture

def answer(kind,cid="",direction="",expected="",text=""):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(
        dict(kind=kind,control_id=cid,direction=direction,amount=1,expected=expected,text=text))}]}}]}

class AgentRunnerTests(unittest.TestCase):
    def target(self,goal=None):
        target=fixture.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,"Navigate to my chosen content",1,time.monotonic(),goal=goal),
                            target,guard_ok=lambda:True)
        return target,broker,target.observe()
    def test_real_planner_multi_step_updates_context_and_independently_verifies(self):
        target,broker,review=self.target(GoalCheck(fixture.TID,"selected",True))
        seen=[]
        def transport(url,payload,key):
            meta=json.loads(payload["contents"][0]["parts"][0]["text"])
            seen.append(meta)
            if not meta["verified_prior_actions"]:
                return answer("expand",fixture.EID,expected="expanded")
            return answer("select",fixture.TID,expected="selected")
        def planner(*a,**kw):
            return plan_step(*a,transport=transport,**kw)
        emit=Mock()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            self.assertTrue(run_agent(broker,review,emit,planner=planner))
        self.assertEqual([a.kind for a in target.executed],["expand","select"])
        self.assertEqual(len(seen),2)
        self.assertTrue(seen[1]["verified_prior_actions"][0]["verified"])
        expanded=next(c for c in seen[1]["controls"] if c["id"]==fixture.EID)
        self.assertTrue(expanded["expanded"])
        self.assertEqual(expanded["capabilities"],["collapse"])
        self.assertNotIn("tools",seen[0])
        self.assertTrue(broker.completed)

    def test_model_done_without_observable_goal_not_success(self):
        target,broker,review=self.target()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            result=run_agent(broker,review,Mock(),planner=lambda *a,**kw:plan_step(
                *a,transport=lambda *_:answer("done",text="Review result"),**kw))
        self.assertFalse(result)
        self.assertFalse(target.executed)

    def test_prompt_injection_or_unknown_control_native_action_denied(self):
        target,broker,review=self.target()
        for result in (answer("invoke",fixture.BID,expected="selected"),answer("select",fixture.BID,expected="selected")):
            with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
                with self.assertRaises(Rejected):
                    plan_step(broker.scope,review,remote_consent=True,transport=lambda *_:result)
        self.assertFalse(target.executed)

    def test_stop_during_provider_request_no_dispatch(self):
        target,broker,review=self.target()
        def transport(*args):
            broker.stop()
            return answer("expand",fixture.EID,expected="expanded")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            with self.assertRaises(Rejected):
                run_agent(broker,review,Mock(),planner=lambda *a,**kw:plan_step(*a,transport=transport,**kw))
        self.assertFalse(target.executed)

    def test_stale_initial_review_no_provider(self):
        from dataclasses import replace
        target,broker,review=self.target()
        review=replace(review,state_digest="0"*64)
        planner=Mock()
        with self.assertRaises(Rejected):
            run_agent(broker,review,Mock(),planner=planner)
        planner.assert_not_called()

    def test_one_authorized_literal_edit_body_not_sent_and_no_postedit_provider(self):
        from hashlib import sha256
        from skydive_assist.agent_session import AgentControl,Observation
        from skydive_assist.semantic_window import SemanticWindow
        cid="ui-"+"f"*24
        literal="Exact local synthetic text"
        class LiteralBoundary:
            identity=SemanticWindow(1,2,3,r"C:\Windows\System32\notepad.exe","Notepad")
            def __init__(self):
                self.text=""
                self.n=0
                self.calls=[]
            def observe(self):
                self.n+=1
                digest=sha256(self.text.encode()).hexdigest()
                item=AgentControl(cid,"editor","",(1,1,100,90),("edit",) if not self.text else (),
                                  text_length=len(self.text),text_sha256=digest)
                return Observation(self.identity,f"{self.n:032x}",time.monotonic(),digest,
                                   fixture.PNG,200,100,(item,))
            def execute(self,*args):
                raise AssertionError("Wrong native dispatch route")
            def execute_literal(self,action,observed,value,cancel):
                self.calls.append((action,value))
                self.text=value
        target=LiteralBoundary()
        scope=AgentSession(target.identity,"Enter the exact approved local literal",1,time.monotonic(),
                           allowed_ops=("edit",),literal_text=literal,literal_control_id=cid)
        broker=PolicyBroker(scope,target,guard_ok=lambda:True)
        review=target.observe()
        transport=Mock(return_value=answer("edit",cid,expected="literal_verified"))
        def planner(*a,**kw):
            return plan_step(*a,transport=transport,**kw)
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            self.assertTrue(run_agent(broker,review,Mock(),planner=planner))
        self.assertEqual(len(target.calls),1)
        self.assertEqual(target.calls[0][1],literal)
        self.assertEqual(target.calls[0][0].text,"")
        transport.assert_called_once()
        wire=json.dumps(transport.call_args.args[1])
        self.assertNotIn(literal,wire)
        self.assertIn("local_literal_authorized",wire)

    def test_tab_focus_planner_metadata_exact_direction_and_scope(self):
        from skydive_assist.agent_session import AgentControl
        target=fixture.TestNative(time.monotonic)
        target.controls=(
            AgentControl(fixture.SID,"checkbox","First",(10,10,50,35),("focus","toggle"),focused=True,toggled=False),
            AgentControl(fixture.TID,"checkbox","Second",(60,20,120,45),("focus","toggle","tab_focus"),focused=False,toggled=False,tab_forward_from=fixture.SID),
        )
        scope=AgentSession(target.identity,"Move keyboard focus to second",1,time.monotonic(),allowed_ops=("tab_focus",))
        frame=target.observe(); seen=[]
        def transport(url,payload,key):
            seen.append(json.loads(payload['contents'][0]['parts'][0]['text']))
            return answer('tab_focus',fixture.TID,'forward','tab_focused')
        with patch.dict('os.environ',{'GEMINI_API_KEY':'synthetic-test-key'}):
            proposed=plan_step(scope,frame,remote_consent=True,transport=transport)
            self.assertEqual((proposed.kind,proposed.control_id,proposed.direction),('tab_focus',fixture.TID,'forward'))
            for invalid in (answer('tab_focus',fixture.TID,'backward','tab_focused'),answer('tab_focus',fixture.SID,'forward','tab_focused'),answer('tab_focus',fixture.TID,'ctrl+tab','tab_focused')):
                with self.assertRaises(Rejected):
                    plan_step(scope,frame,remote_consent=True,transport=lambda *_:invalid)
        dest=next(item for item in seen[0]['controls'] if item['id']==fixture.TID)
        self.assertEqual(dest['tab_forward_from'],fixture.SID)
        self.assertIsNone(dest['tab_backward_from'])
        self.assertFalse(target.executed)
