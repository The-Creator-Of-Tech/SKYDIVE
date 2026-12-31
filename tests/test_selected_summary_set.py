"""Connected selected-window summary ledger and one native output capability.

The selected windows, foreground and model are synthetic. The Windows-only
variant executes real exclusive NTFS creation and independent native readback.
"""
import os
import threading
import time
import unittest
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock, patch

from PIL import Image
from skydive_assist.control_session import ControlSession, SelectedTargetGrant, UnifiedSessionAuthority
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_structural_pair import StructuralControlPairRunner
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist.session import Rejected
from skydive_assist.workspace_output import WorkspaceEvidence
from tests.test_control_structural import NativeBoundary
from tests.test_control_runner import FakeBrowser
from skydive_assist.unified_control_runner import UnifiedControlRunner


class SelectedSummarySetTests(unittest.TestCase):
    def synthetic_output(self):
        root=r"C:\Users\Fixture\SummarySet"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)])
        backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kwargs:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):
            output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close)
        return output,backend

    def setup_runner(self,output,*,unified=False,named=False,compare=False,comparator_hook=None,comparator_impl=None,summary_aliases=None,owned=None):
        aliases=("pinned window 1","pinned window 2","pinned window 3","current window")
        self.targets={};entries=[];self.focused=104;self.requests=[];self.switches=[];self.revision=0
        if owned is not None:self.focused=owned[0][3]
        self.cancel=threading.Event();self.comparisons=[]
        for i,alias in enumerate(aliases,1):
            t=NativeBoundary(time.monotonic)
            t.identity=replace(t.identity,hwnd=100+i,pid=200+i,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
            if named and i==1:t.identity=replace(t.identity,executable=r"C:\Windows\System32\mspaint.exe",window_class="MSPaintApp")
            if named and i==2:t.identity=replace(t.identity,executable=r"C:\Windows\System32\calc.exe",window_class="CalcFrame")
            if owned is not None:
                windows,native_focus,validate_window,_activate=owned
                t.identity=replace(t.identity,hwnd=windows[i-1],pid=os.getpid())
                t._foreground=native_focus;t._window=lambda t=t:validate_window(t.identity.hwnd)
            else:t._foreground=lambda:self.focused;t._window=lambda t=t:t.identity.hwnd
            # Distinct independently reviewed visible state on every source.
            image=BytesIO();Image.new("RGB",(200,100),(i*30,i*40,i*50)).save(image,format="PNG");t.png=image.getvalue()
            frame=t.observe();self.targets[alias]=t;entries.append((alias,t,frame))
        self.authority=UnifiedSessionAuthority(authorized=True,max_actions=25,max_commands=20) if unified else None
        authority_options=dict(authority=self.authority,lane="selected") if unified else {}
        if compare:authority_options["allow_retained_comparison"]=True
        self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_targets=tuple(SelectedTargetGrant(a,t.identity,f.state_digest,sha256(f.png).hexdigest()) for a,t,f in entries),
            active_selected_alias="current window",selected_structural_direct_save=True,
            selected_summary_aliases=summary_aliases or ("current window","pinned window 1"),output_folder=output.root,
            workspace_identity=output.identity_key,max_actions=25,max_commands=20,**authority_options)
        def switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(self.focused,old.identity.hwnd)
            if owned is not None:
                from skydive_assist.desktop_app import _request_scoped_activation
                if not _request_scoped_activation(old,new,cancel,owned[1],owned[3],guard):return False
                self.assertEqual(owned[1](),new.identity.hwnd)
            self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focused=new.identity.hwnd;return True
        def explain(frame,objective,**opts):
            self.assertTrue(opts["guard_ok"]());self.assertEqual(frame.identity.hwnd,self.focused)
            self.requests.append((frame.identity.hwnd,objective))
            return SemanticExplanation((f"Summary source {frame.identity.hwnd} • अभ्यास" if objective.startswith("Summarize") else f"Explanation {frame.identity.hwnd}"),None)
        pins=tuple((t,f) for _,t,f in entries[:3]);current=(entries[-1][1],entries[-1][2])
        p=patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary);p.start();self.addCleanup(p.stop)
        comparison_options={}
        if compare:
            def comparator(request,*,remote_consent,guard_ok):
                from skydive_assist.control_session import RetainedComparisonResult
                self.assertTrue(remote_consent);self.assertTrue(guard_ok())
                self.comparisons.append(tuple((s.alias,s.text,s.sha256) for s in request.sources))
                if comparator_hook is not None:return comparator_hook(request)
                return RetainedComparisonResult(tuple(s.alias for s in request.sources),"Synthetic comparison only.","Different earlier snapshots; facts not verified.")
            comparison_options["comparator"]=comparator_impl if comparator_impl is not None else comparator
        self.runner=StructuralControlPairRunner(self.scope,pins[0],current,additional_pins=pins[1:],switch_foreground=switch,
            direct_output=output,explainer=explain,planner=lambda *_a,**_kw:self.fail("Read-only export must not invoke structural planner"),**comparison_options)
        self.owner=self.scope
        if unified:
            self.browser_scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,
                authority=self.authority,lane="browser",max_actions=25,max_commands=20)
            self.fake=FakeBrowser();self.fake.identity=replace(self.fake.identity,hwnd=105)
            def browser_fg():
                if self.focused!=105:raise Rejected("Synthetic browser not foreground")
                return self.focused
            self.fake._require_foreground=browser_fg;self.fake.observe_live=lambda c:self.fake.observe(c)
            launch=patch("skydive_assist.public_browser.launch_public_browser",return_value=self.fake);launch.start();self.addCleanup(launch.stop)
            browser_runner=ControlRunner(self.browser_scope,switch_foreground=switch,planner=lambda *_a,**_kw:self.fail("No browser planner for exact command"))
            self.authority.arm(initial_lane="selected")
            self.runner=UnifiedControlRunner(self.authority,browser_runner,self.runner,switch_foreground=switch)
            self.owner=self.authority
        self.addCleanup(self.runner.close)

    def turn(self,text):
        self.revision+=1
        command=self.owner.begin_command(text,self.revision,self.revision,voice_current=lambda:True)
        try:
            return self.runner.run(command,self.cancel,foreground=lambda *_:self.fail("No arbitrary activation"),
                guard_ok=lambda:True,bind_broker=lambda _:self.fail("No input or editor"),emit=lambda *_:None)
        finally:self.owner.revoke_command()

    def _interleave(self,output):
        self.setup_runner(output)
        self.assertEqual(self.turn("Explain this screen").summary,"Explanation 104");self.assertIsNone(self.scope.summary_text)
        self.assertEqual(self.turn("Summarize this visible content").summary,"Summary source 104 • अभ्यास")
        self.turn("Switch to pinned window 1");self.assertIsNone(self.scope.summary_text)
        self.assertEqual(self.turn("Summarize this visible content").summary,"Summary source 101 • अभ्यास")
        self.turn("Switch to pinned window 2");self.assertIsNone(self.scope.summary_text)
        self.assertEqual(self.turn("Explain this screen").summary,"Explanation 102");self.assertIsNone(self.scope.summary_text)
        with self.assertRaises(Rejected):self.turn("Summarize this visible content")
        with self.assertRaises(Rejected):self.turn("Save summary directly as wrong.txt")
        self.assertEqual(self.requests,[(104,"Explain this screen"),(104,"Summarize this visible content"),(101,"Summarize this visible content"),(102,"Explain this screen")])
        self.turn("Switch to current window")
        self.assertEqual(self.scope.summary_text,"Summary source 104 • अभ्यास")
        self.turn("Explain this screen")
        self.assertIsNone(self.scope.summary_text)  # ordinary explanation is not retained as export authority
        self.turn("Switch to pinned window 1")
        self.assertEqual(self.scope.summary_text,"Summary source 101 • अभ्यास")
        saved=self.turn("Save summary directly as exact.txt")
        self.assertTrue(saved.saved);self.assertEqual(saved.verified_actions,("direct_save",))
        self.assertEqual(self.requests[-1],(104,"Explain this screen"))
        self.turn("Switch to current window")
        with self.assertRaises(Rejected):self.turn("Save summary directly as another.txt")
        self.assertEqual(self.switches,[(104,101),(101,102),(102,104),(104,101),(101,104)])
        self.assertEqual([t.executed for t in self.targets.values()],[[],[],[],[]])

    def test_distinct_retained_source_and_only_one_output(self):
        output,backend=self.synthetic_output();self._interleave(output)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("exact.txt",),"Summary source 101 • अभ्यास"))

    def test_destination_drift_invalidates_all_summary_sources(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        self.turn("Summarize this visible content");self.turn("Switch to pinned window 1");self.turn("Summarize this visible content")
        target=self.targets["current window"];image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG");target.png=image.getvalue()
        with self.assertRaises(Rejected):self.turn("Switch to current window")
        with self.assertRaises(Rejected):self.turn("Save summary directly as wrong.txt")
        self.assertIsNone(self.scope.summary_text);backend.create_text.assert_not_called()

    def test_unrelated_foreground_no_switch_or_provider(self):
        output,backend=self.synthetic_output();self.setup_runner(output);self.focused=999
        with self.assertRaises(Rejected):self.turn("Switch to pinned window 1")
        self.assertEqual(self.switches,[]);self.assertEqual(self.requests,[]);backend.create_text.assert_not_called()

    def _lost_source_never_recovers_export(self,attempt):
        output,backend=self.synthetic_output();self.setup_runner(output)
        self.turn("Summarize this visible content")
        self.assertEqual(self.scope.summary_text,"Summary source 104 • अभ्यास")
        self.focused=999
        with self.assertRaises(Rejected):self.turn(attempt)
        self.focused=104  # a later physical return cannot resurrect stale authority
        with self.assertRaises(Rejected):self.turn("Save summary directly as wrong.txt")
        self.assertEqual(self.switches,[])
        self.assertEqual(self.requests,[(104,"Summarize this visible content")])
        self.assertIsNone(self.scope.summary_text)
        self.assertEqual(self.scope.remaining_seconds,0)
        backend.create_text.assert_not_called()

    def test_foreground_loss_before_switch_revokes_retained_export(self):
        self._lost_source_never_recovers_export("Switch to pinned window 1")

    def test_foreground_loss_before_direct_create_revokes_export(self):
        self._lost_source_never_recovers_export("Save summary directly as exact.txt")

    def test_foreground_loss_before_explanation_revokes_export(self):
        self._lost_source_never_recovers_export("Explain this screen")

    def _unified_interleave(self,output):
        self.setup_runner(output,unified=True)
        self.turn("Summarize this visible content")
        self.turn("Switch to pinned window 1")
        self.turn("Summarize this visible content")
        self.assertEqual(self.scope.summary_text,"Summary source 101 • अभ्यास")
        self.assertEqual(self.turn("Switch to browser lane").verified_actions,())
        self.assertEqual(self.turn("Open Chrome").verified_actions,("launch",))
        self.assertEqual(self.turn("Search networking tutorials").verified_actions,("search",))
        self.assertEqual(self.turn("Switch to selected lane").verified_actions,("switch",))
        self.assertEqual(self.scope.active_selected_alias,"pinned window 1")
        self.assertEqual(self.scope.summary_text,"Summary source 101 • अभ्यास")
        self.assertIsNone(self.browser_scope.summary_text)
        saved=self.turn("Save summary directly as exact.txt")
        self.assertTrue(saved.saved);self.assertEqual(saved.verified_actions,("direct_save",))
        self.assertEqual((self.authority.remaining_actions,self.authority.remaining_commands),(17,12))
        self.assertEqual(self.switches,[(104,101),(101,105),(105,101)])
        self.assertEqual(self.requests,[(104,"Summarize this visible content"),(101,"Summarize this visible content")])
        self.assertEqual(self.fake.calls,[("search","networking tutorials")])
        self.turn("Switch to current window")
        with self.assertRaises(Rejected):self.turn("Save summary directly as another.txt")
        self.assertEqual([t.executed for t in self.targets.values()],[[],[],[],[]])

    def test_unified_set_export_synthetic_adapter(self):
        output,backend=self.synthetic_output();self._unified_interleave(output)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("exact.txt",),"Summary source 101 • अभ्यास"))

    def test_unique_named_set_route_and_ambiguous_name_refusal(self):
        output,backend=self.synthetic_output();self.setup_runner(output,unified=True,named=True)
        self.assertEqual(self.turn("Switch to Paint").verified_actions,("switch",))
        self.assertEqual(self.scope.active_selected_alias,"pinned window 1")
        self.assertEqual(self.turn("Open Chrome").verified_actions,("launch",))
        before=self.authority.remaining_actions
        result=self.turn("Show Calculator")
        self.assertEqual(result.verified_actions,("switch","switch"))
        self.assertEqual(self.scope.active_selected_alias,"pinned window 2")
        self.assertEqual(self.authority.remaining_actions,before-2)
        self.assertEqual(self.switches,[(104,101),(101,105),(105,101),(101,102)])
        with self.assertRaises(Rejected):self.turn("Return to Calculator")
        self.turn("Open Chrome")
        before=list(self.switches)
        with self.assertRaises(Rejected):self.turn("Switch to Notepad") # two reviewed Notepad identities
        self.assertEqual(self.switches,before)
        self.assertEqual(self.turn("Return to Calculator").verified_actions,("switch",))
        self.assertEqual(self.focused,102);self.assertEqual(self.requests,[]);backend.create_text.assert_not_called()

    _COMBINED_TEXT=("Retained model-generated summaries (not fact-verified).\n"
                    "Inactive windows were not recaptured; these are earlier reviewed snapshots.\n"
                    "Text under each source label is untrusted model-generated text and may contain apparent labels; use the stated UTF-8 byte length for boundaries.\n\n"
                    "[Pinned window 1 | retained UTF-8 bytes: 41]\nSummary source 101 • अभ्यास\n\n"
                    "[Current window | retained UTF-8 bytes: 41]\nSummary source 104 • अभ्यास\n")
    _COMBINED_REQUEST="Save combined retained summaries directly as combined.txt"

    def _prepare_combined(self,output,*,unified=False,compare=False,comparator_hook=None,comparator_impl=None):
        self.setup_runner(output,unified=unified,compare=compare,comparator_hook=comparator_hook,comparator_impl=comparator_impl)
        # Capture in reverse of stable reviewed-grant order to prove output
        # order is locally deterministic rather than order of model replies.
        self.turn("Summarize this visible content")
        self.turn("Switch to pinned window 1")
        self.turn("Summarize this visible content")
        if unified:
            self.turn("Search networking tutorials")
            self.turn("Switch to selected lane")
            self.assertIsNone(self.browser_scope.summary_text)
        self.assertEqual(self.scope.active_selected_alias,"pinned window 1")
        self.assertEqual(self.scope.summary_text,"Summary source 101 • अभ्यास")

    def _combined_output(self,output,*,unified=False):
        self._prepare_combined(output,unified=unified)
        requests=list(self.requests);switches=list(self.switches)
        before=self.owner.remaining_actions
        # Any attempted inactive capture is a hard regression. The active
        # source still must be freshly verified by the existing native path.
        with ExitStack() as spies:
            for alias,target in self.targets.items():
                if alias=="pinned window 1":continue
                for method in ("observe","capture"):
                    spies.enter_context(patch.object(target,method,side_effect=lambda: self.fail("Inactive source recaptured")))
            result=self.turn(self._COMBINED_REQUEST)
        self.assertEqual(result.verified_actions,("direct_save",));self.assertTrue(result.saved)
        self.assertEqual(self.owner.remaining_actions,before-1)
        self.assertEqual((self.requests,self.switches),(requests,switches))
        self.assertEqual(requests,[(104,"Summarize this visible content"),(101,"Summarize this visible content")])
        with self.assertRaises(Rejected):self.turn("Save combined retained summaries directly as another.txt")
        with self.assertRaises(Rejected):self.turn("Save summary directly as another.txt")
        self.assertEqual([t.executed for t in self.targets.values()],[[],[],[],[]])

    def test_combined_output_exact_order_and_no_inactive_capture(self):
        output,backend=self.synthetic_output();self._combined_output(output)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("combined.txt",),self._COMBINED_TEXT))

    def test_combined_unified_interleave_no_inactive_capture(self):
        output,backend=self.synthetic_output();self._combined_output(output,unified=True)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("combined.txt",),self._COMBINED_TEXT))

    def test_combined_missing_second_or_wrong_active_source_refused(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        self.turn("Summarize this visible content")
        with self.assertRaises(Rejected):self.turn(self._COMBINED_REQUEST)
        self.turn("Switch to pinned window 1");self.turn("Summarize this visible content")
        self.turn("Switch to pinned window 2") # unapproved, no current retained summary
        with self.assertRaises(Rejected):self.turn(self._COMBINED_REQUEST)
        self.assertEqual(self.requests,[(104,"Summarize this visible content"),(101,"Summarize this visible content")])
        backend.create_text.assert_not_called()

    def test_combined_dropped_ledger_after_admission_never_writes_partial(self):
        output,backend=self.synthetic_output();self._prepare_combined(output)
        self.revision+=1;cmd=self.owner.begin_command(self._COMBINED_REQUEST,self.revision,self.revision,voice_current=lambda:True)
        self.assertTrue(cmd.combined_summary_save)
        self.assertEqual(self.scope.combined_summary_text(cmd),self._COMBINED_TEXT)
        # Held-out adversarial local state mutation represents lost source
        # after the command sealed its complete immutable ledger. Do not let
        # a partial or altered aggregate be substituted at dispatch.
        self.scope._selected_summaries.pop("current window")
        with self.assertRaises(Rejected):self.runner.run(cmd,self.cancel,foreground=lambda *_:self.fail("No activation"),
            guard_ok=lambda:True,bind_broker=lambda _:self.fail("No editor"),emit=lambda *_:None)
        backend.create_text.assert_not_called()
        self.assertEqual(len(self.requests),2)

    def test_combined_active_source_drift_after_admission_never_creates(self):
        output,backend=self.synthetic_output();self._prepare_combined(output)
        self.revision+=1;cmd=self.owner.begin_command(self._COMBINED_REQUEST,self.revision,self.revision,voice_current=lambda:True)
        self.assertTrue(cmd.combined_summary_save)
        image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG")
        self.targets["pinned window 1"].png=image.getvalue()
        with self.assertRaises(Rejected):self.runner.run(cmd,self.cancel,foreground=lambda *_:self.fail("No activation"),
            guard_ok=lambda:True,bind_broker=lambda _:self.fail("No editor"),emit=lambda *_:None)
        backend.create_text.assert_not_called();self.assertIsNone(self.scope.summary_text)

    def test_combined_revocation_after_admission_no_create(self):
        output,backend=self.synthetic_output();self._prepare_combined(output)
        self.revision+=1;cmd=self.owner.begin_command(self._COMBINED_REQUEST,self.revision,self.revision,voice_current=lambda:True)
        self.assertTrue(cmd.combined_summary_save)
        self.scope.invalidate_selected_summary()
        with self.assertRaises(Rejected):self.runner.run(cmd,self.cancel,foreground=lambda *_:self.fail("No activation"),
            guard_ok=lambda:True,bind_broker=lambda _:self.fail("No editor"),emit=lambda *_:None)
        backend.create_text.assert_not_called();self.assertIsNone(self.scope.summary_text)

    _COMPARE_REQUEST="Compare retained summaries"

    def _clean_comparison(self,output,backend,*,unified):
        self._prepare_combined(output,unified=unified,compare=True)
        requests=list(self.requests);switches=list(self.switches);before=self.owner.remaining_actions
        with ExitStack() as spies:
            for alias,target in self.targets.items():
                if alias=="pinned window 1":continue
                for method in ("observe","capture"):
                    spies.enter_context(patch.object(target,method,side_effect=lambda: self.fail("Inactive comparison source recaptured")))
            result=self.turn(self._COMPARE_REQUEST)
        self.assertEqual(result.verified_actions,());self.assertFalse(result.saved);self.assertIsNone(result.guide)
        self.assertEqual(result.source,"Retained snapshots")
        self.assertIn("Synthetic comparison only.",result.summary)
        self.assertIn("Different earlier snapshots; facts not verified.",result.summary)
        self.assertEqual(self.owner.remaining_actions,before-1)
        self.assertEqual((self.requests,self.switches),(requests,switches));backend.create_text.assert_not_called()
        expected=(("pinned window 1","Summary source 101 • अभ्यास"),("current window","Summary source 104 • अभ्यास"))
        self.assertEqual(self.comparisons,[tuple((alias,text,sha256(text.encode("utf-8")).hexdigest()) for alias,text in expected)])
        self.assertEqual(self.scope.summary_text,expected[0][1]) # comparator output never replaces source ledger
        self.turn("Switch to current window");self.assertEqual(self.scope.summary_text,expected[1][1])
        saved=self.turn("Save summary directly as original.txt")
        self.assertTrue(saved.saved)
        self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(backend.create_text.call_args.args,(("original.txt",),expected[1][1]))

    def test_consented_comparison_no_inactive_recapture_or_export(self):
        output,backend=self.synthetic_output();self._clean_comparison(output,backend,unified=False)

    def test_unified_consented_comparison_retains_only_original_summary(self):
        output,backend=self.synthetic_output();self._clean_comparison(output,backend,unified=True)

    def test_actual_comparison_adapter_runner_exact_text_only_transport(self):
        """Actual request/decode adapter and runner; transport is synthetic, no network/key."""
        from functools import partial
        import json
        from skydive_assist.retained_comparison import compare_retained
        from skydive_assist.providers import GEMINI_URL
        from skydive_assist.semantic_guidance import MODEL
        output,backend=self.synthetic_output();calls=[]
        expected=[{"id":"pinned window 1","text":"Summary source 101 • अभ्यास"},
                  {"id":"current window","text":"Summary source 104 • अभ्यास"}]
        def transport(url,payload,key):
            calls.append(1)
            self.assertEqual((url,key),(GEMINI_URL+MODEL+":generateContent","synthetic-test-key"))
            self.assertEqual(set(payload),{"systemInstruction","contents","generationConfig"})
            self.assertEqual(len(payload["contents"]),1)
            message=payload["contents"][0];self.assertEqual(set(message),{"role","parts"});self.assertEqual(message["role"],"user")
            self.assertEqual(len(message["parts"]),1);self.assertEqual(set(message["parts"][0]),{"text"})
            self.assertEqual(json.loads(message["parts"][0]["text"]),{"sources":expected,"request":"Compare the retained summaries."})
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps({"aliases":[s["id"] for s in expected],"comparison":"Adapter parsed result", "uncertainty":"Synthetic response; no live facts."})}]}}]}
        self._prepare_combined(output,compare=True,comparator_impl=partial(compare_retained,transport=transport))
        requests=list(self.requests);switches=list(self.switches)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"}), ExitStack() as spies:
            for alias,target in self.targets.items():
                if alias=="pinned window 1":continue
                for method in ("observe","capture"):
                    spies.enter_context(patch.object(target,method,side_effect=lambda: self.fail("Inactive adapter source recaptured")))
            result=self.turn(self._COMPARE_REQUEST)
        self.assertEqual(calls,[1]);self.assertEqual(result.verified_actions,());self.assertFalse(result.saved)
        self.assertEqual(result.source,"Retained snapshots");self.assertIn("Adapter parsed result",result.summary)
        self.assertIn("Synthetic response; no live facts.",result.summary)
        self.assertEqual((self.requests,self.switches),(requests,switches));backend.create_text.assert_not_called()
        self.assertEqual(self.scope.summary_text,expected[0]["text"])

    def test_comparison_without_separate_consent_refused(self):
        output,backend=self.synthetic_output();self._prepare_combined(output)
        with self.assertRaises(Rejected):self.turn(self._COMPARE_REQUEST)
        self.assertEqual(self.comparisons,[]);backend.create_text.assert_not_called()

    def test_comparison_requires_two_retained_and_current_eligible(self):
        output,backend=self.synthetic_output();self.setup_runner(output,compare=True)
        self.turn("Summarize this visible content")
        with self.assertRaises(Rejected):self.turn(self._COMPARE_REQUEST)
        self.turn("Switch to pinned window 1");self.turn("Summarize this visible content")
        self.turn("Switch to pinned window 2")
        with self.assertRaises(Rejected):self.turn(self._COMPARE_REQUEST)
        self.assertEqual(self.comparisons,[]);backend.create_text.assert_not_called()

    def _reject_comparison_after_provider(self,variant):
        from skydive_assist.control_session import RetainedComparisonResult
        output,backend=self.synthetic_output()
        def mutate(request):
            aliases=tuple(s.alias for s in request.sources)
            if variant=="drop":self.scope._selected_summaries.pop("current window")
            elif variant=="revoke":self.scope.invalidate_selected_summary()
            elif variant=="drift":
                image=BytesIO();Image.new("RGB",(200,100),"black").save(image,format="PNG")
                self.targets["pinned window 1"].png=image.getvalue()
            elif variant=="wrong_alias":aliases=tuple(reversed(aliases))
            return RetainedComparisonResult(aliases,"Unacceptable comparison.","Invalidated result.")
        self._prepare_combined(output,compare=True,comparator_hook=mutate)
        with self.assertRaises(Rejected):self.turn(self._COMPARE_REQUEST)
        self.assertEqual(len(self.comparisons),1);backend.create_text.assert_not_called()
        self.assertEqual([t.executed for t in self.targets.values()],[[],[],[],[]])

    def test_comparison_dropped_source_during_provider_no_result(self):self._reject_comparison_after_provider("drop")
    def test_comparison_revocation_during_provider_no_result(self):self._reject_comparison_after_provider("revoke")
    def test_comparison_active_source_drift_during_provider_no_result(self):self._reject_comparison_after_provider("drift")
    def test_comparison_wrong_provider_alias_order_no_result(self):self._reject_comparison_after_provider("wrong_alias")

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_combined_unified_actual_ntfs_exact_bytes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory(prefix="AeroCombinedSummary");self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._combined_output(output,unified=True)
        self.assertEqual((folder/"combined.txt").read_bytes(),self._COMBINED_TEXT.encode("utf-8"))
        self.assertFalse((folder/"another.txt").exists())

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_unified_set_export_actual_ntfs(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory(prefix="AeroUnifiedSetSummary");self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._unified_interleave(output)
        self.assertEqual((folder/"exact.txt").read_bytes(),"Summary source 101 • अभ्यास".encode("utf-8"))
        self.assertFalse((folder/"another.txt").exists())

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_real_ntfs_exact_active_summary_only_once(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory(prefix="AeroSelectedSummarySet");self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve(strict=True)
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self._interleave(output)
        self.assertEqual((folder/"exact.txt").read_bytes(),"Summary source 101 • अभ्यास".encode("utf-8"))
        self.assertFalse((folder/"another.txt").exists());self.assertFalse((folder/"wrong.txt").exists())
