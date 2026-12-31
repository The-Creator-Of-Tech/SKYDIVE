"""Reviewed structured eligibility, targeted amendments and actual runner path.

Provider/browser fixtures are synthetic. Windows-only test uses actual pinned
NTFS output. These are independent added regressions, not the user's attachment.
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

from skydive_assist import semantic_intent as intent
from skydive_assist.constraint_amendment import targeted_loss_allowed
from skydive_assist.control_session import ControlSession,_subject_constraints,_compound_request
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_planner import ControlProposal
from skydive_assist.subject_comparison import compare_subjects,EligibilityConstraint
from skydive_assist.direct_summary_output import DirectSummaryOutput
from skydive_assist.workspace_output import WorkspaceEvidence
from skydive_assist.session import Rejected
from tests import test_compound_research
from tests.test_semantic_intent import response,ready,step
from tests.test_semantic_pending import draft,data


def rule(cid,strength,relation,value,unit=""):
    return EligibilityConstraint(cid,strength,relation,value,unit)


def payload(rules):return intent._requirement_payload(rules)


class TargetedAmendmentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.criteria=("price","language","difficulty")
        self.rules=(rule("criterion 1","hard","equals","free"),rule("criterion 2","hard","equals","Hindi"),rule("criterion 3","hard","equals","beginner"))
        self.old=intent.PendingObjective(1,intent.SemanticDraft("networking courses",("free","Hindi","beginner"),self.criteria,False,("clarification",),0,"start",self.rules))

    def revise(self,text,*,constraints=None,requirements=None,criteria=None,mode="replace",topic=None):
        current=replace(self.old.draft,topic=topic or self.old.draft.topic,constraints=constraints if constraints is not None else self.old.draft.constraints,
            requirements=requirements if requirements is not None else self.old.draft.requirements,criteria=criteria or self.criteria,base_revision=1,mode=mode)
        return intent.next_pending(intent.SemanticPlan("clarify","Compare courses",(),"More?",current),self.old,text)

    def test_typed_language_replacement_preserves_other_hard_rules(self):
        replacement=(self.rules[0],rule("criterion 2","hard","equals","English"),self.rules[2])
        for text in ("Actually Hindi ki jagah English chahiye","हिंदी की जगह अंग्रेज़ी चाहिए", "Actually make them in English rather than Hindi"):
            if text.startswith("हिंदी"):continue  # literal Hindi sequence separately tested below
            current=self.revise(text,constraints=("free","English","beginner"),requirements=replacement)
            self.assertEqual(current.revision,2);self.assertEqual(current.draft.requirements,replacement)
        self.assertTrue(targeted_loss_allowed("हिंदी की जगह अंग्रेज़ी चाहिए",("हिंदी",),("अंग्रेज़ी",)))
        with self.assertRaises(Rejected):self.revise("Actually Hindi ki jagah English chahiye",constraints=("free","English","beginner"),requirements=self.rules)

    def test_explicit_relaxation_and_exclusion_are_targeted(self):
        relaxed=(self.rules[0],replace(self.rules[1],strength="soft"),self.rules[2])
        self.assertEqual(self.revise("Make Hindi optional",requirements=relaxed).draft.requirements,relaxed)
        excluded=(self.rules[0],replace(self.rules[1],strength="exclude"),self.rules[2])
        self.assertEqual(self.revise("Exclude Hindi",requirements=excluded).draft.requirements,excluded)
        with self.assertRaises(Rejected):self.revise("Make Hindi optional",requirements=(relaxed[1],))

    def test_negation_conditional_prefix_and_silent_loss_rejected(self):
        for text in ("Don't remove Hindi","Remove Hindi if no Hindi options exist","I do not want to replace Hindi with English"):
            with self.subTest(text=text),self.assertRaises(Rejected):self.revise(text,constraints=("free","beginner"),requirements=(self.rules[0],self.rules[2]))
        self.assertFalse(targeted_loss_allowed("Remove free certificate",("free",),()))
        self.assertTrue(targeted_loss_allowed("Remove free certificate",("free certificate",),()))
        with self.assertRaises(Rejected):self.revise("Certificate bhi free ho",constraints=("free","Hindi","free certificate"),requirements=self.rules,mode="refine")
        with self.assertRaises(Rejected):self.revise("Remove Hindi",topic="unrelated products",constraints=("free","beginner"),requirements=(self.rules[0],self.rules[2]))

    def test_criterion_removal_requires_exact_target_and_reindex_keeps_other_rules(self):
        new_criteria=("language","difficulty")
        reindexed=(replace(self.rules[1],criterion_id="criterion 1"),replace(self.rules[2],criterion_id="criterion 2"))
        with self.assertRaises(Rejected):self.revise("Drop duration",requirements=reindexed,criteria=new_criteria)
        # The user explicitly removes both named price criterion and free condition.
        current=self.revise("Remove price criterion and remove free",constraints=("Hindi","beginner"),requirements=reindexed,criteria=new_criteria)
        self.assertEqual(current.draft.criteria,new_criteria);self.assertEqual(current.draft.requirements,reindexed)


class TypedReportIntegrationTests(unittest.TestCase):
    topic="desk lamps"
    criteria=("wattage","power source","price")
    rules=(rule("criterion 1","hard","at_most","12","watt"),rule("criterion 2","exclude","equals","battery"),rule("criterion 3","soft","at_most","2000","INR"))
    sources=(
        ("Lamp Alpha","https://example.org/alpha","Lamp Alpha: wattage: 15 watts; power source: mains; price: 1000 INR."),
        ("Lamp Beta","https://example.com/beta","Lamp Beta: wattage: 8 watts; power source: mains."),
        ("Lamp Gamma","https://example.org/gamma","Lamp Gamma: wattage: 10 watts; power source: battery; price: 1200 INR."),
    )

    def synthetic_output(self):
        root=r"C:\Users\Fixture\Research";backend=Mock(root_path=root,_chain=[(123,(7,42),root)]);backend.check.return_value=True
        backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        with patch("skydive_assist.direct_summary_output.WorkspaceRoot",return_value=backend):output=DirectSummaryOutput(root,confirmed=True)
        self.addCleanup(output.close);return output,backend

    def run_case(self,output,*,choice="Lamp Beta",tamper=False,target_count=0,source_count=3,tamper_target=False,recommendation_count=None,tamper_recommendation=False):
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=test_compound_research.HOSTS,
            allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
            allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=24)
        caps=intent.capabilities_for(scope)
        proposed=step("subject_report",self.topic+"\nlamps.txt",source_count,False,self.criteria);proposed["requirements"]=payload(self.rules)
        d=draft(topic=self.topic,constraints=(),criteria=self.criteria,output=True,missing=());d["requirements"]=payload(self.rules)
        semantic=data("ready",d,(proposed,))
        utterance=("Compare "+str(target_count)+" desk lamps using "+str(source_count)+" sources" if target_count else "Compare desk lamps")+": at most 12 watts, exclude battery, prefer at most 2000 INR; save lamps.txt"
        if recommendation_count is not None:
            utterance+=(", no recommendation please" if recommendation_count==0 else ", recommend one")
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            plan=intent.propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,transport=Mock(return_value=response(semantic)))
        canonical=intent.canonical_command(plan,caps)
        self.assertIsNotNone(canonical);self.assertEqual(_subject_constraints(canonical),self.rules)
        self.assertEqual(_compound_request(canonical),(self.topic,source_count,"lamps.txt",True))
        self.assertEqual(plan.steps[0].target_subject_count,target_count)
        command=scope.begin_command(canonical,1,1,voice_current=lambda:True)
        self.assertEqual(command.subject_constraints,self.rules)
        self.assertEqual(command.subject_target_count,target_count)
        self.assertEqual(command.subject_recommendation_count,recommendation_count)
        with patch.dict(test_compound_research.TOPICS,{self.topic:self.sources}):native=test_compound_research.NativeResearchFixture(self.topic)
        pending=[]
        def planner(transcript,context,*,allowed_kinds,pre_send,**kw):
            self.assertTrue(pre_send());self.assertEqual(context["subject_requirements"],payload(self.rules))
            if "launch" in allowed_kinds:return ControlProposal("launch","chrome")
            if "search" in allowed_kinds:return ControlProposal("search",self.topic)
            if "open_link" in allowed_kinds:
                choices=context["eligible_results"]
                # Synthetic fixture chooses the one eligible candidate
                # within the two independently approved visits.
                chosen=next((item for item in choices if target_count and item.get("title")==choice),choices[-1])
                return ControlProposal("open_link",chosen["id"])
            if "summarize" in allowed_kinds:return ControlProposal("summarize",context["current_public_page"]["visible_text"][0])
            if "back" in allowed_kinds:return ControlProposal("back")
            if "compare" in allowed_kinds:return ControlProposal("compare")
            self.fail("Unexpected stage")
        def transport(url,body,key):
            detail=json.loads(body["contents"][0]["parts"][0]["text"])
            self.assertEqual(detail["reviewed_constraints"],payload(self.rules))
            self.assertEqual(detail.get("target_subject_count",0),target_count)
            self.assertEqual(detail.get("recommendation_count"),recommendation_count)
            self.assertEqual(len(detail["visible_evidence"]),source_count)
            names=[];subjects=[];cells=[]
            for index,source in enumerate(detail["visible_evidence"],1):
                text=source["text"];name=text.split(":",1)[0];names.append(name);sid=f"subject {index}"
                quote={"source_id":source["id"],"quote":text}
                subjects.append({"id":sid,"name":name,"identity":[quote]})
                for j in (1,2,3):
                    missing=name=="Lamp Beta" and j==3
                    cells.append({"subject_id":sid,"criterion_id":f"criterion {j}","status":"missing" if missing else "observed","evidence":[] if missing else [quote],"inference":"Reported value is limited."})
            sid=f"subject {names.index(choice)+1}"
            obj={"subjects":subjects,"cells":cells,"recommendation":{"subject_id":sid,"basis":[{"subject_id":sid,"criterion_id":f"criterion {i}"} for i in (1,2,3)],"inference":"Model comparison based on the included evidence."},"uncertainty":"Reported specs only."}
            if recommendation_count==0:obj["recommendation"]=None
            pending.append(detail)
            if tamper:scope._compound["subject_request"]=replace(scope._compound["subject_request"],constraints=())
            if tamper_target:scope._compound["subject_request"]=replace(scope._compound["subject_request"],target_subject_count=0)
            if tamper_recommendation:scope._compound["subject_request"]=replace(scope._compound["subject_request"],recommendation_count=1)
            return response(obj)
        runner=ControlRunner(scope,direct_output=output,planner=planner,subject_comparator=partial(compare_subjects,transport=transport))
        self.addCleanup(runner.close)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=native),patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            result=runner.run(command,threading.Event(),foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda *_:True,emit=lambda *_:None)
        self.assertEqual(len(pending),1)
        return result

    def test_generic_typed_eligibility_full_subject_report(self):
        output,backend=self.synthetic_output();self.assertTrue(self.run_case(output).saved)
        text=backend.create_text.call_args.args[1]
        self.assertIn('Model recommendation: "Lamp Beta"',text);self.assertIn('hard at_most "12" watt',text)
        self.assertIn('exclude equals "battery"',text);self.assertIn('soft at_most "2000" INR',text)

    def test_target_count_shortfall_does_not_expand_source_budget(self):
        output,backend=self.synthetic_output();result=self.run_case(output,target_count=3,source_count=2)
        self.assertTrue(result.saved)
        self.assertIn("Requested 3; shortfall 2",result.message)
        text=backend.create_text.call_args.args[1]
        self.assertIn("Retained visible source snapshots: 2",text)
        self.assertIn("Requested qualifying distinct names: 3",text)
        self.assertIn("Exact target shortfall: 2",text)
        self.assertIn("Target unmet: no recommendation is presented.",text)
        self.assertNotIn("Model recommendation:",text)

    def test_target_request_substitution_refused_without_output(self):
        output,backend=self.synthetic_output()
        with self.assertRaises(Rejected):self.run_case(output,target_count=3,source_count=2,tamper_target=True)
        backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_target_shortfall_report(self):
        tmp=TemporaryDirectory(prefix="AeroTargetShortfall");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        result=self.run_case(output,target_count=3,source_count=2)
        self.assertTrue(result.saved);self.assertIn("Requested 3; shortfall 2",result.message)
        text=(folder/"lamps.txt").read_text(encoding="utf-8")
        self.assertIn("Retained visible source snapshots: 2",text)
        self.assertIn("Exact target shortfall: 2",text)
        self.assertNotIn("Model recommendation:",text)

    def test_explicit_no_recommendation_request_native_binding(self):
        output,backend=self.synthetic_output()
        self.assertTrue(self.run_case(output,target_count=1,source_count=2,recommendation_count=0).saved)
        text=backend.create_text.call_args.args[1]
        self.assertIn("Explicit requested recommendation count: 0",text)
        self.assertIn("No recommendation was requested.",text)
        self.assertNotIn("Model recommendation:",text)

    def test_recommendation_request_substitution_refused_without_output(self):
        output,backend=self.synthetic_output()
        with self.assertRaises(Rejected):
            self.run_case(output,target_count=1,source_count=2,recommendation_count=0,tamper_recommendation=True)
        backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_explicit_recommendation_count_report(self):
        tmp=TemporaryDirectory(prefix="AeroRecommendationCount");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        result=self.run_case(output,target_count=1,source_count=2,recommendation_count=0)
        self.assertTrue(result.saved)
        text=(folder/"lamps.txt").read_text(encoding="utf-8")
        self.assertIn("Explicit requested recommendation count: 0",text)
        self.assertIn("No recommendation was requested.",text)
        self.assertNotIn("Model recommendation:",text)

    def test_ineligible_power_and_excluded_battery_fail_without_output(self):
        for choice in ("Lamp Alpha","Lamp Gamma"):
            with self.subTest(choice=choice):
                output,backend=self.synthetic_output()
                with self.assertRaises(Rejected):self.run_case(output,choice=choice)
                backend.create_text.assert_not_called()

    def test_requirement_substitution_before_sink_refused(self):
        output,backend=self.synthetic_output()
        with self.assertRaises(Rejected):self.run_case(output,tamper=True)
        backend.create_text.assert_not_called()

    def test_sealed_controller_review_displays_exact_strength_and_native_binding(self):
        from tests import test_concurrent_controller
        from tests.test_hands_free import candidate
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.live_guidance import FinalVoiceCommand
        from types import SimpleNamespace
        output,backend=self.synthetic_output()
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=test_compound_research.HOSTS,
            allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
            allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=24)
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        c.control_session=scope;c.control_runner=Mock();c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True);c.hotkey=SimpleNamespace(available=True)
        cap=candidate(c.command_turn);item=cap.take_candidate();self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,"cloudy"))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        text="Compare desk lamps at most 12 watts, exclude battery, prefer price under 2000 INR and save lamps.txt"
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,text))
        c.voice_revision=1;dto=FinalVoiceCommand(item.revision,text);c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock()
        proposed=step("subject_report",self.topic+"\nlamps.txt",3,False,self.criteria);proposed["requirements"]=payload(self.rules)
        d=draft(topic=self.topic,constraints=(),criteria=self.criteria,output=True,missing=());d["requirements"]=payload(self.rules)
        transport=Mock(return_value=response(data("ready",d,(proposed,))));guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(intent.propose_semantic_intent,transport=transport)), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):c._dispatch_control_final()
        lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan");c.semantic_pending=value;c._start=Mock(return_value=True)
        with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:c._dispatch_semantic_review()
        shown=review.call_args.args[1]
        self.assertIn("Mandatory: wattage at most 12 watt",shown)
        self.assertIn("Exclude: power source equals battery",shown)
        self.assertIn("Preference: price at most 2000 INR",shown)
        self.assertEqual(scope._command.subject_constraints,self.rules);c._start.assert_called_once()
        backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual pinned NTFS file requires Windows")
    def test_actual_ntfs_typed_eligibility_report(self):
        tmp=TemporaryDirectory(prefix="AeroTypedEligibility");self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.assertTrue(self.run_case(output).saved)
        self.assertIn('Model recommendation: "Lamp Beta"',(folder/"lamps.txt").read_text(encoding="utf-8"))

if __name__=="__main__":unittest.main()
