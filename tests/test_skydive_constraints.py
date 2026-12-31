"""Offline SKYDIVE regression tests against ccb7530.

Copy this file into tests/ at the repository root and run
    python -m unittest -v tests.test_skydive_constraints

These tests inject fictional, structured provider outputs directly into
the original validators. They never call a model, use a desktop, or save
a report. Failures demonstrate acceptance gaps at these boundaries.
If a future schema carries typed eligibility constraints, pass the same
requirements through that schema and keep these outcome assertions.
"""
import hashlib
import json
import threading
import unittest
from dataclasses import replace

from skydive_assist import semantic_intent as intent
from skydive_assist import subject_comparison as comparison
from skydive_assist.session import Rejected


CRITERIA = ("price", "language", "difficulty")
OBJECTIVE = "Only free Hindi beginner networking courses"
ELIGIBLE = ("free", "taught in Hindi", "suitable for beginners")


def proposed_report(first, *, fake_quote=False, missing=False):
    """A model selects the first candidate. Two eligible alternatives exist."""
    sources, subjects, cells = [], [], []
    for i, values in enumerate((first, ELIGIBLE, ELIGIBLE), 1):
        name = ("Alpha Networking", "Beta Networking", "Gamma Networking")[i - 1]
        sid = f"subject {i}"
        source = f"source {i}"
        text = f"{name} is {values[0]}, {values[1]} and {values[2]}."
        sources.append(comparison.VisibleResearchEvidence(
            source, text, hashlib.sha256(text.encode("utf-8")).hexdigest()
        ))
        quote = {"source_id": source, "quote": text}
        subjects.append({"id": sid, "name": name, "identity": [quote]})
        for j, value in enumerate(values, 1):
            cells.append({
                "subject_id": sid, "criterion_id": f"criterion {j}",
                "status": "observed", "evidence": [quote], "inference": value,
            })

    if fake_quote:
        cells[0]["evidence"] = [{"source_id": "source 1",
                                 "quote": "Alpha Networking includes a free certificate."}]
    if missing:
        cells[1].update(status="missing", evidence=[], inference="Unknown")
    request = comparison.SubjectComparisonRequest(
        OBJECTIVE, CRITERIA, tuple(sources), "offline-test", 1, threading.Event()
    )
    raw = json.dumps({
        "subjects": subjects, "cells": cells,
        "recommendation": {
            "subject_id": "subject 1",
            "basis": [{"subject_id": "subject 1", "criterion_id": f"criterion {i}"}
                      for i in range(1, 4)],
            "inference": "This course offers detailed instruction.",
        },
        "uncertainty": "Limited to the supplied descriptions.",
    })
    return request, raw


class EligibilityTests(unittest.TestCase):
    def accepted_choice(self, *args, **kwargs):
        request, raw = proposed_report(*args, **kwargs)
        try:
            result = comparison.parse_subject_comparison(raw, request)
            if not comparison.validate_subject_comparison(result, request):
                return None
            comparison.render_subject_comparison(result, request)
        except Rejected:
            return None
        return result.recommendation.subject_id if result.recommendation else None

    def test_eligible_choice_passes(self):
        self.assertEqual(self.accepted_choice(ELIGIBLE), "subject 1")

    def test_fake_quote_fails(self):
        self.assertIsNone(self.accepted_choice(ELIGIBLE, fake_quote=True))

    def test_missing_language_blocks_recommendation(self):
        self.assertIsNone(self.accepted_choice(ELIGIBLE, missing=True))

    def test_paid_course_ineligible(self):
        self.assertNotEqual(self.accepted_choice(("priced at 900 rupees", *ELIGIBLE[1:])),
                            "subject 1", "A paid course violates the free requirement")

    def test_wrong_language_ineligible(self):
        self.assertNotEqual(self.accepted_choice(("free", "taught only in English", ELIGIBLE[2])),
                            "subject 1", "English-only instruction violates Hindi-only")

    def test_advanced_course_ineligible(self):
        self.assertNotEqual(self.accepted_choice(("free", ELIGIBLE[1], "for experts only")),
                            "subject 1", "An expert-only course violates beginner suitability")


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.prior = intent.PendingObjective(1, intent.SemanticDraft(
            "networking courses", ("free", "Hindi", "beginner"), CRITERIA,
            False, ("clarification",), 0, "start"
        ))

    def revise(self, transcript, constraints, mode="refine"):
        draft = replace(self.prior.draft, constraints=constraints, base_revision=1, mode=mode)
        plan = intent.SemanticPlan("clarify", "Compare networking courses", (),
                                   "Do you want a report?", draft)
        return intent.next_pending(plan, self.prior, transcript)

    def test_add_certificate(self):
        updated = self.prior.draft.constraints + ("free certificate",)
        self.assertEqual(self.revise("Certificate bhi free ho", updated).draft.constraints, updated)

    def test_silent_constraint_loss_rejected(self):
        with self.assertRaises(Rejected):
            self.revise("Certificate bhi free ho", ("free", "beginner", "free certificate"))

    def test_explicit_language_change_preserves_other_constraints(self):
        new = ("free", "English", "beginner")
        try:
            revised = self.revise("Actually Hindi ki jagah English chahiye", new, "replace")
        except Rejected:
            self.fail("Explicit language correction was rejected despite retaining other filters")
        self.assertEqual(revised.revision, 2)
        self.assertEqual(revised.draft.constraints, new)
        self.assertEqual(revised.draft.criteria, CRITERIA)
        self.assertFalse(revised.draft.output_requested)


if __name__ == "__main__":
    unittest.main()
