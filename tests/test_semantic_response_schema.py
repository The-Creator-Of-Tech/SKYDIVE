"""Provider structural output contract plus independent semantic validation.

No live API or desktop calls; synthetic provider payload and malformed/valid
response fixtures are exercised through the actual semantic proposal adapter.
"""
import json
import os
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from skydive_assist import semantic_intent as s
from skydive_assist.semantic_schema import semantic_response_schema
from skydive_assist.session import Rejected
from tests.test_semantic_intent import response, ready, step
from tests.test_semantic_pending import data, draft


class StructuredOutputContract(unittest.TestCase):
    caps=s.SemanticCapabilities(("search","subject_report","summarize"),("chrome",),subject_compare=True)
    criteria=("price","difficulty","language")
    utterance="Find three free beginner networking courses only in Hindi, using two websites, and save report.txt"
    query="free beginner networking courses only in Hindi"
    rules=(
        {"criterion_id":"criterion 1","strength":"hard","relation":"equals","value":"free","unit":""},
        {"criterion_id":"criterion 2","strength":"hard","relation":"includes","value":"beginner","unit":""},
        {"criterion_id":"criterion 3","strength":"hard","relation":"equals","value":"Hindi","unit":""},
    )

    def invoke(self,text,obj,caps=None):
        transport=Mock(return_value=response(obj))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            plan=s.propose_semantic_intent(text,caps or self.caps,remote_consent=True,
                    guard_ok=lambda:True,transport=transport)
        return plan,transport.call_args.args[1]

    def report(self,rules=None,criteria=None,*,d=None):
        proposed=step("subject_report",self.query+"\nreport.txt",2,False,criteria or self.criteria)
        proposed["requirements"]=list(self.rules if rules is None else rules)
        result=ready(proposed)
        result["draft"]=d
        return result

    def test_shape_contract_matches_actual_transport_and_locally_offered_ops(self):
        obj=ready({**step("summarize"),"requirements":[]})
        obj["draft"]=None
        plan,payload=self.invoke("Summarize this screen",obj)
        schema=semantic_response_schema(self.caps.operations)
        self.assertEqual(payload["generationConfig"],{"responseMimeType":"application/json",
            "responseJsonSchema":schema,"candidateCount":1,"maxOutputTokens":2048})
        self.assertNotIn("tools",payload)
        self.assertNotIn("synthetic-only",json.dumps(schema))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]),{"status","goal","steps","clarification","draft"})
        draft_schema=schema["properties"]["draft"]
        step_schema=schema["properties"]["steps"]["items"]
        self.assertEqual(draft_schema["type"],["object","null"])
        self.assertFalse(draft_schema["additionalProperties"])
        self.assertEqual(step_schema["properties"]["kind"]["enum"],list(self.caps.operations))
        self.assertFalse(step_schema["additionalProperties"])
        expected={"criterion_id","strength","relation","value","unit"}
        for container in (draft_schema,step_schema):
            predicate=container["properties"]["requirements"]["items"]
            self.assertEqual(set(predicate["required"]),expected)
            self.assertFalse(predicate["additionalProperties"])
            self.assertEqual(predicate["properties"]["criterion_id"]["enum"],[f"criterion {i}" for i in range(1,9)])
            self.assertFalse(set(container["properties"])&{"recommendation_count","target_subject_count","source_budget","ranking_requested"})
        self.assertEqual(s.canonical_command(plan,self.caps),"Summarize this screen")

    def test_fresh_schema_and_empty_scope_never_admit_operations(self):
        schema=semantic_response_schema(())
        self.assertEqual(schema["properties"]["steps"]["maxItems"],0)
        schema["required"].clear()
        self.assertEqual(len(semantic_response_schema(())["required"]),5)
        caps=s.SemanticCapabilities((),())
        with self.assertRaises(Rejected):
            self.invoke("Summarize screen",ready({**step("summarize"),"requirements":[]}),caps)

    def test_local_derived_counts_bound_without_provider_echoes(self):
        plan,_=self.invoke(self.utterance,self.report())
        self.assertEqual((plan.steps[0].target_subject_count,plan.steps[0].count),(3,2))
        # A conforming schema does not authorize an invented source budget.
        bad=self.report()
        bad["steps"][0]["count"]=3
        with self.assertRaises(Rejected):self.invoke(self.utterance,bad)

    def test_typed_rule_omission_and_dropped_criterion_refused(self):
        for rules,criteria in ((self.rules[:1],self.criteria),(self.rules[:2],self.criteria),
                (self.rules[1:],self.criteria),((),self.criteria),(self.rules[:1],("price",))):
            with self.subTest(rules=rules,criteria=criteria),self.assertRaises(Rejected):
                self.invoke(self.utterance,self.report(rules,criteria))
        plan,_=self.invoke(self.utterance,self.report())
        self.assertEqual(len(plan.steps[0].requirements),3)

    def test_modern_draft_cannot_hide_known_qualifier_before_followup(self):
        d=draft(topic="networking courses",constraints=("free","beginner","Hindi"),
                criteria=self.criteria,output=False,missing=("clarification",))
        d["requirements"]=list(self.rules[:1])
        initial="Find three free beginner networking courses only in Hindi using two websites"
        with self.assertRaises(Rejected):self.invoke(initial,data("clarify",d))
        d["requirements"]=list(self.rules)
        plan,_=self.invoke(initial,data("clarify",d))
        self.assertEqual(len(plan.draft.requirements),3)

    def test_location_not_invented_as_language_and_distinct_free_adjunct(self):
        req=[self.rules[0]]
        obj=ready({**step("subject_report","free museums in Delhi\nreport.txt",2,False,("price",)),"requirements":req})
        obj["draft"]=None
        self.assertEqual(self.invoke("Find two free museums only in Delhi and save report.txt",obj)[0].status,"ready")
        obj=ready({**step("subject_report","courses with free certificate\nreport.txt",2,False,("certificate",)),
            "requirements":[{"criterion_id":"criterion 1","strength":"hard","relation":"includes","value":"free","unit":""}]})
        obj["draft"]=None
        self.assertEqual(self.invoke("Find two courses with a free certificate and save report.txt",obj)[0].status,"ready")

    def test_shape_cannot_override_local_permission_or_negation(self):
        variants=[]
        extra=self.report();extra["steps"][0]["execute"]="shell";variants.append(extra)
        unknown=self.report();unknown["steps"][0]["kind"]="open_app";variants.append(unknown)
        badid=self.report();badid["steps"][0]["requirements"][0]=dict(self.rules[0],criterion_id="criterion 4");variants.append(badid)
        boolid=self.report();boolid["steps"][0]["count"]=True;variants.append(boolid)
        for obj in variants:
            with self.assertRaises(Rejected):self.invoke(self.utterance,obj)
        with self.assertRaises(Rejected):self.invoke("Compare courses; do not save report.txt",self.report())

    def test_actual_network_entrypoint_requires_every_schema_field(self):
        complete=ready({**step("summarize"),"requirements":[]});complete["draft"]=None
        absent_draft=deepcopy(complete);absent_draft.pop("draft")
        absent_rules=deepcopy(complete);absent_rules["steps"][0].pop("requirements")
        legacy_echo=deepcopy(complete);legacy_echo["steps"][0]["target_subject_count"]=0
        for bad in (absent_draft,absent_rules,legacy_echo):
            with self.subTest(bad=bad),patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
                    patch("skydive_assist.semantic_intent.request_json",return_value=response(bad)) as actual,self.assertRaises(Rejected):
                s.propose_semantic_intent("Summarize this screen",self.caps,remote_consent=True,guard_ok=lambda:True)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
                patch("skydive_assist.semantic_intent.request_json",return_value=response(complete)) as actual:
            plan=s.propose_semantic_intent("Summarize this screen",self.caps,remote_consent=True,guard_ok=lambda:True)
        self.assertEqual(s.canonical_command(plan,self.caps),"Summarize this screen")
        actual.assert_called_once()
        # Explicit old fixture transport remains compatible, never the default HTTP path.
        self.assertEqual(self.invoke("Summarize this screen",absent_rules)[0].status,"ready")
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
            s.propose_semantic_intent("Summarize this screen",self.caps,remote_consent=True,guard_ok=lambda:True,
                transport=Mock(return_value=response(absent_rules)),strict_provider_contract=True)

    def test_recognized_language_name_must_not_disappear_with_criterion(self):
        for phrase,value in (("only in Hindi","Hindi"),("sirf Hindi mein","Hindi"),("सिर्फ हिंदी में","Hindi"),
                             ("only in French","French"),("केवल अंग्रेजी में","English")):
            utterance="Find three free beginner courses "+phrase+" and save report.txt"
            rules=(*self.rules[:2],dict(self.rules[2],value=value))
            with self.subTest(phrase=phrase):
                obj=self.report(rules[:2],("price","difficulty"))
                with self.assertRaises(Rejected):self.invoke(utterance,obj)
                obj=self.report(rules,self.criteria)
                self.assertEqual(self.invoke(utterance,obj)[0].status,"ready")

    def test_suffix_and_hinglish_availability_require_exact_language(self):
        for phrase,value,wrong in (("French only","French","German"),
                ("sirf Marathi wale","Marathi","Hindi"),
                ("jo Spanish mein available ho","Spanish","English"),
                ("jo Marathi mein milte hon","Marathi","Hindi"),
                ("available in Portuguese","Portuguese","Spanish"),
                ("only Bengali ones","Bengali","English"),
                ("सिर्फ हिंदी वाले","Hindi","English"),
                ("जो स्पैनिश में उपलब्ध हो","Spanish","French")):
            utterance="Find three free beginner courses "+phrase+" and save report.txt"
            rules=(*self.rules[:2],dict(self.rules[2],value=value))
            with self.subTest(phrase=phrase):
                with self.assertRaises(Rejected):self.invoke(utterance,self.report(rules[:2],("price","difficulty")))
                with self.assertRaises(Rejected):self.invoke(utterance,self.report((*rules[:2],dict(rules[2],value=wrong)),self.criteria))
                self.assertEqual(self.invoke(utterance,self.report(rules,self.criteria))[0].status,"ready")

    def test_language_alternative_not_silently_narrowed(self):
        for phrase in ("only in Hindi or French","French or Hindi only",
                       "Hindi only and French only","not in Hindi","not taught in Hindi"):
            utterance="Find three free beginner courses "+phrase+" and save report.txt"
            with self.subTest(phrase=phrase),self.assertRaises(Rejected):
                self.invoke(utterance,self.report())

    def test_empty_modern_research_draft_cannot_lose_original_constraints(self):
        d=draft(topic="networking courses",constraints=(),criteria=(),output=False,missing=("clarification",))
        d["requirements"]=[]
        initial="Find three free beginner networking courses taught in Hindi, using two websites"
        with self.assertRaises(Rejected):self.invoke(initial,data("clarify",d))
        # Empty draft criteria are not intrinsically invalid for a task without
        # a recognized explicit qualifier.
        self.assertEqual(self.invoke("Find networking courses",data("clarify",d))[0].status,"clarify")

    def test_provider_schema_failure_is_not_retried_or_downgraded(self):
        transport=Mock(side_effect=RuntimeError("schema compilation refused"))
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
            s.propose_semantic_intent(self.utterance,self.caps,remote_consent=True,
                    guard_ok=lambda:True,transport=transport)
        transport.assert_called_once()
        self.assertIn("responseJsonSchema",transport.call_args.args[1]["generationConfig"])


if __name__=="__main__":unittest.main()
