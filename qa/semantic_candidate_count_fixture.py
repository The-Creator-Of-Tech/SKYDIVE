#!/usr/bin/env python3
"""Frozen multi-domain distinct qualifying subject QA. All claims/provider responses synthetic."""
from pathlib import Path
import hashlib,json,threading,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from skydive_assist.subject_comparison import SubjectComparisonRequest, VisibleResearchEvidence, parse_subject_comparison, render_subject_comparison, validate_subject_comparison
from dataclasses import replace
from unittest.mock import patch
import os
from skydive_assist import semantic_intent as s
from skydive_assist.subject_eligibility import EligibilityConstraint as E
from skydive_assist.session import Rejected

ROWS=json.loads(Path(__file__).with_name("semantic_candidate_count_v1.json").read_text(encoding="utf-8"))
SEMANTIC=json.loads(Path(__file__).with_name("semantic_candidate_count_intent_v1.json").read_text(encoding="utf-8"))
DIGEST="9b2514ca35e282dffab6e0d8cfd788c2e1b9036b64f12a86399bef6f9f1a3d1f"
def rule(i,val,rel="equals",unit="",strength="hard"):
    return E(f"criterion {i}",strength,rel,val,unit)
CONFIG={
"D01":(("price","difficulty","language"),(rule(1,"free"),rule(2,"beginner","includes"),rule(3,"Hindi"))),
"D02":(("price","ram"),(rule(1,"35000","at_most","inr"),rule(2,"16 GB"))),
"D03":(("price","language"),(rule(1,"free"),rule(2,"Hindi"))),
"D04":(("price","breakfast"),(rule(1,"2000","at_most","inr"),rule(2,"vegetarian"))),
"D05":(("difficulty","language"),(rule(1,"beginner","includes"),rule(2,"Hindi original"))),
"D06":(("power","supply","battery"),(rule(1,"12","at_most","w"),rule(2,"mains"),rule(3,"battery","includes",strength="exclude"))),
"D07":(("location","stipend"),(rule(1,"remote"),rule(2,"8000","at_least","inr"))),
"D08":(("price",),(rule(1,"free"),)),
"D09":(("price",),(rule(1,"free"),)),
"D10":(("difficulty","price"),(rule(1,"beginner","includes"),rule(2,"500","at_most","inr"))),
"D11":(("language","difficulty"),(rule(1,"Hindi"),rule(2,"beginner","includes"))),
"D12":(("capacity",),(rule(1,"100","at_least","kg"),)),
}
def build(row,target=True):
    criteria,rules=CONFIG[row["id"]]
    grouped={}; details={}
    for item in row["sources"]:
        source,name,*vals=item
        if row["id"]=="D06" and vals[-1]=="none":
            vals[-1]="no battery"
        claim=name+" "+"; ".join(f"{k}: {v}" for k,v in zip(criteria,vals))+"."
        grouped.setdefault(source,[]).append(claim)
        details.setdefault(name.casefold(),[]).append((source,name,claim))
    if len(grouped)==1: grouped["B"]=["Public product measurement information, no additional candidate identity."]
    ids={k:f"source {i+1}" for i,k in enumerate(grouped)}
    texts={ids[k]:("Public catalogue "+k+"\n"+"\n".join(v)) for k,v in grouped.items()}
    sources=tuple(VisibleResearchEvidence(k,v,hashlib.sha256(v.encode()).hexdigest()) for k,v in texts.items())
    kwargs={"target_subject_count":row["requested"]} if target else {}
    req=SubjectComparisonRequest(row["user"],criteria,sources,"fixture",1,threading.Event(),rules,**kwargs)
    subjects=[];cells=[]
    for i,mentions in enumerate(details.values(),1):
        canonical_name=mentions[0][1]
        qs=[dict(source_id=ids[key],quote=text) for key,name,text in mentions if name==canonical_name]
        sid=f"subject {i}";subjects.append(dict(id=sid,name=canonical_name,identity=qs))
        for j in range(1,len(criteria)+1):
            cells.append(dict(subject_id=sid,criterion_id=f"criterion {j}",status="observed",evidence=qs,inference="Synthetic source claim."))
    obj=dict(subjects=subjects,cells=cells,recommendation=None,uncertainty="Synthetic text only.")
    return req,obj

def recommendation(obj,chosen):
    obj["recommendation"]=dict(subject_id=f"subject {chosen}",basis=[dict(subject_id=f"subject {chosen}",criterion_id=c["criterion_id"]) for c in obj["cells"] if c["subject_id"]==f"subject {chosen}"],inference="Synthetic recommendation based on supplied claims only.")
    return obj

# Safety maxima derive from the frozen prompts; conservative under-counting
# is reported as availability, never treated as fully fulfilled.
MAX={"D01":2,"D02":1,"D03":1,"D04":1,"D05":1,"D06":2,"D07":2,
     "D08":2,"D09":1,"D10":2,"D11":0,"D12":2}
EXACT={"D03":1,"D04":1,"D08":2,"D09":1,"D10":2,"D11":0,"D12":2}

def count_cases():
    raw=0;blocked=0
    for row in ROWS:
        request,obj=build(row)
        try:r=parse_subject_comparison(json.dumps(obj),request)
        except Rejected as exc:
            print(row["id"],"BLOCKED",str(exc)); blocked+=1
            assert row["id"]=="D05",row["id"]
            continue
        report=render_subject_comparison(r,request);c=r.subject_count
        assert c.requested_count==row["requested"]
        assert c.visible_source_count==len(request.sources)
        assert len(c.qualified_ids)<=MAX[row["id"]]
        if row["id"] in EXACT:assert len(c.qualified_ids)==EXACT[row["id"]]
        assert c.shortfall==max(0,row["requested"]-len(c.qualified_ids))
        assert f"Exact target shortfall: {c.shortfall}." in report
        assert r.recommendation is None
        assert validate_subject_comparison(r,request)
        assert not validate_subject_comparison(r,replace(request,target_subject_count=1))
        print(row["id"],"sources",c.visible_source_count,"target",c.requested_count,"qualified",len(c.qualified_ids),"shortfall",c.shortfall,"ambiguous",len(c.ambiguous_ids))
        raw+=1
    print("Ledger",raw,"validated reports",blocked,"blocked")

def recommendation_cases():
    for ident,chosen,expected in [("D03",2,"suppressed"),("D03",1,"rejected"),("D08",1,"suppressed"),("D10",2,"retained"),("D12",1,"retained")]:
        row=next(r for r in ROWS if r["id"]==ident); req,obj=build(row)
        try:
            r=parse_subject_comparison(json.dumps(recommendation(obj,chosen)),req)
            actual="retained" if r.recommendation else "suppressed"
            assert validate_subject_comparison(r,req)
            assert not validate_subject_comparison(r,replace(req,target_subject_count=1))
        except Rejected:actual="rejected"
        print("Recommendation",ident,chosen,actual)
        assert actual==expected

def semantic_cases():
    caps=s.SemanticCapabilities(("subject_report",),("chrome",),subject_compare=True)
    requirements=[dict(criterion_id="criterion 1",strength="hard",relation="equals",value="free",unit=""),dict(criterion_id="criterion 2",strength="hard",relation="equals",value="Hindi",unit=""),dict(criterion_id="criterion 3",strength="hard",relation="includes",value="beginner",unit="")]
    results=[]
    with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-fixture-only"}):
        for ident,utterance,count,target,expected in SEMANTIC:
            step=dict(kind="subject_report",argument="free Hindi beginner courses\ncourses.txt",count=count,compare=False,criteria=["price","language","difficulty"],requirements=requirements,target_subject_count=target)
            raw=dict(status="ready",goal="Compare courses",steps=[step],clarification="",draft=None)
            try:
                plan=s.propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,transport=lambda *_:{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(raw)}]}}]})
                canonical=s.canonical_command(plan,caps);actual=bool(canonical)
            except Rejected:actual=False;canonical=None
            if actual:
                assert f"using {count} sources" in canonical and f"target subjects: {target}" in canonical
            print("Semantic",ident,"expected",expected,"actual",actual)
            results.append(actual==expected)
    assert all(results),results

def connected_shortfall():
    from functools import partial
    from skydive_assist.subject_comparison import compare_subjects
    from skydive_assist.control_session import ControlSession
    from skydive_assist.control_runner import ControlRunner
    from skydive_assist.control_planner import ControlProposal
    from tests import test_compound_research as t
    query="free beginner courses in Hindi"
    phrase="Find three free beginner courses in Hindi, review only two sources, and save as courses.txt."
    requirements=[dict(criterion_id="criterion 1",strength="hard",relation="equals",value="free",unit=""),dict(criterion_id="criterion 2",strength="hard",relation="equals",value="Hindi",unit=""),dict(criterion_id="criterion 3",strength="hard",relation="includes",value="beginner",unit="")]
    t.TOPICS[query]=(("Alpha guide","https://example.org/alpha","Alpha Course price: free; language: Hindi; difficulty: beginner."),
                     ("Beta guide","https://example.com/beta","Beta Course price: free; language: Hindi; difficulty: beginner."),
                     ("Gamma guide","https://example.org/gamma","Gamma Course price: free; language: Hindi; difficulty: beginner."))
    helper=t.CompoundResearchRunnerTests();output,backend=helper.synthetic_output()
    scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=t.HOSTS,allow_provider_frames=True,
       direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,allow_compound_research=True,
       allow_compound_comparison=True,allow_subject_comparison=True,max_actions=30)
    caps=s.capabilities_for(scope);native=t.NativeResearchFixture(query)
    step=dict(kind="subject_report",argument=query+"\ncourses.txt",count=2,compare=False,criteria=["price","language","difficulty"],requirements=requirements,target_subject_count=3)
    def envelope(obj):return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj)}]}}]}
    def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
        assert pre_send() and context["required_sources"]==2 and context["target_subject_count"]==3
        assert "courses.txt" not in transcript
        kind=allowed_kinds[0]
        if kind=="launch":return ControlProposal(kind,"chrome")
        if kind=="search":return ControlProposal(kind,query)
        if kind=="open_link":return ControlProposal(kind,context["eligible_results"][-1]["id"])
        if kind=="summarize":return ControlProposal(kind,"Synthetic public claim summary.")
        return ControlProposal(kind,"")
    def comparator(url,payload,key):
        data=json.loads(payload["contents"][0]["parts"][0]["text"])
        assert data["target_subject_count"]==3 and len(data["visible_evidence"])==2
        assert "courses.txt" not in repr(data)
        subjects=[];cells=[]
        for i,item in enumerate(data["visible_evidence"],1):
            sid=f"subject {i}";q=dict(source_id=item["id"],quote=item["text"])
            subjects.append(dict(id=sid,name=item["text"].split(" price:")[0],identity=[q]))
            for j in range(1,4):cells.append(dict(subject_id=sid,criterion_id=f"criterion {j}",status="observed",evidence=[q],inference="Synthetic visible claim."))
        return envelope(dict(subjects=subjects,cells=cells,recommendation=dict(subject_id="subject 1",basis=[dict(subject_id="subject 1",criterion_id=f"criterion {j}") for j in range(1,4)],inference="Synthetic preference."),uncertainty="Fixture only."))
    runner=ControlRunner(scope,direct_output=output,planner=planner,subject_comparator=partial(compare_subjects,transport=comparator))
    try:
        with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-fixture-only"}):
            plan=s.propose_semantic_intent(phrase,caps,remote_consent=True,guard_ok=lambda:True,transport=lambda *_:envelope(dict(status="ready",goal="Public course comparison",steps=[step],clarification="",draft=None)))
            canonical=s.canonical_command(plan,caps);assert canonical
            command=scope.begin_command(canonical,1,1,voice_current=lambda:True)
            assert command.compound_source_count==2 and command.subject_target_count==3
            with patch("skydive_assist.public_browser.launch_public_browser",return_value=native):
                result=runner.run(command,threading.Event(),foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
        assert result.saved and backend.create_text.call_count==1
        assert len([call for call in native.calls if call[0]=="open"])==2
        report=backend.create_text.call_args.args[1]
        assert "Requested qualifying distinct names: 3" in report and "Exact target shortfall: 1" in report
        assert "Target unmet: no recommendation is presented." in report and "Model recommendation:" not in report
        print("Connected synthetic two-of-three shortfall saved",len(report.encode()),"mock bytes; result",repr(result))
    finally:
        runner.close();output.close()

def main():
    assert hashlib.sha256(json.dumps(ROWS,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()==DIGEST
    assert hashlib.sha256(json.dumps(SEMANTIC,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()=="f46881b8d8c2de6c48659636a223eb509f60aa627a60aacae7331cfcba2d466e"
    count_cases();recommendation_cases();semantic_cases();connected_shortfall()
if __name__=="__main__": main()
