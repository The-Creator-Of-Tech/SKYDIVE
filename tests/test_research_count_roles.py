"""Offline role binding and review/sink tests; no live provider/browser."""
from dataclasses import replace
import os
import unittest
from unittest.mock import Mock, patch

from skydive_assist import semantic_intent as s
from skydive_assist.control_session import _compound_request, _subject_recommendation_count, _subject_target_count
from skydive_assist.session import Rejected
from skydive_assist.subject_comparison import render_subject_comparison, validate_subject_comparison
from skydive_assist.subject_count_intent import count_intent
from tests.test_semantic_intent import step, response, ready
from tests.test_semantic_pending import data, draft
from tests.test_subject_count import fixture, parse

CAPS=s.SemanticCapabilities(("subject_report",),("chrome",),subject_compare=True,local_filename_choice=True)


class ResearchRoles(unittest.TestCase):
    def propose(self, text, obj, pending=None):
        with patch.dict(os.environ, {"GEMINI_API_KEY":"synthetic-only"}):
            return s.propose_semantic_intent(text,CAPS,pending=pending,remote_consent=True,
                    guard_ok=lambda: True,transport=Mock(return_value=response(obj)))

    def test_candidate_and_selection_roles_multilingual(self):
        for utterance, target in (
                ("Compare four free notebooks and choose the best one.",4),
                ("Mujhe sangeet ke teen free tools dhundo aur best ek recommend karo",3),
                ("Mujhe do drawing apps dhundo, ek best batao",2),
                ("Find three tools and pick one.",3)):
            with self.subTest(utterance=utterance):
                roles=count_intent(utterance)
                self.assertEqual(roles.candidates,{target})
                self.assertEqual(roles.recommendations,{1})
        self.assertEqual(count_intent("Find three tools and find two alternatives").candidates,{2,3})

    def test_exact_single_selection_in_canonical_local_review(self):
        utterance="Find four drawing tools using only two websites, compare price, recommend one, and save tools.txt"
        p=self.propose(utterance,ready(step("subject_report","drawing tools\ntools.txt",2,False,("price",))))
        self.assertEqual(p.steps[0].target_subject_count,4)
        self.assertEqual(p.steps[0].count,2)
        self.assertEqual(p.steps[0].recommendation_count,1)
        canonical=s.canonical_command(p,CAPS)
        self.assertEqual(_compound_request(canonical),("drawing tools",2,"tools.txt",True))
        self.assertEqual(_subject_target_count(canonical),4)
        self.assertEqual(_subject_recommendation_count(canonical),1)
        self.assertIsNone(_compound_request(canonical.replace("recommendations: 1","recommendations: 2")))
        for wrong in ({"target_subject_count":1},{"recommendation_count":None},{"recommendation_count":2},{"count":3}):
            proposed={**step("subject_report","drawing tools\ntools.txt",2,False,("price",)),**wrong}
            with self.subTest(wrong=wrong), self.assertRaises(Rejected):
                self.propose(utterance,ready(proposed))

    def test_pending_axes_survive_followup_without_model_echo(self):
        first="Find four drawing tools using two websites and recommend one"
        p=self.propose(first,data("clarify",draft(topic="drawing tools",constraints=(),criteria=("price",))))
        pending=s.next_pending(p,None,first)
        self.assertEqual((pending.draft.target_subject_count,pending.draft.source_budget,pending.draft.recommendation_count),(4,2,1))
        utterance="Actually make it three and retain the same criteria"
        p=self.propose(utterance,data("clarify",draft(topic="drawing tools",constraints=(),criteria=("price",),base=1,mode="refine")),pending)
        pending=s.next_pending(p,pending,utterance)
        self.assertEqual((pending.draft.target_subject_count,pending.draft.source_budget,pending.draft.recommendation_count),(3,2,1))
        d=draft(topic="drawing tools",constraints=(),criteria=("price",),base=2,mode="refine",output=True,missing=("filename",))
        proposed=step("subject_report","drawing tools",2,False,("price",))
        p=self.propose("Save the comparison report",data("needs_filename",d,(proposed,)),pending)
        self.assertEqual((p.steps[0].target_subject_count,p.steps[0].count,p.steps[0].recommendation_count),(3,2,1))
        with self.assertRaises(Rejected):self.propose("Save the comparison report",data("needs_filename",d,({**proposed,"count":3},)),pending)

    def test_multi_winner_and_full_rank_cannot_flatten_to_legacy_one(self):
        for directive in ("recommend at most two winners","make two recommendations","give me your top two","shortlist two","rank all candidates","select the first and second"):
            utterance="Find three tools and "+directive+" and save tools.txt"
            with self.subTest(directive=directive),self.assertRaises(Rejected):
                self.propose(utterance,ready(step("subject_report","tools\ntools.txt",2,False,("price",))))

    def test_zero_selection_exact_admission_and_native_evidence_sink(self):
        for directive in ("no recommendation please","choose none","skip the recommendation","I don't need any recommendation","selection is not required","no shortlist please"):
            p=self.propose("Find two apps, "+directive+" and save apps.txt",
                           ready(step("subject_report","apps\napps.txt",2,False,("price",))))
            self.assertEqual(p.steps[0].recommendation_count,0)
            self.assertEqual(_subject_recommendation_count(s.canonical_command(p,CAPS)),0)
        req,obj=fixture((("Alpha Lamp","Alpha Lamp price: free",1),("Beta Lamp","Beta Lamp price: free",2)),2)
        zero=replace(req,recommendation_count=0)
        with self.assertRaises(Rejected):parse(zero,obj)
        obj["recommendation"]=None
        result=parse(zero,obj)
        self.assertTrue(validate_subject_comparison(result,zero))
        self.assertFalse(validate_subject_comparison(result,replace(zero,recommendation_count=1)))
        rendered=render_subject_comparison(result,zero)
        self.assertIn("Explicit requested recommendation count: 0",rendered)
        self.assertNotIn("Model recommendation:",rendered)

    def test_explicit_rank_in_pending_draft_not_silently_dropped(self):
        p=self.propose("Find three tools and rank all candidates",
                       data("clarify",draft(topic="tools",constraints=(),criteria=("price",))))
        pending=s.next_pending(p,None,"Find three tools and rank all candidates")
        self.assertTrue(pending.draft.ranking_requested)
        d=draft(topic="tools",constraints=(),criteria=("price",),base=1,mode="refine",output=True,missing=("filename",))
        with self.assertRaises(Rejected):
            self.propose("Save the report",data("needs_filename",d,(step("subject_report","tools",2,False,("price",)),)),pending)


if __name__=="__main__":unittest.main()
