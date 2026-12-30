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
    ActionReview, DEFAULT_ACTIONS, DEFAULT_TTL, MAX_ACTIONS, MAX_TTL, MAX_APPROVAL_AGE,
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
        self.png=PNG
        self.executed=[]
        self.before_observe=None
        self.on_execute=None

    def observe(self):
        self.rev+=1
        if self.before_observe: self.before_observe(self)
        digest=sha256(repr(self.controls).encode()).hexdigest()
        return Observation(self.identity,f"{self.rev:032x}",self.clock(),digest,self.png,200,100,self.controls)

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
                elif action.kind=="focus": c=replace(c,focused=True)
                elif action.kind=="toggle": c=replace(c,toggled=not c.toggled)
                elif action.kind=="move": c=replace(c,pointer_here=True)
                elif action.kind=="click":
                    c=replace(c,toggled=not c.toggled,pointer_here=True) if c.role=="checkbox" else replace(c,selected=True,pointer_here=True)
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
        for bad in (replace(b.scope,ttl_seconds="bad"),replace(b.scope,max_actions=99),replace(b.scope,allowed_ops=("arbitrary-click",))):
            with self.subTest(bad=bad),self.assertRaises(Rejected): validate_scope(bad,c.now)


class ScopedCapabilitiesTests(unittest.TestCase):
    def make_broker(self, *, ops=("focus", "toggle", "move", "select", "click"), control_ids=None,
                    approval=None, guard=lambda:True, goal=None):
        clock=Clock()
        t=TestNative(clock)
        t.controls=(
            AgentControl(SID,"document","Read area",(0,0,200,90),("focus",),focused=False),
            AgentControl(TID,"checkbox","Display option",(1,1,30,12),("toggle","click"),toggled=False,pointer_here=False),
            AgentControl(EID,"list-item","Local category",(1,15,50,28),("select","click"),selected=False,pointer_here=False),
            AgentControl(BID,"button","Action surface",(110,0,150,20),("move",),pointer_here=False),
        )
        scope=AgentSession(t.identity,"Inspect the selected app",3,clock(),allowed_ops=ops,
                           allowed_control_ids=control_ids,goal=goal)
        return PolicyBroker(scope,t,guard_ok=guard,clock=clock,approval=approval),t,clock

    def test_configurable_budget_not_legacy_hard_limit(self):
        b,t,c=setup()
        self.assertEqual((b.scope.max_actions,b.scope.ttl_seconds),(DEFAULT_ACTIONS,DEFAULT_TTL))
        scope=replace(b.scope,max_actions=12,ttl_seconds=300,authorized_at=c())
        b=PolicyBroker(scope,t,guard_ok=lambda:True,clock=c)
        frame=b.observe()
        # Eleven verified semantic state changes, not merely validation of a
        # larger integer. Old max-eight and max-32 observations would fail.
        for n in range(11):
            c.now+=11 if n==8 else 15
            # Refresh at current time before each action to avoid stale frame.
            frame=b.observe()
            r=b.step(NextAction("scroll",SID,"down" if n%2==0 else "up",1,"scroll_changed"),frame)
            self.assertTrue(r.verified)
        self.assertEqual(r.action_count,11)
        self.assertGreater(c()-scope.authorized_at,120)
        self.assertEqual(len(t.executed),11)
        for scope in (replace(scope,max_actions=MAX_ACTIONS+1),replace(scope,ttl_seconds=MAX_TTL+1),
                      replace(scope,max_actions=True),replace(scope,ttl_seconds=True)):
            with self.assertRaises(Rejected):validate_scope(scope,c())

    def test_per_control_grant_intersection_and_focus_receipt(self):
        b,t,_=self.make_broker(ops=("focus","toggle"),control_ids=(SID,),
                               goal=GoalCheck(SID,"focused",True))
        f=b.observe()
        self.assertEqual(permitted_actions(b.scope,f),{SID:("focus",)})
        r=b.step(NextAction("focus",SID,expected="focused"),f)
        self.assertTrue(r.verified and r.completed and r.observation.controls[0].focused)
        self.assertEqual(len(t.executed),1)
        b,t,_=self.make_broker(ops=("focus","toggle"),control_ids=(SID,),approval=lambda _:True)
        with self.assertRaises(Rejected):b.step(NextAction("toggle",TID,expected="toggled"),b.observe())
        self.assertEqual(t.executed,[])

    def test_effectful_controls_require_fresh_local_approval(self):
        for kind,cid,expected in (("toggle",TID,"toggled"),("select",EID,"selected"),("move",BID,"pointer_here"),("click",TID,"clicked_verified"),("click",EID,"clicked_verified")):
            with self.subTest(kind=kind):
                a=NextAction(kind,cid,expected=expected)
                for callback in (None,lambda _:False,lambda _:1):
                    b,t,_=self.make_broker(approval=callback)
                    with self.assertRaises(Rejected):b.step(a,b.observe())
                    self.assertEqual(t.executed,[])
                reviews=[]
                b,t,_=self.make_broker(approval=lambda request:reviews.append(request) or True)
                r=b.step(a,b.observe())
                self.assertTrue(r.verified)
                self.assertEqual(t.executed,[a])
                self.assertEqual(len(reviews),1)
                review=reviews[0]
                self.assertIs(type(review),ActionReview)
                self.assertEqual((review.identity,review.epoch,review.action,review.control.id),
                                 (t.identity,3,a,cid))
                self.assertEqual(review.observation_revision,review.observation.revision)
                self.assertEqual(review.observation.png,t.png)
                # The native dispatch used later, freshly captured state.
                self.assertNotEqual(r.observation.revision,review.observation_revision)

    def test_effectful_approval_revoked_by_stop_stale_pixels_or_control(self):
        for mode in ("stop","guard","pixels","control","expiry","identity"):
            with self.subTest(mode=mode):
                state=[True]
                def approve(_request):
                    if mode=="stop":b.stop()
                    elif mode=="guard":state[0]=False
                    elif mode=="pixels":
                        changed=BytesIO();Image.new("RGB",(200,100),"blue").save(changed,format="PNG")
                        t.png=changed.getvalue()  # same semantic digest, different actual pixels
                    elif mode=="control":t.controls=(t.controls[0],replace(t.controls[1],name="Different"),*t.controls[2:])
                    elif mode=="expiry":c.now+=MAX_APPROVAL_AGE+1
                    elif mode=="identity":t.identity=replace(t.identity,creation_time=t.identity.creation_time+1)
                    return True
                b,t,c=self.make_broker(approval=approve,guard=lambda:state[0])
                with self.assertRaises(Rejected):b.step(NextAction("toggle",TID,expected="toggled"),b.observe())
                self.assertEqual(t.executed,[])
                self.assertTrue(b.cancel.is_set())

    def test_human_review_age_is_separate_from_fresh_dispatch_age(self):
        def approve(request):
            c.now+=20  # longer than native frame age, within local review age
            with self.assertRaises(Rejected):validate_observation(request.observation,b.scope,c())
            return True
        b,t,c=self.make_broker(approval=approve)
        observed_times=[]
        def execute(target,action,cancel):
            observed_times.append(c())
            target.controls=(target.controls[0],replace(target.controls[1],toggled=True),*target.controls[2:])
        t.on_execute=execute
        r=b.step(NextAction("toggle",TID,expected="toggled"),b.observe())
        self.assertTrue(r.verified)
        self.assertEqual(observed_times,[120.])
        self.assertEqual(r.observation.captured_at,120.)

    def test_verified_states_not_just_changed_digest(self):
        for kind,cid,expected in (("focus",SID,"focused"),("toggle",TID,"toggled"),("move",BID,"pointer_here")):
            b,t,_=self.make_broker(approval=lambda _:True)
            # A different control changes but the proposed effect does not.
            t.on_execute=lambda t,a,c:setattr(t,"controls",(t.controls[0],t.controls[1],replace(t.controls[2],name="Changed"),t.controls[3]))
            with self.subTest(kind=kind),self.assertRaises(Rejected):b.step(NextAction(kind,cid,expected=expected),b.observe())
            self.assertEqual(len(t.executed),1)
            self.assertFalse(b.completed)

    def test_unknown_local_target_requires_every_action_review_scope(self):
        b,t,c=setup()
        t.requires_action_review=True
        scope=b.scope
        with self.assertRaises(Rejected):PolicyBroker(scope,t,guard_ok=lambda:True,clock=c)
        for value in (True,False,1,"true",None):
            if type(value) is bool:continue
            with self.subTest(value=value),self.assertRaises(Rejected):validate_scope(replace(scope,review_all_actions=value),c())
        reviewed=replace(scope,review_all_actions=True)
        b=PolicyBroker(reviewed,t,guard_ok=lambda:True,clock=c)
        with self.assertRaises(Rejected):b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
        self.assertEqual(t.executed,[])
        approvals=[]
        b=PolicyBroker(reviewed,t,guard_ok=lambda:True,clock=c,approval=lambda request:approvals.append(request) or True)
        r=b.step(NextAction("scroll",SID,"down",1,"scroll_changed"),b.observe())
        self.assertTrue(r.verified)
        self.assertEqual(len(approvals),1)
        # A mutable target flag cannot silently downgrade the review gate.
        t.requires_action_review=False
        with self.assertRaises(Rejected):b.step(NextAction("expand",EID,expected="expanded"),r.observation)
        self.assertEqual(len(t.executed),1)

    def test_click_requires_stateful_control_exact_effect_not_pointer_motion(self):
        for action in (NextAction("click",BID,expected="clicked_verified"),
                       NextAction("click",TID,expected="pointer_here")):
            b,t,c=self.make_broker(approval=lambda _:True)
            with self.subTest(action=action),self.assertRaises(Rejected):b.step(action,b.observe())
            self.assertEqual(t.executed,[])
        b,t,c=self.make_broker(approval=lambda _:True)
        t.on_execute=lambda t,a,c:setattr(t,"controls",(t.controls[0],replace(t.controls[1],pointer_here=True),*t.controls[2:]))
        # Pointer arrived, intended checkbox state did not change. This does
        # not prove successful click; broker stops instead of claiming it.
        with self.assertRaises(Rejected):b.step(NextAction("click",TID,expected="clicked_verified"),b.observe())
        self.assertFalse(b.completed)
        self.assertEqual(len(t.executed),1)
        b,t,c=self.make_broker(approval=lambda _:True)
        t.controls=(t.controls[0],t.controls[1],replace(t.controls[2],selected=True),t.controls[3])
        self.assertNotIn("click",permitted_actions(b.scope,b.observe()).get(EID,()))

    def test_wait_observes_real_state_change_without_native_dispatch(self):
        b,t,c=setup(allowed_ops=("wait",),goal=GoalCheck(EID,"expanded",True))
        frame=b.observe()
        self.assertEqual(permitted_actions(b.scope,frame),{SID:("wait",),TID:("wait",),EID:("wait",),BID:("wait",)})
        def update(target):
            # State change happens after broker's fresh pre-action observation.
            if target.rev==3:target.controls=(*target.controls[:2],replace(target.controls[2],expanded=True),target.controls[3])
        t.before_observe=update
        r=b.step(NextAction("wait",EID,expected="state_changed"),frame)
        self.assertTrue(r.verified and r.completed)
        self.assertFalse(r.native_dispatched)
        self.assertEqual(t.executed,[])
        self.assertEqual(r.action_count,1)

    def test_wait_timeout_and_stop_never_claim_effect_or_dispatch(self):
        b,t,c=setup(allowed_ops=("wait",))
        frame=b.observe()
        # Name-only and cursor changes do not establish the requested state change.
        def changed_only_label(target):
            if target.rev>=3:target.controls=(*target.controls[:2],replace(target.controls[2],name="changed label",pointer_here=True),target.controls[3])
        t.before_observe=changed_only_label
        r=b.step(NextAction("wait",EID,expected="state_changed"),frame)
        self.assertFalse(r.verified or r.completed or r.native_dispatched)
        self.assertTrue(r.needs_review)
        self.assertEqual(t.executed,[])
        b,t,c=setup(allowed_ops=("wait",))
        frame=b.observe()
        t.before_observe=lambda target:b.stop() if target.rev>=3 else None
        with self.assertRaises(Rejected):b.step(NextAction("wait",EID,expected="state_changed"),frame)
        self.assertTrue(b.cancel.is_set())
        self.assertEqual(t.executed,[])

    def test_bad_capability_metadata_and_control_scope_rejected(self):
        b,t,c=self.make_broker()
        f=t.observe()
        for bad_control in (replace(f.controls[0],focused=1),replace(f.controls[0],focused=None),
                            replace(f.controls[1],toggled=None),replace(f.controls[3],pointer_here="true"),
                            replace(f.controls[3],pointer_here=None)):
            controls=tuple(bad_control if x.id==bad_control.id else x for x in f.controls)
            with self.subTest(bad_control=bad_control),self.assertRaises(Rejected):validate_observation(replace(f,controls=controls),b.scope,c())
        for ids in ((),(SID,SID),("invented",),[SID],(3,)):
            with self.subTest(ids=ids),self.assertRaises(Rejected):validate_scope(replace(b.scope,allowed_control_ids=ids),c())


class ExactTabFocusTests(unittest.TestCase):
    def setup_tab(self,*,approval=None,control_ids=(SID,TID,EID),review_all=False):
        clock=Clock();target=TestNative(clock)
        target.controls=(
            AgentControl(SID,"checkbox","Source",(0,0,30,12),("focus",),focused=True,toggled=False),
            AgentControl(TID,"radio-button","Forward",(1,20,30,32),("focus","tab_focus"),selected=False,
                         focused=False,tab_forward_from=SID),
            AgentControl(EID,"tab-item","Backward",(1,40,30,52),("focus","tab_focus"),selected=False,
                         focused=False,tab_backward_from=SID),
            AgentControl(BID,"button","Unrelated",(110,0,150,20),(),focused=False),
        )
        scope=AgentSession(target.identity,"Move keyboard focus only",7,clock(),allowed_ops=("tab_focus",),
                           allowed_control_ids=control_ids,review_all_actions=review_all)
        return PolicyBroker(scope,target,guard_ok=lambda:True,clock=clock,approval=approval),target,clock

    @staticmethod
    def apply_exact_focus(target,action,_cancel):
        # Simulated native boundary: exact source loses focus, destination
        # gains it; traversal metadata is recomputed for the new source.
        out=[]
        for c in target.controls:
            if c.id==SID:
                c=replace(c,focused=False,capabilities=("focus","tab_focus"),
                          tab_forward_from=action.control_id,tab_backward_from=None)
            elif c.id==action.control_id:
                c=replace(c,focused=True,capabilities=("focus",),tab_forward_from=None,tab_backward_from=None)
            elif c.role in {"radio-button","tab-item"}:
                c=replace(c,capabilities=("focus",),tab_forward_from=None,tab_backward_from=None)
            out.append(c)
        target.controls=tuple(out)

    def test_forward_backward_exact_source_destination_review_and_verified_focus(self):
        for direction,dest in (("forward",TID),("backward",EID)):
            reviews=[]
            b,t,_=self.setup_tab(approval=lambda review:reviews.append(review) or True)
            t.on_execute=self.apply_exact_focus
            f=b.observe()
            self.assertEqual(permitted_actions(b.scope,f),{TID:("tab_focus",),EID:("tab_focus",)})
            action=NextAction("tab_focus",dest,direction,1,"tab_focused")
            receipt=b.step(action,f)
            self.assertTrue(receipt.verified and receipt.native_dispatched)
            self.assertEqual(t.executed,[action])
            self.assertEqual(len(reviews),1)
            review=reviews[0]
            self.assertEqual(review.control.id,dest)
            self.assertEqual(getattr(review.control,"tab_"+direction+"_from"),SID)
            self.assertEqual(review.action,action)
            self.assertEqual(tuple(c.id for c in receipt.observation.controls if c.focused is True),(dest,))
            self.assertFalse(receipt.completed)  # no independent final objective supplied

    def test_unreviewed_wrong_direction_and_ungranted_source_destination_rejected(self):
        for mode in ("no-approval","declined","wrong-direction","no-source-grant","no-target-grant","unknown-mode","unknown-role","arbitrary-key"):
            with self.subTest(mode=mode):
                kwargs={"approval":lambda _:True}
                if mode=="no-approval":kwargs["approval"]=None
                if mode=="declined":kwargs["approval"]=lambda _:False
                if mode=="no-source-grant":kwargs["control_ids"]=(TID,EID)
                if mode=="no-target-grant":kwargs["control_ids"]=(SID,EID)
                if mode=="unknown-mode":kwargs["review_all"]=True
                b,t,_=self.setup_tab(**kwargs)
                action=NextAction("tab_focus",BID if mode=="unknown-role" else TID,
                                  "backward" if mode=="wrong-direction" else "alt-tab" if mode=="arbitrary-key" else "forward",1,"tab_focused")
                with self.assertRaises(Rejected):b.step(action,b.observe())
                self.assertEqual(t.executed,[])

    def test_tab_metadata_rejects_forged_missing_unsafe_or_ambiguous_focus(self):
        for mode in ("missing-source","other-source","same-control","ambiguous-focus","unsafe-source","focused-dest","no-capability","no-direction","malformed-source"):
            with self.subTest(mode=mode):
                b,t,c=self.setup_tab()
                f=t.observe();controls=list(f.controls)
                if mode=="missing-source": controls[1]=replace(controls[1],tab_forward_from="ui-"+"e"*24)
                elif mode=="other-source": controls[1]=replace(controls[1],tab_forward_from=EID)
                elif mode=="same-control": controls[1]=replace(controls[1],tab_forward_from=TID)
                elif mode=="ambiguous-focus": controls[3]=replace(controls[3],focused=True)
                elif mode=="unsafe-source": controls[0]=replace(controls[0],role="button",toggled=None)
                elif mode=="focused-dest": controls[1]=replace(controls[1],focused=True)
                elif mode=="no-capability": controls[1]=replace(controls[1],capabilities=("focus",))
                elif mode=="no-direction": controls[1]=replace(controls[1],tab_forward_from=None)
                else: controls[1]=replace(controls[1],tab_forward_from=123)
                with self.assertRaises(Rejected):validate_observation(replace(f,controls=tuple(controls)),b.scope,c())

    def test_conflicting_native_destinations_same_source_direction_rejected_before_dispatch(self):
        for direction in ("forward","backward"):
            with self.subTest(direction=direction):
                reviews=[]
                b,t,c=self.setup_tab(approval=lambda r:reviews.append(r) or True)
                t.controls=tuple(replace(control,tab_forward_from=SID if direction=="forward" else None,
                    tab_backward_from=SID if direction=="backward" else None)
                    if control.id in (TID,EID) else control for control in t.controls)
                with self.assertRaisesRegex(Rejected,"ambiguous"):
                    validate_observation(t.observe(),b.scope,c())
                with self.assertRaises(Rejected):
                    b.step(NextAction("tab_focus",TID,direction,1,"tab_focused"),t.observe())
                self.assertEqual(t.executed,[])
                self.assertEqual(reviews,[])

    def test_tab_review_fresh_source_changed_or_stop_never_dispatch(self):
        for mode in ("stop","source-changed"):
            def review(_request):
                if mode=="stop":b.stop()
                else:
                    # A different safe source now has focus. The old action
                    # cannot be repurposed for it even if destination is same.
                    t.controls=(replace(t.controls[0],focused=False),
                                replace(t.controls[1],tab_forward_from=EID),
                                replace(t.controls[2],focused=True,capabilities=("focus",),tab_backward_from=None),
                                t.controls[3])
                return True
            b,t,_=self.setup_tab(approval=review)
            with self.subTest(mode=mode),self.assertRaises(Rejected):
                b.step(NextAction("tab_focus",TID,"forward",1,"tab_focused"),b.observe())
            self.assertEqual(t.executed,[])

    def test_tab_postcondition_rejects_nonfocus_changes_or_ambiguous_focus(self):
        for mode in ("selected","toggled","pointer","geometry","name","dropped-control","other-focus","source-still-focused","wrong-destination"):
            b,t,_=self.setup_tab(approval=lambda _:True)
            def effect(target,action,cancel):
                self.apply_exact_focus(target,action,cancel)
                controls=list(target.controls)
                if mode=="selected":controls[1]=replace(controls[1],selected=True)
                elif mode=="toggled":controls[0]=replace(controls[0],toggled=True)
                elif mode=="pointer":controls[1]=replace(controls[1],pointer_here=True)
                elif mode=="geometry":controls[1]=replace(controls[1],bounds=(1,21,30,33))
                elif mode=="name":controls[1]=replace(controls[1],name="Unexpected")
                elif mode=="dropped-control":controls.pop()
                elif mode=="other-focus":controls[3]=replace(controls[3],focused=True)
                elif mode=="source-still-focused":controls[0]=replace(controls[0],focused=True,
                                                                capabilities=("focus",),tab_forward_from=None)
                else:
                    controls[0]=replace(controls[0],capabilities=("focus",),tab_forward_from=None)
                    controls[1]=replace(controls[1],focused=False)
                    controls[2]=replace(controls[2],focused=True)
                target.controls=tuple(controls)
            t.on_execute=effect
            with self.subTest(mode=mode),self.assertRaises(Rejected):
                b.step(NextAction("tab_focus",TID,"forward",1,"tab_focused"),b.observe())
            self.assertEqual(len(t.executed),1)  # may have dispatched; never report verified
            self.assertFalse(b.completed)


if __name__=="__main__":unittest.main()
