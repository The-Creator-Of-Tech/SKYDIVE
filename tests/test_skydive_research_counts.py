"""Independent SKYDIVE tests for the number of candidates versus winners.

Put in tests/ and run from the repository root with test dependencies installed
    python -m unittest -v tests.test_skydive_research_counts

Use the same synthetic response for both wordings of the user's request.
No live model, browsing, desktop control or report writing is involved.
An accepted needs_filename plan remains subject to local review.
"""
import unittest
import os
from unittest.mock import patch,Mock
from skydive_assist import semantic_intent as s
from skydive_assist.subject_count_intent import subject_counts,resolve_target
from skydive_assist.session import Rejected
from tests.test_semantic_pending import data,draft
from tests.test_semantic_intent import response,step

original=("Find three free networking courses suitable for beginners, "
          "compare their duration, difficulty and course content, recommend the best one for me, "
          "create a comparison document and save it.")
def report(text):
    query="free beginner networking courses"
    criteria=("price","difficulty","duration","course content")
    rules=[dict(criterion_id="criterion 1",strength="hard",relation="equals",value="free",unit=""),
           dict(criterion_id="criterion 2",strength="hard",relation="includes",value="beginner",unit="")]
    caps=s.SemanticCapabilities(("subject_report",),("chrome",),subject_compare=True,local_filename_choice=True)
    proposal=step("subject_report",query,3,False,criteria)
    proposal.update(requirements=rules,target_subject_count=3)
    d=draft(topic="networking courses",constraints=("free","beginner"),criteria=criteria,output=True,missing=("filename",))
    d.update(requirements=rules,target_subject_count=3)
    raw=data("needs_filename",d,(proposal,),goal="Compare three courses and recommend the best fit.")
    with patch.dict(os.environ, {"GEMINI_API_KEY":"offline-fixture-only"}):
        return s.propose_semantic_intent(text,caps,remote_consent=True,guard_ok=lambda:True,
                                         transport=Mock(return_value=response(raw)))


class ResearchCountTests(unittest.TestCase):
    def check_report(self, wording):
        try:
            plan = report(wording)
        except Rejected as exc:
            self.fail(f"Valid three-course report proposal rejected. {exc}")
        self.assertEqual(plan.status, "needs_filename")
        self.assertEqual(plan.draft.target_subject_count, 3)
        self.assertEqual(plan.steps[0].target_subject_count, 3)
        self.assertEqual(plan.steps[0].count, 3)

    def test_original_acceptance_request(self):
        self.check_report(original)

    def test_same_request_with_course_instead_of_one(self):
        self.check_report(original.replace("best one", "best course"))

    def test_one_winner_does_not_change_comparison_size(self):
        self.assertEqual(resolve_target("Compare three free drawing tools and pick one for me."), 3)

    def test_digit_winner_and_website_limit(self):
        text = "Find 3 free writing tools using two websites, then choose 1 winner."
        self.assertEqual(resolve_target(text), 3)

    def test_existing_target_is_not_a_winner_count(self):
        self.assertEqual(resolve_target("Recommend one for me", 3, followup=True), 3)

    def test_explicit_count_change_is_honored(self):
        self.assertEqual(resolve_target("Actually make it two", 3, followup=True), 2)

    def test_one_is_a_valid_new_objective(self):
        self.assertEqual(resolve_target("Find one free networking course"), 1)

    def test_two_website_budget_is_not_candidate_count(self):
        text = "Find three free networking courses using only two websites."
        self.assertEqual(resolve_target(text), 3)

    def test_hinglish_quantity_after_topic(self):
        text = "Mujhe networking ke teen free beginner courses dhundo aur courses.txt mein save kar do"
        self.assertEqual(resolve_target(text), 3)

    def test_hinglish_original_quantity(self):
        text = "Bro mere liye teen free beginner-friendly networking courses dhundo jo Hindi mein available ho."
        self.assertEqual(resolve_target(text), 3)

    def test_genuine_two_search_objectives_do_not_collapse(self):
        text = "Find three courses and find two bootcamps."
        self.assertIsNone(resolve_target(text))


if __name__ == "__main__":
    unittest.main()
