"""Synthetic text providers and real local admission; not live model accuracy."""
import json
import os
import unittest
from unittest.mock import Mock,patch
from dataclasses import replace
from skydive_assist.semantic_intent import (SemanticCapabilities,SemanticPlan,SemanticStep,
    propose_semantic_intent,canonical_command,capabilities_for,exact_local_request,_safe_query)
from skydive_assist.control_session import ControlSession
from skydive_assist.session import Rejected

CAPS=SemanticCapabilities(("search","open_result","research_report","subject_report","summarize","save_direct","switch_app"),("chrome",),("calculator",),True,True)
def response(data):return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data,ensure_ascii=False)}]}}]}
def step(kind,arg="",count=0,compare=False,criteria=()):return {"kind":kind,"argument":arg,"count":count,"compare":compare,"criteria":list(criteria)}
def ready(*steps):return {"status":"ready","goal":"Understand the requested public topic.","steps":list(steps),"clarification":""}

class SemanticIntentTests(unittest.TestCase):
    def provider(self,utterance,data,*,caps=CAPS,context=(),guard=lambda:True):
        transport=Mock(return_value=response(data))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            result=propose_semantic_intent(utterance,caps,context=context,remote_consent=True,guard_ok=guard,transport=transport)
        return result,transport
    def test_paraphrases_use_model_adapter_without_lexical_grammar(self):
        for utterance in ("Please find useful public ocean facts for me", "समुद्र के बारे में जानकारी ढूँढो", "Bro mere liye ocean facts dhund do"):
            plan,transport=self.provider(utterance,ready(step("search","ocean facts")))
            self.assertEqual(canonical_command(plan,CAPS),"Search for ocean facts")
            payload=json.loads(transport.call_args.args[1]["contents"][0]["parts"][0]["text"])
            self.assertEqual(payload["utterance"],utterance)
            self.assertEqual(set(payload),{"utterance","previous_context","operations","apps","reviewed_apps","source_comparison","subject_comparison"})
    def test_context_and_missing_filename_require_clarification(self):
        plan,transport=self.provider("Sirf Hindi wale",{"status":"clarify","goal":"Hindi courses","steps":[],"clarification":"What new .txt filename?"},context=("Find free beginner networking courses",))
        self.assertIsNone(canonical_command(plan,CAPS))
        self.assertIn("filename",plan.clarification)
        self.assertEqual(json.loads(transport.call_args.args[1]["contents"][0]["parts"][0]["text"])["previous_context"],["Find free beginner networking courses"])
    def test_latest_explicit_filename_cannot_be_replaced_or_defaulted(self):
        from tests.test_semantic_pending import data,draft
        for kind in ("save_notepad","save_direct"):
            caps=replace(CAPS,operations=(kind,),apps=("notepad",),local_filename_choice=True)
            old=("Save report as Old.txt",)
            for utterance in ("Actually save it as New.txt","Save it as New Old.txt","Save report as Annual report Old.txt","Save it as New.txt or Old.txt","Not Old.txt"):
                with self.subTest(kind=kind,utterance=utterance),self.assertRaises(Rejected):
                    self.provider(utterance,ready(step(kind,"Old.txt")),caps=caps,context=old)
            plan,_=self.provider("Actually save it as New.txt",ready(step(kind,"New.txt")),caps=caps,context=old)
            self.assertEqual(plan.steps[0].argument,"New.txt")
            plan,_=self.provider("Save it",ready(step(kind,"New.txt")),caps=caps,context=(*old,"Actually save it as New.txt"))
            self.assertEqual(plan.steps[0].argument,"New.txt")
            with self.assertRaises(Rejected):self.provider("Save it",ready(step(kind,"Old.txt")),caps=caps,context=(*old,"Actually save it as New.txt"))
            with self.assertRaises(Rejected):self.provider("Save it",ready(step(kind,"Old.txt")),caps=caps,context=(*old,"Don't save it"))
            with self.assertRaises(Rejected):
                self.provider("Save the summary as New.txt",data("needs_filename",draft(topic="summary",constraints=(),criteria=(),output=True,missing=("filename",)),(step(kind),)),caps=caps)

    def test_filename_sentence_period_not_path_or_extension_suffix(self):
        from skydive_assist.semantic_intent import _leaf_matches
        self.assertTrue(_leaf_matches("tools.txt","Find two tools, no recommendation please, save tools.txt.",()))
        self.assertTrue(_leaf_matches("tools.txt","Save it as tools.txt!",()))
        for suffix in (".exe",".bak","..","/else","\\else",":stream","-other","_other"):
            with self.subTest(suffix=suffix):self.assertFalse(_leaf_matches("tools.txt","Save it as tools.txt"+suffix,()))

    def test_subject_plan_maps_to_actual_scoped_native_admission(self):
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com","example.org"),allow_provider_frames=True,
            direct_file_save=True,output_folder=r"C:\Users\Fixture\Research",workspace_identity="fixture",allow_compound_research=True,
            allow_compound_comparison=True,allow_subject_comparison=True)
        caps=capabilities_for(scope)
        data=ready(step("subject_report","Hindi beginner networking courses\ncomparison.txt",3,False,("price","duration","language")))
        plan,_=self.provider("Mere liye Hindi courses compare karo aur report banao comparison.txt",data,caps=caps)
        canonical=canonical_command(plan,caps)
        command=scope.begin_command(canonical,1,1,voice_current=lambda:True)
        self.assertEqual(command.compound_topic,"Hindi beginner networking courses")
        self.assertEqual(command.subject_criteria,("price","duration","language"))
        self.assertEqual(command.output_name,"comparison.txt")
        self.assertTrue(command.compound_research)
    def test_multi_step_proposal_does_not_silently_run_partial_task(self):
        plan,_=self.provider("Search for waves and open result two",ready(step("search","waves"),step("open_result","2")))
        self.assertEqual(len(plan.steps),2);self.assertIsNone(canonical_command(plan,CAPS))
    def test_model_cannot_expand_approved_app_path_or_action(self):
        variants=(step("open_app","powershell"),step("save_direct","../private.txt"),step("search","secret token 123456"),
                  step("subject_report","ocean facts\nreport.txt",3,False,("password",)),step("open_result","99"))
        for bad in variants:
            with self.subTest(bad=bad),self.assertRaises(Rejected):self.provider("Find public ocean facts",ready(bad))
        with self.assertRaises(Rejected):self.provider("Research public ocean facts",ready(step("research_report","ocean facts\nreport.txt",3,True)),caps=replace(CAPS,research_compare=False))
    def test_semantic_provider_failure_diagnostic_is_fixed_and_no_retry(self):
        from skydive_assist.providers import ProviderResponseJSONRejected
        cases=((Rejected("Provider request failed (HTTP 400)."),"HTTP 400"),
               (Rejected("Provider quota or rate limit reached. No automatic retry or paid fallback."),"HTTP 429"),
               (Rejected("Provider rejected credentials or model access. Check your project permissions."),"HTTP 401/403"),
               (ProviderResponseJSONRejected("PRIVATE-RAW"),"Invalid outer response JSON"),
               (RuntimeError("PRIVATE-RAW"),"transport or service response"),
               (Rejected("PRIVATE-RAW"),"transport or service response"))
        for failure,expected in cases:
            with self.subTest(expected=expected):
                transport=Mock(side_effect=failure)
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected) as err:
                    propose_semantic_intent("Find public courses",CAPS,remote_consent=True,guard_ok=lambda:True,transport=transport)
                self.assertIn(expected,str(err.exception));self.assertIn("No plan authorized",str(err.exception))
                self.assertNotIn("PRIVATE-RAW",str(err.exception));transport.assert_called_once()

    def test_rejection_stage_only_no_raw_provider_content(self):
        from skydive_assist.semantic_intent import _decode
        from skydive_assist.semantic_schema import semantic_response_schema
        schema=semantic_response_schema(CAPS.operations)
        cases=(
            ({"candidates":[{"finishReason":"PRIVATE-RAW"}]}, "CANDIDATE", None),
            ({"candidates":[{"finishReason":"STOP","content":{"parts":[{"toolCall":"PRIVATE-RAW"}]}}]}, "PARTS", None),
            ({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"PRIVATE-RAW"}]}}]}, "JSON", None),
            ({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"status":"ready","status":"PRIVATE-RAW"}'}]}}]}, "JSON", None),
            (response({"status":"PRIVATE-RAW"}), "SCHEMA", schema),
            (response(ready(step("search","secret token 123456"))), "LOCAL", None),
        )
        for wire,stage,contract in cases:
            with self.subTest(stage=stage),self.assertRaises(Rejected) as err:
                _decode(wire,CAPS,transcript="Find ocean facts",strict_schema=contract)
            self.assertIn("SEMANTIC-PLAN/"+stage+":",str(err.exception))
            self.assertIn("No plan authorized",str(err.exception))
            self.assertNotIn("PRIVATE-RAW",str(err.exception))
            self.assertNotIn("123456",str(err.exception))

    def test_private_input_never_reaches_transport(self):
        for utterance in ("मेरे फ़ोन का पासवर्ड","secret token 123456","10.0.0.1 log query","my company financial report"):
            with self.subTest(utterance=utterance):
                self.assertFalse(_safe_query(utterance))
                transport=Mock()
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
                    propose_semantic_intent(utterance,CAPS,remote_consent=True,transport=transport,guard_ok=lambda:True)
                transport.assert_not_called()
    def test_consent_guard_and_stale_provider_response(self):
        transport=Mock()
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            with self.assertRaises(Rejected):propose_semantic_intent("Find courses",CAPS,guard_ok=lambda:True,transport=transport)
            with self.assertRaises(Rejected):propose_semantic_intent("Find courses",CAPS,remote_consent=True,guard_ok=lambda:False,transport=transport)
            transport.assert_not_called()
            alive=[True]
            def stale(*args):alive[0]=False;return response(ready(step("search","course")))
            with self.assertRaises(Rejected):propose_semantic_intent("Find courses",CAPS,remote_consent=True,guard_ok=lambda:alive[0],transport=stale)
    def test_exact_commands_keep_original_path(self):
        self.assertTrue(exact_local_request("Open Chrome"));self.assertTrue(exact_local_request("Search Python"))
        self.assertFalse(exact_local_request("Find three free courses and compare them"))
