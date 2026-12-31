"""Independent target-specific discard vs whole pending-objective reset tests."""
import unittest
from dataclasses import replace

from skydive_assist.session import Rejected
from skydive_assist.semantic_intent import PendingObjective, SemanticDraft, SemanticPlan, next_pending
from skydive_assist.constraint_amendment import (
    explicit_reset, explicit_removal, targeted_loss_allowed,
)


class WholeObjectiveResetTests(unittest.TestCase):
    def test_standalone_or_explicit_entire_objective(self):
        for utterance in (
            "Chhodo.", "छोड़ो", "Start over", "New task",
            "Forget previous task", "Forget the entire objective and compare lamps",
            "पुराना काम छोड़ो", "pichla task chhodo", "Chhodo purana kaam",
            "ab naya task: find a PDF reader",
            "नया काम शुरू करो",
        ):
            with self.subTest(utterance=utterance):
                self.assertTrue(explicit_reset(utterance))

    def test_target_specific_edit_is_not_whole_reset(self):
        for utterance in (
            "Chhodo Hindi filter", "Chodo free certificate",
            "छोड़ो हिंदी फ़िल्टर", "Hindi chhodo", "ab naya price range",
            "new task criterion", "forget previous task's deadline",
            "forget previous objective filter", "start over only language",
            "छोड़ो पुराना मूल्य फ़िल्टर", "Now",
        ):
            with self.subTest(utterance=utterance):
                self.assertFalse(explicit_reset(utterance))

    def test_named_discard_preserves_unrelated_condition(self):
        for utterance,target in (
            ("Chhodo Hindi filter","Hindi"),
            ("Hindi chhodo","Hindi"),
            ("छोड़ो हिंदी फ़िल्टर","हिंदी"),
            ("हिंदी छोड़ो","हिंदी"),
        ):
            with self.subTest(utterance=utterance):
                self.assertTrue(explicit_removal(utterance,target))
                self.assertTrue(targeted_loss_allowed(utterance,{target},set()))
                self.assertFalse(targeted_loss_allowed(utterance,{target,"free"},set()))
                self.assertFalse(explicit_reset(utterance))

    def test_negated_target_discard_does_not_remove(self):
        for utterance in ("Hindi mat chhodo","Mat chhodo Hindi","Hindi chhodo nahi",
                          "हिंदी मत छोड़ो","मत छोड़ो हिंदी"):
            with self.subTest(utterance=utterance):
                target="हिंदी" if "हिंदी" in utterance else "Hindi"
                self.assertFalse(explicit_removal(utterance,target))
                self.assertFalse(explicit_reset(utterance))

    def test_controller_pending_objective_preserves_unrelated_filter(self):
        prior=PendingObjective(1,SemanticDraft("networking learning options",
            ("free","Hindi","beginner"),("price","language","difficulty"),
            False,("clarification",),0,"start"))
        # Same topic, one explicit target removed. Unrelated constraints must
        # survive a model-proposed replacement.
        good=replace(prior.draft,constraints=("free","beginner"),base_revision=1,mode="replace")
        bad=replace(good,constraints=("beginner",))
        for utterance in ("Chhodo Hindi filter","Hindi chhodo"):
            with self.subTest(utterance=utterance):
                self.assertEqual(next_pending(SemanticPlan("clarify","Updated",(),"More?",good),
                    prior,utterance).draft.constraints,("free","beginner"))
                with self.assertRaises(Rejected):
                    next_pending(SemanticPlan("clarify","Updated",(),"More?",bad),prior,utterance)

    def test_controller_explicit_whole_reset_can_replace_topic(self):
        prior=PendingObjective(1,SemanticDraft("networking learning options",
            ("free","Hindi","beginner"),("price","language","difficulty"),
            False,("clarification",),0,"start"))
        draft=SemanticDraft("lamps",(),(),False,("clarification",),1,"replace")
        result=next_pending(SemanticPlan("clarify","New objective",(),"More?",draft),
                            prior,"Forget previous task and compare lamps")
        self.assertEqual(result.draft.topic,"lamps")
        self.assertEqual(result.draft.constraints,())

    def test_conditional_quoted_or_reported_reset_rejected(self):
        for utterance in ("if you forget previous task","Suppose new task",
                          '"start over"', "he said start over",
                          "Forget previous task?", "Do not forget previous task",
                          "Don't restart", "अगर नया काम"):
            with self.subTest(utterance=utterance):
                self.assertFalse(explicit_reset(utterance))


if __name__=="__main__":
    unittest.main()

