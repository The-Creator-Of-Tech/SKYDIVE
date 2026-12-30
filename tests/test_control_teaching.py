"""Synthetic teaching boundaries; never evidence of actual Windows overlay visibility."""
from dataclasses import replace
import threading
import unittest
from unittest.mock import Mock,patch

from skydive_assist import control_teaching as teaching
from skydive_assist.control_session import ControlSession
from skydive_assist.semantic_guidance import SemanticExplanation
from skydive_assist.session import Rejected
from tests.test_semantic_guidance import frame,CID


class TeachingTests(unittest.TestCase):
    def setUp(self):
        self.scope=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True)
        self.command=self.scope.begin_command("Teach me how to use this control",1,1,voice_current=lambda:True)
        self.assertTrue(self.command.teaching_only)
        self.frame=frame()
        self.cancel=threading.Event()
        self.guard=Mock(return_value=True)
        self.emit=Mock()
        self.fake=Mock()
        self.fake.capture.return_value=replace(self.frame,revision="d"*32)
        self.guide=Mock(visible=True)
        harness=self
        class FakeTarget:
            def __init__(self,identity):self.identity=identity;harness.fake.construct(identity)
            def _window(self):return self.identity.hwnd
            def _foreground(self):return self.identity.hwnd
            def capture(self):return harness.fake.capture()
            def verify_frame(self,frame):harness.fake.verify_frame(frame)
            def close(self):harness.fake.close()
        self.target_type=FakeTarget
        self.patches=[patch.object(teaching,"SemanticWindowTarget",FakeTarget),
                      patch.object(teaching,"SemanticGuide",return_value=self.guide),
                      patch.object(teaching.native,"_Foreground",return_value=self.frame.identity.hwnd,create=True),
                      patch.object(teaching,"_VISIBLE_SECONDS",.06),patch.object(teaching,"_REFOCUS_SECONDS",.06)]
        self.mocks=[p.start() for p in self.patches]
        for patcher in self.patches:self.addCleanup(patcher.stop)

    def offer(self):
        offer=teaching.make_teaching_offer(self.scope,self.command,self.frame,SemanticExplanation("Provider untrusted wording",CID))
        # Normal read-only result delivery revokes old action command. The
        # explicit Result gesture uses the controller's fresh independent guard.
        self.scope.revoke_command()
        return offer

    def show(self,offer):return teaching.show_teaching_offer(offer,11,self.cancel,self.guard,self.emit)

    def test_exact_fresh_ring_only_and_one_shot(self):
        offer=self.offer()
        self.assertEqual(offer.control.id,CID)
        self.assertTrue(self.command.cancel.is_set())
        self.assertTrue(self.show(offer))
        self.fake.construct.assert_called_once_with(self.frame.identity)
        self.fake.verify_frame.assert_called_once_with(self.fake.capture.return_value)
        args,kwargs=self.mocks[1].call_args
        self.assertEqual(args[0],11);self.assertIs(type(args[1]),self.target_type)
        self.assertEqual(args[3],SemanticExplanation("Selected control.",CID))
        self.assertEqual(kwargs["label"],"")
        self.guide.show.assert_called_once_with();self.guide.close.assert_called_once_with();self.fake.close.assert_called_once_with()
        with self.assertRaises(Rejected):self.show(offer)
        self.guide.show.assert_called_once_with()

    def test_no_teaching_for_missing_invalid_or_other_read_only_id(self):
        self.assertIsNone(teaching.make_teaching_offer(self.scope,self.command,self.frame,SemanticExplanation("Explanation",None)))
        with self.assertRaises(Rejected):teaching.make_teaching_offer(self.scope,self.command,self.frame,SemanticExplanation("Other","ui-"+"f"*24))
        with self.assertRaises(Rejected):teaching.make_teaching_offer(self.scope,self.command,replace(self.frame,captured_at=self.frame.captured_at-60),SemanticExplanation("Old",CID))
        cmd=self.scope.begin_command("Explain this screen",2,2,voice_current=lambda:True)
        self.assertFalse(cmd.teaching_only)
        with self.assertRaises(Rejected):teaching.make_teaching_offer(self.scope,cmd,self.frame,SemanticExplanation("Other",CID))
        self.mocks[1].assert_not_called()

    def test_pixels_or_control_state_changed_prevents_overlay(self):
        offer=self.offer()
        self.fake.capture.return_value=replace(self.frame,png=b"changed")
        with self.assertRaises(Rejected):self.show(offer)
        self.mocks[1].assert_not_called()
        self.fake.close.assert_called_once_with()

    def test_no_focus_activation_and_bounded_wait(self):
        offer=self.offer()
        self.mocks[2].return_value=0
        with self.assertRaises(Rejected):self.show(offer)
        self.fake.capture.assert_not_called()
        self.mocks[1].assert_not_called()
        self.emit.assert_called_once_with("thinking","Focus the same reviewed app to show the local ring.")

    def test_revoke_guard_and_stop_during_capture(self):
        offer=self.offer()
        def stop_capture():self.cancel.set();return self.frame
        self.fake.capture.side_effect=stop_capture
        with self.assertRaises(Rejected):self.show(offer)
        self.mocks[1].assert_not_called();self.fake.close.assert_called_once_with()

    def test_expired_scope_or_result_rejects_before_capture(self):
        offer=self.offer();self.scope.close()
        with self.assertRaises(Rejected):self.show(offer)
        self.fake.capture.assert_not_called()
        self.mocks[1].assert_not_called()

    def test_stop_during_visible_ring_closes_no_stale_receipt(self):
        offer=self.offer()
        self.emit.side_effect=lambda phase,msg:self.cancel.set() if phase=="guide" else None
        with self.assertRaises(Rejected):self.show(offer)
        self.guide.show.assert_called_once_with();self.guide.close.assert_called_once_with();self.fake.close.assert_called_once_with()


if __name__=="__main__":unittest.main()
