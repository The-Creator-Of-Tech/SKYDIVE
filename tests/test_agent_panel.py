"""Real consent/review controller methods; no GUI or external physical proof."""
import queue
import threading
import time
import unittest
from unittest.mock import Mock,patch
from skydive_assist.agent_panel import AgentPanel
from tests import test_agent_session as fixture

class AgentPanelTests(unittest.TestCase):
    def panel(self):
        p=object.__new__(AgentPanel)
        c=p.controller=Mock()
        c.generation=1
        c.cancel=threading.Event()
        c._review_generation.side_effect=lambda:c.generation
        c._review_valid.side_effect=lambda n:n==c.generation and not c.cancel.is_set()
        c._busy.return_value=False
        c.hotkey.available=True
        c.voice_revision=0
        p.closed=False
        p.window=Mock()
        p.status=Mock()
        p.question=Mock()
        p.question.get.return_value="Navigate the view"
        p.target=fixture.TestNative(time.monotonic)
        p.frame=p.target.observe()
        p.goal_picker=Mock()
        p.goal_picker.current.return_value=0
        p.goals=(("Review result",None),)
        p.events=queue.Queue()
        p.event_lock=threading.Lock()
        return p

    def test_no_unreviewed_navigation(self):
        p=self.panel()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"test-key"}),patch("skydive_assist.agent_panel.messagebox.askyesno",return_value=False):
            self.assertFalse(p.ask())
        p.controller._start.assert_not_called()

    def test_stop_during_session_consent_rejects_stale_yes(self):
        p=self.panel()
        def consent(*a,**kw):
            p.controller.generation+=1
            p.controller.cancel.set()
            return True
        with patch.dict("os.environ",{"GEMINI_API_KEY":"test-key"}),patch("skydive_assist.agent_panel.messagebox.askyesno",side_effect=consent):
            self.assertFalse(p.ask())
        p.controller._start.assert_not_called()

    def test_new_speech_during_session_consent_invalidates(self):
        p=self.panel()
        def consent(*a,**kw):
            p.controller.voice_revision+=1
            return True
        with patch.dict("os.environ",{"GEMINI_API_KEY":"test-key"}),patch("skydive_assist.agent_panel.messagebox.askyesno",side_effect=consent):
            self.assertFalse(p.ask())
        p.controller._start.assert_not_called()

    def test_heard_text_only_fills_review_objective_never_dispatches(self):
        p=self.panel()
        c=p.controller
        c.heard=Mock(revision=5)
        c.media_lease=Mock()
        c.coordinator.reviewed_text.return_value="Expand the section and select the second tab"
        p.ask=Mock(return_value=True)
        self.assertTrue(p.use_heard())
        c.coordinator.reviewed_text.assert_called_once_with(c.media_lease,5)
        p.question.set.assert_called_once_with("Expand the section and select the second tab")
        p.ask.assert_called_once_with(expected_voice_revision=0)
        c._start.assert_not_called()

    def test_actual_live_proposal_requires_exact_heard_goal_and_selected_panel(self):
        from tests import test_concurrent_controller as concurrent
        from skydive_assist.live_guidance import LiveUserEvent,LiveTaskRequest
        c=concurrent.ConcurrentControllerTests().controller()
        text="Expand the left section and navigate down"
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial",text))
        self.assertFalse(c._on_task_request(c.media_lease,LiveTaskRequest("call0","navigate_selected_app",text,text)))
        c.agent_panel=Mock(closed=False,target=Mock(),frame=Mock())
        self.assertFalse(c._on_task_request(c.media_lease,LiveTaskRequest("call1","navigate_selected_app","invented goal",text)))
        self.assertTrue(c._on_task_request(c.media_lease,LiveTaskRequest("call2","navigate_selected_app",text,text)))
        proposal=c.proposal
        c.agent_panel.ask.return_value=True
        self.assertTrue(c._begin_proposed_task(proposal))
        c.agent_panel.question.set.assert_called_once_with(text)
        args=c.agent_panel.ask.call_args.kwargs
        self.assertEqual(args["expected_voice_revision"],proposal.voice_revision)
        self.assertTrue(args["consent_guard"]())

    def test_model_draft_only_copies_into_local_review_box(self):
        from skydive_assist.agent_native import LiteralEditTarget
        p=self.panel(); p.target=object.__new__(LiteralEditTarget)
        p.pending_draft="Unverified model draft\nReview this exact body"
        p.literal_input=Mock()
        self.assertTrue(p.use_draft())
        p.literal_input.insert.assert_called_once_with("1.0",p.pending_draft)
        p.controller._start.assert_not_called()  # no model-text desktop input
