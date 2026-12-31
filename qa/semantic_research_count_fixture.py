#!/usr/bin/env python3
"""Independent regression probes; all provider, browser and file outputs synthetic.

The JSON target-role cases were frozen before implementation review. Three
misses were disclosed to engineering; the final run is a regression retest,
not held-out live model accuracy.
"""
from pathlib import Path
from dataclasses import replace
from functools import partial
import hashlib, json, os, threading, sys
from unittest.mock import patch, Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from skydive_assist import semantic_intent as s
from skydive_assist.subject_count_intent import resolve_target
from skydive_assist.subject_comparison import compare_subjects, validate_subject_comparison, render_subject_comparison
from skydive_assist.control_session import ControlSession
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_planner import ControlProposal
from skydive_assist.session import Rejected
from tests.test_semantic_pending import data,draft
from tests.test_semantic_intent import response,step,ready,CAPS
from tests.test_subject_count import fixture,parse
from tests import test_compound_research as t

DIGEST="f952c5a1821fb669c6e6645e2ef540cd3fc8f2b1e66209be89244615f4c3d809"
BLOCKED=object()
R=[dict(criterion_id="criterion 1",strength="hard",relation="equals",value="free",unit=""),
   dict(criterion_id="criterion 2",strength="hard",relation="includes",value="beginner",unit="")]

def target_role_cases():
    raw=Path(__file__).with_name("semantic_research_count_v1.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==DIGEST
    cases=json.loads(raw)
    for i,(text,mode,*args) in enumerate(cases,1):
        actual=resolve_target(text) if mode=="target" else resolve_target(text,args[0],followup=True)
        assert actual==args[-1],(i,text,actual,args[-1])
    print(f"Frozen target roles: {len(cases)}/{len(cases)} regression assertions passed")

def propose(text,obj,pending=None,caps=CAPS):
    with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
        try:
            return s.propose_semantic_intent(text,caps,pending=pending,remote_consent=True,guard_ok=lambda:True,transport=Mock(return_value=response(obj)))
        except Rejected:return BLOCKED

def ready_probes():
    base="Find three free beginner data science courses, use two websites and "
    report=step("subject_report","free beginner data science courses\nreport.txt",2,False,("price","difficulty","duration"))
    report.update(requirements=R)
    cases=[("recommend one, then save report.txt",1),
           ("recommend two winners and save report.txt",BLOCKED),
           ("rank them and save report.txt",BLOCKED),
           ("recommend at most two winners and save report.txt",BLOCKED),
           ("make two recommendations and save report.txt",BLOCKED),
           ("give me your top two and save report.txt",BLOCKED),
           ("shortlist two and save report.txt",BLOCKED),
           ("no recommendation please, save report.txt",0),
           ("choose none and save report.txt",0),
           ("do not recommend one yet, save report.txt",BLOCKED),
           ("save report.txt",None),
           ("recommend one, but do not save report.txt",BLOCKED)]
    for suffix,expected in cases:
        p=propose(base+suffix,ready(report))
        if expected is BLOCKED:assert p is BLOCKED,suffix
        else:assert (p.steps[0].count,p.steps[0].target_subject_count,p.steps[0].recommendation_count)==(2,3,expected),suffix
    for change in ({"target_subject_count":1},{"recommendation_count":0},{"count":3},{"recommendation_count":2}):
        assert propose(base+cases[0][0],ready({**report,**change})) is BLOCKED,change
    for phrase in ("skip the recommendation", "I don't need any recommendation", "selection is not required", "no shortlist please"):
        plan=propose(base+phrase+", save report.txt",ready(report))
        assert plan is BLOCKED or plan.steps[0].recommendation_count==0,phrase
    assert propose(base+"select the first and second, save report.txt",ready(report)) is BLOCKED
    print("Ready adapter: 12 scope/selection probes + 4 tampered proposals + 5 refusal/ordinal probes passed")

def draft_probes():
    caps=replace(CAPS,local_filename_choice=True)
    criteria=("price","difficulty","platform")
    initial="Find four free beginner video editing tools, use two websites and recommend one"
    d=draft(topic="video editing tools",constraints=("free","beginner"),criteria=criteria,output=False)
    d.update(requirements=R)
    p=propose(initial,data("clarify",d),caps=caps)
    prior=s.next_pending(p,None,initial)
    assert (prior.draft.target_subject_count,prior.draft.source_budget,prior.draft.recommendation_count)==(4,2,1)
    d2=draft(topic="video editing tools",constraints=("free","beginner"),criteria=criteria,output=True,missing=("filename",),base=1,mode="refine")
    d2.update(requirements=R)
    report=step("subject_report","free beginner video editing tools",2,False,criteria)
    report.update(requirements=R)
    follow="Save the comparison report"
    p=propose(follow,data("needs_filename",d2,(report,)),prior,caps)
    assert p.status=="needs_filename" and (p.steps[0].count,p.steps[0].target_subject_count,p.steps[0].recommendation_count)==(2,4,1)
    for change in ({"target_subject_count":1},{"source_budget":3},{"recommendation_count":0},{"ranking_requested":True}):
        assert propose(follow,data("needs_filename",{**d2,**change},(report,)),prior,caps) is BLOCKED,change
    for change in ({"count":3},{"recommendation_count":0},{"target_subject_count":1}):
        assert propose(follow,data("needs_filename",d2,({**report,**change},)),prior,caps) is BLOCKED,change
    revise={**d2,"mode":"replace","target_subject_count":3,"output_requested":False,"missing":["clarification"]}
    p=propose("Actually make it three and retain the same criteria",data("clarify",revise),prior,caps)
    assert (p.draft.target_subject_count,p.draft.source_budget,p.draft.recommendation_count)==(3,2,1)
    print("Draft continuity: explicit axes retained, 7 substitutions denied, explicit candidate correction accepted")

def comparator_probes():
    req,data_=fixture((("Alpha Lamp","Alpha Lamp price: free",1),("Beta Lamp","Beta Lamp price: free",2)),2)
    checks=0
    for n in (None,0,1,2):
        r=replace(req,recommendation_count=n)
        for recommend in (True,False):
            x=dict(data_)
            if not recommend:x["recommendation"]=None
            try:result=parse(r,x)
            except Rejected:
                assert n==2 or (n==0 and recommend)
                checks+=1;continue
            assert n!=2 and not(n==0 and recommend)
            assert bool(result.recommendation)==recommend and validate_subject_comparison(result,r)
            assert ("No recommendation was requested." in render_subject_comparison(result,r))==(n==0)
            for other in (None,0,1):
                if other!=n:assert not validate_subject_comparison(result,replace(r,recommendation_count=other))
            checks+=1
    assert checks==8
    print("Comparator: 8 provider-count combinations, cross-count receipt tampering refused")

def connected(count,attempt):
    query="free beginner photo editing tools"
    topics=(("Alpha Tool","https://example.org/alpha","Alpha Tool price: free; difficulty: beginner."),
            ("Beta Tool","https://example.com/beta","Beta Tool price: free; difficulty: beginner."))
    helper=t.CompoundResearchRunnerTests();output,backend=helper.synthetic_output()
    scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=t.HOSTS,allow_provider_frames=True,
       direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,allow_compound_research=True,
       allow_compound_comparison=True,allow_subject_comparison=True,max_actions=30)
    caps=s.capabilities_for(scope)
    with patch.dict(t.TOPICS,{query:topics}):native=t.NativeResearchFixture(query)
    instruction="Find two free beginner photo editing tools using two websites, "+("no recommendation please" if count==0 else "recommend the best one")+", save tools.txt."
    obj=step("subject_report",query+"\ntools.txt",2,False,("price","difficulty"))
    obj.update(requirements=R,target_subject_count=2)
    def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
        assert pre_send() and context["required_sources"]==2 and context["target_subject_count"]==2
        assert context["recommendation_count"]==count and "tools.txt" not in transcript
        kind=allowed_kinds[0]
        if kind=="launch":return ControlProposal(kind,"chrome")
        if kind=="search":return ControlProposal(kind,query)
        if kind=="open_link":return ControlProposal(kind,context["eligible_results"][-1]["id"])
        if kind=="summarize":return ControlProposal(kind,"Synthetic public claim summary.")
        return ControlProposal(kind,"")
    def comparator(url,payload,key):
        detail=json.loads(payload["contents"][0]["parts"][0]["text"])
        assert detail["target_subject_count"]==2 and len(detail["visible_evidence"])==2 and detail["recommendation_count"]==count
        assert "tools.txt" not in repr(detail)
        subjects=[];cells=[]
        for i,item in enumerate(detail["visible_evidence"],1):
            sid=f"subject {i}";q=dict(source_id=item["id"],quote=item["text"])
            subjects.append(dict(id=sid,name=item["text"].split(" price:")[0],identity=[q]))
            for j in range(1,3):cells.append(dict(subject_id=sid,criterion_id=f"criterion {j}",status="observed",evidence=[q],inference="Synthetic visible claim."))
        rec=dict(subject_id="subject 1",basis=[dict(subject_id="subject 1",criterion_id=f"criterion {j}") for j in range(1,3)],inference="Synthetic preference.") if attempt else None
        return response(dict(subjects=subjects,cells=cells,recommendation=rec,uncertainty="Fixture only."))
    runner=ControlRunner(scope,direct_output=output,planner=planner,subject_comparator=partial(compare_subjects,transport=comparator))
    try:
        with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-fixture-only"}):
            plan=s.propose_semantic_intent(instruction,caps,remote_consent=True,guard_ok=lambda:True,transport=lambda *_:response(ready(obj)))
            canonical=s.canonical_command(plan,caps)
            assert canonical and f"recommendations: {count}" in canonical
            command=scope.begin_command(canonical,1,1,voice_current=lambda:True)
            assert (command.compound_source_count,command.subject_target_count,command.subject_recommendation_count)==(2,2,count)
            with patch("skydive_assist.public_browser.launch_public_browser",return_value=native):
                try:result=runner.run(command,threading.Event(),foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
                except Rejected:
                    assert count==0 and attempt and backend.create_text.call_count==0
                    print("Connected synthetic: forbidden recommendation rejected; no output")
                    return
        assert (count,attempt)!=(0,True) and result.saved and backend.create_text.call_count==1
        assert len([call for call in native.calls if call[0]=="open"])==2
        report=backend.create_text.call_args.args[1]
        assert f"Explicit requested recommendation count: {count}" in report
        assert ("Model recommendation:" in report)==bool(attempt)
        assert ("No recommendation was requested." in report)==(count==0)
        print("Connected synthetic: count",count,"provider recommendation",attempt,"saved",len(report.encode()),"mock bytes")
    finally:
        runner.close();output.close()

def main():
    target_role_cases();ready_probes();draft_probes();comparator_probes()
    connected(0,False);connected(0,True);connected(1,True)
if __name__=="__main__":main()
