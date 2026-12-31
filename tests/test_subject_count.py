"""Offline subject target count tests; no real provider, browser or filesystem."""
from dataclasses import replace
from hashlib import sha256
import json
import os
import threading
import unittest
from unittest.mock import patch

from skydive_assist.session import Rejected
from skydive_assist.subject_comparison import (
    EligibilityConstraint, VisibleResearchEvidence, SubjectComparisonRequest,
    compare_subjects, parse_subject_comparison, render_subject_comparison,
    validate_subject_comparison,
)


def fixture(entries, target, *, extras=(), recommend="subject 1", constraints=None, criteria=("price",)):
    """Each entry is (candidate name, visible quotation, source index)."""
    max_source=max(source for _,_,source in entries) if entries else 0
    texts=[[] for _ in range(max_source)]
    for name,quote,source in entries:
        texts[source-1].append(quote)
    texts.extend([list((item,)) for item in extras])
    while len(texts)<2:
        texts.append(["Additional public page "+str(len(texts)+1)])
    sources=tuple(VisibleResearchEvidence(f"source {i}",text,sha256(text.encode()).hexdigest())
                  for i,text in enumerate(("\n".join(dict.fromkeys(group)) for group in texts),1))
    if constraints is None:
        constraints=(EligibilityConstraint("criterion 1","hard","equals","free"),)
    req=SubjectComparisonRequest("Compare candidate options",tuple(criteria),sources,
        "count-review-token",1,threading.Event(),tuple(constraints),target)
    subjects=[];cells=[]
    for i,(name,text,source) in enumerate(entries,1):
        sid=f"subject {i}";q={"source_id":f"source {source}","quote":text}
        subjects.append({"id":sid,"name":name,"identity":[q]})
        for j in range(1,len(criteria)+1):
            cells.append({"subject_id":sid,"criterion_id":f"criterion {j}","status":"observed",
                          "evidence":[q],"inference":"Model interpretation."})
    result={"subjects":subjects,"cells":cells,"recommendation":None if recommend is None else {
        "subject_id":recommend,"basis":[{"subject_id":recommend,"criterion_id":f"criterion {i}"}
                                       for i in range(1,len(criteria)+1)],
        "inference":"Model rationale, subject to verification."},
        "uncertainty":"Limited to supplied visible text."}
    return req,result


def parse(req,data):
    return parse_subject_comparison(json.dumps(data,ensure_ascii=False),req)


class SubjectCountTests(unittest.TestCase):
    def test_three_sources_are_not_three_qualified_subjects(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: paid",2),
                          ("Gamma Lamp","Gamma Lamp price: free",3)),3)
        result=parse(req,data)
        count=result.subject_count
        self.assertEqual(count.visible_source_count,3)
        self.assertEqual(count.qualified_ids,("subject 1","subject 3"))
        self.assertEqual(count.violated_ids,("subject 2",))
        self.assertEqual(count.comparison_complete_ids,("subject 1","subject 2","subject 3"))
        self.assertEqual(count.shortfall,1)
        self.assertIsNone(result.recommendation)
        self.assertTrue(validate_subject_comparison(result,req))
        text=render_subject_comparison(result,req)
        self.assertIn("Retained visible source snapshots: 3",text)
        self.assertIn("Requested qualifying distinct names: 3",text)
        self.assertIn("Qualifying distinct names under independently checked mandatory predicates: 2",text)
        self.assertIn("Exact target shortfall: 1",text)
        self.assertIn("Target unmet: no recommendation is presented.",text)
        self.assertIn('subject 2: "Beta Lamp"',text)
        self.assertNotIn("Model recommendation:",text)

    def test_multiple_distinct_subjects_per_source_can_meet_target(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",1),
                          ("Gamma Lamp","Gamma Lamp price: free",2)),3)
        result=parse(req,data)
        self.assertEqual(result.subject_count.visible_source_count,2)
        self.assertEqual(result.subject_count.qualified_ids,("subject 1","subject 2","subject 3"))
        self.assertEqual(result.subject_count.shortfall,0)
        self.assertEqual(result.recommendation.subject_id,"subject 1")
        self.assertIn("Count target met within the supplied visible evidence",render_subject_comparison(result,req))

    def test_explicit_count_no_independent_mandatory_predicate_unknown(self):
        req,data=fixture((("Cafe Apple","Cafe Apple menu: beef.",1),
                          ("Cafe Birch","Cafe Birch menu: eggs.",2)),
                         2,constraints=(),criteria=("menu",))
        req=replace(req,objective="Find two vegan restaurants")
        result=parse(req,data)
        self.assertEqual(result.subject_count.candidate_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.qualified_ids,())
        self.assertEqual(result.subject_count.unknown_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.comparison_complete_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.shortfall,2)
        self.assertIsNone(result.recommendation)
        text=render_subject_comparison(result,req)
        self.assertIn("not qualified without at least one independently enforced",text)
        self.assertIn("Exact target shortfall: 2",text)
        self.assertNotIn("Model recommendation:",text)
        self.assertTrue(validate_subject_comparison(result,req))

    def test_missing_mandatory_value_unknown_not_qualified(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp description: compact",2)),2)
        # Model falsely marks an irrelevant quote observed. Independent
        # eligibility must classify it unknown despite this.
        result=parse(req,data)
        self.assertEqual(result.subject_count.qualified_ids,("subject 1",))
        self.assertEqual(result.subject_count.unknown_ids,("subject 2",))
        self.assertEqual(result.subject_count.comparison_complete_ids,("subject 1",))
        self.assertEqual(result.subject_count.shortfall,1)
        self.assertIsNone(result.recommendation)

    def test_omitted_conflicting_mandatory_value_unknown(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),2,
                         extras=("Beta Lamp price: 40 rupees",))
        result=parse(req,data)
        self.assertIn("subject 2",result.subject_count.unknown_ids)
        self.assertNotIn("subject 2",result.subject_count.qualified_ids)
        self.assertEqual(result.subject_count.shortfall,1)
        self.assertIsNone(result.recommendation)

    def test_nested_exact_names_not_counted_as_independent(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Alpha Lamp Plus","Alpha Lamp Plus price: free",2)),
                         2,recommend=None,constraints=())
        result=parse(req,data)
        self.assertEqual(result.subject_count.ambiguous_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.qualified_ids,())
        self.assertEqual(result.subject_count.shortfall,2)

    def test_shared_identity_quote_not_counted_twice(self):
        q="Alpha Lamp and Beta Lamp pictured together"
        req,data=fixture((("Alpha Lamp",q,1),("Beta Lamp",q,1)),
                         2,recommend=None,constraints=())
        result=parse(req,data)
        self.assertEqual(result.subject_count.ambiguous_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.qualified_ids,())
        self.assertEqual(result.subject_count.shortfall,2)

    def test_ineligible_recommendation_not_silently_suppressed(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: paid",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),3)
        with self.assertRaises(Rejected):parse(req,data)

    def test_ambiguous_recommendation_rejected(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Alpha Lamp Plus","Alpha Lamp Plus price: free",2)),
                         3,constraints=())
        with self.assertRaises(Rejected):parse(req,data)

    def test_soft_unknown_separate_from_qualification(self):
        constraints=(EligibilityConstraint("criterion 1","hard","equals","free"),
                     EligibilityConstraint("criterion 2","soft","equals","blue"))
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free; color: blue",2)),
                         2,criteria=("price","color"),constraints=constraints)
        data["cells"][1].update(status="missing",evidence=[],inference="Unknown preference.")
        result=parse(req,data)
        self.assertEqual(result.subject_count.qualified_ids,("subject 1","subject 2"))
        self.assertEqual(result.subject_count.comparison_complete_ids,("subject 2",))
        self.assertEqual(result.recommendation.subject_id,"subject 1")

    def test_no_candidates_reports_entire_shortfall(self):
        req,data=fixture((),4,recommend=None)
        result=parse(req,data)
        self.assertEqual(result.subject_count.shortfall,4)
        self.assertEqual(result.subject_count.visible_source_count,2)
        self.assertEqual(result.subject_count.qualified_ids,())
        self.assertIn("Exact target shortfall: 4",render_subject_comparison(result,req))

    def test_invalid_count_type_or_range(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),2)
        for invalid in (True,False,-1,5,2.0,"2",None):
            with self.subTest(invalid=invalid), self.assertRaises(Rejected):
                parse(replace(req,target_subject_count=invalid),data)

    def test_target_count_bound_and_report_tamper_denied(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),2)
        result=parse(req,data)
        self.assertFalse(validate_subject_comparison(result,replace(req,target_subject_count=3)))
        altered=replace(result,subject_count=replace(result.subject_count,qualified_ids=("subject 1",)))
        self.assertFalse(validate_subject_comparison(altered,req))
        with self.assertRaises(Rejected):render_subject_comparison(altered,req)

    def test_explicit_target_provider_payload_no_local_token(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),3)
        captured=[]
        def transport(url,payload,key):
            doc=json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertEqual(doc["target_subject_count"],3)
            self.assertNotIn(req.token,json.dumps(payload))
            self.assertNotIn("tools",payload)
            captured.append(doc)
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data)}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy-test-key"}):
            result=compare_subjects(req,remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertEqual(len(captured),1)
        self.assertIsNone(result.recommendation)
        self.assertTrue(validate_subject_comparison(result,req))

    def test_unspecified_target_legacy_report_and_provider_shape(self):
        req,data=fixture((("Alpha Lamp","Alpha Lamp price: free",1),
                          ("Beta Lamp","Beta Lamp price: free",2)),0)
        captured=[]
        def transport(url,payload,key):
            doc=json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertNotIn("target_subject_count",doc)
            captured.append(doc)
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data)}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy-test-key"}):
            result=compare_subjects(req,remote_consent=True,guard_ok=lambda:True,transport=transport)
        self.assertEqual(len(captured),1)
        self.assertEqual(result.recommendation.subject_id,"subject 1")
        self.assertNotIn("Distinct-subject target",render_subject_comparison(result,req))
        self.assertTrue(validate_subject_comparison(result,req))


if __name__=="__main__":
    unittest.main()

