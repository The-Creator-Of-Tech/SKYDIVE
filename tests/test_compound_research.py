"""Connected public research runner; browser and model boundaries synthetic.

The Windows-only case performs actual pinned NTFS exclusive creation and
independent readback. No browser, microphone, provider key or network used.
"""
from dataclasses import replace
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
import os
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote_plus

from PIL import Image
from skydive_assist.control_planner import ControlProposal
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_session import ControlSession, UnifiedSessionAuthority, UnifiedRoutedCommand
from skydive_assist.desktop_broker import DesktopIdentity, DesktopFrame, DesktopAffordance
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.public_browser import BrowserLink, BrowserObservation, BrowserRankedResult
from skydive_assist.research_comparison import compare_research_sources
from skydive_assist.providers import GEMINI_URL
from skydive_assist.semantic_guidance import MODEL
from skydive_assist.session import Rejected
from skydive_assist.workspace_output import WorkspaceEvidence
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.unified_control_runner import UnifiedControlRunner
from tests.test_control_structural import NativeBoundary


HOSTS=("www.google.com","example.org","example.com")
TOPICS={
    "Urban balcony gardening":(
        ("Container drainage basics","https://example.org/garden-containers","Fixture drainage overview"),
        ("Sunlight and plant selection","https://example.com/garden-light","Fixture light overview"),
        ("Watering containers","https://example.org/garden-water","Fixture watering overview"),
    ),
    "Lunar geology":(
        ("Lunar rocks overview","https://example.org/lunar-rocks","Fixture rock overview"),
        ("Impact crater formation","https://example.com/lunar-craters","Fixture crater overview"),
        ("Basalt and lunar maria","https://example.org/lunar-basalt","Fixture basalt overview"),
    ),
}


def summary_for(text):return "Visible fixture summary: "+text+" • अभ्यास"


class NativeResearchFixture:
    """Synthetic native-boundary evidence, including changing organic group order."""
    def __init__(self,topic,variant=""):
        self.topic=topic;self.variant=variant;self.url="about:blank";self.rev=0
        self.search_url="https://www.google.com/search?q="+quote_plus(topic)
        self.identity=DesktopIdentity("chrome",101,50,123,r"C:\Program Files\Chrome\chrome.exe","compound-fixture")
        self.sources=TOPICS[topic][:2] if variant=="missing_source" else TOPICS[topic]
        self.by_url={url:(title,text) for title,url,text in self.sources};self.calls=[];self.pending=None
        self.round=0;self.drift=False;self.source_drift=False;self.closed=False;self.focus=None

    def _window(self):
        if self.closed:raise Rejected("Synthetic target closed")
        return self.identity.hwnd
    def _require_foreground(self):
        if self.focus is not None and self.focus[0]!=self.identity.hwnd:raise Rejected("Synthetic native foreground lost")
        return self._window()
    def close(self):self.closed=True;self.pending=None

    def _ranked(self):
        groups=[("Outside approved domain","https://example.net/other","Not an approved source")]
        order=self.sources if self.round%2==0 else tuple(reversed(self.sources))
        groups.extend(order)
        links=[];cards=[]
        for rank,(title,url,_) in enumerate(groups,1):
            ident="link-"+sha256((self.topic+url+str(self.round)).encode()).hexdigest()[:24]
            group="group-"+sha256((self.topic+title+str(self.round)).encode()).hexdigest()[:24]
            if self.drift and rank==2:title+=" changed"
            links.append(BrowserLink(ident,title,url,(10,40+(rank-1)*42,390,65+(rank-1)*42),rank!=1))
            cards.append(BrowserRankedResult(rank,group,ident,title,url))
        return tuple(links),tuple(cards)

    def observe(self,cancel=None):
        self._window();self.rev+=1
        if cancel is not None and cancel.is_set():raise Rejected("Synthetic cancel")
        settled=self.url!="about:blank"
        attrs=(DesktopAffordance("chrome_address",(0,0,400,32),self.url),)
        if settled:attrs+=(DesktopAffordance("chrome_results",(0,33,400,240)),)
        links=();cards=();visible=()
        if self.url==self.search_url:
            links,cards=self._ranked();visible=("Synthetic search results",)
            if self.variant=="missing_rank":cards=()
        elif self.url in self.by_url:visible=(self.by_url[self.url][1]+(" changed" if self.source_drift else ""),)
        img=BytesIO();color=sha256(self.url.encode()).digest()[:3];Image.new("RGB",(400,240),tuple(color)).save(img,format="PNG")
        state=sha256(repr((self.url,links,cards,visible)).encode()).hexdigest()
        frame=DesktopFrame(self.identity,str(self.rev),time.monotonic(),state,img.getvalue(),400,240,attrs,settled,"",self.url)
        self.pending=BrowserObservation(frame,links,visible,cards);return self.pending

    def rank_evidence(self,observed,rank):
        if observed is not self.pending or not 1<=rank<=len(observed.ranked_results):return None
        return observed.ranked_results[rank-1]

    def observe_live(self,cancel):
        actual=self.observe(cancel);self.pending=None;return actual

    def _authorize(self,observed,cancel,guard_ok):
        if observed is not self.pending or cancel.is_set() or not guard_ok():raise Rejected("Synthetic native pending frame revoked")

    def search(self,query,observed,cancel,*,guard_ok):
        self._authorize(observed,cancel,guard_ok)
        if query!=self.topic:raise Rejected("Synthetic wrong query")
        self.calls.append(("search",query));self.url=self.search_url;return self.observe(cancel)

    def open_ranked_link(self,rank,group_id,link_id,observed,cancel,*,guard_ok):
        self._authorize(observed,cancel,guard_ok)
        member=self.rank_evidence(observed,rank)
        if self.url!=self.search_url or member is None or (member.group_id,member.link_id)!=(group_id,link_id) or member.url not in self.by_url:
            raise Rejected("Synthetic exact organic proof failed")
        self.calls.append(("open",member.url,rank,link_id));self.url=member.url
        return self.observe(cancel)

    def open_link(self,*args,**kwargs):raise AssertionError("Compound cannot use generic link route")

    def return_to_previous(self,url,observed,cancel,*,guard_ok):
        self._authorize(observed,cancel,guard_ok)
        if self.url not in self.by_url or url!=self.search_url:raise Rejected("Synthetic wrong return destination")
        self.calls.append(("back",url));self.url=url;self.round+=1;return self.observe(cancel)


class CompoundResearchRunnerTests(unittest.TestCase):
    def synthetic_output(self):
        root=r"C:\Users\Fixture\Research"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)]);backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):
            output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close);return output,backend

    def setup_runner(self,output,topic,*,variant="",count=2,consent=True,max_actions=30,unified=False,
                     comparison=False,comparison_consent=True,analysis_variant="",subject=False):
        self.topic=topic;self.variant=variant;self.count=count;self.cancel=threading.Event()
        self.native=NativeResearchFixture(topic,variant);self.plans=[];self.offers=[];self.summarized=[];self.comparison_calls=[]
        self.authority=UnifiedSessionAuthority(authorized=True,max_actions=max_actions) if unified else None
        authority_options=dict(authority=self.authority,lane="browser") if unified else {}
        self.scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=HOSTS,
            allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
            allow_compound_research=consent,allow_compound_comparison=comparison and comparison_consent,
            allow_subject_comparison=subject,max_actions=max_actions,**authority_options)
        def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
            self.assertTrue(remote_consent);self.assertTrue(guard_ok());self.assertTrue(pre_send())
            self.assertEqual(transcript,"Research "+topic)
            self.assertNotIn("research.txt",transcript);self.assertNotIn("Comparison report",transcript)
            self.assertTrue(context["compound_research"]);self.assertEqual(context["research_topic"],topic)
            self.assertEqual(context["required_sources"],count);self.assertNotIn("workspace_identity",context)
            self.plans.append(tuple(allowed_kinds))
            if "launch" in allowed_kinds:return ControlProposal("launch","chrome")
            if "search" in allowed_kinds:
                return ControlProposal("search",topic if variant!="wrong_query" else "Other unrelated query")
            if "open_link" in allowed_kinds:
                self.assertEqual(len(screen_parts),1);eligible=context["eligible_results"]
                self.assertTrue(eligible);self.assertNotIn("example.net",[x["host"] for x in eligible]);self.offers.append(tuple(x["id"] for x in eligible))
                if variant=="stop":return ControlProposal("stop")
                if variant=="unknown_link":return ControlProposal("open_link","link-"+"0"*24)
                if variant=="drift":self.native.drift=True
                if variant=="repeat" and self.native.round:
                    old=self.summarized[0][0]
                    return ControlProposal("open_link",next(card.link_id for card in self.native._ranked()[1] if card.url==old))
                if variant=="cancel":self.cancel.set()
                return ControlProposal("open_link",eligible[-1]["id"])
            if "summarize" in allowed_kinds:
                self.assertEqual(len(screen_parts),1);text=context["current_public_page"]["visible_text"][0]
                result=summary_for(text);self.summarized.append((self.native.url,result));return ControlProposal("summarize",result)
            if "back" in allowed_kinds:return ControlProposal("back")
            if "compare" in allowed_kinds:
                self.assertTrue(comparison);self.assertEqual(screen_parts,());self.assertNotIn("current_public_page",context)
                if analysis_variant=="stop":return ControlProposal("stop")
                return ControlProposal("compare","unexpected argument" if analysis_variant=="planner_body" else "")
            if "direct_save" in allowed_kinds:return ControlProposal("direct_save","wrong.txt" if variant=="wrong_filename" else "")
            self.fail("Unexpected compound stage")
        def transport(url,payload,key):
            self.assertTrue(comparison);self.assertEqual(len(self.summarized),count)
            self.assertEqual(self.native.url,self.summarized[-1][0])
            self.assertEqual((url,key),(GEMINI_URL+MODEL+":generateContent","synthetic-research-key"))
            self.assertEqual(set(payload),{"systemInstruction","contents","generationConfig"})
            self.assertEqual(len(payload["contents"]),1)
            message=payload["contents"][0];self.assertEqual(set(message),{"role","parts"});self.assertEqual(message["role"],"user")
            self.assertEqual(len(message["parts"]),1);self.assertEqual(set(message["parts"][0]),{"text"})
            expected=[{"id":f"source {i}","text":text} for i,(_,text) in enumerate(self.summarized,1)]
            self.assertEqual(json.loads(message["parts"][0]["text"]),{"topic":topic,"sources":expected})
            self.comparison_calls.append((tuple(self.native.calls),expected))
            response=dict(source_ids=[x["id"] for x in expected],comparison=self._COMPARISON,
                          uncertainty=self._UNCERTAINTY,recommended_source_id="source 2",reason=self._REASON)
            if analysis_variant=="wrong_ids":response["source_ids"].reverse()
            elif analysis_variant=="wrong_recommendation":response["recommended_source_id"]="source 4"
            elif analysis_variant=="invented_citation":response["comparison"]="Sources 1 and 99 agree; see [99]."
            elif analysis_variant=="invented_url":response["reason"]="Read https://example.org/unknown"
            elif analysis_variant=="invalid_result":response.pop("reason")
            elif analysis_variant=="source_drift":self.native.source_drift=True
            elif analysis_variant=="dropped":self.scope._compound["records"].pop()
            elif analysis_variant=="revoked":self.scope.revoke_command()
            elif analysis_variant=="no_recommendation":response["recommended_source_id"]=None;response["reason"]=self._NO_REASON
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(response)}]}}]}
        comparison_options={"research_comparator":partial(compare_research_sources,transport=transport)} if comparison else {}
        self.runner=ControlRunner(self.scope,direct_output=output,planner=planner,**comparison_options)
        self.owner=self.scope
        if unified:
            self.focus=[100];self.native.focus=self.focus;self.switches=[]
            selected=NativeBoundary(time.monotonic)
            selected.identity=replace(selected.identity,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
            selected._window=lambda:selected.identity.hwnd
            def selected_fg():
                if self.focus[0]!=selected.identity.hwnd:raise Rejected("Selected synthetic focus lost")
                return self.focus[0]
            selected._foreground=selected_fg
            selected_scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
                selected_structural=True,selected_route_identity=selected.identity,max_actions=max_actions,authority=self.authority,lane="selected")
            with patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary):
                selected_runner=StructuralControlRunner(selected_scope,selected,selected.observe(),planner=lambda *_a,**_kw:self.fail("No selected planner for browser route"),
                    explainer=lambda *_a,**_kw:self.fail("No selected provider transfer for browser route"))
            def switch(old,new,cancel,guard):
                self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(old.identity.hwnd,self.focus[0]);self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focus[0]=new.identity.hwnd;return True
            self.runner.switch_foreground=switch
            self.authority.arm(initial_lane="selected")
            self.runner=UnifiedControlRunner(self.authority,self.runner,selected_runner,switch_foreground=switch)
            self.owner=self.authority
        self.addCleanup(self.runner.close)

    def run_turn(self,utterance):
        command=self.owner.begin_command(utterance,1,1,voice_current=lambda:True)
        self.assertTrue(type(command) is UnifiedRoutedCommand or command.compound_research)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native),patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-research-key"}):
            return self.runner.run(command,self.cancel,foreground=lambda *_:None,guard_ok=lambda:True,
                bind_broker=lambda _:self.fail("No editor/input broker in direct research"),emit=lambda *_:None)

    def _utterance(self,topic,count):
        return (f"Research {topic} and save summary directly as research.txt" if count==2 else
                f"Research {topic} using {count} sources and save summary directly as research.txt")

    @staticmethod
    def _comparison_utterance(topic,count):
        return f"Research {topic} using {count} sources and compare them and recommend one source and save summary directly as research.txt"

    _COMPARISON="Source 1 and source 2 cover different fixture details, including 2026 and 15 examples • अभ्यास."
    _UNCERTAINTY="Only earlier fixture summaries; facts not independently checked."
    _REASON="Source 2 is useful for this fixture topic; confidence is limited."
    _NO_REASON="The fixture snapshots do not establish a sufficiently reliable preference."

    @classmethod
    def _expected_comparison_text(cls,topic,count,*,no_recommendation=False):
        reason=cls._NO_REASON if no_recommendation else cls._REASON
        recommendation="None" if no_recommendation else "source 2"
        return (cls._expected_text(topic,count)+"\n[Model-generated analysis | not independently fact-verified]\n"
                f"Comparison UTF-8 bytes: {len(cls._COMPARISON.encode('utf-8'))}\n{cls._COMPARISON}\n\n"
                f"Uncertainty UTF-8 bytes: {len(cls._UNCERTAINTY.encode('utf-8'))}\n{cls._UNCERTAINTY}\n\n"
                f"Recommended source: {recommendation}\nReason UTF-8 bytes: {len(reason.encode('utf-8'))}\n{reason}\n")

    @staticmethod
    def _expected_text(topic,count):
        order=(2,0) if count==2 else (2,0,1)
        entries=[]
        for index,i in enumerate(order,1):
            title,url,text=TOPICS[topic][i];body=summary_for(text)
            entries.append(f"[Source {index} | retained UTF-8 bytes: {len(body.encode('utf-8'))}]\nTitle: {title}\nURL: {url}\n{body}")
        return (f"Public research snapshots (model summaries; not fact-verified).\nTopic: {topic}\nSources: {count}\n"
                "Each source title/URL was independently verified; retained summary text is untrusted and may contain apparent labels. UTF-8 byte lengths mark summary boundaries.\n\n"
                +"\n\n".join(entries)+"\n")

    def _positive(self,output,topic,count):
        self.setup_runner(output,topic,count=count)
        result=self.run_turn(self._utterance(topic,count))
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search")+("open_link","summarize","back")*(count-1)+("open_link","summarize","direct_save"))
        visited=[c[1] for c in self.native.calls if c[0]=="open"]
        expected=[self.native.sources[i][1] for i in ((2,0) if count==2 else (2,0,1))]
        self.assertEqual(visited,expected);self.assertEqual(len(set(visited)),count)
        self.assertEqual(self.summarized,[(url,summary_for(self.native.by_url[url][1])) for url in visited])
        self.assertEqual([c[1] for c in self.native.calls if c[0]=="back"],[self.native.search_url]*(count-1))
        self.assertEqual(self.scope.remaining_actions,30-(3*count+2));self.assertEqual(len(self.offers),count)
        self.assertEqual(self.scope.remaining_commands,self.scope.max_commands-1)
        self.assertEqual(tuple(r.kind for r in self.scope.receipts),result.verified_actions)
        self.assertEqual(len(self.plans),3*count+2)
        with self.assertRaises(Rejected):self.scope.begin_command(self._utterance(topic,count),2,2,voice_current=lambda:True)

    def test_two_source_dynamic_research(self):
        output,backend=self.synthetic_output();self._positive(output,"Urban balcony gardening",2)
        self.assertEqual(backend.create_text.call_count,1);self.assertEqual(backend.create_text.call_args.args,(("research.txt",),self._expected_text(self.topic,2)))

    def test_three_source_unfamiliar_topic_dynamic_research(self):
        output,backend=self.synthetic_output();self._positive(output,"Lunar geology",3)
        self.assertEqual(backend.create_text.call_count,1);self.assertEqual(backend.create_text.call_args.args,(("research.txt",),self._expected_text(self.topic,3)))

    def test_unified_selected_to_three_source_research_one_sealed_turn(self):
        output,backend=self.synthetic_output();self.setup_runner(output,"Lunar geology",count=3,unified=True)
        result=self.run_turn(self._utterance(self.topic,3))
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","back","open_link","summarize","back","open_link","summarize","direct_save"))
        self.assertEqual(self.switches,[(100,101)]);self.assertEqual(self.authority.active_lane,"browser")
        self.assertEqual((self.authority.remaining_commands,self.authority.remaining_actions),(self.authority.max_commands-1,18))
        self.assertEqual(backend.create_text.call_count,1);self.assertEqual(backend.create_text.call_args.args,(("research.txt",),self._expected_text(self.topic,3)))

    def test_refused_contaminated_or_partial_tasks_never_write(self):
        for variant in ("wrong_query","unknown_link","drift","cancel","missing_rank","missing_source","repeat","wrong_filename","stop"):
            with self.subTest(variant=variant):
                output,backend=self.synthetic_output();count=3 if variant=="missing_source" else 2
                self.setup_runner(output,"Lunar geology",variant=variant,count=count)
                if variant=="stop":self.assertFalse(self.run_turn(self._utterance(self.topic,count)).saved)
                else:
                    with self.assertRaises(Rejected):self.run_turn(self._utterance(self.topic,count))
                backend.create_text.assert_not_called()

    def test_missing_compound_consent_or_worst_case_budget_refused_before_provider(self):
        for consent,max_actions in ((False,30),(True,10)):
            with self.subTest(consent=consent,max_actions=max_actions):
                output,backend=self.synthetic_output();self.setup_runner(output,"Lunar geology",count=3,consent=consent,max_actions=max_actions)
                with self.assertRaises(Rejected):self.run_turn(self._utterance(self.topic,3))
                self.assertEqual(self.plans,[]);self.assertEqual(self.native.calls,[]);backend.create_text.assert_not_called()

    def _positive_comparison(self,output,*,unified=False,no_recommendation=False):
        topic="Lunar geology";count=3
        self.setup_runner(output,topic,count=count,comparison=True,unified=unified,analysis_variant="no_recommendation" if no_recommendation else "")
        result=self.run_turn(self._comparison_utterance(topic,count))
        self.assertTrue(result.saved)
        self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","back","open_link","summarize","back","open_link","summarize","compare","direct_save"))
        # Comparison is independently checked text provenance, not a native
        # browser action receipt. It nevertheless consumes one global action.
        self.assertEqual(tuple(r.kind for r in self.scope.receipts),tuple(x for x in result.verified_actions if x!="compare"))
        self.assertEqual(len(self.comparison_calls),1);self.assertEqual(self.comparison_calls[0][0],tuple(self.native.calls))
        self.assertEqual(self.owner.remaining_commands,self.owner.max_commands-1)
        self.assertEqual(self.owner.remaining_actions,30-12-int(unified));self.assertEqual(len(self.plans),11)
        self.assertIn("compare",self.plans[-1]);self.assertNotIn("direct_save",self.plans[-1])
        if unified:self.assertEqual(self.switches,[(100,101)])

    def test_actual_adapter_comparison_recommendation_report_exact_bytes(self):
        output,backend=self.synthetic_output();self._positive_comparison(output,unified=True)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("research.txt",),self._expected_comparison_text(self.topic,3)))

    def test_comparison_no_reliable_preference_truthful_report(self):
        output,backend=self.synthetic_output();self._positive_comparison(output,no_recommendation=True)
        self.assertEqual(backend.create_text.call_args.args,(("research.txt",),self._expected_comparison_text(self.topic,3,no_recommendation=True)))

    def test_comparison_refused_invalid_or_revoked_result_no_output(self):
        for variant in ("wrong_ids","wrong_recommendation","invented_citation","invented_url","invalid_result","source_drift","dropped","revoked","stop","planner_body"):
            with self.subTest(variant=variant):
                output,backend=self.synthetic_output();self.setup_runner(output,"Lunar geology",count=3,comparison=True,analysis_variant=variant)
                if variant=="stop":self.assertFalse(self.run_turn(self._comparison_utterance(self.topic,3)).saved)
                else:
                    with self.assertRaises(Rejected):self.run_turn(self._comparison_utterance(self.topic,3))
                backend.create_text.assert_not_called()
                self.assertEqual(len(self.comparison_calls),0 if variant in ("stop","planner_body") else 1)

    def test_comparison_requires_separate_consent_and_extra_budget_before_provider(self):
        for consent,budget in ((False,30),(True,11)):
            with self.subTest(consent=consent,budget=budget):
                output,backend=self.synthetic_output();self.setup_runner(output,"Lunar geology",count=3,comparison=True,comparison_consent=consent,max_actions=budget)
                with self.assertRaises(Rejected):self.run_turn(self._comparison_utterance(self.topic,3))
                self.assertEqual(self.plans,[]);self.assertEqual(self.comparison_calls,[]);backend.create_text.assert_not_called()

    def _subject_workflow(self,output,variant="",semantic_default=False):
        from skydive_assist.subject_comparison import compare_subjects
        self.setup_runner(output,"Lunar geology",count=3,comparison=True,subject=True)
        def transport(url,payload,key):
            data=json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertEqual(data["objective"],"Lunar geology")
            self.assertEqual(data["criteria"],[{"id":"criterion 1","label":"visible coverage"}])
            self.assertEqual(len(data["visible_evidence"]),3)
            self.assertEqual([s["text"] for s in data["visible_evidence"]],[self.native.by_url[url][1] for url,_ in self.summarized])
            self.assertTrue(all("Visible fixture summary" not in item["text"] for item in data["visible_evidence"]))
            subjects=[];cells=[]
            for index,source in enumerate(data["visible_evidence"][:2],1):
                name=source["text"]
                quote={"source_id":source["id"],"quote":name}
                subjects.append({"id":f"subject {index}","name":name,"identity":[quote]})
                cells.append({"subject_id":f"subject {index}","criterion_id":"criterion 1","status":"observed","evidence":[quote],"inference":"Visible fixture content is limited."})
            result={"subjects":subjects,"cells":cells,"recommendation":{"subject_id":"subject 1","basis":[{"subject_id":"subject 1","criterion_id":"criterion 1"}],"inference":"The first candidate appears suitable for this fixture."},"uncertainty":"Fixture evidence only."}
            if variant=="invented_quote":result["cells"][0]["evidence"][0]={"source_id":"source 1","quote":"Invented content"}
            if variant=="source_drift":self.native.source_drift=True
            if variant=="revoked":self.scope.revoke_command()
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(result)}]}}]}
        self.runner.subject_comparator=partial(compare_subjects,transport=transport)
        command="Research Lunar geology using 3 sources and evaluate subjects by criteria: visible coverage and save summary directly as research.txt"
        if semantic_default:
            from skydive_assist.semantic_intent import (propose_semantic_intent,capabilities_for,canonical_command,local_filename_plan)
            from tests.test_semantic_pending import draft,data
            from tests.test_semantic_intent import response,step
            caps=capabilities_for(self.scope)
            fixture=data("needs_filename",draft(topic="Lunar geology",constraints=(),criteria=("visible coverage",),output=True,missing=("filename",)),
                         (step("subject_report","Lunar geology",3,False,("visible coverage",)),))
            with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
                plan=propose_semantic_intent("Compare Lunar geology by visible coverage and save a document",caps,remote_consent=True,guard_ok=lambda:True,
                    transport=Mock(return_value=response(fixture)))
            self.assertIsNone(canonical_command(plan,caps))
            reviewed=local_filename_plan(plan,caps,self.scope)
            self.assertIsNotNone(reviewed)
            command=canonical_command(reviewed,caps)
        return self.run_turn(command)

    def test_connected_subject_comparison_synthetic_browser_model_exact_file(self):
        output,backend=self.synthetic_output();self.assertTrue(self._subject_workflow(output).saved)
        text=backend.create_text.call_args.args[1]
        self.assertIn("visible coverage — observed",text)
        self.assertIn("Model recommendation:",text)
        self.assertIn("Identity evidence [source 1]",text)
        self.assertNotIn("Recommended source:",text)

    def test_subject_compare_denies_bad_quote_drift_and_revocation(self):
        for variant in ("invented_quote","source_drift","revoked"):
            with self.subTest(variant=variant):
                output,backend=self.synthetic_output()
                with self.assertRaises(Rejected):self._subject_workflow(output,variant)
                backend.create_text.assert_not_called()

    def test_subject_report_requires_separate_raw_text_consent(self):
        output,backend=self.synthetic_output();self.setup_runner(output,"Lunar geology",count=3,comparison=True)
        with self.assertRaises(Rejected):self.run_turn("Research Lunar geology using 3 sources and evaluate subjects by criteria: visible coverage and save summary directly as research.txt")
        self.assertEqual(self.plans,[]);backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_actual_ntfs_subject_report(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        tmp=TemporaryDirectory(prefix="AeroSubjectResearch");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.assertTrue(self._subject_workflow(output).saved)
        text=(folder/"research.txt").read_text(encoding="utf-8")
        self.assertIn("visible coverage — observed",text)
        self.assertIn("Model recommendation:",text)
        self.assertNotIn("Recommended source:",text)

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_actual_ntfs_semantic_local_default_subject_report(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        tmp=TemporaryDirectory(prefix="AeroLocalDefaultResearch");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        original=folder/"Comparison report.txt";original.write_bytes(b"preserve exact bytes")
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.assertTrue(self._subject_workflow(output,semantic_default=True).saved)
        self.assertEqual(original.read_bytes(),b"preserve exact bytes")
        new=folder/"Comparison report 2.txt";self.assertTrue(new.is_file())
        text=new.read_text(encoding="utf-8")
        self.assertIn("visible coverage — observed",text);self.assertIn("Model recommendation:",text)

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_actual_ntfs_compared_research_report_exact_bytes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        tmp=TemporaryDirectory(prefix="AeroComparedResearch");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._positive_comparison(output,unified=True)
        self.assertEqual((folder/"research.txt").read_bytes(),self._expected_comparison_text(self.topic,3).encode("utf-8"))

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_three_source_actual_ntfs_new_file(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        tmp=TemporaryDirectory(prefix="AeroCompoundResearch");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._positive(output,"Lunar geology",3)
        self.assertEqual((folder/"research.txt").read_bytes(),self._expected_text(self.topic,3).encode("utf-8"))

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_actual_ntfs_existing_file_never_overwritten(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        tmp=TemporaryDirectory(prefix="AeroExistingResearch");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        existing=folder/"research.txt";existing.write_bytes(b"preserve existing file")
        self.setup_runner(output,"Lunar geology",count=3)
        with self.assertRaises(Rejected):self.run_turn(self._utterance(self.topic,3))
        self.assertEqual(existing.read_bytes(),b"preserve existing file")
        self.assertNotIn("direct_save",[r.kind for r in self.scope.receipts])
