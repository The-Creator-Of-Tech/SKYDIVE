import threading
import unittest
from unittest.mock import Mock
from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
from skydive_assist.session import Rejected

class CoordinatorTests(unittest.TestCase):
    def test_concurrent_independent_leases_and_manual_stop(self):
        c=ConcurrentSessionCoordinator()
        media=c.start("media")
        action=c.start("action")
        broker=Mock()
        self.assertTrue(c.bind_broker(action,broker))
        self.assertTrue(c.cancel_action())
        self.assertTrue(action.cancel.is_set())
        self.assertFalse(media.cancel.is_set())
        broker.stop.assert_called_once()
        with self.assertRaises(Rejected):
            c.start("action")  # cleanup still active
        self.assertTrue(c.finish(action))
        new=c.start("action")
        self.assertNotEqual(action.nonce,new.nonce)
        c.stop_all()
        self.assertTrue(new.cancel.is_set())
        self.assertTrue(media.cancel.is_set())
    def test_late_binding_after_correction_denied(self):
        c=ConcurrentSessionCoordinator()
        action=c.start("action")
        c.cancel_action()
        broker=Mock()
        self.assertFalse(c.bind_broker(action,broker))
        broker.stop.assert_called_once()
    def test_input_dto_revokes_only_action_and_requires_review(self):
        from skydive_assist.live_guidance import LiveUserEvent
        c=ConcurrentSessionCoordinator()
        media=c.start("media")
        action=c.start("action")
        broker=Mock()
        c.bind_broker(action,broker)
        stopped,review=c.on_input_event(media,LiveUserEvent("onset",""))
        self.assertTrue(stopped)
        self.assertIsNone(review)
        self.assertFalse(media.cancel.is_set())
        _,review=c.on_input_event(media,LiveUserEvent("transcript_partial","search Java"))
        self.assertEqual(review.text,"search Java")
        _,new=c.on_input_event(media,LiveUserEvent("transcript_partial","search Java tutorials"))
        with self.assertRaises(Rejected):
            c.reviewed_text(media,review.revision)
        self.assertEqual(c.reviewed_text(media,new.revision),"search Java tutorials")
        self.assertTrue(action.cancel.is_set())
        c.cancel_media()
        self.assertEqual(c.on_input_event(media,LiveUserEvent("transcript_partial","late")), (False,None))
