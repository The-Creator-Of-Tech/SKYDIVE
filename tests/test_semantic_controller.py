"""Connected original sealed controller path; provider and Windows boundaries synthetic."""
import json
import os
import threading
import time
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock,patch

from skydive_assist.control_session import ControlSession
from skydive_assist.command_turn import CommandTurn
from skydive_assist.live_guidance import FinalVoiceCommand
from skydive_assist.semantic_intent import propose_semantic_intent
from tests.test_hands_free import candidate
from tests import test_concurrent_controller
from tests.test_semantic_intent import response,ready,step


class SemanticControllerTests(unittest.TestCase):
    def setup_current(self,utterance="Bro mere liye samundar ke baare mein jankari dhund do"):
        c=test_concurrent_controller.ConcurrentControllerTests().controller();c.coordinator.finish(c.action_lease)
        scope=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True)
        c.control_session=scope;c.control_runner=Mock();c.control_choices=SimpleNamespace(allow_semantic_intent=True)
        c.control_reply_offer=None;c.control_final_pending=None;c.semantic_pending=None;c.semantic_context=();c.semantic_calls=0
        c.command_turn=CommandTurn(final_capture=True,hands_free=True)
        cap=candidate(c.command_turn);item=cap.take_candidate()
        self.assertTrue(c.command_turn.confirm_handsfree_candidate(item.revision,item.pcm,'cloudy'))
        while (evt:=c.command_turn.next_wire()) is not None:c.command_turn.sent(evt)
        sealed=c.command_turn.take_sealed();self.assertTrue(c.command_turn.complete_final(sealed,utterance))
        c.voice_revision=1;c.hotkey=SimpleNamespace(available=True)
        dto=FinalVoiceCommand(item.revision,utterance)
        c.control_final_pending=(c.media_lease,dto,c.voice_revision)
        c._dialog_parent=Mock(return_value=None);c._remember=Mock();c._emit=Mock()
        return c,scope,dto

    def queue_proposal(self,c):
        transport=Mock(return_value=response(ready(step("search","ocean facts"))))
        guard=Mock(available=True);guard.start.return_value=True
        def start(kind,fn,*args,**kw):
            fn(c.cancel,c.generation);return True
        c._start=Mock(side_effect=start)
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            c._dispatch_control_final()
        transport.assert_called_once()
        lease,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
        c.semantic_pending=value;c._start=Mock(return_value=True)
        return value

    def test_local_review_then_actual_native_admission(self):
        c,scope,dto=self.setup_current();self.queue_proposal(c)
        self.assertIsNone(scope._command)
        with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
            c._dispatch_semantic_review()
        self.assertIn(dto.transcript,review.call_args.args[1]);self.assertIn("Search for ocean facts",review.call_args.args[1])
        self.assertEqual(scope._command.search_query,"ocean facts")
        self.assertEqual(scope.remaining_commands,scope.max_commands-1)
        self.assertEqual(c.semantic_context,(dto.transcript,));c._start.assert_called_once()

    def test_declined_or_stale_review_never_admits(self):
        for mode in ("decline","stale","expired","repeat"):
            with self.subTest(mode=mode):
                c,scope,dto=self.setup_current();entry=self.queue_proposal(c)
                if mode=="expired":c.semantic_pending=(*entry[:-1],time.monotonic()-46)
                def review(*args,**kwargs):
                    if mode=="stale":c.voice_revision+=1
                    return mode!="decline"
                with patch("skydive_assist.concurrent_controller.messagebox.askyesno",side_effect=review) as dialog:
                    c._dispatch_semantic_review()
                    if mode=="expired":dialog.assert_not_called()
                if mode=="repeat":
                    self.assertIsNotNone(scope._command)
                    c.semantic_pending=entry
                    # Existing admitted revision cannot mint a second grant.
                    with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as repeat:
                        c._dispatch_semantic_review();repeat.assert_not_called()
                    self.assertEqual(scope.remaining_commands,scope.max_commands-1)
                else:
                    self.assertIsNone(scope._command);c._start.assert_not_called()

    def test_default_off_preserves_exact_native_path(self):
        c,scope,_=self.setup_current("Search Python");c.control_choices=SimpleNamespace(allow_semantic_intent=False)
        c._start=Mock(return_value=True)
        c._dispatch_control_final()
        self.assertEqual(scope._command.search_query,"Python")
        self.assertEqual(c.semantic_calls,0)

if __name__=="__main__":unittest.main()
