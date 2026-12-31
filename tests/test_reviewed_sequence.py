"""Connected bounded semantic sequence tests.

Browser/provider/editor boundaries are synthetic. Scope receipts are actual
product types; Windows-only direct output exercises actual pinned NTFS bytes.
Portable Notepad fixture writes/independently reads real temp-file bytes, not
actual native editor UI. No microphone, live provider or external browser.
"""
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace

from skydive_assist.control_session import ControlSession,ReviewedSequencePermit,sequence_kinds
from skydive_assist.control_runner import ControlRunner,ControlResult
from skydive_assist.control_planner import ControlProposal
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.desktop_broker import DesktopReceipt
from skydive_assist.session import Rejected
from skydive_assist.semantic_intent import (capabilities_for,canonical_sequence,canonical_command,propose_semantic_intent)
from skydive_assist.workspace_output import WorkspaceEvidence
from tests import test_compound_research,test_control_runner,test_concurrent_controller
from tests.test_semantic_intent import response,ready,step
from tests.test_hands_free import candidate
from skydive_assist.command_turn import CommandTurn
from skydive_assist.live_guidance import FinalVoiceCommand

HOSTS=test_compound_research.HOSTS
SUMMARY="Visible source summary: अभ्यास • Lunar rocks"
QUERY="Lunar geology"
LEAF="study notes.txt"
COMMANDS=("Search for Lunar geology","Open second result","Summarize this screen","Save summary directly as study notes.txt")


class ReviewedSequenceTests(unittest.TestCase):
    def synthetic_output(self):
        root=r"C:\Users\Fixture\Research"
        backend=Mock(root_path=root,_chain=[(123,(7,42),root)]);backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):
            output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close);return output,backend

    def setup_runner(self,output,*,variant="",budget=20):
        self.scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=HOSTS,allow_provider_frames=True,
            output_folder=output.root,direct_file_save=True,workspace_identity=output.identity_key,max_actions=budget,max_commands=1)
        self.native=test_compound_research.NativeResearchFixture(QUERY,variant)
        self.planner_calls=[];self.cancel=threading.Event();self.alive=[True]
        def planner(transcript,context,**kw):
            self.assertTrue(kw["pre_send"]());self.assertTrue(kw["guard_ok"]())
            self.assertEqual(transcript,"Summarize this screen");self.assertNotIn(LEAF,str(context))
            self.planner_calls.append(context)
            if variant=="bad_summary":return ControlProposal("stop")
            if variant=="cancel_summary":self.alive[0]=False
            return ControlProposal("summarize",SUMMARY)
        self.runner=ControlRunner(self.scope,direct_output=output,planner=planner)
        self.addCleanup(self.runner.close)

    def run_permit(self,permit):
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native):
            return self.runner.run(permit,self.cancel,foreground=lambda *_:None,guard_ok=lambda:True,
                bind_broker=lambda *_:self.fail("No editor in direct sequence"),emit=lambda *_:None)

    def permit(self,commands=COMMANDS):
        return self.scope.begin_reviewed_sequence(commands,17,91,voice_current=lambda:self.alive[0])

    def test_one_reviewed_sequence_same_revision_and_exact_receipts(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        permit=self.permit();self.assertEqual(self.scope.remaining_commands,0)
        actual_steps=[];original=self.scope.finish_sequence_step
        def record(p,command,result):
            actual_steps.append((command.voice_revision,command.command_revision,command.transcript))
            return original(p,command,result)
        self.scope.finish_sequence_step=record
        result=self.run_permit(permit)
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","direct_save"))
        self.assertEqual(actual_steps,[(17,91,text) for text in COMMANDS])
        self.assertEqual(self.scope.remaining_commands,0);self.assertEqual(self.scope.remaining_actions,15)
        self.assertEqual(len(self.planner_calls),1);self.assertEqual(self.native.calls[1][2],2)
        self.assertEqual(backend.create_text.call_args.args,((LEAF,),SUMMARY))
        self.assertEqual(result.summary,SUMMARY);self.assertTrue(permit.cancel.is_set())
        with self.assertRaises(Rejected):self.scope.begin_sequence_step(permit)

    def test_general_sequence_composes_search_rank_back_summary(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        commands=("Open Chrome","Search for Lunar geology","Open third result","Go back","Summarize this screen")
        result=self.run_permit(self.permit(commands))
        self.assertEqual(result.verified_actions,("launch","search","open_link","back","summarize"))
        self.assertFalse(result.saved);self.assertEqual(result.summary,SUMMARY)
        backend.create_text.assert_not_called();self.assertEqual(self.native.url,self.native.search_url)

    def test_no_output_on_rank_summary_and_revision_failure(self):
        for variant in ("missing_rank","bad_summary","cancel_summary"):
            with self.subTest(variant=variant):
                output,backend=self.synthetic_output();self.setup_runner(output,variant=variant)
                with self.assertRaises(Rejected):self.run_permit(self.permit())
                backend.create_text.assert_not_called();self.assertNotIn("direct_save",[r.kind for r in self.scope.receipts])

    def test_source_drift_between_summary_and_save_rejected(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        original=self.scope.finish_sequence_step
        def drift(p,command,result):
            count=original(p,command,result)
            if command.read_only:self.native.source_drift=True
            return count
        self.scope.finish_sequence_step=drift
        with self.assertRaisesRegex(Rejected,"source changed before output"):self.run_permit(self.permit())
        backend.create_text.assert_not_called();self.assertIsNone(self.scope.summary_text)

    def test_manual_stop_after_first_receipt_no_following_steps(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        original=self.scope.finish_sequence_step
        def cancel(p,command,result):
            count=original(p,command,result);self.scope.revoke_command();return count
        self.scope.finish_sequence_step=cancel
        permit=self.permit()
        with self.assertRaises(Rejected):self.run_permit(permit)
        self.assertEqual(self.native.calls,[('search',QUERY)]);backend.create_text.assert_not_called();self.assertEqual(self.planner_calls,[])
        self.assertTrue(permit.cancel.is_set())

    def test_dependency_budget_wrong_destination_and_forged_receipt_rejected(self):
        for commands in (("Open second result","Summarize this screen"),
                         ("Search for Lunar geology","Save summary directly as study notes.txt"),
                         ("Search for Lunar geology","Summarize this screen","Search for Python","Save summary directly as study notes.txt"),
                         ("Search for Lunar geology","Summarize this screen","Save summary as study notes.txt"),
                         ("Search for Lunar geology","Open Calculator")):
            with self.subTest(commands=commands):
                output,backend=self.synthetic_output();self.setup_runner(output)
                with self.assertRaises(Rejected):self.permit(commands)
                backend.create_text.assert_not_called();self.assertEqual(self.native.calls,[])
        output,backend=self.synthetic_output();self.setup_runner(output,budget=4)
        with self.assertRaises(Rejected):self.permit()
        self.assertEqual(self.native.calls,[])
        output,backend=self.synthetic_output();self.setup_runner(output)
        permit=self.permit();command=self.scope.begin_sequence_step(permit)
        with self.assertRaises(Rejected):self.scope.finish_sequence_step(permit,command,ControlResult(("search",),"fake"))
        self.assertTrue(permit.cancel.is_set());self.assertEqual(self.native.calls,[])

    def semantic_default_commands(self,scope,*,exists=os.path.lexists):
        from skydive_assist.semantic_intent import local_filename_plan
        from tests.test_semantic_pending import draft,data
        caps=capabilities_for(scope)
        obj=data("needs_filename",draft(topic=QUERY,constraints=(),criteria=(),output=True,missing=("filename",)),
            (step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct")))
        transport=Mock(return_value=response(obj))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            plan=propose_semantic_intent("Search Lunar geology, open the second result, summarize and save a document",caps,
                remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertIsNone(canonical_sequence(plan,caps))
        self.assertNotIn("Summary 2.txt",str(transport.call_args.args[1]))
        filled=local_filename_plan(plan,caps,scope,exists=exists)
        self.assertIsNotNone(filled)
        return canonical_sequence(filled,caps)

    def test_default_file_sequence_local_only(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        commands=self.semantic_default_commands(self.scope,exists=lambda path:path.endswith("Summary.txt"))
        self.assertEqual(commands[-1],"Save summary directly as Summary 2.txt")
        result=self.run_permit(self.permit(commands));self.assertTrue(result.saved)
        self.assertEqual(backend.create_text.call_args.args,(("Summary 2.txt",),SUMMARY))

    def test_semantic_sequence_rejects_no_save_multi_source_and_invented_name(self):
        output,backend=self.synthetic_output();self.setup_runner(output);caps=capabilities_for(self.scope)
        model=ready(step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct",LEAF))
        for utterance,context in (("Explain lunar geology",("Save an older task as study notes.txt",)),
                                  ("Search lunar geology and save",()),("Search three sources and save study notes.txt",()),
                                  ("Do not save study notes.txt",())):
            with self.subTest(utterance=utterance):
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
                    propose_semantic_intent(utterance,caps,context=context,remote_consent=True,guard_ok=lambda:True,
                        transport=Mock(return_value=response(model)))
        backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_default_filename_sequence_preserves_collision(self):
        tmp=TemporaryDirectory(prefix="AeroSequenceDefault");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);(folder/"Summary.txt").write_bytes(b"preserve original")
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.setup_runner(output);commands=self.semantic_default_commands(self.scope)
        self.assertTrue(self.run_permit(self.permit(commands)).saved)
        self.assertEqual((folder/"Summary.txt").read_bytes(),b"preserve original")
        self.assertEqual((folder/"Summary 2.txt").read_bytes(),SUMMARY.encode("utf-8"))

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_reviewed_browser_sequence_new_file(self):
        tmp=TemporaryDirectory(prefix="AeroReviewedSequence");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.setup_runner(output);result=self.run_permit(self.permit())
        self.assertTrue(result.saved);self.assertEqual((folder/LEAF).read_bytes(),SUMMARY.encode("utf-8"))

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_reviewed_sequence_preflight_exists_no_browser(self):
        tmp=TemporaryDirectory(prefix="AeroReviewedSequenceExisting");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);target=folder/LEAF;target.write_bytes(b"unchanged existing")
        output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.setup_runner(output)
        with self.assertRaises(Rejected):self.run_permit(self.permit())
        self.assertEqual(self.native.calls,[]);self.assertEqual(target.read_bytes(),b"unchanged existing")

    def test_verified_existing_notepad_adapter_sequence_real_file_bytes_fixture(self):
        from skydive_assist.document_workflow import _parent_snapshot
        tmp=TemporaryDirectory(prefix="AeroSequenceNotepad");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);editor=test_control_runner.NamedOutputFixtureTests.Editor()
        scope=ControlSession(authorized=True,approved_apps=("chrome","notepad"),approved_hosts=HOSTS,allow_provider_frames=True,
            output_folder=str(folder),max_actions=20,max_commands=1)
        native=test_compound_research.NativeResearchFixture(QUERY);focused=[None];native.focus=focused
        editor._require_foreground=lambda:editor.identity.hwnd if focused[0]==editor.identity.hwnd else (_ for _ in ()).throw(Rejected("wrong focus"))
        def foreground(target,cancel):self.assertFalse(cancel.is_set());focused[0]=target.identity.hwnd
        def switch(old,new,cancel,guard):self.assertTrue(guard());self.assertEqual(focused[0],old.identity.hwnd);focused[0]=new.identity.hwnd;return True
        def planner(transcript,context,**kw):self.assertTrue(kw["pre_send"]());return ControlProposal("summarize",SUMMARY)
        runner=ControlRunner(scope,output_parents=_parent_snapshot(folder/"scope sentinel.txt"),planner=planner,switch_foreground=switch)
        self.addCleanup(runner.close)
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
        commands=("Search for Lunar geology","Open second result","Summarize this screen","Save summary as study notes.txt")
        permit=scope.begin_reviewed_sequence(commands,1,1,voice_current=lambda:True)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=native), \
             patch("skydive_assist.desktop_native.launch_fresh_app"), \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=editor), \
             patch("skydive_assist.control_runner.DesktopBroker",Broker), \
             patch("skydive_assist.control_runner._same_path",side_effect=lambda a,b:a==b):
            result=runner.run(permit,threading.Event(),foreground=foreground,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *_:None)
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","search","open_link","summarize","launch","draft","save"))
        self.assertEqual((folder/LEAF).read_bytes(),SUMMARY.encode());self.assertEqual(scope.remaining_commands,0)

    def test_semantic_adapter_and_one_review_controller_entry(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        scope=self.scope;runner=self.runner
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        c.control_session=scope;c.control_runner=runner;c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True);c.hotkey=SimpleNamespace(available=True)
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        utterance="Lunar geology search karo, second result kholo, summary banao aur study notes.txt save karo"
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,utterance))
        c.voice_revision=1;dto=FinalVoiceCommand(item.revision,utterance);c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock();c._foreground=lambda *_:None;c._bind_broker=lambda *_:True
        model=ready(step("search",QUERY),step("open_result","2"),step("summarize"),step("save_direct",LEAF))
        transport=Mock(return_value=response(model));guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch("skydive_assist.public_browser.launch_public_browser",return_value=self.native), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
            c._dispatch_control_final();lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            c.semantic_pending=value;c._dispatch_semantic_review();review.assert_called_once()
            self.assertIn("1. Search for Lunar geology",review.call_args.args[1]);self.assertIn("4. Save summary directly as study notes.txt",review.call_args.args[1])
            _,kind,receipt=c.media_events.get_nowait();self.assertEqual(kind,"control_result");self.assertTrue(receipt[-1].saved)
        self.assertEqual(backend.create_text.call_args.args,((LEAF,),SUMMARY));self.assertEqual(scope.remaining_commands,0)

if __name__=="__main__":unittest.main()
