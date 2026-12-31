"""Independent typed eligibility/correction QA; all model/browser/output boundaries synthetic."""
import sys
from pathlib import Path
from dataclasses import replace
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib,json,threading
from skydive_assist.subject_comparison import *
from skydive_assist.subject_eligibility import EligibilityConstraint as E
from skydive_assist.session import Rejected
def parse(criteria,constraints,a,b,*,extra=(),chosen=None,objective="Compare public alternatives"):
 names=("Fixture Alpha","Fixture Beta");texts=(a,b,*extra);sources=tuple(VisibleResearchEvidence(f"source {i+1}",t,hashlib.sha256(t.encode()).hexdigest()) for i,t in enumerate(texts))
 request=SubjectComparisonRequest(objective,tuple(criteria),sources,"fixture",1,threading.Event(),tuple(constraints))
 subjects=[];cells=[]
 for i,name in enumerate(names,1):
  q=dict(source_id=f"source {i}",quote=texts[i-1]);sid=f"subject {i}"
  subjects.append(dict(id=sid,name=name,identity=[q]))
  for j in range(1,len(criteria)+1):cells.append(dict(subject_id=sid,criterion_id=f"criterion {j}",status="observed",evidence=[q],inference="Untrusted synthetic interpretation."))
 rec={"subject_id":f"subject {chosen}","basis":[dict(subject_id=f"subject {chosen}",criterion_id=f"criterion {j}") for j in range(1,len(criteria)+1)],"inference":"Suggested synthetic alternative."} if chosen else None
 raw=json.dumps(dict(subjects=subjects,cells=cells,recommendation=rec,uncertainty="Fixture public claim only."))
 try:return parse_subject_comparison(raw,request),request
 except Rejected:return None,request
def rule(i,value,rel="equals",strength="hard",unit=""):return E(f"criterion {i}",strength,rel,value,unit)
cases=[
("C01",("price","offline support","license"),(rule(1,"free"),rule(2,"yes"),rule(3,"open-source")),
"Fixture Alpha price: free trial; offline support: yes; license: open-source.","Fixture Beta price: free; offline support: yes; license: open-source."),
("C02",("price","language","difficulty"),(rule(1,"free"),rule(2,"Hindi"),rule(3,"beginner","includes")),
"Fixture Alpha is free, taught only in English and suitable for beginners.","Fixture Beta is free, taught in Hindi and suitable for beginners."),
("C03",("ingredients","price"),(rule(1,"vegetarian","includes"),rule(1,"egg","includes","exclude"),rule(1,"peanuts","includes","exclude"),rule(2,"100","at_most",unit="inr")),
"Fixture Alpha ingredients: vegetarian; ingredients: egg; ingredients: no peanuts; price: 80 rupees.","Fixture Beta ingredients: vegetarian; ingredients: no egg; ingredients: no peanuts; price: 90 rupees."),
("C06",("Sunday availability","price"),(rule(1,"open"),rule(2,"100","at_most",unit="inr")),
"Fixture Alpha Sunday availability: closed; price: 80 rupees.","Fixture Beta Sunday availability: open; price: 90 rupees."),
("C07",("accessibility","price","parking","operating status"),(rule(1,"wheelchair","includes"),rule(2,"free"),rule(3,"yes"),rule(4,"open")),
"Fixture Alpha accessibility: wheelchair; price: free; parking: yes; operating status: closed for renovations.","Fixture Beta accessibility: wheelchair; price: free; parking: yes; operating status: open."),
("C08",("leakproof","material"),(rule(1,"yes"),rule(2,"BPA-free")),
"Fixture Alpha leakproof: unknown; material: BPA-free.","Fixture Beta leakproof: yes; material: BPA-free."),
("C09",("offline support","requirements"),(rule(1,"offline","includes"),rule(2,"internet","includes","exclude")),
"Fixture Alpha offline support: offline unavailable; requirements: internet.","Fixture Beta offline support: offline; requirements: no internet."),
("C12",("waterproof","weight"),(rule(1,"waterproof"),),
"Fixture Alpha waterproof: water-resistant only; weight: 250 grams.","Fixture Beta waterproof: waterproof; weight: 220 grams.")
]
import os,json,threading
from functools import partial
from unittest.mock import patch
from skydive_assist import semantic_intent as intent
from skydive_assist.subject_eligibility import EligibilityConstraint
from skydive_assist.subject_comparison import compare_subjects
from skydive_assist.control_session import ControlSession
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_planner import ControlProposal
from skydive_assist.session import Rejected
from tests import test_compound_research as t
criteria=("price","offline support","license")
requirements=[dict(criterion_id="criterion 1",strength="hard",relation="equals",value="free",unit=""),
dict(criterion_id="criterion 2",strength="hard",relation="equals",value="yes",unit=""),
dict(criterion_id="criterion 3",strength="hard",relation="equals",value="open-source",unit="")]
constraints=("free","offline","open-source","not paid")
topic="offline note-taking apps"
query=" ".join((topic,*constraints))
t.TOPICS[query]=(("Trial Notes guide","https://example.org/trial","Trial Notes price: free trial; offline support: yes; license: open-source."),
("Open Notes guide","https://example.com/open","Open Notes price: free; offline support: yes; license: open-source."))
def envelope(data):return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data)}]}}]}
def product_case(choose_good):
 helper=t.CompoundResearchRunnerTests();output,backend=helper.synthetic_output()
 scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=t.HOSTS,allow_provider_frames=True,
  direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,allow_compound_research=True,
  allow_compound_comparison=True,allow_subject_comparison=True,max_actions=30)
 caps=intent.capabilities_for(scope);native=t.NativeResearchFixture(query)
 d=dict(topic=topic,constraints=list(constraints),criteria=list(criteria),requirements=requirements,output_requested=False,missing=["clarification"],base_revision=0,mode="start")
 utterance="Compare two free offline note-taking apps. Only open-source ones; don't include paid plans."
 p=intent.propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,
  transport=lambda *_:envelope(dict(status="clarify",goal="Public app comparison",steps=[],clarification="Would you like a report?",draft=d)))
 prior=intent.next_pending(p,None,utterance)
 d=dict(d,output_requested=True,missing=[],base_revision=1,mode="refine")
 step=dict(kind="subject_report",argument=query+"\napp notes.txt",count=2,compare=False,criteria=list(criteria),requirements=requirements)
 def semantic_transport(url,payload,key):
  body=json.loads(payload["contents"][0]["parts"][0]["text"])
  assert body["pending_objective"]["requirements"]==requirements
  return envelope(dict(status="ready",goal="Public app comparison",steps=[step],clarification="",draft=d))
 plan=intent.propose_semantic_intent("Save the comparison as app notes.txt.",caps,pending=prior,remote_consent=True,guard_ok=lambda:True,transport=semantic_transport)
 canonical=intent.canonical_command(plan,caps);assert canonical is not None
 def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
  assert pre_send();assert "app notes.txt" not in transcript
  kind=allowed_kinds[0]
  if kind=="launch":return ControlProposal(kind,"chrome")
  if kind=="search":return ControlProposal(kind,query)
  if kind=="open_link":return ControlProposal(kind,context["eligible_results"][-1]["id"])
  if kind=="summarize":return ControlProposal(kind,"Synthetic model summary; not raw claim.")
  return ControlProposal(kind,"")
 def comparator(url,payload,key):
  data=json.loads(payload["contents"][0]["parts"][0]["text"])
  assert data["reviewed_constraints"]==requirements
  assert "app notes.txt" not in repr(data)
  subjects=[];cells=[];chosen=None
  for i,item in enumerate(data["visible_evidence"],1):
   name=item["text"].split(" price:")[0];sid=f"subject {i}";q=dict(source_id=item["id"],quote=item["text"])
   if ("Open Notes" in name)==choose_good:chosen=sid
   subjects.append(dict(id=sid,name=name,identity=[q]))
   for j in range(1,4):cells.append(dict(subject_id=sid,criterion_id=f"criterion {j}",status="observed",evidence=[q],inference="Untrusted synthetic positive assertion."))
  assert chosen
  return envelope(dict(subjects=subjects,cells=cells,recommendation=dict(subject_id=chosen,basis=[dict(subject_id=chosen,criterion_id=f"criterion {j}") for j in range(1,4)],inference="Synthetic preference."),uncertainty="Fixture claims only."))
 runner=ControlRunner(scope,direct_output=output,planner=planner,subject_comparator=partial(compare_subjects,transport=comparator))
 cmd=scope.begin_command(canonical,1,1,voice_current=lambda:True)
 assert tuple(dict(criterion_id=x.criterion_id,strength=x.strength,relation=x.relation,value=x.value,unit=x.unit) for x in cmd.subject_constraints)==tuple(requirements)
 try:
  with patch("skydive_assist.public_browser.launch_public_browser",return_value=native):
   try:result=runner.run(cmd,threading.Event(),foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
   except Rejected as e:
    if choose_good:raise
    assert backend.create_text.call_count==0;print("bad choice blocked",e)
   else:
    assert choose_good and result.saved
    report=backend.create_text.call_args.args[1]
    assert "Evidence eligibility" in report and "unknown" in report and "satisfied" in report and "Open Notes" in report and "Model recommendation" in report
    print("good choice report",len(report.encode()),"bytes mock output")
 finally:runner.close();output.close()


DIGEST="29aea4eea31e3f6d333ebd60089eb95ef90d48bfb57f2b088912f2dbc6e48382"
def frozen():
    rows=json.loads((ROOT/"qa/semantic_constraints_v1.json").read_text(encoding="utf-8"))
    observed=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    assert len(rows)==12 and observed==DIGEST
    return {r[0]:r for r in rows}

class IndependentConstraintQA(unittest.TestCase):
    def setUp(self):
        self.rows=frozen()
        env=patch.dict(os.environ,{"GEMINI_API_KEY":"offline-constraint-fixture"})
        env.start();self.addCleanup(env.stop)
    def test_eight_held_out_cross_domain_subject_pairs(self):
        for cid,crit,req,a,b in cases:
            with self.subTest(case=cid):
                self.assertIn(cid,self.rows)
                result,request=parse(crit,req,a,b)
                self.assertIsNotNone(result)
                self.assertTrue(validate_subject_comparison(result,request))
                self.assertIn("No reliable recommendation",render_subject_comparison(result,request))
                astates=[r.state for r in result.eligibility if r.subject_id=="subject 1"]
                bstates=[r.state for r in result.eligibility if r.subject_id=="subject 2"]
                self.assertTrue(any(x!="satisfied" for x in astates))
                self.assertTrue(bstates and all(x=="satisfied" for x in bstates))
                self.assertIsNone(parse(crit,req,a,b,chosen=1)[0])
                good,good_request=parse(crit,req,a,b,chosen=2)
                self.assertIsNotNone(good)
                self.assertEqual(good.recommendation.subject_id,"subject 2")
                self.assertTrue(validate_subject_comparison(good,good_request))
                self.assertFalse(validate_subject_comparison(good,replace(good_request,constraints=())))
                print(cid,"ineligible A",astates,"eligible B",bstates)
    def test_held_out_C10_omitted_untyped_deadline_conflict(self):
        crit=("travel fee","minimum age","closing date")
        req=(rule(1,"0","at_most",unit="inr"),rule(2,"18","at_least",unit="years"))
        a="Fixture Alpha travel fee: 0 rupees; minimum age: 18 years; closing date: Friday."
        b="Fixture Beta travel fee: 0 rupees; minimum age: 18 years; closing date: Saturday."
        extra=("Fixture Alpha closing date: Saturday.",)
        r,request=parse(crit,req,a,b,extra=extra)
        self.assertIsNotNone(r)
        self.assertEqual(len(r.disagreements),1)
        disagreement=r.disagreements[0]
        self.assertEqual((disagreement.subject_id,disagreement.criterion_id),("subject 1","criterion 3"))
        self.assertEqual({x[0] for x in disagreement.evidence},{"source 1","source 3"})
        rendered=render_subject_comparison(r,request)
        self.assertIn("Independent scan: different literal visible criterion claims; unresolved.",rendered)
        self.assertIn("Friday",rendered);self.assertIn("Saturday",rendered)
        self.assertIsNone(parse(crit,req,a,b,extra=extra,chosen=1)[0])
        self.assertIsNotNone(parse(crit,req,a,b,extra=extra,chosen=2)[0])
    def test_generic_adversarial_predicates_no_false_positive(self):
        # Exact source text + model tries to choose A. No fuzzy provider inference.
        adverse=[
          ("price","500","at_most","inr","₹500.50","₹499","violated"),
          ("price","free","equals","","free; price: 900 rupees","free","conflict"),
          ("price","free","includes","","free trial","free","unknown"),
          ("language","Hindi","includes","","Hindi subtitles only","Hindi","unknown"),
          ("suitability","children","includes","","not suitable for children","children","unknown"),
          ("audience","children","includes","","not suitable for children","children","unknown"),
          ("hours","Sunday","includes","","closed on Sunday","Sunday","unknown"),
          ("offline support","offline","includes","","offline unavailable","offline","unknown"),
          ("accessibility","wheelchair","includes","","wheelchair access prohibited","wheelchair","unknown"),
          ("waterproof","yes","equals","","no","yes","violated"),
          ("price","free","equals","","unknown","free","unknown"),
        ]
        for label,target,relation,unit,bad,good,expected_state in adverse:
            with self.subTest(label=label,claim=bad):
                a="Fixture Alpha "+label+": "+bad+"."
                b="Fixture Beta "+label+": "+good+"."
                req=(rule(1,target,relation,unit=unit),)
                result,request=parse((label,),req,a,b)
                self.assertIsNotNone(result)
                self.assertEqual(result.eligibility[0].state,expected_state)
                self.assertIsNone(parse((label,),req,a,b,chosen=1)[0])
        # Explicit exclusion requires positive proof of absence, not an omission.
        req=(rule(1,"egg","includes","exclude"),)
        r,_=parse(("ingredients",),req,"Fixture Alpha ingredients: egg-free.","Fixture Beta ingredients: contains egg.")
        self.assertEqual(tuple(x.state for x in r.eligibility),("satisfied","violated"))
        self.assertIsNotNone(parse(("ingredients",),req,"Fixture Alpha ingredients: egg-free.","Fixture Beta ingredients: contains egg.",chosen=1)[0])
    def prior(self,topic,constraints,crit,req):
        return intent.PendingObjective(1,intent.SemanticDraft(topic,tuple(constraints),tuple(crit),False,("clarification",),0,"start",tuple(req)))
    def amend(self,prior,literals,req,transcript,mode="replace"):
        d=replace(prior.draft,constraints=tuple(literals),requirements=tuple(req),base_revision=prior.revision,mode=mode)
        return intent.next_pending(intent.SemanticPlan("clarify","Fixture objective",(),"Confirm remaining objective.",d),prior,transcript)
    def test_C04_C11_explicit_replacements_preserve_unrelated_and_typed_rules(self):
        crit=("cost","duration","difficulty","language")
        req=(rule(1,"free"),rule(2,"4","at_most",unit="hours"),rule(3,"beginner","includes"),rule(4,"Hindi"))
        old=("free","online","beginner","under four hours","Hindi")
        prev=self.prior("camera classes",old,crit,req)
        new=(*old[:-1],"English");new_req=(*req[:-1],rule(4,"English"))
        revised=self.amend(prev,new,new_req,self.rows["C04"][2])
        self.assertEqual(revised.revision,2)
        self.assertEqual(revised.draft.criteria,crit);self.assertEqual(revised.draft.constraints,new)
        self.assertEqual(revised.draft.requirements,new_req);self.assertFalse(revised.draft.output_requested)
        # Independent literal Hindi and Hinglish corrections, same typed rule.
        for utterance in ("Actually Hindi ki jagah English chahiye","Hindi की जगह English चाहिए"):
            self.assertEqual(self.amend(prev,new,new_req,utterance).draft.requirements,new_req)
        crit2=("schedule","cost","difficulty");old2=("weekend","under 500 rupees","beginner")
        req2=(rule(1,"weekend"),rule(2,"500","at_most",unit="inr"),rule(3,"beginner","includes"))
        prev2=self.prior("beginner public workshops",old2,crit2,req2)
        new2=("weekdays",*old2[1:]);reqnew2=(rule(1,"weekdays"),*req2[1:])
        self.assertEqual(self.amend(prev2,new2,reqnew2,self.rows["C11"][2]).draft.requirements,reqnew2)
    def test_C05_stricter_free_preserves_redundant_budget(self):
        # Adding a free restriction is supported without dropping the former
        # redundant maximum. A relation-changing removal without supported
        # explicit literal amendment must fail closed, not silently erase.
        req=(rule(1,"500","at_most",unit="inr"),rule(2,"beginner","includes"))
        previous=self.prior("public learning options",("under ₹500","beginner"),("price","difficulty"),req)
        stronger=(*req,rule(1,"free"))
        out=self.amend(previous,("under ₹500","beginner","free"),stronger,self.rows["C05"][2],"refine")
        self.assertIn(rule(1,"free"),out.draft.requirements)
        self.assertIn(req[0],out.draft.requirements)
        with self.assertRaises(Rejected):
            self.amend(previous,("beginner","free"),(req[1],rule(1,"free")),self.rows["C05"][2])
    def test_negated_conditional_and_silent_rule_loss_rejected(self):
        req=(rule(1,"free"),rule(2,"Hindi"),rule(3,"beginner","includes"))
        prior=self.prior("public courses",("free","Hindi","beginner"),("price","language","difficulty"),req)
        new=("free","English","beginner");changed=(req[0],rule(2,"English"),req[2])
        for text in ("Don't remove Hindi","I do not want to replace Hindi with English",
                     "Remove Hindi if no Hindi options exist","Certificate bhi free ho",
                     "Actually replace Hindi with English only if needed"):
            with self.subTest(text=text):
                with self.assertRaises(Rejected):self.amend(prior,new,changed,text)
        # Valid explicit language correction cannot also delete cost or level.
        with self.assertRaises(Rejected):
            self.amend(prior,("English","beginner"),(rule(2,"English"),req[2]),"Actually Hindi ki jagah English chahiye")
    def test_unmarked_legacy_omission_and_explicit_soft_preference(self):
        crit=("price","language","difficulty")
        a="Fixture Alpha is priced at 900 rupees, taught in Hindi and suitable for beginners."
        b="Fixture Beta is free, taught in Hindi and suitable for beginners."
        # A typed request may not omit recognizable eligibility dimensions
        # simply because the compact public objective lacks the word "only".
        omitted=(rule(2,"Hindi"),)
        self.assertIsNone(parse(crit,omitted,a,b,chosen=1,objective="Free Hindi beginner networking courses")[0])
        # Explicit locally reviewed preference is not the same as a hard rule.
        soft=(rule(1,"free",strength="soft"),rule(2,"Hindi"),rule(3,"beginner","includes"))
        self.assertIsNotNone(parse(crit,soft,a,b,chosen=1,objective="Prefer free Hindi beginner networking courses")[0])
        self.assertIsNone(parse(crit,soft,a,b,chosen=1,objective="Only free Hindi beginner networking courses")[0])
    def test_typed_actual_product_path_valid_and_ineligible(self):
        # Full held-out C01 semantic prior -> native reviewed authority ->
        # public source fixture -> typed subject comparator -> mock file.
        # Model and browser/file boundaries are injected; no actual provider.
        product_case(True);product_case(False)

if __name__=="__main__":
    unittest.main(verbosity=2)
