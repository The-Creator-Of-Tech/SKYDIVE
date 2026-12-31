"""Offline evidence eligibility regressions; no model, desktop or saved files."""
from dataclasses import replace
from hashlib import sha256
import json
import threading
import unittest
from unittest.mock import patch
import os

from skydive_assist.session import Rejected
from skydive_assist.subject_comparison import (
    EligibilityConstraint, VisibleResearchEvidence, SubjectComparisonRequest,
    parse_subject_comparison, validate_subject_comparison, render_subject_comparison,
    compare_subjects,
)


def fixture(criteria, constraints, first, second, *, extra=(), first_quotes=None):
    source_texts=(first,second,*extra)
    sources=tuple(VisibleResearchEvidence(f"source {i}",text,sha256(text.encode()).hexdigest())
                  for i,text in enumerate(source_texts,1))
    req=SubjectComparisonRequest("Compare the candidate objects",tuple(criteria),sources,
        "typed-review",1,threading.Event(),tuple(constraints))
    subjects=[];cells=[]
    for i,text in enumerate((first,second),1):
        sid=f"subject {i}";name=("Object A","Object B")[i-1]
        q={"source_id":f"source {i}","quote":text}
        subjects.append({"id":sid,"name":name,"identity":[q]})
        for j in range(1,len(criteria)+1):
            qs=[q] if i!=1 or first_quotes is None else first_quotes
            cells.append({"subject_id":sid,"criterion_id":f"criterion {j}","status":"observed",
                          "evidence":qs,"inference":"Model interpretation, not verified fact."})
    result={"subjects":subjects,"cells":cells,"recommendation":{
        "subject_id":"subject 1","basis":[{"subject_id":"subject 1","criterion_id":f"criterion {i}"}
                                          for i in range(1,len(criteria)+1)],
        "inference":"This appears suitable."},"uncertainty":"Limited to captured evidence."}
    return req,result


def constraint(kind,value,relation="equals",unit="",i=1):
    return EligibilityConstraint(f"criterion {i}",kind,relation,value,unit)


class EligibilityTests(unittest.TestCase):
    def parse(self,req,result):
        return parse_subject_comparison(json.dumps(result,ensure_ascii=False),req)

    def denied(self,req,result,state=None):
        with self.assertRaises(Rejected):
            self.parse(req,result)
        # Honest comparison remains available without the invalid recommendation.
        result["recommendation"]=None
        parsed=self.parse(req,result)
        self.assertIsNone(parsed.recommendation)
        if state is not None:
            self.assertEqual(parsed.eligibility[0].state,state)
        return parsed

    def test_numeric_decimal_bound(self):
        req,obj=fixture(("price",),(constraint("hard","500","at_most","INR"),),
                        "Object A price: ₹500.50","Object B price: ₹420")
        self.denied(req,obj,"violated")

    def test_numeric_decimal_bound_positive(self):
        req,obj=fixture(("wattage",),(constraint("hard","8.25","at_most","W"),),
                        "Object A wattage: 8.2 watts","Object B wattage: 10 watts")
        result=self.parse(req,obj)
        self.assertEqual(result.eligibility[0].state,"satisfied")
        self.assertTrue(validate_subject_comparison(result,req))

    def test_unknown_unit_not_converted(self):
        req,obj=fixture(("duration",),(constraint("hard","2","at_most","hour"),),
                        "Object A duration: 90 minutes","Object B duration: 1 hour")
        self.denied(req,obj,"unknown")

    def test_omitted_cross_source_conflict(self):
        req,obj=fixture(("price",),(constraint("hard","free"),),
                        "Object A price: free","Object B price: free",
                        extra=("Object A price: 900 rupees",))
        self.denied(req,obj,"conflict")

    def test_same_sentence_conflict(self):
        req,obj=fixture(("price",),(constraint("hard","free"),),
                        "Object A price: free; price: 900 rupees","Object B price: free")
        self.denied(req,obj,"conflict")

    def test_different_numeric_values_even_if_both_qualify(self):
        req,obj=fixture(("duration",),(constraint("hard","5","at_most","hour"),),
                        "Object A duration: 2 hours","Object B duration: 1 hour",
                        extra=("Object A duration: 3 hours",))
        self.denied(req,obj,"conflict")

    def test_free_trial_does_not_establish_free(self):
        req,obj=fixture(("price",),(constraint("hard","free","includes"),),
                        "Object A price: free trial","Object B price: free")
        self.denied(req,obj,"unknown")

    def test_subtitles_do_not_establish_instruction_language(self):
        req,obj=fixture(("language",),(constraint("hard","Marathi","includes"),),
                        "Object A language: Marathi subtitles only","Object B taught in Marathi")
        self.denied(req,obj,"unknown")

    def test_arbitrary_language_extracted_not_fixed_names(self):
        req,obj=fixture(("language",),(constraint("hard","Icelandic"),),
                        "Object A taught in Icelandic","Object B taught in Danish")
        result=self.parse(req,obj)
        self.assertEqual(result.eligibility[0].state,"satisfied")
        self.assertEqual(result.eligibility[1].state,"violated")

    def test_arbitrary_language_legacy_strict(self):
        req,obj=fixture(("price","language","difficulty"),(),
                        "Object A is free, taught in Tamil and suitable for beginners.",
                        "Object B is free, taught in Punjabi and suitable for beginners.")
        req=replace(req,objective="Only free Tamil beginner materials")
        result=self.parse(req,obj)
        self.assertEqual([a.state for a in result.eligibility[:3]],["satisfied"]*3)
        self.assertEqual(next(a.state for a in result.eligibility if a.subject_id=="subject 2"
                              and a.constraint.criterion_id=="criterion 2"),"violated")

    def test_multilingual_value_exact_hindi_label(self):
        req,obj=fixture(("रंग",),(constraint("hard","नीला"),),
                        "Object A रंग: नीला","Object B रंग: हरा")
        self.assertEqual(self.parse(req,obj).eligibility[0].state,"satisfied")

    def test_generic_explicit_attribute_mismatch(self):
        req,obj=fixture(("waterproof",),(constraint("hard","yes"),),
                        "Object A waterproof: no","Object B waterproof: yes")
        self.denied(req,obj,"violated")

    def test_negated_audience_cannot_qualify_generic_inclusion(self):
        req,obj=fixture(("audience",),(constraint("hard","children","includes"),),
                        "Object A audience: not suitable for children","Object B audience: children")
        self.denied(req,obj,"unknown")

    def test_generic_includes_requires_explicit_positive_member(self):
        for criterion,value,a in (
            ("hours","Sunday","closed on Sunday"),
            ("offline support","offline","offline unavailable"),
            ("accessibility","wheelchair","wheelchair access prohibited"),
        ):
            with self.subTest(criterion=criterion):
                req,obj=fixture((criterion,),(constraint("hard",value,"includes"),),
                    f"Object A {criterion}: {a}",f"Object B {criterion}: {value}")
                self.denied(req,obj,"unknown")

    def test_direct_suffix_exclusion(self):
        req,obj=fixture(("ingredients",),(constraint("exclude","egg","includes"),),
                        "Object A ingredients: egg-free","Object B ingredients: contains egg")
        result=self.parse(req,obj)
        self.assertEqual([a.state for a in result.eligibility],["satisfied","violated"])

    def test_explicit_exclusion(self):
        req,obj=fixture(("ingredients",),(constraint("exclude","egg","includes"),),
                        "Object A ingredients: no egg","Object B ingredients: egg")
        result=self.parse(req,obj)
        self.assertEqual(result.eligibility[0].state,"satisfied")
        self.assertEqual(result.eligibility[1].state,"violated")

    def test_exclusion_requires_positive_nonmatch_evidence(self):
        req,obj=fixture(("ingredients",),(constraint("exclude","egg","includes"),),
                        "Object A ingredients: wheat","Object B ingredients: egg")
        self.denied(req,obj,"unknown")

    def test_missing_soft_preference_does_not_disqualify(self):
        req,obj=fixture(("waterproof","color"),(constraint("hard","yes"),constraint("soft","blue",i=2)),
                        "Object A waterproof: yes","Object B waterproof: no")
        obj["cells"][1].update(status="missing",evidence=[],inference="Unknown")
        result=self.parse(req,obj)
        self.assertEqual([a.state for a in result.eligibility[:2]],["satisfied","unknown"])
        rendered=render_subject_comparison(result,req)
        self.assertIn("Evidence eligibility (soft equals",rendered)
        self.assertIn("unknown",rendered)

    def test_missing_hard_preference_disqualifies(self):
        req,obj=fixture(("waterproof",),(constraint("hard","yes"),),
                        "Object A waterproof: yes","Object B waterproof: no")
        obj["cells"][0].update(status="missing",evidence=[],inference="Unknown")
        self.denied(req,obj,"unknown")

    def test_multi_subject_attribution_is_unknown(self):
        req,obj=fixture(("color",),(constraint("hard","blue"),),
                        "Object A and Object B color: blue","Object B color: blue")
        self.denied(req,obj,"unknown")

    def test_model_inference_is_not_evidence(self):
        req,obj=fixture(("color",),(constraint("hard","blue"),),
                        "Object A material: wood","Object B color: blue")
        obj["cells"][0]["inference"]="Blue color, verified."
        self.denied(req,obj,"unknown")

    def test_typed_constraint_binding(self):
        req,obj=fixture(("color",),(constraint("hard","blue"),),
                        "Object A color: blue","Object B color: green")
        parsed=self.parse(req,obj)
        self.assertFalse(validate_subject_comparison(parsed,replace(req,constraints=(constraint("soft","blue"),))))

    def test_explicit_strict_untyped_unrecognized_blocks(self):
        req,obj=fixture(("waterproof",),(),"Object A waterproof: yes","Object B waterproof: no")
        req=replace(req,objective="Only waterproof objects")
        # Legacy unknown grammar cannot infer a hard predicate.
        self.denied(req,obj)

    def test_untyped_omitted_literal_disagreement_blocks_recommendation(self):
        req,obj=fixture(("closing date",),(),
                        "Object A closing date: Friday","Object B closing date: Monday",
                        extra=("Object A closing date: Saturday",))
        parsed=self.denied(req,obj)
        self.assertEqual(len(parsed.disagreements),1)
        rendered=render_subject_comparison(parsed,req)
        self.assertIn("different literal visible criterion claims",rendered)
        self.assertIn("Object A closing date: Friday",rendered)
        self.assertIn("Object A closing date: Saturday",rendered)

    def test_numeric_equivalent_surface_forms_not_literal_disagreement(self):
        req,obj=fixture(("duration",),(),
                        "Object A duration: 2 hours","Object B duration: 3 hours",
                        extra=("Object A duration: 2 hrs",))
        self.assertFalse(self.parse(req,obj).disagreements)

    def test_soft_review_supersedes_unmarked_legacy_inference(self):
        req,obj=fixture(("price","language","difficulty"),(
                    constraint("hard","free"),constraint("soft","Bengali",i=2),
                    constraint("hard","beginner","includes",i=3)),
                    "Object A is free, taught in Tamil and suitable for beginners.",
                    "Object B is free, taught in Bengali and suitable for beginners.")
        req=replace(req,objective="free Bengali beginner materials")
        parsed=self.parse(req,obj)
        self.assertEqual([a.state for a in parsed.eligibility[:3]],["satisfied","violated","satisfied"])
        self.assertIsNotNone(parsed.recommendation)

    def test_typed_unmarked_legacy_cannot_silently_omit_recognized_language_or_level(self):
        req,obj=fixture(("price","language","difficulty"),(constraint("hard","free"),),
                        "Object A is free, taught in Tamil and suitable for beginners.",
                        "Object B is free, taught in Bengali and suitable for beginners.")
        req=replace(req,objective="free Bengali beginner materials")
        with self.assertRaises(Rejected):self.parse(req,obj)

    def test_strict_legacy_hard_cannot_be_replaced_by_soft(self):
        req,obj=fixture(("price","language","difficulty"),(
                    constraint("hard","free"),constraint("soft","Bengali",i=2),
                    constraint("hard","beginner","includes",i=3)),
                    "Object A is free, taught in Tamil and suitable for beginners.",
                    "Object B is free, taught in Bengali and suitable for beginners.")
        req=replace(req,objective="Only free Bengali beginner materials")
        with self.assertRaises(Rejected):self.parse(req,obj)

    def test_free_trial_does_not_prove_exclusion_of_paid(self):
        req,obj=fixture(("price",),(constraint("exclude","paid"),),
                        "Object A price: free trial","Object B price: free")
        self.denied(req,obj,"unknown")

    def test_generic_ambiguous_mixed_prose_list_is_unknown(self):
        req,obj=fixture(("hours",),(constraint("hard","Sunday","includes"),),
                        "Object A hours: closed Monday and Sunday","Object B hours: Sunday")
        self.denied(req,obj,"unknown")

    def test_typed_eligibility_payload_and_result_guard(self):
        req,obj=fixture(("waterproof",),(constraint("hard","yes"),),
                        "Object A waterproof: yes","Object B waterproof: no")
        calls=[]
        def transport(url,payload,key):
            detail=json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertEqual(detail["reviewed_constraints"],[
                {"criterion_id":"criterion 1","strength":"hard","relation":"equals","value":"yes","unit":""}])
            calls.append(detail)
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj)}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test-key"}):
            result=compare_subjects(req,remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertEqual(len(calls),1)
        self.assertTrue(validate_subject_comparison(result,req))


if __name__=="__main__":
    unittest.main()

