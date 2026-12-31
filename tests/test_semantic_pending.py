"""Connected structured conversational draft and local-only filename boundary.

Provider, microphone samples and UI approval are synthetic; actual control
session admission is used. No external provider or desktop actions invoked.
"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock,patch
from dataclasses import replace

from skydive_assist.command_turn import CommandTurn
from skydive_assist.control_session import ControlSession
from skydive_assist.live_guidance import FinalVoiceCommand
from skydive_assist.semantic_intent import (SemanticPlan,SemanticCapabilities,SemanticDraft,PendingObjective,
    propose_semantic_intent,capabilities_for,canonical_command,next_pending,local_filename_plan,cancels_output)
from skydive_assist.session import Rejected
from tests.test_hands_free import candidate
from tests import test_concurrent_controller
from tests.test_semantic_intent import response,step


def draft(topic="networking courses",constraints=("free",),criteria=("price",),output=False,missing=("clarification",),base=0,mode="start"):
    return dict(topic=topic,constraints=list(constraints),criteria=list(criteria),output_requested=output,missing=list(missing),base_revision=base,mode=mode)


def data(status,objective,steps=(),goal="Proposed objective"):
    return dict(status=status,goal=goal,steps=list(steps),clarification="What matters next?" if status in ("clarify","unsupported") else "",draft=objective)


class PendingSemanticTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name).resolve(strict=True)
        self.scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com","example.org"),
            allow_provider_frames=True,direct_file_save=True,output_folder=str(self.folder),workspace_identity="local-fixture",
            allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=40)
        self.caps=capabilities_for(self.scope)

    def plan(self,utterance,obj,pending=None,context=(),caps=None):
        transport=Mock(return_value=response(obj))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            result=propose_semantic_intent(utterance,caps or self.caps,context=context,pending=pending,remote_consent=True,guard_ok=lambda:True,transport=transport)
        payload=json.loads(transport.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertNotIn(str(self.folder),json.dumps(payload));self.assertNotIn("local-fixture",json.dumps(payload))
        return result,payload

    def initial(self):
        plan,_=self.plan("Find free networking courses",data("clarify",draft()))
        return next_pending(plan,None,"Find free networking courses")

    def test_exact_revision_preserves_constraints_and_criteria(self):
        pending=self.initial();self.assertEqual(pending.revision,1)
        plan,payload=self.plan("Sirf Hindi wale",data("clarify",draft(constraints=("free","Hindi"),criteria=("price","language"),base=1,mode="refine")),pending)
        self.assertEqual(payload["pending_objective"],dict(revision=1,topic="networking courses",constraints=["free"],criteria=["price"],output_requested=False,missing=["clarification"]))
        current=next_pending(plan,pending,"Sirf Hindi wale")
        self.assertEqual(current.revision,2);self.assertEqual(current.draft.constraints,("free","Hindi"))
        for bad in (draft(constraints=("Hindi",),criteria=("price","language"),base=1,mode="refine"),
                    draft(constraints=("free","Hindi"),criteria=("language",),base=1,mode="refine"),
                    draft(topic="Java courses",base=1,mode="refine"),draft(base=0,mode="refine"),draft(base=1,mode="replace"),
                    draft(base=1,mode="refine",output=True)):
            with self.subTest(bad=bad),self.assertRaises(Rejected):self.plan("Sirf Hindi wale",data("clarify",bad),pending)

    def test_correction_keeps_constraints_unless_explicit_reset(self):
        pending=self.initial()
        revised=draft(topic="Java courses",base=1,mode="replace")
        plan,_=self.plan("Ruko, Java courses",data("clarify",revised),pending)
        self.assertEqual(next_pending(plan,pending,"Ruko, Java courses").draft.topic,"Java courses")
        with self.assertRaises(Rejected):self.plan("Ruko, Java courses",data("clarify",draft(topic="Java courses",constraints=(),criteria=(),base=1,mode="replace")),pending)
        reset,_=self.plan("New task: compare astronomy guides",data("clarify",draft(topic="astronomy guides",constraints=(),criteria=(),base=1,mode="replace")),pending)
        self.assertEqual(reset.draft.constraints,())

    def test_explicit_source_count_correction_changes_only_count(self):
        plan,_=self.plan("Find free networking courses from two sources",data("clarify",draft(constraints=("free","two sources"))))
        pending=next_pending(plan,None,"Find free networking courses from two sources")
        corrected=draft(constraints=("free","three sources"),base=1,mode="replace",output=True,missing=("filename",))
        plan,_=self.plan("Actually three sources and save the report",data("needs_filename",corrected,
            (step("subject_report","free networking courses",3,False,("price",)),)),pending)
        self.assertEqual(plan.draft.constraints,("free","three sources"))
        with self.assertRaises(Rejected):self.plan("Actually three sources and save the report",data("needs_filename",corrected,
            (step("subject_report","free networking courses",2,False,("price",)),)),pending)

    def test_polite_and_hindi_save_requests(self):
        for utterance in ("Could you save a new document?","make a fresh report","दस्तावेज बना दो"):
            plan,_=self.plan(utterance,data("needs_filename",draft(output=True,missing=("filename",)),
                (step("subject_report","free networking courses",2,False,("price",)),)))
            self.assertEqual(plan.status,"needs_filename")
        with self.assertRaises(Rejected):self.plan("Don't make a fresh report",data("needs_filename",draft(output=True,missing=("filename",)),
            (step("subject_report","free networking courses",2,False,("price",)),)))

    def test_no_file_proposal_without_save_intent_and_no_old_summary_substitution(self):
        pending=self.initial()
        subject=step("subject_report","free networking courses",2,False,("price",))
        d=draft(output=True,missing=("filename",),base=1,mode="refine")
        with self.assertRaises(Rejected):self.plan("Please compare",data("needs_filename",d,(subject,)),pending)
        with self.assertRaises(Rejected):self.plan("Save it",data("needs_filename",d,(step("save_direct"),)),pending)
        with self.assertRaises(Rejected):self.plan("Save it",data("ready",draft(output=True,missing=(),base=1,mode="refine"),
            (step("subject_report","free networking courses\nInvented file.txt",2,False,("price",)),)),pending)
        with self.assertRaises(Rejected):self.plan("Save three sources",data("needs_filename",draft(output=True,missing=("filename",),base=1,mode="refine"),(subject,)),pending)

    def test_local_only_default_leaf_collision_and_native_admission(self):
        pending=self.initial()
        (self.folder/"Comparison report.txt").write_text("preserve",encoding="utf-8")
        obj=data("needs_filename",draft(output=True,missing=("filename",),base=1,mode="refine"),
                 (step("subject_report","free networking courses",2,False,("price",)),))
        plan,payload=self.plan("Create a new text document and save it; do not overwrite",obj,pending)
        self.assertIsNone(canonical_command(plan,self.caps))
        self.assertNotIn("Comparison report",json.dumps(payload));self.assertTrue(payload["local_filename_choice"])
        filled=local_filename_plan(plan,self.caps,self.scope)
        self.assertEqual(filled.steps[0].argument,"free networking courses\nComparison report 2.txt")
        self.assertIsNone(local_filename_plan(plan,self.caps,self.scope,exists=lambda _:True))
        self.assertIsNone(local_filename_plan(plan,replace(self.caps,local_filename_choice=False),self.scope))
        self.assertEqual((self.folder/"Comparison report.txt").read_text(),"preserve")
        self.assertFalse((self.folder/"Comparison report 2.txt").exists())
        command=self.scope.begin_command(canonical_command(filled,self.caps),1,1,voice_current=lambda:True)
        self.assertEqual(command.output_name,"Comparison report 2.txt")
        self.assertEqual(command.subject_criteria,("price",));self.assertEqual(self.scope.remaining_commands,7)

    def test_explicit_save_cancel_cannot_keep_old_output_authority(self):
        first,_=self.plan("Save free networking courses",data("clarify",draft(output=True,missing=("filename",))))
        pending=next_pending(first,None,"Save free networking courses")
        self.assertTrue(cancels_output("Actually don't save anything"))
        with self.assertRaises(Rejected):self.plan("Actually don't save anything",data("needs_filename",draft(output=True,missing=("filename",),base=1,mode="refine"),(step("subject_report","free networking courses",2,False,("price",)),)),pending)
        cancelled,_=self.plan("Actually don't save anything",data("clarify",draft(output=False,base=1,mode="refine")),pending)
        self.assertFalse(cancelled.draft.output_requested)

    def controller(self):
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        c.control_session=self.scope;c.control_runner=Mock();c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.control_final_pending=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True);c.hotkey=SimpleNamespace(available=True)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock()
        return c

    def seal(self,c,text):
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertIsNotNone(item)
        self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,text))
        c.voice_revision+=1;dto=FinalVoiceCommand(item.revision,text)
        c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        return dto

    def feed(self,c,text,model):
        self.seal(c,text)
        transport=Mock(return_value=response(model));guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):c._dispatch_control_final()
        transport.assert_called_once();lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
        c.semantic_pending=value;c._start=Mock(return_value=True)
        return json.loads(transport.call_args.args[1]["contents"][0]["parts"][0]["text"])

    def test_four_sealed_turns_one_review_one_native_admission(self):
        c=self.controller()
        turns=(
            ("Bro mere liye networking ka best free course dhundo",draft()),
            ("Sirf Hindi wale",draft(constraints=("free","Hindi"),criteria=("price","language"),base=1,mode="refine")),
            ("Jo beginner friendly hai",draft(constraints=("free","Hindi","beginner"),criteria=("price","language","difficulty"),base=2,mode="refine")),
        )
        with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
            for i,(text,d) in enumerate(turns,1):
                payload=self.feed(c,text,data("clarify",d));c._dispatch_semantic_review()
                self.assertEqual(c._current_semantic_objective(self.scope,c.command_turn).revision,i)
                self.assertIsNone(self.scope._command);self.assertEqual(self.scope.remaining_commands,8)
                review.assert_not_called()
                if i>1:self.assertEqual(payload["pending_objective"]["revision"],i-1)
            final=draft(constraints=("free","Hindi","beginner"),criteria=("price","language","difficulty"),output=True,missing=("filename",),base=3,mode="refine")
            payload=self.feed(c,"Comparison document bana ke save kar do",data("needs_filename",final,
                (step("subject_report","free Hindi beginner networking courses",3,False,("price","language","difficulty")),)))
            self.assertEqual(payload["pending_objective"]["constraints"],["free","Hindi","beginner"])
            self.assertNotIn("Comparison report.txt",json.dumps(payload))
            c._dispatch_semantic_review();review.assert_called_once()
            message=review.call_args.args[1]
            self.assertIn("Comparison report.txt",message);self.assertIn(str(self.folder),message)
            self.assertIn("free; Hindi; beginner",message)
            command=self.scope._command
            self.assertEqual(command.subject_criteria,("price","language","difficulty"))
            self.assertEqual(command.compound_topic,"free Hindi beginner networking courses")
            self.assertEqual(command.output_name,"Comparison report.txt")
            self.assertEqual(self.scope.remaining_commands,7)
            self.assertIsNone(c._current_semantic_objective(self.scope,c.command_turn))

    def test_local_cancel_does_not_invoke_provider_and_pending_cannot_restore(self):
        c=self.controller();self.feed(c,"Save free networking courses",data("clarify",draft(output=True,missing=("filename",))))
        c._dispatch_semantic_review();self.assertTrue(c._current_semantic_objective(self.scope,c.command_turn).draft.output_requested)
        self.seal(c,"Actually don't save anything")
        with patch("skydive_assist.semantic_intent.propose_semantic_intent") as provider:c._dispatch_control_final();provider.assert_not_called()
        new=c._current_semantic_objective(self.scope,c.command_turn);self.assertEqual(new.revision,2);self.assertFalse(new.draft.output_requested)
        self.assertIsNone(self.scope._command);self.assertEqual(self.scope.remaining_commands,8)
        c._manual_takeover();self.assertIsNone(c._current_semantic_objective(self.scope,c.command_turn))

if __name__=="__main__":unittest.main()
