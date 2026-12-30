import unittest
from skydive_assist.conversation_receipt import ConversationReceipt, receipt_fields


class ConversationReceiptTests(unittest.TestCase):
    def test_verified_completion_and_partial_failure_are_distinct(self):
        self.assertEqual(receipt_fields(ConversationReceipt(4, "switch", True), "completed"), {
            "verified_steps": 4, "last_verified_action": "switch", "independently_verified_goal": True})
        self.assertEqual(receipt_fields(ConversationReceipt(2, "click", False), "failed"), {
            "verified_steps": 2, "last_verified_action": "click", "independently_verified_goal": False})
        self.assertEqual(receipt_fields(ConversationReceipt(0, "none", False), "cancelled"), {
            "verified_steps": 0, "last_verified_action": "none", "independently_verified_goal": False})

    def test_malformed_unsafe_and_contradictory_rejected(self):
        for receipt, status in [
            (ConversationReceipt(True, "click", True), "completed"),
            (ConversationReceipt(65, "click", False), "cancelled"),
            (ConversationReceipt(-1, "click", False), "failed"),
            (ConversationReceipt(1, "private path C:/secret", True), "completed"),
            (ConversationReceipt(1, "none", True), "completed"),
            (ConversationReceipt(0, "click", False), "failed"),
            (ConversationReceipt(1, "click", False), "completed"),
            (ConversationReceipt(1, "click", True), "failed"),
            (ConversationReceipt(1, "click", 1), "completed"),
            ({"verified_steps": 1,"last_action_kind":"click","independently_verified_goal": True}, "completed"),
        ]:
            with self.subTest(receipt=receipt, status=status):
                self.assertIsNone(receipt_fields(receipt,status))
