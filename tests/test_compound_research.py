"""Connected public research runner; browser and model boundaries synthetic.

The Windows-only case performs actual pinned NTFS exclusive creation and
independent readback. No browser, microphone, provider key or network used.
"""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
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
        self.round=0;self.drift=False;self.closed=False;self.focus=None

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
        elif self.url in self.by_url:visible=(self.by_url[self.url][1],)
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

    def setup_runner(self,output,topic,*,variant="",count=2,consent=True,max_actions=30,unified=False):
        self.topic=topic;self.variant=variant;self.count=count;self.cancel=threading.Event()
        self.native=NativeResearchFixture(topic,variant);self.plans=[];self.offers=[];self.summarized=[]
        self.authority=UnifiedSessionAuthority(authorized=True,max_actions=max_actions) if unified else None
        authority_options=dict(authority=self.authority,lane="browser") if unified else {}
        self.scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=HOSTS,
            allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
            allow_compound_research=consent,max_actions=max_actions,**authority_options)
        def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
            self.assertTrue(remote_consent);self.assertTrue(guard_ok());self.assertTrue(pre_send())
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
            if "direct_save" in allowed_kinds:return ControlProposal("direct_save","wrong.txt" if variant=="wrong_filename" else "")
            self.fail("Unexpected compound stage")
        self.runner=ControlRunner(self.scope,direct_output=output,planner=planner)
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
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native):
            return self.runner.run(command,self.cancel,foreground=lambda *_:None,guard_ok=lambda:True,
                bind_broker=lambda _:self.fail("No editor/input broker in direct research"),emit=lambda *_:None)

    def _utterance(self,topic,count):
        return (f"Research {topic} and save summary directly as research.txt" if count==2 else
                f"Research {topic} using {count} sources and save summary directly as research.txt")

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
