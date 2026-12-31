"""Synthetic transport/visible-text fixtures, NEVER live provider/browser evidence."""
from dataclasses import replace
from hashlib import sha256
import json
import os
import threading
import unittest
from unittest.mock import patch

from skydive_assist.session import Rejected
from skydive_assist.subject_comparison import (
    VisibleResearchEvidence, SubjectComparisonRequest, compare_subjects,
    parse_subject_comparison, render_subject_comparison, validate_subject_comparison,
)


def evidence(i, text):
    return VisibleResearchEvidence(f"source {i}", text, sha256(text.encode()).hexdigest())


def request():
    return SubjectComparisonRequest("Hindi beginner courses", ("शुल्क", "Duration"),
        (evidence(1, "Course Amber — शुल्क: निःशुल्क\nCourse Amber lasts 6 hours."),
         evidence(2, "Course Cedar — शुल्क: ₹500\nCourse Cedar lasts 10 hours."),
         evidence(3, "Course Amber — शुल्क: ₹100\nCourse Cedar includes exercises.")),
        "local-token-1", 1, threading.Event())


def quote(i, text):
    return {"source_id": f"source {i}", "quote": text}


def obj():
    return {"subjects":[
        {"id":"subject 1","name":"Course Amber","identity":[quote(1,"Course Amber — शुल्क: निःशुल्क")]},
        {"id":"subject 2","name":"Course Cedar","identity":[quote(2,"Course Cedar — शुल्क: ₹500")]},
    ],"cells":[
        {"subject_id":"subject 1","criterion_id":"criterion 1","status":"conflict",
         "evidence":[quote(1,"Course Amber — शुल्क: निःशुल्क"),quote(3,"Course Amber — शुल्क: ₹100")],
         "inference":"Two pages appear to disagree on price."},
        {"subject_id":"subject 1","criterion_id":"criterion 2","status":"observed",
         "evidence":[quote(1,"Course Amber lasts 6 hours.")],"inference":"This may fit a short study session."},
        {"subject_id":"subject 2","criterion_id":"criterion 1","status":"observed",
         "evidence":[quote(2,"Course Cedar — शुल्क: ₹500")],"inference":"यह मुफ़्त नहीं लगता।"},
        {"subject_id":"subject 2","criterion_id":"criterion 2","status":"observed",
         "evidence":[quote(2,"Course Cedar lasts 10 hours.")],"inference":"Longer stated duration."},
    ],"recommendation":None,"uncertainty":"No reliable free course choice; pricing disagreement."}


def recommendation(subject="subject 2"):
    return {"subject_id":subject,
            "basis":[{"subject_id":subject,"criterion_id":f"criterion {i}"} for i in (1,2)],
            "inference":"These criteria appear to favour this choice, subject to verification."}


def response(data):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data,ensure_ascii=False)}]}}]}


class SubjectComparisonTests(unittest.TestCase):
    def rejected(self, data, req=None):
        with self.assertRaises(Rejected):
            parse_subject_comparison(json.dumps(data,ensure_ascii=False), req or request())

    def test_conflict_missing_and_multilingual_render(self):
        data=obj()
        data["cells"][3].update(status="missing",evidence=[],inference="Duration unknown.")
        req=request()
        result=parse_subject_comparison(json.dumps(data),req)
        self.assertTrue(validate_subject_comparison(result, req))
        self.assertEqual([c.status for c in result.cells],["conflict","observed","observed","missing"])
        text=render_subject_comparison(result,req)
        self.assertIn("शुल्क — conflict",text)
        self.assertIn("Course Amber — शुल्क: ₹100",text)
        self.assertIn("Duration — missing",text)
        self.assertIn("Model inference:",text)
        self.assertIn("No reliable recommendation",text)
        self.assertIn("NOT independently fact-verified",text)

    def test_subject_recommendation_not_source(self):
        data=obj(); data["recommendation"]=recommendation()
        req=request()
        result=parse_subject_comparison(json.dumps(data),req)
        self.assertEqual(result.recommendation.subject_id,"subject 2")
        self.assertIn('Model recommendation: "Course Cedar" [subject 2]',render_subject_comparison(result,req))

    def test_unseen_non_course_comparison_hinglish(self):
        req=replace(request(),objective="Light desk lamps compare karo",criteria=("wattage",),
                    sources=(evidence(1,"Lamp Blue uses 8 watts"),evidence(2,"Lamp Green uses 12 watts")))
        data={"subjects":[{"id":"subject 1","name":"Lamp Blue","identity":[quote(1,"Lamp Blue uses 8 watts")]},
                          {"id":"subject 2","name":"Lamp Green","identity":[quote(2,"Lamp Green uses 12 watts")]}],
              "cells":[{"subject_id":"subject 1","criterion_id":"criterion 1","status":"observed",
                        "evidence":[quote(1,"Lamp Blue uses 8 watts")],"inference":"Kam power requirement lagti hai."},
                       {"subject_id":"subject 2","criterion_id":"criterion 1","status":"observed",
                        "evidence":[quote(2,"Lamp Green uses 12 watts")],"inference":"Yeh zyada power use kar sakta hai."}],
              "recommendation":{"subject_id":"subject 1","basis":[{"subject_id":"subject 1","criterion_id":"criterion 1"}],
                                "inference":"कम बताई गई ऊर्जा जरूरत के आधार पर।"},"uncertainty":"Reported specifications not independently measured."}
        res=parse_subject_comparison(json.dumps(data),req)
        self.assertIn("Lamp Blue",render_subject_comparison(res,req))
        self.assertEqual(res.recommendation.subject_id,"subject 1")

    def test_no_candidate(self):
        data={"subjects":[],"cells":[],"recommendation":None,"uncertainty":"No candidate names visible."}
        req=request()
        self.assertIn("No reliable recommendation",render_subject_comparison(parse_subject_comparison(json.dumps(data),req),req))

    def test_invented_subject_name(self):
        data=obj();data["subjects"][0]["name"]="Course Violet"; self.rejected(data)

    def test_subject_name_cannot_be_prefix_of_another_name(self):
        data=obj();data["subjects"][0]["name"]="Course Amb"; self.rejected(data)

    def test_invented_evidence_quote(self):
        data=obj();data["cells"][1]["evidence"][0]["quote"]="Course Amber lasts 4 hours."; self.rejected(data)

    def test_quote_wrong_source(self):
        data=obj();data["cells"][1]["evidence"][0]["source_id"]="source 2"; self.rejected(data)

    def test_quote_unknown_source(self):
        data=obj();data["cells"][1]["evidence"][0]["source_id"]="source 99"; self.rejected(data)

    def test_quote_other_subject(self):
        data=obj();data["cells"][1]["evidence"][0]=quote(2,"Course Cedar lasts 10 hours."); self.rejected(data)

    def test_required_all_cells(self):
        data=obj();data["cells"].pop(); self.rejected(data)

    def test_unknown_criterion(self):
        data=obj();data["cells"][0]["criterion_id"]="criterion 7"; self.rejected(data)

    def test_duplicate_cell(self):
        data=obj();data["cells"][0]=data["cells"][1]; self.rejected(data)

    def test_observed_requires_evidence(self):
        data=obj();data["cells"][1]["evidence"]=[]; self.rejected(data)

    def test_missing_cannot_claim_evidence(self):
        data=obj();data["cells"][1]["status"]="missing"; self.rejected(data)

    def test_conflict_requires_distinct_sources(self):
        data=obj();data["cells"][0]["evidence"]=[quote(1,"Course Amber — शुल्क: निःशुल्क"),quote(1,"Course Amber lasts 6 hours.")]; self.rejected(data)

    def test_conflict_requires_different_quotes(self):
        data=obj(); req=request()
        req=replace(req,sources=(req.sources[0],req.sources[1],evidence(3,"Course Amber — शुल्क: निःशुल्क\nDifferent page.")))
        data["cells"][0]["evidence"][1]=quote(3,"Course Amber — शुल्क: निःशुल्क")
        self.rejected(data,req)

    def test_conflicted_recommendation_denied(self):
        data=obj();data["recommendation"]=recommendation("subject 1"); self.rejected(data)

    def test_missing_recommendation_denied(self):
        data=obj();data["recommendation"]=recommendation()
        data["cells"][3].update(status="missing",evidence=[])
        self.rejected(data)

    def test_wrong_basis_rejected(self):
        data=obj();data["recommendation"]=recommendation()
        data["recommendation"]["basis"][0]["subject_id"]="subject 1"; self.rejected(data)

    def test_source_id_recommendation_rejected(self):
        data=obj();data["recommendation"]=recommendation("source 2"); self.rejected(data)

    def test_model_action_not_accepted(self):
        data=obj();data["action"]={"kind":"open_link","argument":"https://example.com"}; self.rejected(data)

    def test_inference_citation_and_url_rejected(self):
        for inference in ("According to source 99.", "See [12].", "See https://elsewhere.invalid."):
            data=obj();data["cells"][1]["inference"]=inference;self.rejected(data)

    def test_changed_evidence_and_duplicate_criteria_rejected(self):
        req=request(); data=obj()
        changed=replace(req.sources[0],text="Corrupt")
        self.rejected(data,replace(req,sources=(changed,*req.sources[1:])))
        self.rejected(data,replace(req,criteria=("Duration"," duration ")))

    def test_private_evidence_rejected(self):
        req=request();data=obj()
        self.rejected(data,replace(req,sources=(req.sources[0],evidence(2,"password: secret"))))

    def test_stale_sink_result_rejected(self):
        req=request(); res=parse_subject_comparison(json.dumps(obj()),req)
        req=replace(req,sources=(evidence(1,"Course Amber changed"),*req.sources[1:]))
        self.assertFalse(validate_subject_comparison(res,req))
        with self.assertRaises(Rejected):
            render_subject_comparison(res,req)

    def test_criteria_revision_objective_and_token_binding(self):
        req=request(); res=parse_subject_comparison(json.dumps(obj()),req)
        for changed in (replace(req,criteria=("Cost","Hours")), replace(req,epoch=2),
                        replace(req,objective="Another public subject"), replace(req,token="token-2")):
            self.assertFalse(validate_subject_comparison(res,changed))
        req.cancel.set()
        self.assertFalse(validate_subject_comparison(res,req))

    def test_strict_duplicate_json_keys_rejected(self):
        with self.assertRaises(Rejected):
            parse_subject_comparison('{"subjects":[],"subjects":[]}',request())

    def test_adapter_exact_payload_and_no_model_tools(self):
        req=request();seen=[]
        def transport(url,payload,key):
            seen.append((url,payload,key))
            self.assertTrue(url.startswith("https://generativelanguage.googleapis.com/v1beta/models/"))
            self.assertNotIn("tools",payload)
            detail=json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertEqual({"objective","criteria","visible_evidence"},set(detail))
            self.assertEqual([c["label"] for c in detail["criteria"]],list(req.criteria))
            self.assertEqual([s["text"] for s in detail["visible_evidence"]],[x.text for x in req.sources])
            self.assertNotIn(req.token,json.dumps(payload))
            self.assertEqual(key,"dummy-test-key")
            return response(obj())
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy-test-key"}):
            result=compare_subjects(req,remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertEqual(len(seen),1)
        self.assertTrue(validate_subject_comparison(result,req))

    def test_no_consent_never_dispatches(self):
        calls=[]
        with self.assertRaises(Rejected):
            compare_subjects(request(),guard_ok=lambda:True,transport=lambda *x:calls.append(x))
        self.assertFalse(calls)

    def test_stale_guard_never_dispatches(self):
        calls=[]
        with self.assertRaises(Rejected):
            compare_subjects(request(),remote_consent=True,guard_ok=lambda:False,transport=lambda *x:calls.append(x))
        self.assertFalse(calls)

    def test_cancel_during_provider_discards_late_result(self):
        req=request()
        def transport(*args):
            req.cancel.set()
            return response(obj())
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy-test-key"}):
            with self.assertRaises(Rejected):
                compare_subjects(req,remote_consent=True,guard_ok=lambda:True,transport=transport)

    def test_malformed_provider_tool_response_rejected(self):
        bad={"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{}}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy-test-key"}):
            with self.assertRaises(Rejected):
                compare_subjects(request(),remote_consent=True,guard_ok=lambda:True,transport=lambda *a:bad)


if __name__ == "__main__":
    unittest.main()

