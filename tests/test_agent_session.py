"""Portable policy tests use real broker; fake target is test-only native boundary."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import threading
import unittest

from PIL import Image

from skydive_assist.agent_session import (
    AgentControl, Observation, AgentSession, NextAction, GoalCheck, PolicyBroker,
    StaleObservation, validate_observation, validate_scope, permitted_actions,
)
from skydive_assist.semantic_window import SemanticWindow
from skydive_assist.session import Rejected

SID="ui-"+"a"*24
TID="ui-"+"b"*24
EID="ui-"+"c"*24
BID="ui-"+"d"*24
IDENTITY=SemanticWindow(100,200,300,r"C:\Program Files\Reader\Reader.exe","Reader")
image=BytesIO()
Image.new("RGB",(200,100),"white").save(image,format="PNG")
PNG=image.getvalue()


class Clock:
    def __init__(self): self.now=100.
    def __call__(self): return self.now


class TestNative:
    def __init__(self,clock):
        self.clock=clock
        self.identity=IDENTITY
        self.controls=(
            AgentControl(SID,"document","",(0,0,200,90),("scroll",),scroll_vertical=10.),
            AgentControl(TID,"tab-item","",(0,0,50,10),("select",),selected=False),
            AgentControl(EID,"tree-item","",(0,20,50,40),("expand","collapse"),expanded=False),
            AgentControl(BID,"button","Unknown effect",(100,0,150,20),("select",),selected=False),
        )
        self.rev=0
        self.executed=[]
        self.before_observe=None
        self.on_execute=None

    def observe(self):
        self.rev+=1
        if self.before_observe: self.before_observe(self)
        digest=sha256(repr(self.controls).encode()).hexdigest()
        return Observation(self.identity,f"{self.rev:032x}",self.clock(),digest,PNG,200,100,self.controls)

    def execute(self,action,observed,cancel):
        if cancel.is_set(): raise Rejected("cancel")
        self.executed.append(action)
        if self.on_execute is not None:
            self.on_execute(self,action,cancel)
            return
        out=[]
        for c in self.controls:
            if c.id==action.control_id:
                if action.kind=="scroll":
                    c=replace(c,scroll_vertical=c.scroll_vertical+(10 if action.direction=="down" else -10))
                elif action.kind=="expand": c=replace(c,expanded=True)
                elif action.kind=="collapse": c=replace(c,expanded=False)
                elif action.kind=="select": c=replace(c,selected=True)
            out.append(c)
        self.controls=tuple(out)


def setup(*,goal=None,max_actions=8,allowed_ops=("scroll","expand","collapse","select"),guard=lambda:True,cancel=None):
    clock=Clock();target=TestNative(clock)
    scope=AgentSession(IDENTITY,"Inspect ordinary local document",1,clock(),max_actions=max_actions,
                       allowed_ops=allowed_ops,goal=goal)
    b=PolicyBroker(scope,target,guard_ok=guard,clock=clock,cancel=cancel)
    return b,target,clock


class AgentSessionTests(unittest.TestCase):
    def test_dynamic_multiple_observed_steps_and_final_user_review(self):
        b,t,_=setup()
        f=b.observe()
        self.assertEqual(permitted_actions(b.scope,f),{SID:("scroll",),TID:("select",),EID:("expand",)})
        r=b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),f)
        self.assertTrue(r.verified);self.assertFalse(r.completed)
        r=b.step(NextAction("expand",EID,expected="expanded"),r.observation)
        self.assertTrue(r.verified)
        r=b.step(NextAction("select",TID,expected="selected"),r.observation)
        self.assertTrue(r.verified)
        r=b.step(NextAction("done","",text="Model thinks done"),r.observation)
        self.assertFalse(r.completed);self.assertTrue(r.needs_review);self.assertFalse(r.verified)
        self.assertEqual(len(t.executed),3)
        with self.assertRaises(Rejected): b.observe()

    def test_explicit_goal_independent_native_postcondition(self):
        cancel=threading.Event()
        b,t,_=setup(goal=GoalCheck(EID,"expanded",True),cancel=cancel)
        r=b.step(NextAction("expand",EID,expected="expanded"),b.observe())
        self.assertTrue(r.completed and r.verified and b.completed)
        self.assertFalse(cancel.is_set())  # real terminal receipt still deliverable
        b.close()
        self.assertFalse(cancel.is_set())
        self.assertEqual(len(t.executed),1)
        with self.assertRaises(Rejected): b.observe()

    def test_model_done_cannot_certify_unmet_goal(self):
        b,t,_=setup(goal=GoalCheck(TID,"selected",True))
        r=b.step(NextAction("done","",text="Completed"),b.observe())
        self.assertFalse(r.completed);self.assertTrue(r.needs_review);self.assertEqual(t.executed,[])

    def test_unknown_button_or_arbitrary_actions_never_dispatch(self):
        for a in (NextAction("select",BID,expected="selected"),NextAction("click",BID),
                  NextAction("scroll",SID,"down",2,"scroll_changed"),
                  NextAction("scroll",SID,"down",1,"fake"),
                  NextAction("scroll",SID,"down",1,"scroll_changed","inject"),
                  NextAction("expand",SID,expected="expanded")):
            b,t,_=setup()
            with self.subTest(a=a),self.assertRaises(Rejected): b.step(a,b.observe())
            self.assertEqual(t.executed,[]);self.assertTrue(b.cancel.is_set())

    def test_guide_only_never_native_action(self):
        b,t,_=setup()
        r=b.step(NextAction("guide",BID,text="This is a visible button; effect unknown."),b.observe())
        self.assertFalse(r.verified or r.completed);self.assertTrue(r.needs_review)
        self.assertEqual(t.executed,[])

    def test_stale_before_dispatch_reobserve_then_verified_step(self):
        b,t,_=setup()
        f=b.observe()
        t.controls=(replace(t.controls[0],scroll_vertical=20.),*t.controls[1:])
        with self.assertRaises(StaleObservation): b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),f)
        self.assertEqual(t.executed,[]);self.assertFalse(b.cancel.is_set())
        r=b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
        self.assertTrue(r.verified)

    def test_different_direction_or_no_change_never_claims_verified(self):
        for wrong in (False,True):
            b,t,_=setup()
            def execute(target,action,cancel):
                if wrong: target.controls=(replace(target.controls[0],scroll_vertical=0.),*target.controls[1:])
            t.on_execute=execute
            with self.subTest(wrong=wrong),self.assertRaises(Rejected):
                b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
            self.assertEqual(len(t.executed),1);self.assertTrue(b.cancel.is_set())

    def test_external_stop_guard_loss_and_expiry_no_dispatch(self):
        for mode in ("stop","guard","expiry"):
            healthy=[True];shared=threading.Event()
            b,t,c=setup(guard=lambda:healthy[0],cancel=shared)
            f=b.observe()
            if mode=="stop": shared.set()
            elif mode=="guard": healthy[0]=False
            else: c.now+=121
            with self.subTest(mode=mode),self.assertRaises(Rejected):
                b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),f)
            self.assertEqual(t.executed,[])

    def test_cancel_during_native_call_never_verifies_completion(self):
        b,t,_=setup()
        def stop(target,action,cancel):
            target.controls=(replace(target.controls[0],scroll_vertical=30.),*target.controls[1:])
            cancel.set()
        t.on_execute=stop
        with self.assertRaises(Rejected): b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
        self.assertFalse(b.completed);self.assertEqual(len(t.executed),1)

    def test_replay_forged_observation_and_action_limit(self):
        b,t,_=setup()
        f=b.observe()
        with self.assertRaises(Rejected): b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),replace(f))
        self.assertEqual(t.executed,[])
        b,t,_=setup(max_actions=1)
        r=b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
        with self.assertRaises(Rejected): b.step(NextAction("expand",EID,expected="expanded"),r.observation)
        self.assertEqual(len(t.executed),1)

    def test_exact_literal_edit_uses_special_native_path_and_hash_terminal(self):
        clock=Clock()
        target=TestNative(clock)
        target.identity=SemanticWindow(101,201,301,r"C:\Windows\System32\Notepad.exe","Notepad")
        eid="ui-"+"e"*24
        literal="First line\r\nSecond line"
        target.controls=(AgentControl(eid,"editor","",(0,0,200,100),("edit",),
                        text_length=0,text_sha256=sha256(b"").hexdigest()),)
        ordinary=[]
        target.execute=lambda *args: ordinary.append(args)
        received=[]
        def literal_native(action,observed,text,cancel):
            received.append((action,text))
            normalized=text.replace("\r\n","\n").replace("\r","\n")
            target.controls=(replace(target.controls[0],capabilities=(),text_length=len(normalized),
                                    text_sha256=sha256(normalized.encode()).hexdigest()),)
        target.execute_literal=literal_native
        scope=AgentSession(target.identity,"Enter one approved literal in fresh Notepad",1,clock(),
                           allowed_ops=("edit",),literal_text=literal,literal_control_id=eid)
        shared=threading.Event()
        broker=PolicyBroker(scope,target,guard_ok=lambda:True,clock=clock,cancel=shared)
        first=broker.observe()
        self.assertEqual(permitted_actions(scope,first),{eid:("edit",)})
        action=NextAction("edit",eid,expected="literal_verified")
        receipt=broker.step(action,first)
        self.assertTrue(receipt.completed and receipt.verified and broker.completed)
        self.assertEqual(received,[(action,literal)])
        self.assertEqual(ordinary,[])
        self.assertFalse(shared.is_set())
        with self.assertRaises(Rejected): broker.observe()
        self.assertEqual(receipt.observation.controls[0].text_sha256,
                         sha256(b"First line\nSecond line").hexdigest())

    def test_literal_scope_rejects_unknown_or_mixed_authority(self):
        clock=Clock()
        note=SemanticWindow(101,201,301,r"C:\Windows\System32\Notepad.exe","Notepad")
        eid="ui-"+"e"*24
        good=AgentSession(note,"Fresh reviewed literal",1,clock(),allowed_ops=("edit",),
                          literal_text="approved",literal_control_id=eid)
        validate_scope(good,clock())
        for bad in (replace(good,identity=IDENTITY),replace(good,allowed_ops=("edit","scroll")),
                    replace(good,literal_text=None),replace(good,literal_text="x"*1001),
                    replace(good,literal_control_id=None),replace(good,goal=GoalCheck(eid,"selected",True)),
                    replace(good,allowed_ops=("scroll",))):
            with self.subTest(bad=bad),self.assertRaises(Rejected):validate_scope(bad,clock())

    def test_literal_model_text_nonblank_and_bad_readback_fail_closed(self):
        for bad in ("model_text","nonblank","hash","length","missing_adapter"):
            with self.subTest(bad=bad):
                clock=Clock();target=TestNative(clock)
                target.identity=SemanticWindow(101,201,301,r"C:\Windows\System32\Notepad.exe","Notepad")
                eid="ui-"+"e"*24
                target.controls=(AgentControl(eid,"editor","",(0,0,200,100),("edit",),
                    text_length=0,text_sha256=sha256(b"").hexdigest()),)
                if bad=="nonblank":
                    target.controls=(replace(target.controls[0],capabilities=(),text_length=1,
                                             text_sha256=sha256(b"x").hexdigest()),)
                calls=[]
                def literal_native(action,obs,text,cancel):
                    calls.append(text)
                    target.controls=(replace(target.controls[0],capabilities=(),
                        text_length=len(text)+(1 if bad=="length" else 0),
                        text_sha256=sha256((text if bad!="hash" else "wrong").encode()).hexdigest()),)
                if bad!="missing_adapter":target.execute_literal=literal_native
                scope=AgentSession(target.identity,"Fresh reviewed literal",1,clock(),
                    allowed_ops=("edit",),literal_text="approved",literal_control_id=eid)
                b=PolicyBroker(scope,target,guard_ok=lambda:True,clock=clock)
                with self.assertRaises(Rejected):
                    b.step(NextAction("edit",eid,expected="literal_verified",
                                      text="model text" if bad=="model_text" else ""),b.observe())
                self.assertFalse(b.completed);self.assertTrue(b.cancel.is_set())
                self.assertEqual(calls,["approved"] if bad in {"hash","length"} else [])

    def test_scope_and_observation_validation_bounds(self):
        b,t,c=setup();f=t.observe()
        for bad in (replace(f,png=b"bad"),replace(f,revision="bad"),replace(f,captured_at=c.now-11),
                    replace(f,controls=(f.controls[0],f.controls[0])),
                    replace(f,controls=(replace(f.controls[0],scroll_vertical=float("nan")),)),
                    replace(f,controls=(replace(f.controls[0],bounds=(-1,0,10,10)),))):
            with self.subTest(bad=bad),self.assertRaises(Rejected): validate_observation(bad,b.scope,c.now)
        for bad in (replace(b.scope,ttl_seconds="bad"),replace(b.scope,max_actions=99),replace(b.scope,allowed_ops=("click",))):
            with self.subTest(bad=bad),self.assertRaises(Rejected): validate_scope(bad,c.now)


if __name__=="__main__":unittest.main()
