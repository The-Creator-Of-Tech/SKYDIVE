"""Offline regression tests for the SKYDIVE language requirement at 3446141.

Place in tests/ and run from the repository root with project test dependencies.
    python -m unittest -v tests.test_skydive_language_intent

A synthetic response goes through the production strict schema and semantic
decoder. No real API request, microphone, native action or file write occurs.
A negative test allows refusal or clarification provided that the assistant
does not silently retain a changed objective or offer the wrong report.
"""
import os
import unittest
from unittest.mock import patch

from skydive_assist import semantic_intent as intent
from skydive_assist.session import Rejected
from tests.test_semantic_intent import response, step
from tests.test_semantic_pending import data, draft


CAPS = intent.SemanticCapabilities(
    ("subject_report",), ("chrome",), subject_compare=True, local_filename_choice=True
)
BASE = "Find three free beginner networking courses"
EN = BASE + " only in Hindi and save report.txt"
HINGLISH = (
    "Bro mere liye teen free beginner-friendly networking courses dhundo "
    "jo Hindi mein available ho. Unki duration, syllabus aur certificate compare karo. "
    "Mere cybersecurity career ke liye best recommend karo aur comparison document "
    "Desktop par save kar do."
)


def decode(text, language, *, prior=None, status="ready"):
    criteria = ["price", "difficulty", "duration", "course content", "certificate"]
    rules = [
        dict(criterion_id="criterion 1", strength="hard", relation="equals", value="free", unit=""),
        dict(criterion_id="criterion 2", strength="hard", relation="includes", value="beginner", unit=""),
    ]
    constraints = ["free", "beginner"]
    query = "free beginner networking courses"
    if language:
        query += " in " + language
        criteria.append("language")
        constraints.append(language)
        rules.append(dict(criterion_id="criterion 6", strength="hard",
                          relation="equals", value=language, unit=""))
    missing = {"ready": (), "clarify": ("clarification",), "needs_filename": ("filename",)}
    objective = draft(topic="networking courses", constraints=constraints, criteria=criteria,
                      output=status != "clarify", missing=missing[status],
                      base=prior.revision if prior else 0, mode="refine" if prior else "start")
    objective["requirements"] = rules
    arg = query + ("\nreport.txt" if status == "ready" else "")
    proposal = step("subject_report", arg, 3, False, criteria)
    proposal["requirements"] = rules
    raw = data(status, objective, () if status == "clarify" else (proposal,),
               goal="Compare networking courses.")
    schema = intent.semantic_response_schema(CAPS.operations)
    if not intent.matches_semantic_schema(raw, schema):
        raise AssertionError("Fixture must be structurally valid before checking user intent")
    with patch.dict(os.environ, {"GEMINI_API_KEY": "offline-only"}), \
            patch.object(intent, "request_json", return_value=response(raw)) as transport:
        try:
            return intent.propose_semantic_intent(
                text, CAPS, pending=prior, remote_consent=True, guard_ok=lambda: True
            )
        finally:
            transport.assert_called_once()


class LanguageIntentTests(unittest.TestCase):
    def initial(self):
        plan = decode(BASE, None, status="clarify")
        return intent.next_pending(plan, None, BASE)

    def check_no_changed_report(self, text, proposed, status):
        try:
            plan = decode(text, proposed, status=status)
        except Rejected:
            return
        self.assertNotIn(plan.status, ("ready", "needs_filename"),
                         "Hindi must not disappear or change before review")

    def test_english_correct_report(self):
        self.assertEqual(decode(EN, "Hindi").status, "ready")

    def test_english_only_in_rejects_wrong_language(self):
        self.check_no_changed_report(EN, "English", "ready")

    def test_english_only_in_rejects_missing_language(self):
        self.check_no_changed_report(EN, None, "ready")

    def test_hinglish_correct_report(self):
        plan = decode(HINGLISH, "Hindi", status="needs_filename")
        self.assertEqual(plan.status, "needs_filename")
        self.assertEqual(plan.steps[0].target_subject_count, 3)
        self.assertEqual(plan.steps[0].requirements[-1].value, "Hindi")

    def test_hinglish_must_not_drop_language(self):
        self.check_no_changed_report(HINGLISH, None, "needs_filename")

    def test_hinglish_must_not_substitute_english(self):
        self.check_no_changed_report(HINGLISH, "English", "needs_filename")

    def test_sirf_hindi_wale_preserves_free_beginner_and_count(self):
        prior = self.initial()
        text = "Sirf Hindi wale."
        plan = decode(text, "Hindi", prior=prior, status="clarify")
        revised = intent.next_pending(plan, prior, text)
        self.assertEqual(revised.draft.constraints, ("free", "beginner", "Hindi"))
        self.assertEqual(revised.draft.target_subject_count, 3)

    def check_followup(self, text):
        prior = self.initial()
        try:
            plan = decode(text, None, prior=prior, status="clarify")
            revised = intent.next_pending(plan, prior, text)
        except Rejected:
            return
        if revised is not None:
            self.assertIn("Hindi", revised.draft.constraints,
                          "A revised draft silently lost the user's only new condition")

    def test_sirf_hindi_mein_omission_blocked(self):
        self.check_followup("Sirf Hindi mein")

    def test_sirf_hindi_wale_omission_blocked(self):
        self.check_followup("Sirf Hindi wale.")

    def test_hindi_only_omission_blocked(self):
        self.check_followup("Hindi only")


if __name__ == "__main__":
    unittest.main()