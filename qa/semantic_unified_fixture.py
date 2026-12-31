"""Independent selected-window sequence fixture QA. All app/provider/file boundaries synthetic."""
import json,hashlib,os,sys,threading,time,unittest
from pathlib import Path
from dataclasses import replace
from functools import partial
from io import BytesIO
from unittest.mock import Mock,patch
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from skydive_assist import semantic_intent as s
from skydive_assist.control_session import ControlSession,SelectedTargetGrant,UnifiedSessionAuthority,selected_sequence_kinds
from skydive_assist.control_runner import ControlRunner,ControlResult
from skydive_assist.control_structural_pair import StructuralControlPairRunner
from skydive_assist.unified_control_runner import UnifiedControlRunner
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist.retained_comparison import compare_retained
from skydive_assist.session import Rejected
from skydive_assist.workspace_output import WorkspaceEvidence
from tests.test_control_structural import NativeBoundary
DIGEST="6fcd62c21a15969770ba2ebdeba5a2a0e4e79fffd5c99aaafb1b6fea8bbe0a07"
def corpus():
 rows=json.loads((ROOT/"qa/semantic_unified_v1.json").read_text(encoding="utf-8"))
 assert len(rows)==19 and hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()==DIGEST
 return {r[0]:r for r in rows}
def step(kind,argument=""):return dict(kind=kind,argument=argument,count=0,compare=False,criteria=[])
def envelope(steps=None,status=None,draft=None):
 obj=dict(status=status or ("ready" if steps else "unsupported"),goal="Independent fixture proposal",steps=steps or [],
          clarification="" if steps else "Not an exact supported reviewed-window sequence.")
 if draft is not None:obj["draft"]=draft
 return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj,ensure_ascii=False)}]}}]}
def missing_draft():
 return dict(topic="reviewed window report",constraints=[],criteria=[],output_requested=True,missing=["filename"],base_revision=0,mode="start")
SUM=step("summarize")
READY={
 "W01":([SUM,step("switch_reviewed","pinned window 3"),SUM,step("save_combined","review notes.txt")],"pinned window 1",False,4),
 "W02":([step("switch_reviewed","pinned window 2"),SUM,step("switch_reviewed","pinned window 1"),SUM,step("compare_retained")],"pinned window 1",False,4),
 "W03":([step("switch_reviewed","pinned window 3"),SUM,step("switch_reviewed","pinned window 2"),SUM,step("save_combined")],"pinned window 1",True,4),
 "W06":([SUM,step("switch_reviewed","pinned window"),SUM,step("compare_retained"),step("save_combined")],"current window",True,2),
 "W07":([SUM,step("switch_reviewed","pinned window 2"),SUM],"pinned window 1",False,4),
}
class Env:
 root=r"C:\Users\Fixture\LOCAL ONLY selected QA"
 def __init__(self,*,unified=False,n=4,compare=True,summary_aliases=None,max_actions=30):
  self.aliases=("pinned window","current window") if n==2 else tuple(f"pinned window {i}" for i in range(1,n))+("current window",)
  self.cancel=threading.Event();self.voice=[True];self.rev=0;self.runtime=False
  self.backend=Mock(root_path=self.root,_chain=[(123,(7,42),self.root)]);self.backend.check.return_value=True
  self.backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),hashlib.sha256(text.encode()).hexdigest())
  with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=self.backend):self.output=DirectSummaryOutput(self.root,confirmed=True)
  self.targets={};entries=[];self.focused=100+n;self.requests=[];self.switches=[];self.captures=[];self.compares=[];self.fault=None
  for i,alias in enumerate(self.aliases,1):
   t=NativeBoundary(time.monotonic)
   exe,klass=(("notepad.exe","Notepad") if i==1 or i==n else ("mspaint.exe","MSPaintApp") if i==2 else ("calc.exe","CalcFrame"))
   t.identity=replace(t.identity,hwnd=100+i,pid=200+i,executable="C:\\Windows\\System32\\"+exe,window_class=klass)
   t._foreground=lambda:self.focused;t._window=lambda t=t:t.identity.hwnd
   image=BytesIO();Image.new("RGB",(200,100),(i*31,i*41,i*51)).save(image,format="PNG");t.png=image.getvalue();frame=t.observe()
   orig=t.observe
   def observe(t=t,orig=orig,a=alias):
    if self.runtime:
     assert self.focused==t.identity.hwnd,f"inactive capture {a}"
     self.captures.append(a)
    return orig()
   t.observe=observe;self.targets[alias]=t;entries.append((alias,t,frame))
  self.authority=UnifiedSessionAuthority(authorized=True,max_actions=max_actions,max_commands=20) if unified else None
  opts=dict(authority=self.authority,lane="selected") if unified else {}
  self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
    selected_targets=tuple(SelectedTargetGrant(a,t.identity,f.state_digest,hashlib.sha256(f.png).hexdigest()) for a,t,f in entries),
    active_selected_alias="current window",selected_structural_direct_save=True,selected_summary_aliases=summary_aliases or self.aliases,
    output_folder=self.output.root,workspace_identity=self.output.identity_key,max_actions=max_actions,max_commands=20,allow_retained_comparison=compare,**opts)
  def switch(old,new,cancel,guard):
   assert guard() and not cancel.is_set() and self.focused==old.identity.hwnd
   self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focused=new.identity.hwnd;return True
  def explain(frame,objective,**opts):
   assert opts["guard_ok"]() and opts["remote_consent"] and frame.identity.hwnd==self.focused and objective=="Summarize this screen"
   self.requests.append((frame.identity.hwnd,objective));return SemanticExplanation(f"Independent fixture summary HWND {frame.identity.hwnd} • अभ्यास",None)
  def transport(url,payload,key):
   body=json.loads(payload["contents"][0]["parts"][0]["text"])
   assert set(body)=={"sources","request"} and all(set(src)=={"id","text"} for src in body["sources"])
   assert self.root not in repr(body) and self.output.identity_key not in repr(body)
   self.compares.append(body);aliases=[src["id"] for src in body["sources"]]
   if self.fault=="wrong_order":aliases.reverse()
   if self.fault=="revoke_compare":self.owner.revoke_command()
   return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(dict(aliases=aliases,comparison="Synthetic comparison across exact snapshots.",uncertainty="Historical observations only."))}]}}]}
  self.patch=patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary);self.patch.start()
  pins=tuple((t,f) for _,t,f in entries[:-1]);cur=(entries[-1][1],entries[-1][2])
  self.pair=StructuralControlPairRunner(self.scope,pins[0],cur,additional_pins=pins[1:],switch_foreground=switch,
    direct_output=self.output,explainer=explain,comparator=partial(compare_retained,transport=transport),planner=lambda *_a,**_kw:(_ for _ in ()).throw(AssertionError("No structural planner")))
  self.owner=self.scope;self.runner=self.pair;self.browser_runner=None
  if unified:
   browser_scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,
     authority=self.authority,lane="browser",max_actions=max_actions,max_commands=20)
   self.browser_runner=ControlRunner(browser_scope,switch_foreground=switch,planner=lambda *_a,**_kw:(_ for _ in ()).throw(AssertionError("Inactive browser planner")))
   self.authority.arm(initial_lane="selected")
   self.runner=UnifiedControlRunner(self.authority,self.browser_runner,self.pair,switch_foreground=switch);self.owner=self.authority
  self.runtime=True
 def close(self):
  try:self.runner.close()
  finally:self.patch.stop()
 def turn(self,canonical):
  self.rev+=1;c=self.owner.begin_command(canonical,self.rev,self.rev,voice_current=lambda:True)
  try:return self.runner.run(c,self.cancel,foreground=lambda *_:(_ for _ in ()).throw(AssertionError("arbitrary focus")),guard_ok=lambda:True,bind_broker=lambda _:(_ for _ in ()).throw(AssertionError("input/editor")),emit=lambda *_:None)
  finally:self.owner.revoke_command()
 def preswitch(self,alias):
  if alias!=self.scope.active_selected_alias:self.turn("Switch to "+alias)
  self.switches.clear();self.captures.clear();self.requests.clear()
 def propose(self,utterance,steps=None,status=None,draft=None,context=()):
  caps=s.capabilities_for(self.owner);calls=[]
  def transport(url,payload,key):
   body=json.loads(payload["contents"][0]["parts"][0]["text"])
   assert body["utterance"]==utterance and body["selected_active"]==caps.selected_active
   assert body["selected_sequence"]==[{"alias":a,"app":name} for a,name in caps.selected_sequence]
   assert self.root not in repr(body) and self.output.identity_key not in repr(body)
   assert not any(k in body for k in ("native_ids","frames","screen","source_text","window_title"))
   calls.append(body);return envelope(steps,status,draft)
  try:return s.propose_semantic_intent(utterance,caps,context=context,remote_consent=True,guard_ok=lambda:True,transport=transport),caps,calls
  except Rejected:return None,caps,calls
 def run(self,commands,*,emit=lambda *_:None):
  self.rev+=1;permit=self.owner.begin_reviewed_sequence(commands,self.rev,self.rev,voice_current=lambda:self.voice[0]);self.permit=permit
  return self.runner.run(permit,self.cancel,foreground=lambda *_:(_ for _ in ()).throw(AssertionError("arbitrary focus")),guard_ok=lambda:True,
    bind_broker=lambda _:(_ for _ in ()).throw(AssertionError("input/editor")),emit=emit)

def run_corpus():
 counts={};details=[]
 for cid,row in corpus().items():
  spec=READY.get(cid);e=Env(n=spec[3] if spec else 4)
  try:
   if spec:e.preswitch(spec[1])
   before=(e.owner.remaining_commands,e.owner.remaining_actions)
   plan,caps,calls=e.propose(row[2],spec[0] if spec else None,"needs_filename" if spec and spec[2] else None,missing_draft() if spec and spec[2] else None)
   canonical=s.canonical_sequence(plan,caps) if plan else None
   if spec and spec[2] and plan:
    assert canonical is None
    filled=s.local_filename_plan(plan,caps,e.owner,exists=lambda p:p.endswith("Combined summary.txt"))
    canonical=s.canonical_sequence(filled,caps) if filled else None
   assert (e.owner.remaining_commands,e.owner.remaining_actions)==before and e.scope._command is None and not e.requests
   label="fixture_ready_sequence" if spec and canonical else "clarification_required" if cid=="W06" and spec and canonical is None else "ready_reference_rejected" if spec else "fixture_unsupported" if plan and plan.status=="unsupported" else "private_preflight" if plan is None and not calls else "unexpected"
   counts[label]=counts.get(label,0)+1;details.append((cid,row[1],label,canonical))
  finally:e.close()
 return dict(mode="synthetic fixture adapter only",digest=DIGEST,counts=counts,details=details)

class QA(unittest.TestCase):
 def env(self,**kw):
  e=Env(**kw);self.addCleanup(e.close);return e
 def prepare(self,cid,unified=False):
  spec=READY[cid];e=self.env(unified=unified,n=spec[3]);e.preswitch(spec[1]);before=(e.owner.remaining_commands,e.owner.remaining_actions)
  plan,caps,calls=e.propose(corpus()[cid][2],spec[0],"needs_filename" if spec[2] else None,missing_draft() if spec[2] else None)
  if cid=="W06":
   # The frozen ambiguous phrase "saved document" is not explicit new
   # file authority. Keep the rejected reference and simulate clarification.
   self.assertIsNone(plan)
   plan,caps,calls=e.propose("Yes, save a new combined report and include the comparison.",spec[0],"needs_filename",missing_draft(),context=(corpus()[cid][2],))
  self.assertIsNotNone(plan,cid)
  if spec[2]:
   self.assertIsNone(s.canonical_sequence(plan,caps));plan=s.local_filename_plan(plan,caps,e.owner,exists=lambda p:p.endswith("Combined summary.txt"))
   self.assertIsNotNone(plan);self.assertNotIn("Combined summary 2.txt",repr(calls))
  commands=s.canonical_sequence(plan,caps);self.assertIsNotNone(commands)
  self.assertEqual((e.owner.remaining_commands,e.owner.remaining_actions),before);self.assertEqual(e.requests,[])
  return e,commands,before
 def execute(self,cid,unified=False):
  e,commands,before=self.prepare(cid,unified);result=e.run(commands)
  self.assertEqual((e.owner.remaining_commands,e.owner.remaining_actions),(before[0]-1,before[1]-len(commands)))
  self.assertFalse(e.scope.sequence_current(e.permit));old=(list(e.requests),list(e.switches),e.backend.create_text.call_count)
  with self.assertRaises(Rejected):e.runner.run(e.permit,e.cancel,foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
  self.assertEqual((e.requests,e.switches,e.backend.create_text.call_count),old)
  if unified:self.assertEqual(e.authority.active_lane,"selected");self.assertIsNone(e.browser_runner.browser)
  return e,result
 def test_W01_named_save_standalone_and_unified(self):
  for unified in (False,True):
   with self.subTest(unified=unified):
    e,r=self.execute("W01",unified);self.assertTrue(r.saved)
    self.assertEqual(e.requests,[(101,"Summarize this screen"),(103,"Summarize this screen")]);self.assertEqual(e.switches,[(101,103)])
    self.assertEqual(e.compares,[]);parts,body=e.backend.create_text.call_args.args
    self.assertEqual(parts,("review notes.txt",));self.assertIn("Pinned window 1",body);self.assertIn("Pinned window 3",body)
    self.assertNotIn("HWND 102",body);self.assertNotIn("HWND 104",body);self.assertIn("Inactive windows were not recaptured",body)
 def test_W02_compare_only_and_W07_summary_only(self):
  e,r=self.execute("W02",True);self.assertFalse(r.saved);e.backend.create_text.assert_not_called()
  self.assertEqual(e.requests,[(102,"Summarize this screen"),(101,"Summarize this screen")])
  self.assertEqual([src["id"] for src in e.compares[0]["sources"]],["pinned window 1","pinned window 2"]);self.assertIn("Synthetic comparison",r.summary)
  e,r=self.execute("W07");self.assertFalse(r.saved);e.backend.create_text.assert_not_called()
  for text in ("pinned window 1","pinned window 2","HWND 101","HWND 102"):self.assertIn(text,r.summary)
 def test_W03_default_and_W06_comparison_export(self):
  e,r=self.execute("W03",True);self.assertTrue(r.saved);self.assertEqual(e.backend.create_text.call_args.args[0],("Combined summary 2.txt",))
  self.assertEqual(e.requests,[(103,"Summarize this screen"),(102,"Summarize this screen")])
  e,r=self.execute("W06");self.assertTrue(r.saved);body=e.backend.create_text.call_args.args[1]
  for text in ("Synthetic comparison across exact snapshots.","Historical observations only.","Model comparison","not independently fact-verified"):self.assertIn(text,body)
 def test_four_source_bounded_and_no_inherited_summary(self):
  e=self.env(unified=True);e.turn("Summarize this screen");self.assertTrue(e.scope.summary_text);e.requests.clear()
  before=(e.owner.remaining_commands,e.owner.remaining_actions)
  cmds=("Switch to pinned window 3","Summarize this screen","Switch to pinned window 2","Summarize this screen","Switch to pinned window 1","Summarize this screen","Compare retained summaries","Save combined retained summaries directly as recent.txt")
  r=e.run(cmds);self.assertTrue(r.saved);self.assertEqual([x[0] for x in e.requests],[103,102,101])
  self.assertNotIn("HWND 104",e.backend.create_text.call_args.args[1]);self.assertEqual((e.owner.remaining_commands,e.owner.remaining_actions),(before[0]-1,before[1]-len(cmds)))
  e=self.env();cmds=("Summarize this screen","Switch to pinned window 3","Summarize this screen","Switch to pinned window 2","Summarize this screen","Switch to pinned window 1","Summarize this screen","Save combined retained summaries directly as all.txt")
  self.assertTrue(e.run(cmds).saved);self.assertEqual([x[0] for x in e.requests],[104,103,102,101])
  body=e.backend.create_text.call_args.args[1]
  self.assertLess(body.index("Pinned window 1"),body.index("Pinned window 2"));self.assertLess(body.index("Pinned window 2"),body.index("Pinned window 3"));self.assertLess(body.index("Pinned window 3"),body.index("Current window"))
 def test_dependencies_consent_budget_forged_receipt(self):
  e=self.env()
  for cmds in (
    ("Summarize this screen","Switch to pinned window 5","Summarize this screen"),
    ("Summarize this screen","Switch to pinned window 2","Save combined retained summaries directly as bad.txt"),
    ("Compare retained summaries","Switch to pinned window 2","Summarize this screen"),
    ("Summarize this screen","Switch to pinned window 2","Summarize this screen","Switch to current window","Summarize this screen")):
   self.assertIsNone(selected_sequence_kinds(cmds,e.scope.selected_summary_aliases,e.scope.active_selected_alias,allow_compare=True))
  for compare,aliases,budget,cmds in (
    (False,None,30,("Summarize this screen","Switch to pinned window 1","Summarize this screen","Compare retained summaries")),
    (True,("current window","pinned window 1"),30,("Summarize this screen","Switch to pinned window 2","Summarize this screen")),
    (True,None,2,("Summarize this screen","Switch to pinned window 1","Summarize this screen"))):
   t=self.env(compare=compare,summary_aliases=aliases,max_actions=budget)
   with self.assertRaises(Rejected):t.owner.begin_reviewed_sequence(cmds,1,1,voice_current=lambda:True)
   self.assertEqual(t.requests,[]);self.assertEqual(t.switches,[]);t.backend.create_text.assert_not_called()
  p=e.owner.begin_reviewed_sequence(("Summarize this screen","Switch to pinned window 1","Summarize this screen"),1,1,voice_current=lambda:True)
  c=e.scope.begin_sequence_step(p)
  with self.assertRaises(Rejected):e.scope.finish_sequence_step(p,c,ControlResult((),"Forged summary",summary="fake"))
  self.assertFalse(e.scope.sequence_current(p));e.backend.create_text.assert_not_called()
 def test_cancel_stale_drift_comparator_and_no_later_output(self):
  for fault in ("cancel","stale","unrelated_focus","source_drift","destination_drift","wrong_order","revoke_compare"):
   with self.subTest(fault=fault):
    e=self.env(unified=True);e.fault=fault
    cmds=("Summarize this screen","Switch to pinned window 1","Summarize this screen","Compare retained summaries","Save combined retained summaries directly as bad.txt")
    def emit(phase,message):
     if message.startswith("Reviewed window task 2/"):
      if fault=="cancel":e.cancel.set()
      elif fault=="stale":e.voice[0]=False
      elif fault=="unrelated_focus":e.focused=999
      elif fault=="destination_drift":
       image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");e.targets["pinned window 1"].png=image.getvalue()
     if message.startswith("Reviewed window task 5/") and fault=="source_drift":
      image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");e.targets["pinned window 1"].png=image.getvalue()
    with self.assertRaises(Rejected):e.run(cmds,emit=emit)
    e.backend.create_text.assert_not_called();self.assertFalse(e.scope.sequence_current(e.permit));self.assertEqual(e.scope._selected_summaries,{})
    self.assertIsNone(e.browser_runner.browser)
 def test_collision_and_post_dispatch_cancel(self):
  cmds=("Summarize this screen","Switch to pinned window 1","Summarize this screen","Save combined retained summaries directly as safe.txt")
  e=self.env()
  with patch("os.path.lexists",return_value=True):
   with self.assertRaises(Rejected):e.run(cmds)
  self.assertEqual(e.requests,[]);self.assertEqual(e.switches,[]);e.backend.create_text.assert_not_called()
  e=self.env()
  def create(parts,text,**kwargs):
   e.cancel.set();return WorkspaceEvidence(parts,"text",len(text.encode()),hashlib.sha256(text.encode()).hexdigest())
  e.backend.create_text.side_effect=create
  with self.assertRaises(Rejected) as caught:e.run(cmds)
  self.assertIn("file may exist",str(caught.exception));self.assertEqual(e.backend.create_text.call_count,1);self.assertEqual(e.scope._selected_summaries,{})
 def test_semantic_alias_omissions_mixed_unsupported(self):
  e=self.env();base=[SUM,step("switch_reviewed","pinned window 2"),SUM]
  for text,steps in (
    ("Summarize current reviewed window and reviewed window 3.",base),
    ("Summarize current reviewed window and reviewed window 5.",base),
    ("Summarize these two reviewed windows and email the results.",base),
    ("Compare the current reviewed window and reviewed window 2, save as both.txt.",base+[step("save_combined","both.txt")]),
    ("Summarize current reviewed window and reviewed window 2, save as both.txt.",base),
    ("Summarize these two reviewed windows.",base+[step("compare_retained")]),
    ("Summarize these two reviewed windows and compare them.",[SUM,step("switch_reviewed","pinned window 5"),SUM,step("compare_retained")]),
    ("Summarize these three reviewed windows.",base),
    ("Summarize these two reviewed windows.",base+[step("save_combined","invented.txt")])):
   with self.subTest(text=text):self.assertIsNone(e.propose(text,steps)[0],text)
  self.assertEqual(e.requests,[]);e.backend.create_text.assert_not_called()

def main():
 with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-selected-qa"}):
  report=run_corpus();print(json.dumps(report,ensure_ascii=False,indent=2))
  result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(QA))
 return 0 if result.wasSuccessful() and report["counts"]=={"fixture_unsupported":14,"fixture_ready_sequence":4,"clarification_required":1} else 1
if __name__=="__main__":raise SystemExit(main())
