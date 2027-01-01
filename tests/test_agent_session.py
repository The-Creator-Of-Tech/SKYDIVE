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

    def test_combo_and_menu_expansion_mandatory_review_and_actual_effect(self):
        for role in ("combobox","menu-item"):
            for callback in (None,lambda _:False,lambda _:True):
                clock=Clock(); target=TestNative(clock)
                target.controls=(replace(target.controls[2],role=role),)
                scope=AgentSession(IDENTITY,"Open exact menu",1,clock(),allowed_ops=("expand","collapse"))
                broker=PolicyBroker(scope,target,guard_ok=lambda:True,clock=clock,approval=callback)
                action=NextAction("expand",EID,expected="expanded")
                current=broker.observe()
                self.assertEqual(permitted_actions(scope,current),{EID:("expand",)})
                if callback is not None and callback(None):
                    r=broker.step(action,current)
                    self.assertTrue(r.verified)
                    self.assertEqual(target.executed,[action])
                    self.assertEqual(permitted_actions(scope,r.observation),{EID:("collapse",)})
                else:
                    with self.assertRaises(Rejected):
                        broker.step(action,current)
                    self.assertEqual(target.executed,[])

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


if __name__=="__main__":unittest.main()
