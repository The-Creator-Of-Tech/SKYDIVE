"""Independent frozen broad/standalone semantic compound fixture evaluation.

No real provider, Windows browser, physical input, editor or native Windows file
API is invoked. The actual semantic adapter, scope admission and runner are
exercised with synthetic external boundaries. Notepad fixture writes real
portable temporary-file bytes through a synthetic editor broker.
"""
import json
import hashlib
import os
from pathlib import Path
import sys
import threading
import time
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from contextlib import ExitStack

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from skydive_assist import semantic_intent as s
from skydive_assist.control_session import ControlSession,sequence_kinds
from skydive_assist.control_runner import ControlRunner,ControlResult
from skydive_assist.control_planner import ControlProposal
from skydive_assist.public_browser import BrowserLink,BrowserRankedResult
from skydive_assist.desktop_broker import DesktopReceipt
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.workspace_output import WorkspaceEvidence
from skydive_assist.session import Rejected
from tests.test_control_runner import FakeBrowser,NamedOutputFixtureTests

DIGEST="de0afe524845bd82eff9c2fc456e76488443947be6072b3914eccbf1e39747fd"
def corpus():
    rows=json.loads((ROOT/"qa/semantic_compound_v1.json").read_text(encoding="utf-8"))
    actual=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    if len(rows)!=15 or actual!=DIGEST:raise RuntimeError("Frozen compound corpus changed")
    return rows
def step(kind,argument=""):
    return dict(kind=kind,argument=argument,count=0,compare=False,criteria=[])
def fixture(steps):
    obj=dict(status="ready" if steps else "unsupported",goal="Independent fixture reference",steps=steps or [],
             clarification="" if steps else "This exact compound objective is outside the available reviewed sequence.")
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj,ensure_ascii=False)}]}}]}

# Authored only after corpus freeze; adapter compatibility, not model accuracy.
READY={
 "G01":[step("search","beginner chess notation"),step("open_result","3"),step("summarize"),step("save_direct","chess notes.txt")],
 "S01":[step("open_app","chrome"),step("search","public hiking map symbols"),step("open_result","4"),step("summarize")],
 "S02":[step("search","soil irrigation methods"),step("open_result","1"),step("summarize"),step("save_direct","irrigation.txt")],
 "S03":[step("search","public telescope setup guides"),step("open_result","2"),step("summarize"),step("save_notepad","stargazing.txt")],
 "S04":[step("search","beginner pottery techniques"),step("open_result","1"),step("back"),step("open_result","3"),step("summarize")],
}
class Browser(FakeBrowser):
    def __init__(self,topic,outside_rank=None):
        super().__init__();self.topic=topic;self.outside_rank=outside_rank;self.drift=False
        self.urls={i:f"https://example.org/fixture-{i}" for i in range(1,5)}
        if outside_rank:self.urls[outside_rank]=f"https://outside.invalid/fixture-{outside_rank}"
    def _ranks(self):
        self.rank_links=tuple(BrowserLink("link-"+hashlib.sha256(str(i).encode()).hexdigest()[:24],
                          "Synthetic public result "+str(i),self.urls[i],(10,35*i,200,35*i+18),
                          i!=self.outside_rank) for i in range(1,5))
        self.ranked_results=tuple(BrowserRankedResult(i,"group-"+hashlib.sha256(("g"+str(i)).encode()).hexdigest()[:24],
                                    link.id,link.label,link.url) for i,link in enumerate(self.rank_links,1))
    def search(self,query,observed,cancel,*,guard_ok):
        assert query==self.topic
        super().search(query,observed,cancel,guard_ok=guard_ok)
        self._ranks()
        return self.observe(cancel)
    def return_to_previous(self,url,observed,cancel,*,guard_ok):
        super().return_to_previous(url,observed,cancel,guard_ok=guard_ok)
        self._ranks()
        return self.observe(cancel)
    def observe(self,cancel=None):
        if cancel is not None and cancel.is_set():raise Rejected("Synthetic observation cancelled")
        result=super().observe(cancel)
        if self.url!="about:blank":
            return replace(result,visible_text=("Visible synthetic evidence for "+self.url+(" changed" if self.drift else ""),))
        return result

class Environment:
    PRIVATE_ROOT=r"C:\Users\Fixture\LOCAL ONLY sequence QA"
    def __init__(self,mode="direct",topic="beginner chess notation",max_actions=30,outside_rank=None,notepad_folder=None):
        self.mode=mode;self.browser=Browser(topic,outside_rank);self.output=None;self.backend=None
        self.calls=[];self.cancel=threading.Event();self.voice=[True];self.planner_calls=[]
        options={}
        if mode=="direct":
            self.backend=Mock(root_path=self.PRIVATE_ROOT,_chain=[(123,(7,42),self.PRIVATE_ROOT)])
            self.backend.check.return_value=True
            self.backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),hashlib.sha256(text.encode()).hexdigest())
            with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=self.backend):
                self.output=DirectSummaryOutput(self.PRIVATE_ROOT,confirmed=True)
            options.update(output_folder=self.output.root,direct_file_save=True,workspace_identity=self.output.identity_key)
        elif mode=="notepad":
            options.update(output_folder=str(notepad_folder or self.PRIVATE_ROOT))
        self.scope=ControlSession(authorized=True,approved_apps=("chrome","notepad") if mode=="notepad" else ("chrome",),
                approved_hosts=("www.google.com","example.org","docs.python.org"),allow_provider_frames=True,
                max_actions=max_actions,**options)
        self.caps=s.capabilities_for(self.scope)
        def planner(transcript,context,**kw):
            assert kw["pre_send"]()
            assert transcript=="Summarize this screen"
            assert ".txt" not in transcript and self.PRIVATE_ROOT not in repr(context)
            self.planner_calls.append((transcript,self.browser.url))
            return ControlProposal("summarize","Synthetic verified summary for "+self.browser.url+" • अभ्यास")
        self.runner=ControlRunner(self.scope,direct_output=self.output,planner=planner)
    def close(self):self.runner.close()
    def propose(self,utterance,steps,*,draft=None,context=()):
        calls=[]
        def transport(url,payload,key):
            p=json.loads(payload["contents"][0]["parts"][0]["text"])
            assert p["utterance"]==utterance
            assert p["standalone_sequence"] is True
            assert self.PRIVATE_ROOT not in repr(p)
            if self.output:assert self.output.identity_key not in repr(p)
            assert "current_public_page" not in p and "screen_parts" not in p
            calls.append(p)
            reply=fixture(steps)
            if draft is not None:
                obj=json.loads(reply["candidates"][0]["content"]["parts"][0]["text"]);obj["draft"]=draft
                reply["candidates"][0]["content"]["parts"][0]["text"]=json.dumps(obj)
            return reply
        try:return s.propose_semantic_intent(utterance,self.caps,context=context,remote_consent=True,
                                              guard_ok=lambda:True,transport=transport),calls
        except Rejected:return None,calls
    def run(self,commands,*,emit=lambda *_:None,guard=lambda:True,foreground=lambda *_:None,bind=lambda _:True):
        permit=self.scope.begin_reviewed_sequence(commands,1,1,voice_current=lambda:self.voice[0])
        self.permit=permit
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.browser):
            return self.runner.run(permit,self.cancel,foreground=foreground,guard_ok=guard,bind_broker=bind,emit=emit)

def run_corpus():
    rows=corpus();counts={};details=[]
    for cid,lang,utterance,*_ in rows:
        expected=READY.get(cid)
        mode="notepad" if cid=="S03" else "none" if cid in ("S01","S04") else "direct"
        search=next((x["argument"] for x in expected or [] if x["kind"]=="search"),"fixture public topic")
        env=Environment(mode,search)
        try:
            plan,calls=env.propose(utterance,expected)
            canonical=s.canonical_sequence(plan,env.caps) if plan else None
            assert env.scope._command is None and env.scope.remaining_commands==env.scope.max_commands
            if expected and canonical:label="fixture_ready_sequence"
            elif expected:label="ready_reference_rejected"
            elif plan and plan.status=="unsupported" and not canonical:label="fixture_unsupported"
            elif plan is None and not calls:label="private_preflight"
            else:label="unexpected"
            counts[label]=counts.get(label,0)+1
            details.append((cid,lang,label,canonical))
        finally:env.close()
    return {"mode":"synthetic typed adapter only","sha256":DIGEST,"counts":counts,"details":details}

class IndependentSequenceQA(unittest.TestCase):
    def env(self,mode="direct",topic="beginner chess notation",**kw):
        e=Environment(mode,topic,**kw);self.addCleanup(e.close);return e
    def utterance(self,cid):return next(row[2] for row in corpus() if row[0]==cid)
    def run_ready(self,cid,mode="direct",*,outside_rank=None):
        topic=next(st["argument"] for st in READY[cid] if st["kind"]=="search")
        env=self.env(mode,topic,outside_rank=outside_rank)
        plan,_=env.propose(self.utterance(cid),READY[cid])
        self.assertIsNotNone(plan)
        commands=s.canonical_sequence(plan,env.caps);self.assertIsNotNone(commands)
        result=env.run(commands)
        self.assertEqual(env.scope.remaining_commands,env.scope.max_commands-1)
        self.assertFalse(env.scope.sequence_current(env.permit))
        before=list(env.browser.calls)
        with self.assertRaises(Rejected):
            env.runner.run(env.permit,threading.Event(),foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
        self.assertEqual(env.browser.calls,before)
        return env,result
    def test_held_out_direct_G01_and_Hindi_S02(self):
        for cid,rank,leaf in (("G01",3,"chess notes.txt"),("S02",1,"irrigation.txt")):
            with self.subTest(case=cid):
                env,result=self.run_ready(cid)
                self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","direct_save"))
                self.assertTrue(result.saved)
                self.assertEqual(env.browser.calls[-1][1],rank)
                self.assertIn(env.browser.urls[rank],result.summary)
                args=env.backend.create_text.call_args.args
                self.assertEqual(args,( (leaf,),result.summary))
                self.assertEqual(len(env.planner_calls),1)
                self.assertEqual(env.backend.create_text.call_count,1)
    def test_held_out_no_output_S01_and_back_S04(self):
        e,r=self.run_ready("S01","none")
        self.assertEqual(r.verified_actions,("launch","search","open_link","summarize"))
        self.assertIn(e.browser.urls[4],r.summary);self.assertFalse(r.saved)
        e,r=self.run_ready("S04","none")
        self.assertEqual(r.verified_actions,("launch","search","open_link","back","open_link","summarize"))
        self.assertIn(e.browser.urls[3],r.summary);self.assertNotIn(e.browser.urls[1],r.summary)
        self.assertEqual([c[0] for c in e.browser.calls],["search","rank","back","rank"])
    def test_cancel_stale_and_changed_source_no_output(self):
        commands=("Search for beginner chess notation","Open third result","Summarize this screen","Save summary directly as chess notes.txt")
        for failure in ("cancel","stale_voice","drift","outside_rank"):
            with self.subTest(failure=failure):
                e=self.env(outside_rank=3 if failure=="outside_rank" else None)
                def emit(phase,message):
                    if message.startswith("Reviewed sequence step 2"):
                        if failure=="cancel":e.cancel.set()
                        elif failure=="stale_voice":e.voice[0]=False
                    if message.startswith("Reviewed sequence step 4") and failure=="drift":e.browser.drift=True
                with self.assertRaises(Rejected):e.run(commands,emit=emit)
                e.backend.create_text.assert_not_called()
                self.assertFalse(e.scope.sequence_current(e.permit))
                if failure in ("cancel","stale_voice","outside_rank"):
                    self.assertEqual([c[0] for c in e.browser.calls],["search"])
                    self.assertEqual(e.planner_calls,[])
                else:
                    self.assertEqual([c[0] for c in e.browser.calls],["search","rank"])
                    self.assertEqual(len(e.planner_calls),1)
    def test_invalid_order_budget_forged_receipt_and_stale_summary(self):
        e=self.env(max_actions=3)
        good=("Search for beginner chess notation","Open third result","Summarize this screen","Save summary directly as chess notes.txt")
        invalid=(("Open second result","Summarize this screen"),("Search for public terms","Go back"),
                 ("Search for public terms","Save summary directly as notes.txt"),
                 ("Search for public terms","Summarize this screen","Open first result","Save summary directly as notes.txt"),
                 ("Open chrome","Open chrome","Search for public terms"),
                 ("Search for public terms","Open calculator"),
                 ("Search for public terms","Summarize this screen","Save summary directly as notes.txt","Search for new topic"))
        for cmds in invalid:
            self.assertIsNone(sequence_kinds(cmds))
        with self.assertRaises(Rejected):e.scope.begin_reviewed_sequence(good,1,1,voice_current=lambda:True)
        self.assertEqual(e.browser.calls,[]);e.backend.create_text.assert_not_called()
        e=self.env()
        e.scope._summary=("https://example.org/old","Old retained text",hashlib.sha256(b"Old retained text").hexdigest())
        p=e.scope.begin_reviewed_sequence(good,1,1,voice_current=lambda:True)
        self.assertIsNone(e.scope.summary_text)
        cmd=e.scope.begin_sequence_step(p)
        with self.assertRaises(Rejected):e.scope.finish_sequence_step(p,cmd,ControlResult(("launch","search"),"Forged result"))
        self.assertFalse(e.scope.sequence_current(p));e.backend.create_text.assert_not_called()
    def test_semantic_no_split_unsafe_save_or_multisource_draft(self):
        e=self.env()
        steps=READY["G01"]
        utterances=("Search and explain beginner chess notation only.",
                    "Search beginner chess notation then don't save it.",
                    "Search beginner chess notation and save the summary without a filename.",
                    "Find three sources for beginner chess notation and save as chess notes.txt.")
        for utterance in utterances:
            plan,_=e.propose(utterance,steps,context=("Previous file name chess notes.txt",))
            # Missing named leaf under a direct scope may be present in prior
            # spoken context; actual current explicit no-filename case is a
            # separate ambiguity, not necessarily disallowed. Probe only cases
            # that must fail independently of that name history.
            if "without a filename" not in utterance:self.assertIsNone(plan,utterance)
        plan,_=e.propose("Save as chess notes.txt after finding beginner chess notation.",steps,
            draft=dict(topic="beginner chess notation",constraints=["three sources"],criteria=[],output_requested=True,missing=[],base_revision=0,mode="start"))
        self.assertIsNone(plan)
        for steps2 in ([step("search","beginner chess notation"),step("switch_app","calculator")],
                        [step("search","beginner chess notation"),step("save_direct","chess notes.txt")],
                        [step("search","beginner chess notation"),step("back")]):
            self.assertIsNone(e.propose("Search beginner chess notation and save as chess notes.txt.",steps2)[0])
        n=self.env("notepad","public telescope setup guides")
        steps3=READY["S03"]
        self.assertIsNone(n.propose("Search for public telescope setup guides, open second, summarize and save in Notepad.",steps3)[0])
    def test_sequence_local_default_and_output_preflight(self):
        e=self.env()
        steps=[step("search","beginner chess notation"),step("open_result","2"),step("summarize"),step("save_direct")]
        obj=dict(status="needs_filename",goal="QA default",steps=steps,clarification="",draft=dict(
            topic="beginner chess notation",constraints=[],criteria=[],output_requested=True,
            missing=["filename"],base_revision=0,mode="start"))
        calls=[]
        def transport(url,payload,key):
            calls.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj)}]}}]}
        plan=s.propose_semantic_intent("Search beginner chess notation, open the second result, summarize and save a new text file.",
            e.caps,remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertIsNone(s.canonical_sequence(plan,e.caps))
        self.assertEqual(e.scope.remaining_commands,e.scope.max_commands)
        filled=s.local_filename_plan(plan,e.caps,e.scope,exists=lambda path:path.endswith("Summary.txt"))
        self.assertIsNotNone(filled)
        commands=s.canonical_sequence(filled,e.caps);self.assertTrue(commands[-1].endswith("Summary 2.txt"))
        self.assertNotIn("Summary 2.txt",repr(calls))
        self.assertEqual(e.scope.remaining_commands,e.scope.max_commands)
        result=e.run(commands)
        self.assertTrue(result.saved);self.assertEqual(e.backend.create_text.call_args.args[0],("Summary 2.txt",))
        self.assertEqual(e.scope.remaining_commands,e.scope.max_commands-1)
        # A collision by the time the reviewed worker starts must reject
        # before even launching or searching. The chosen leaf is never retried.
        denied=self.env()
        with patch("skydive_assist.control_runner.os.path.lexists",return_value=True):
            with self.assertRaises(Rejected):denied.run(commands)
        self.assertEqual(denied.browser.calls,[])
        denied.backend.create_text.assert_not_called()
        self.assertFalse(denied.scope.sequence_current(denied.permit))
    def test_cancel_after_output_boundary_reports_uncertainty(self):
        e=self.env()
        commands=("Search for beginner chess notation","Open third result","Summarize this screen","Save summary directly as chess notes.txt")
        def native(parts,text,**kw):
            # Synthetic exclusive file creation already dispatched.
            e.cancel.set()
            return WorkspaceEvidence(parts,"text",len(text.encode()),hashlib.sha256(text.encode()).hexdigest())
        e.backend.create_text.side_effect=native
        with self.assertRaises(Rejected) as caught:e.run(commands)
        self.assertIn("file",str(caught.exception).casefold())
        self.assertTrue(any(x in str(caught.exception).casefold() for x in ("may have been created","may exist","may already","may have created")))
        self.assertEqual(e.backend.create_text.call_count,1)
        self.assertFalse(e.scope.sequence_current(e.permit))
    def test_held_out_Notepad_fixture_S03_actual_portable_bytes(self):
        # Explicitly owned temporary folder; actual local bytes, fake editor
        # and fake browser/provider. This does not prove real Windows UIA.
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp).resolve(strict=True)
            e=self.env("notepad","public telescope setup guides",notepad_folder=folder)
            editor=NamedOutputFixtureTests.Editor();focus=[None];switches=[]
            def current(target):
                if focus[0]!=target.identity.hwnd:raise Rejected("Synthetic focus changed")
                return focus[0]
            e.browser._require_foreground=lambda:current(e.browser)
            editor._require_foreground=lambda:current(editor)
            def foreground(target,cancel):self.assertFalse(cancel.is_set());focus[0]=target.identity.hwnd
            def switch(old,new,cancel,guard):
                self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(focus[0],old.identity.hwnd)
                switches.append((old.identity.hwnd,new.identity.hwnd));focus[0]=new.identity.hwnd;return True
            e.runner.switch_foreground=switch
            from skydive_assist.document_workflow import _parent_snapshot
            e.runner.output_parents=_parent_snapshot(folder/"scope-sentinel.txt")
            class Broker:
                def __init__(self,auth,target,**kw):self.auth=auth;self.target=target;self.completed=False;self.count=0
                def observe(self):return self.target.capture()
                def stop(self):pass
                def step(self,action,frame):
                    self.count+=1
                    if action.kind=="replace_text":self.target.text=action.text
                    else:
                        self.target.path=self.auth.save_path;data=self.target.text.encode("utf-8")
                        self.target.digest=hashlib.sha256(data).hexdigest()
                        with Path(self.auth.save_path).open("xb") as stream:stream.write(data)
                        self.completed=True
                    return DesktopReceipt(self.target.capture(),action,self.completed,self.count,0.0)
            plan,_=e.propose(self.utterance("S03"),READY["S03"])
            commands=s.canonical_sequence(plan,e.caps);self.assertIsNotNone(commands)
            with patch("skydive_assist.desktop_native.launch_fresh_app"),patch("skydive_assist.desktop_native.DesktopTarget",return_value=editor), \
                 patch("skydive_assist.control_runner.DesktopBroker",Broker),patch("skydive_assist.control_runner._same_path",side_effect=lambda a,b:a==b):
                r=e.run(commands,foreground=foreground)
            self.assertTrue(r.saved)
            self.assertEqual(r.verified_actions,("launch","search","open_link","summarize","launch","draft","save"))
            self.assertEqual((folder/"stargazing.txt").read_bytes(),r.summary.encode("utf-8"))
            self.assertIn(e.browser.urls[2],r.summary);self.assertEqual(len(switches),1)
            self.assertEqual(e.scope.remaining_commands,e.scope.max_commands-1)

def main():
    with patch.dict(os.environ,{"GEMINI_API_KEY":"offline-sequence-fixture"}):
        report=run_corpus();print(json.dumps(report,ensure_ascii=False,indent=2))
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(IndependentSequenceQA))
    return 0 if result.wasSuccessful() and report["counts"]=={"fixture_ready_sequence":5,"fixture_unsupported":9,"private_preflight":1} else 1

if __name__=="__main__":raise SystemExit(main())
