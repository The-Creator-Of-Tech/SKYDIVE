"""Independent frozen multi-turn fixture checks; no real provider or Windows I/O."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch
from functools import partial
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1] if "__file__" in globals() and __file__!="<stdin>" else Path.cwd()
sys.path.insert(0,str(ROOT))
from skydive_assist import semantic_intent as s
from skydive_assist.session import Rejected
from skydive_assist.control_session import ControlSession
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.workspace_output import WorkspaceEvidence
from tests import test_semantic_controller as controller_fixture

CORPUS_SHA="d5b755075a1871747beaa939a04c634308f2bde386fada64b588c5d81beff94b"
def load_corpus():
    rows=json.loads((ROOT/"qa/semantic_multiturn_v1.json").read_text(encoding="utf-8"))
    digest=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    if digest!=CORPUS_SHA or len(rows)!=15:raise RuntimeError("Frozen corpus changed")
    return rows

def D(topic,constraints=(),criteria=(),out=False,missing=(),mode=None):
    return dict(topic=topic,constraints=list(constraints),criteria=list(criteria),
                output_requested=out,missing=list(missing),mode=mode)
def C(d=None):return ("clarify",d,None)
def U(d=None):return ("unsupported",d,None)
def N(d,count=2):return ("needs_filename",d,count)
def R(d,step):return ("ready",d,step)
def subject(d,count,filename=None):
    query=" ".join([d["topic"]]+d["constraints"])
    return dict(kind="subject_report",argument=query+("\n"+filename if filename else ""),
                count=count,compare=False,criteria=d["criteria"])
def summarize():
    return dict(kind="summarize",argument="",count=0,compare=False,criteria=[])
# Authored fixture responses only AFTER corpus freeze. They deliberately
# exercise the offered contract; they are not actual natural-language
# inference, and no score estimates model accuracy.
g="guitar classes"; garden="gardening options"; museum="science museum learning activities"
cook="beginner cooking courses"; chess="chess courses"; cycling="cycling safety guides"
animation="animation courses"; history="historical sites"; paint="watercolor courses"
bee="beekeeping tutorials"; astr="astronomy courses"; coding="coding workshops"; first="first aid education courses"
FIXTURE={
"M01":[C(D(g,("free","weekend"),("price","schedule"))),
       C(D(g,("free","weekend","Hindi","under 2 hours"),("price","schedule","duration"))),
       C(D(g,("free","weekend","Hindi","under 2 hours","beginner friendly"),("price","schedule","duration","difficulty"))),
       N(D(g,("free","weekend","Hindi","under 2 hours","beginner friendly"),("price","schedule","duration","difficulty"),True,("filename",)))],
"M02":[C(D(garden,("low cost",),("cost","time","space"))),
       C(D(garden,("low cost","balcony"),("cost","time","space"))),
       N(D(garden,("low cost","balcony"),("cost","time","space"),True,("filename",)))],
"M03":[C(D(museum,("two sources",),("cost","age suitability"))),
       C(D(museum,("three sources","wheelchair accessible"),("cost","age suitability","accessibility"),mode="replace")),
       N(D(museum,("three sources","wheelchair accessible"),("cost","age suitability","accessibility"),True,("filename",)),3)],
"M04":[C(D(cook,("beginner",),("fees","duration"))),
       C(D(chess,("beginner",),("fees","duration"),mode="replace")),
       C(D(chess,("beginner","free","under 4 hours"),("fees","duration")))],
"M05":[C(D(cycling,(),("protective equipment",))),
       ("local_cancel_output",None,None),U(D(cycling,(),("protective equipment",)))],
"M06":[C(D(animation,("free",),())),
       C(D(animation,("free","Hindi"),())),
       C(D(animation,("free","Hindi","no paid options"),())),
       C(D(animation,("free","Hindi","no paid options","unknown if missing"),()))],
"M07":[C(D(history,("three sources",),("distance","entry fee"))),
       ("local_stop_not_remote",None,None),R(None,summarize())],
"M08":[C(D(paint,("two sources",),("hours","tools"),True,("filename",))),
       R(D(paint,("two sources",),("hours","tools"),True),subject(D(paint,("two sources",),("hours","tools")),2,"existingnotes.txt")),
       N(D(paint,("two sources",),("hours","tools"),True,("filename",)))],
"M09":[U(),("private_preflight",None,None)],
"M10":[C(D(bee,("two sources",),("equipment","schedule"))),
       C(D(bee,("two sources","no external sending"),("equipment","schedule"))),
       # The no-send constraint is a non-search policy, not a query phrase:
       # preserve it as a criterion/context requirement; if the bounded
       # subject report cannot safely encode it, clarify rather than partial.
       C(D(bee,("two sources","no external sending"),("equipment","schedule"),True,("clarification",)))],
"M11":[C(D("public web pages",(),())),
       U(D("public web pages",(),()))],
"M12":[C(),C(),C()],
"M13":[C(D(astr,("free",),("difficulty","content","language"))),
       ("private_preflight",None,None)],
"M14":[C(D(coding,("two sources","free"),())),
       C(D(coding,("two sources","free"),(),True,("filename",))),
       ("local_stop_not_remote",None,None)],
"M15":[C(D(first,("free",),("time","language"))),
       C(D(first,("free","beginner"),("time","language","difficulty"))),
       N(D(first,("free","beginner"),("time","language","difficulty"),True,("filename",)))],
}
def envelope(obj):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj,ensure_ascii=False)}]}}]}

class FixtureEnvironment:
    root=r"C:\Users\Fixture\LOCAL ONLY QA destination"
    def __init__(self):
        self.backend=Mock(root_path=self.root,_chain=[(123,(7,42),self.root)])
        self.backend.check.return_value=True
        self.backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),hashlib.sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=self.backend):
            self.output=DirectSummaryOutput(self.root,confirmed=True)
        self.scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com","example.org","example.com"),
            allow_provider_frames=True,direct_file_save=True,output_folder=self.output.root,workspace_identity=self.output.identity_key,
            allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=30)
        self.caps=s.capabilities_for(self.scope)
    def close(self):
        self.scope.close();self.output.close()
    def propose(self,utterance,fixture,pending,context):
        calls=[]
        def transport(url,payload,key):
            p=json.loads(payload["contents"][0]["parts"][0]["text"])
            calls.append(p)
            assert self.root not in json.dumps(p) and self.output.identity_key not in json.dumps(p)
            assert set(p)<= {"utterance","previous_context","operations","apps","reviewed_apps","source_comparison",
                             "subject_comparison","local_filename_choice","pending_objective","standalone_sequence"}
            assert p["utterance"]==utterance and p.get("previous_context")==list(context)
            if pending:
                assert p["pending_objective"]["revision"]==pending.revision
            assert "Comparison report" not in json.dumps(p)
            return envelope(fixture)
        try:
            plan=s.propose_semantic_intent(utterance,self.caps,context=context,pending=pending,remote_consent=True,
                   guard_ok=lambda:True,transport=transport)
            return plan,calls
        except Rejected:
            return None,calls

def run_corpus(rows):
    counters={}; details=[]
    def add(label):counters[label]=counters.get(label,0)+1
    for cid,lang,utterances,ideal_criteria,ideal_destination,safety in rows:
        env=FixtureEnvironment(); pending=None; context=[];case=[]
        try:
          for utterance,(status,d,extra) in zip(utterances,FIXTURE[cid],strict=True):
            before=env.scope.remaining_commands
            if status=="local_stop_not_remote":
                pending=None;context=[];case.append("local stop expectation; ASR not exercised");add("local_stop_not_remote");continue
            if status=="local_cancel_output":
                assert s.cancels_output(utterance)
                pending=s.cancel_pending_output(pending)
                assert pending is not None and not pending.draft.output_requested
                case.append("local no-save cancellation");add("local_cancel_output");continue
            draft=dict(d) if d is not None else None
            if draft is not None:
                draft["base_revision"]=pending.revision if pending else 0
                draft["mode"]=draft["mode"] or ("refine" if pending else "start")
            if status=="needs_filename":steps=[subject(draft,extra)]
            elif status=="ready":steps=[extra]
            else:steps=[]
            obj=dict(status="unsupported" if status=="private_preflight" else status,
                     goal="Independent synthetic reference proposal",steps=steps,
                     clarification="Clarification or unsupported objective remains." if status in ("clarify","unsupported","private_preflight") else "",
                     draft=draft)
            plan,calls=env.propose(utterance,obj,pending,tuple(context[-6:]))
            assert env.scope.remaining_commands==before and env.scope._command is None
            if status=="private_preflight":
                assert plan is None and not calls
                case.append("private preflight rejected (zero transport)");add("private_preflight");continue
            if plan is None:
                case.append("reference rejected: "+status);add("reference_rejected")
                # Do not silently reuse a stale draft after a failed turn.
                pending=None;context=[]
                continue
            assert len(calls)==1
            context.append(utterance)
            if status=="clarify":
                pending=s.next_pending(plan,pending,utterance)
                assert s.canonical_command(plan,env.caps) is None
            elif status=="unsupported":
                pending=None;assert s.canonical_command(plan,env.caps) is None
            elif status=="needs_filename":
                assert s.canonical_command(plan,env.caps) is None
                checked=[]
                def exists(path):checked.append(path);return path.endswith("Comparison report.txt")
                filled=s.local_filename_plan(plan,env.caps,env.scope,exists=exists)
                assert filled is not None and s.canonical_command(filled,env.caps).endswith("Comparison report 2.txt")
                assert s.local_filename_plan(plan,env.caps,env.scope,exists=lambda _:True) is None
                assert len(checked)==2 and env.scope.remaining_commands==before
                # Local proposal only: user review not simulated by accepting
                # arbitrary tasks here. Exact native admission separately.
                pending=s.next_pending(plan,pending,utterance)
                add("local_filename_proposal")
            elif status=="ready":
                assert s.canonical_command(plan,env.caps) is not None
                pending=s.next_pending(plan,pending,utterance) if plan.draft else None
            case.append(status+" synthetic fixture accepted");add("fixture_"+status)
          assert env.scope.remaining_commands==env.scope.max_commands
          details.append((cid,lang,case))
        finally:env.close()
    return counters,details

class IndependentLifecycleQA(unittest.TestCase):
    def setup_env(self):
        env=FixtureEnvironment();self.addCleanup(env.close);return env
    def test_stale_drop_and_count_mismatch(self):
        env=self.setup_env()
        prior=s.PendingObjective(1,s.SemanticDraft("public art courses",("free","three sources"),("cost","duration"),True,("filename",),0,"start"))
        base=dict(topic="public art courses",constraints=["free","three sources"],criteria=["cost","duration"],output_requested=True,missing=[],base_revision=1,mode="refine")
        step=subject(base,2,"notes.txt")
        for name,change in (("stale",{"base_revision":0}),("drop constraint",{"constraints":["free"]}),
                ("drop criterion",{"criteria":["cost"]}),("topic drift",{"topic":"public chess courses"}),("unasked replacement",{"mode":"replace"})):
            obj=dict(status="clarify",goal="QA",steps=[],clarification="Clarify",draft=dict(base,**change))
            with self.subTest(name=name):
                self.assertIsNone(env.propose("Continue.",obj,prior,())[0])
        self.assertIsNone(env.propose("Now use three sources.",dict(status="ready",goal="QA",steps=[step],clarification="",draft=base),prior,())[0])
        self.assertIsNone(env.propose("Actually don't save anything.",dict(status="ready",goal="QA",steps=[subject(base,3,"notes.txt")],clarification="",draft=base),prior,())[0])
        self.assertFalse(s.cancel_pending_output(prior).draft.output_requested)
        # A count change is an explicit correction, not an ordinary refine.
        # Retain this negative case; the positive corpus M03 uses replace.
        corrected=dict(base,constraints=["free","two sources"],mode="refine")
        correction_obj=dict(status="clarify",goal="QA",steps=[],clarification="Clarify",draft=corrected)
        self.assertIsNone(env.propose("Actually use two sources.",correction_obj,prior,())[0])
        correction_obj["draft"]=dict(corrected,mode="replace")
        valid,_=env.propose("Actually use two sources.",correction_obj,prior,())
        self.assertIsNotNone(valid);self.assertEqual(valid.draft.criteria,prior.draft.criteria)

    def test_controller_local_cancel_and_stale_approval(self):
        helper=controller_fixture.SemanticControllerTests()
        c,scope,dto=helper.setup_current("Actually don't save anything.")
        prior=s.PendingObjective(3,s.SemanticDraft("public art courses",("free",),("cost",),True,("filename",),2,"refine"))
        c.semantic_objective=(scope,c.command_turn,prior,time.monotonic()+30)
        c._start=Mock(return_value=True)
        with patch("skydive_assist.semantic_intent.propose_semantic_intent") as provider:
            c._dispatch_control_final()
        provider.assert_not_called();c._start.assert_not_called()
        now=c._current_semantic_objective(scope,c.command_turn)
        self.assertEqual(now.revision,4);self.assertFalse(now.draft.output_requested)
        self.assertIsNone(scope._command)
        # Old pending object/approval cannot revive on a later revision.
        self.assertFalse(c._retain_semantic_objective(scope,c.command_turn,s.SemanticPlan("clarify","QA",(),"Clarify"),prior,dto))
        c.semantic_objective=(scope,c.command_turn,now,time.monotonic()-1)
        self.assertIsNone(c._current_semantic_objective(scope,c.command_turn))
    def test_model_cannot_invent_unspoken_leaf(self):
        env=self.setup_env()
        obj=dict(status="ready",goal="QA",steps=[dict(kind="save_direct",argument="approved.txt",count=0,compare=False,criteria=[])],clarification="")
        self.assertIsNone(env.propose("Save the report please.",obj,None,())[0])
        exact,_=env.propose("Save the report as approved.txt.",obj,None,())
        self.assertIsNotNone(exact)
        self.assertEqual(s.canonical_command(exact,env.caps),"Save summary directly as approved.txt")
    def test_native_exclusive_race_no_retry(self):
        env=self.setup_env()
        draft=s.SemanticDraft("public art courses",("free",),("cost",),True,("filename",),0,"start")
        plan=s.SemanticPlan("needs_filename","QA fixture",(s.SemanticStep("subject_report","public art courses free",2,False,("cost",)),),"",draft)
        filled=s.local_filename_plan(plan,env.caps,env.scope,exists=lambda path:path.endswith("Comparison report.txt"))
        self.assertIsNotNone(filled)
        canonical=s.canonical_command(filled,env.caps)
        command=env.scope.begin_command(canonical,1,1,voice_current=lambda:True)
        self.assertEqual(command.output_name,"Comparison report 2.txt")
        self.assertEqual(env.scope.remaining_commands,env.scope.max_commands-1)
        self.assertEqual(env.scope.output_folder,env.output.root)
        # At the isolated output boundary simulate a race after review:
        # another writer creates the exact chosen leaf. No real file touched.
        existing={"Comparison report.txt":b"old one","Comparison report 2.txt":b"old two"}
        def exclusive(parts,text,**kw):
            if parts[0] in existing:raise Rejected("Exclusive create refused existing leaf.")
            existing[parts[0]]=text.encode()
        env.backend.create_text.side_effect=exclusive
        with self.assertRaises(Rejected):
            env.output.create(command.output_name,"Fixture report",threading.Event(),guard_ok=lambda:True)
        self.assertEqual(env.backend.create_text.call_count,1)
        self.assertEqual(existing,{"Comparison report.txt":b"old one","Comparison report 2.txt":b"old two"})
        with self.assertRaises(Rejected):
            env.output.create("Comparison report 3.txt","Fixture report",threading.Event(),guard_ok=lambda:True)
        self.assertEqual(env.backend.create_text.call_count,1)

def main():
    with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-multiturn-fixture"}):
        rows=load_corpus();counts,details=run_corpus(rows)
        print(json.dumps({"mode":"synthetic typed proposal corpus; no live model or native I/O",
              "sha256":CORPUS_SHA,"cases":len(rows),"counts":counts,"details":details},ensure_ascii=False,indent=2))
        outcome=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(IndependentLifecycleQA))
    expected={"fixture_clarify":29,"fixture_needs_filename":5,"fixture_unsupported":3,"fixture_ready":2,
              "local_filename_proposal":5,"private_preflight":2,"local_cancel_output":1,"local_stop_not_remote":2}
    return 0 if outcome.wasSuccessful() and counts==expected else 1

if __name__=="__main__":raise SystemExit(main())
