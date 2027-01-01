"""One reviewed natural browser objective across unified selected/Edge lanes.

Provider, focus, browser ranks and selected/Notepad native windows are test
boundaries. The portable editor test uses real exclusive file
bytes via the existing editor fixture; Windows-only uses actual pinned NTFS.
Neither proves an actual external Edge, microphone, Gemini or editor session.
"""
from dataclasses import replace
from functools import partial
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from skydive_assist.control_session import ControlSession,UnifiedSessionAuthority,UnifiedRoutedCommand,ReviewedSequencePermit
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_planner import ControlProposal
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.unified_control_runner import UnifiedControlRunner
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.semantic_intent import capabilities_for,canonical_sequence,propose_semantic_intent
from skydive_assist.session import Rejected
from skydive_assist.workspace_output import WorkspaceEvidence
from skydive_assist.command_turn import CommandTurn
from skydive_assist.live_guidance import FinalVoiceCommand
from tests.test_control_structural import NativeBoundary
from tests.test_compound_research import NativeResearchFixture,HOSTS
from tests import test_concurrent_controller
from tests.test_hands_free import candidate
from tests.test_semantic_intent import response,ready,step

QUERY="Urban balcony gardening"
SUMMARY="Visible fixture drainage overview • अभ्यास"
LEAF="garden notes.txt"
COMMANDS=("Search for "+QUERY,"Open second result","Summarize this screen","Save summary directly as "+LEAF)
UTTERANCE="In Microsoft Edge, find urban balcony gardening, open the second result, explain it and save garden notes.txt"


class UnifiedBrowserSequenceTests(unittest.TestCase):
    def synthetic_output(self):
        root=r"C:\Users\Fixture\Research"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)]);backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):
            output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close);return output,backend

    def setup_runner(self,output,*,budget=20,variant="",topic=QUERY,editor_folder=None,max_commands=1):
        limits=dict(max_commands=max_commands,max_actions=budget)
        self.authority=UnifiedSessionAuthority(authorized=True,**limits)
        self.focus=[100];self.switches=[];self.providers=[];self.alive=[True];self.cancel=threading.Event()
        self.native=NativeResearchFixture(topic,variant);self.native.focus=self.focus
        self.native.identity=replace(self.native.identity,executable=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",browser_engine="edge")
        if editor_folder is not None:
            from skydive_assist.document_workflow import _parent_snapshot
            output_options=dict(output_folder=str(editor_folder));runner_options=dict(output_parents=_parent_snapshot(editor_folder/"scope sentinel.txt"));apps=("chrome","notepad")
        else:
            output_options=dict(output_folder=output.root,direct_file_save=True,workspace_identity=output.identity_key)
            runner_options=dict(direct_output=output);apps=("chrome",)
        self.browser_scope=ControlSession(authorized=True,browser_engine="edge",approved_apps=apps,approved_hosts=HOSTS,allow_provider_frames=True,
            authority=self.authority,lane="browser",**limits,**output_options)
        selected=NativeBoundary(time.monotonic)
        selected.identity=replace(selected.identity,executable=r"C:\Windows\System32\notepad.exe",window_class="Notepad")
        selected._window=lambda:selected.identity.hwnd
        def selected_fg():
            if self.focus[0]!=selected.identity.hwnd:raise Rejected("Synthetic selected focus lost")
            return self.focus[0]
        selected._foreground=selected_fg
        selected_scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_route_identity=selected.identity,authority=self.authority,lane="selected",**limits)
        with patch("skydive_assist.control_structural.AgentNativeTarget",NativeBoundary):
            selected_runner=StructuralControlRunner(selected_scope,selected,selected.observe(),
                planner=lambda *_a,**_kw:self.fail("No inactive selected planner"),explainer=lambda *_a,**_kw:self.fail("No inactive selected provider transfer"))
        def switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set());self.assertEqual(old.identity.hwnd,self.focus[0]);self.switches.append((old.identity.hwnd,new.identity.hwnd));self.focus[0]=new.identity.hwnd;return True
        def planner(transcript,context,**kw):
            self.assertTrue(kw["pre_send"]());self.assertTrue(kw["guard_ok"]());self.assertEqual(transcript,"Summarize this screen")
            self.providers.append(context)
            if variant=="voice_correction":self.alive[0]=False
            if variant=="source_drift":self.native.source_drift=True
            return ControlProposal("summarize",SUMMARY)
        browser_runner=ControlRunner(self.browser_scope,planner=planner,switch_foreground=switch,**runner_options)
        self.authority.arm(initial_lane="selected")
        self.runner=UnifiedControlRunner(self.authority,browser_runner,selected_runner,switch_foreground=switch)
        self.addCleanup(self.runner.close)

    def run_permit(self,permit):
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native) as launch:
            result=self.runner.run(permit,self.cancel,foreground=lambda *_:self.fail("No arbitrary focus"),guard_ok=lambda:True,
                bind_broker=lambda _:self.fail("No editor in direct sequence"),emit=lambda *_:None)
            if launch.call_count:self.assertEqual(launch.call_args.args[0].browser_engine,"edge")
            return result

    def permit(self,commands=COMMANDS):
        return self.authority.begin_reviewed_sequence(commands,17,91,voice_current=lambda:self.alive[0])

    def test_natural_model_sequence_single_review_and_exact_unified_route(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        caps=capabilities_for(self.authority);self.assertTrue(caps.sequence_enabled);self.assertEqual(caps.apps,("edge",))
        transport=Mock(return_value=response(ready(step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct",LEAF))))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            plan=propose_semantic_intent(UTTERANCE,caps,remote_consent=True,guard_ok=lambda:True,transport=transport)
        exact=canonical_sequence(plan,caps);self.assertEqual(exact,COMMANDS)
        route=self.permit(exact);self.assertIs(type(route),UnifiedRoutedCommand);self.assertEqual(route.sequence_commands,COMMANDS)
        actual_steps=[];original=self.browser_scope.finish_sequence_step
        def record(p,command,result):
            actual_steps.append((command.voice_revision,command.command_revision,command.transcript));return original(p,command,result)
        self.browser_scope.finish_sequence_step=record
        result=self.run_permit(route)
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","direct_save"))
        self.assertEqual(actual_steps,[(17,91,text) for text in COMMANDS]);self.assertEqual(self.authority.remaining_commands,0)
        self.assertEqual(self.authority.remaining_actions,14);self.assertEqual(self.switches,[(100,101)])
        self.assertEqual(len(self.providers),1);self.assertEqual(self.native.calls[1][2],2)
        self.assertEqual(backend.create_text.call_args.args,((LEAF,),SUMMARY));self.assertTrue(route.cancel.is_set())
        self.assertEqual(self.authority.active_lane,"browser")
        with self.assertRaises(Rejected):self.run_permit(route)

    def test_correction_and_missing_rank_never_create_file(self):
        for variant in ("voice_correction","missing_rank","source_drift"):
            with self.subTest(variant=variant):
                output,backend=self.synthetic_output();self.setup_runner(output,variant=variant)
                with self.assertRaises(Rejected):self.run_permit(self.permit())
                backend.create_text.assert_not_called();self.assertNotIn("direct_save",[r.kind for r in self.browser_scope.receipts])

    def test_budget_engine_and_cancel_before_route_no_native_dispatch(self):
        output,backend=self.synthetic_output();self.setup_runner(output,budget=5)
        with self.assertRaises(Rejected):self.permit()
        self.assertEqual(self.authority.active_lane,"selected");self.assertEqual(self.native.calls,[])
        output,backend=self.synthetic_output();self.setup_runner(output)
        with self.assertRaises(Rejected):self.permit(("Open Chrome",*COMMANDS))
        self.assertEqual(self.authority.active_lane,"selected");self.assertEqual(self.native.calls,[])
        output,backend=self.synthetic_output();self.setup_runner(output)
        route=self.permit();self.alive[0]=False
        with self.assertRaises(Rejected):self.run_permit(route)
        self.assertEqual(self.native.calls,[]);self.assertEqual(self.switches,[]);backend.create_text.assert_not_called()

    def test_unrelated_foreground_and_correction_before_focus_no_browser_or_file(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        route=self.permit();self.focus[0]=999
        with self.assertRaises(Rejected):self.run_permit(route)
        self.assertEqual(self.switches,[]);self.assertEqual(self.native.calls,[]);backend.create_text.assert_not_called()

    def test_second_natural_sequence_while_edge_already_active_no_lane_or_relaunch(self):
        output,backend=self.synthetic_output();self.setup_runner(output,max_commands=2)
        first=self.authority.begin_command("Search for "+QUERY,1,1,voice_current=lambda:True)
        result=self.run_permit(first);self.assertEqual(result.verified_actions,("launch","search"))
        self.assertEqual(self.authority.active_lane,"browser")
        permit=self.authority.begin_reviewed_sequence(COMMANDS,2,2,voice_current=lambda:True)
        self.assertIs(type(permit),ReviewedSequencePermit)
        with patch("skydive_assist.public_browser.launch_public_browser",side_effect=AssertionError("Do not relaunch existing browser")):
            result=self.runner.run(permit,self.cancel,foreground=lambda *_:self.fail("No arbitrary focus"),guard_ok=lambda:True,
                bind_broker=lambda _:self.fail("No editor"),emit=lambda *_:None)
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("search","open_link","summarize","direct_save"))
        self.assertEqual(self.switches,[(100,101)]);self.assertEqual(backend.create_text.call_args.args,((LEAF,),SUMMARY))

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS output requires Windows")
    def test_actual_ntfs_natural_unified_edge_ranked_summary(self):
        tmp=TemporaryDirectory(prefix="AeroUnifiedBrowserSequence");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.setup_runner(output);result=self.run_permit(self.permit())
        self.assertTrue(result.saved);self.assertEqual((folder/LEAF).read_bytes(),SUMMARY.encode("utf-8"))

    def _verified_editor_fixture(self):
        from skydive_assist.desktop_broker import DesktopReceipt
        from tests.test_control_runner import NamedOutputFixtureTests
        editor=NamedOutputFixtureTests.Editor()
        # Unified result retention independently validates image geometry. The
        # older local-only editor double omitted PNG; provide a real encoded
        # synthetic test image, not a bypass of the product frame validation.
        from io import BytesIO
        from PIL import Image
        capture=editor.capture
        def capture_frame():
            frame=capture();digest=sha256((editor.text+editor.path).encode()).hexdigest()
            img=BytesIO();Image.new("RGB",(100,100),tuple(bytes.fromhex(digest)[:3])).save(img,"PNG")
            return replace(frame,png=img.getvalue(),state_digest=digest)
        editor.capture=capture_frame
        editor._require_foreground=lambda:editor.identity.hwnd if self.focus[0]==editor.identity.hwnd else (_ for _ in ()).throw(Rejected("Synthetic editor focus lost"))
        class Broker:
            def __init__(self,auth,target,**kw):self.auth=auth;self.target=target;self.completed=False;self.count=0
            def observe(self):return self.target.capture()
            def stop(self):pass
            def step(self,action,frame):
                self.count+=1
                if action.kind=="replace_text":self.target.text=action.text
                else:
                    self.target.path=self.auth.save_path;raw=self.target.text.encode("utf-8");self.target.digest=sha256(raw).hexdigest()
                    with Path(self.auth.save_path).open("xb") as stream:stream.write(raw)
                    self.completed=True
                return DesktopReceipt(self.target.capture(),action,self.completed,self.count,0.)
        return editor,Broker

    def test_unified_edge_to_separately_granted_notepad_fixture_real_file_bytes(self):
        tmp=TemporaryDirectory(prefix="AeroUnifiedBrowserNotepad");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);self.setup_runner(None,editor_folder=folder)
        editor,Broker=self._verified_editor_fixture()
        commands=(*COMMANDS[:-1],"Save summary as "+LEAF)
        permit=self.permit(commands)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native), \
             patch("skydive_assist.desktop_native.launch_fresh_app"), \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=editor), \
             patch("skydive_assist.control_runner.DesktopBroker",Broker), \
             patch("skydive_assist.control_runner._same_path",side_effect=lambda a,b:a==b):
            result=self.runner.run(permit,self.cancel,foreground=lambda *_:self.fail("No arbitrary focus"),guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","launch","draft","save"))
        self.assertEqual(self.switches,[(100,101),(101,editor.identity.hwnd)])
        self.assertEqual((folder/LEAF).read_bytes(),SUMMARY.encode("utf-8"));self.assertEqual(self.authority.remaining_commands,0)

    def test_controller_unnamed_notepad_save_on_approved_desktop_no_overwrite(self):
        from tests.test_semantic_pending import data,draft
        tmp=TemporaryDirectory(prefix="AeroUnnamedNotepad");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True)/"Desktop";folder.mkdir();(folder/"Summary.txt").write_bytes(b"old untouched")
        self.setup_runner(None,editor_folder=folder)
        editor,Broker=self._verified_editor_fixture()
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        c.control_session=self.authority;c.control_runner=self.runner;c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True);c.hotkey=SimpleNamespace(available=True)
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        utterance="In Microsoft Edge, find urban balcony gardening, open the second result, summarize it and save it in Notepad on Desktop"
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,utterance))
        c.voice_revision=1;dto=FinalVoiceCommand(item.revision,utterance);c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock();c._foreground=lambda *_:None;c._bind_broker=lambda *_:True
        model=data("needs_filename",draft(topic=QUERY,constraints=(),criteria=(),output=True,missing=("filename",)),
            (step("search",QUERY),step("open_result","2"),step("summarize"),step("save_notepad")))
        transport=Mock(return_value=response(model));guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch("skydive_assist.semantic_intent._known_folder_path",return_value=str(folder)), \
             patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native), \
             patch("skydive_assist.desktop_native.launch_fresh_app"), \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=editor), \
             patch("skydive_assist.control_runner.DesktopBroker",Broker), \
             patch("skydive_assist.control_runner._same_path",side_effect=lambda a,b:a==b), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
            c._dispatch_control_final();lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            c.semantic_pending=value;c._dispatch_semantic_review();review.assert_called_once()
            self.assertIn("4. Save summary as Summary 2.txt",review.call_args.args[1]);self.assertIn(str(folder/"Summary 2.txt"),review.call_args.args[1])
            self.assertNotIn(str(folder),str(transport.call_args.args[1]));self.assertNotIn("Summary 2.txt",str(transport.call_args.args[1]))
            _,kind,receipt=c.media_events.get_nowait();self.assertEqual(kind,"control_result");self.assertTrue(receipt[-1].saved)
        self.assertEqual((folder/"Summary.txt").read_bytes(),b"old untouched")
        self.assertEqual((folder/"Summary 2.txt").read_bytes(),SUMMARY.encode("utf-8"));self.assertEqual(self.authority.remaining_commands,0)
        self.assertEqual(self.switches,[(100,101),(101,editor.identity.hwnd)])

    def test_default_direct_filename_and_review_scope_uses_browser_not_initial_selected(self):
        from tests.test_semantic_pending import data,draft
        from skydive_assist.semantic_intent import local_filename_plan,semantic_output_scope,output_location_matches
        output,backend=self.synthetic_output();self.setup_runner(output)
        caps=capabilities_for(self.authority);self.assertTrue(caps.local_filename_choice)
        model=data("needs_filename",draft(topic=QUERY,constraints=(),criteria=(),output=True,missing=("filename",)),
            (step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct")))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            plan=propose_semantic_intent("Search gardening and save the summary",caps,remote_consent=True,guard_ok=lambda:True,transport=Mock(return_value=response(model)))
        self.assertIs(semantic_output_scope(plan,self.authority),self.browser_scope)
        filled=local_filename_plan(plan,caps,self.authority,exists=lambda path:False)
        self.assertEqual(canonical_sequence(filled,caps)[-1],"Save summary directly as Summary.txt")
        self.assertFalse(output_location_matches("Save it on Desktop",self.browser_scope))
        self.assertIsNone(local_filename_plan(plan,caps,self.authority,exists=lambda path:False,transcript="Save it on Desktop"))
        backend.create_text.assert_not_called();self.assertEqual(self.native.calls,[])

    def test_destination_guard_does_not_equate_names_or_discard_explicit_location(self):
        from skydive_assist.semantic_intent import output_location_matches
        downloads=SimpleNamespace(output_directory=r"C:\Users\Fixture\Downloads")
        shell={"desktop":r"C:\Users\Fixture\OneDrive\Desktop","downloads":downloads.output_directory}
        wrong=("Save kar do Desktop par","Summary ko save kar do Desktop pe","Save summary Desktop par",
               "Put the summary on my Desktop",r"Save summary to D:\Different\Desktop",
               "Save summary on Desktop, not Downloads","Save summary to Downloads instead of Desktop",
               "Save the summary without Desktop, in Downloads","Save summary in some folder")
        with patch("skydive_assist.semantic_intent._known_folder_path",side_effect=shell.get), \
             patch("skydive_assist.semantic_intent.os.path.samefile",side_effect=lambda a,b:a==b):
            for utterance in wrong:
                with self.subTest(utterance=utterance):self.assertFalse(output_location_matches(utterance,downloads))
            self.assertTrue(output_location_matches("Save kar do Downloads par",downloads))
            self.assertTrue(output_location_matches("Save summary in Notepad",downloads))
            self.assertFalse(output_location_matches("Save summary on Desktop",SimpleNamespace(output_directory=r"D:\Different\Desktop")))
            self.assertTrue(output_location_matches("Put the summary on my Desktop",SimpleNamespace(output_directory=shell["desktop"])))
        with patch("skydive_assist.semantic_intent._known_folder_path",return_value=None):
            self.assertFalse(output_location_matches("Save summary on Desktop",SimpleNamespace(output_directory=shell["desktop"])))

    def test_controller_voice_final_one_review_no_manual_lane_command(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        c.control_session=self.authority;c.control_runner=self.runner;c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True);c.hotkey=SimpleNamespace(available=True)
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,UTTERANCE))
        c.voice_revision=1;dto=FinalVoiceCommand(item.revision,UTTERANCE);c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock();c._foreground=lambda *_:None;c._bind_broker=lambda *_:True
        transport=Mock(return_value=response(ready(step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct",LEAF))))
        guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
            c._dispatch_control_final();lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            c.semantic_pending=value;c._dispatch_semantic_review();review.assert_called_once()
            self.assertIn("1. Search for "+QUERY,review.call_args.args[1]);self.assertIn("4. Save summary directly as "+LEAF,review.call_args.args[1])
            _,kind,receipt=c.media_events.get_nowait();self.assertEqual(kind,"control_result");self.assertTrue(receipt[-1].saved)
        self.assertEqual(backend.create_text.call_args.args,((LEAF,),SUMMARY));self.assertEqual(self.authority.remaining_commands,0)

if __name__=="__main__":unittest.main()
