"""Actual controller and model-boundary tests using inert reviewed UI fixtures."""
import json
import os
import time
import unittest
from unittest.mock import Mock,patch
from skydive_assist.agent_voice_intent import (
    VoiceTaskContext, VoiceTaskHistory, advance_voice_history, voice_context_fields,
)
from skydive_assist.conversation_receipt import ConversationReceipt
from skydive_assist.session import Rejected
from tests import test_agent_voice_session as fixture


class VoiceTaskLedgerTests(unittest.TestCase):
    def test_followup_uses_bounded_ordered_receipts_and_exact_current_objective(self):
        h=fixture.TalkAndActDispatchTests()
        c,panel=h.controller()
        old_ticket=None
        for n, objective in enumerate(("Expand the first row","Inspect the next row",
            "Select the third item","Focus the result","Scroll down","What did we do first?")):
            dto=h.queue_turn(c,objective)
            classify=h.route(c,"desktop_task")
            projected=classify.call_args.kwargs["prior_task"]
            if n>=2:
                fields=voice_context_fields(projected)
                self.assertEqual(len(fields["approved_task_history"]),min(n,4))
                self.assertEqual(fields["approved_task_history"][-1]["previous_task_status"],"failed")
                revisions=[x["local_turn_revision"] for x in fields["approved_task_history"]]
                self.assertEqual(revisions,sorted(set(revisions)))
                self.assertNotIn("png",json.dumps(fields))
            c._review_agent_voice_route()
            self.assertEqual(panel.question.set.call_args.args[0],dto.transcript)
            if n>=2:
                self.assertEqual(voice_context_fields(panel.ask.call_args.kwargs["voice_context"]),
                                 voice_context_fields(projected))
            ticket=c.agent_voice_receipt_ticket
            if old_ticket is not None:
                self.assertFalse(c._accept_agent_voice_result((old_ticket,"failed",ConversationReceipt(1,"scroll",False))))
            self.assertTrue(c._accept_agent_voice_result((ticket,"failed",ConversationReceipt(1,"scroll",False))))
            old_ticket=ticket
        self.assertEqual(len(c.agent_voice_ledger),4)
        self.assertEqual(c.agent_voice_ledger[0][1].objective,"Select the third item")
        c._clear_agent_voice_turns(end=True)
        self.assertEqual(c.agent_voice_ledger,())
        self.assertIsNone(c._agent_voice_projection(c.agent_voice_binding))

    def test_held_out_end_session_during_immutable_receipt_advance_discards_result(self):
        h=fixture.TalkAndActDispatchTests()
        c,panel=h.controller()
        h.queue_turn(c,"Expand the first row")
        h.route(c,"desktop_task");c._review_agent_voice_route()
        ticket=c.agent_voice_receipt_ticket
        c._display.reset_mock();c._remember.reset_mock()
        original=advance_voice_history
        def compute_then_end(*args,**kwargs):
            value=original(*args,**kwargs)
            # Exact independent QA held-out interruption: end clears state
            # after immutable advance but before the caller can assign it.
            c._clear_agent_voice_turns(end=True)
            return value
        with patch("skydive_assist.agent_voice_intent.advance_voice_history",side_effect=compute_then_end):
            self.assertFalse(c._accept_agent_voice_result((ticket,"failed",ConversationReceipt(1,"expand",False))))
        self.assertIsNone(c.agent_voice_binding)
        self.assertIsNone(c.agent_voice_history)
        self.assertEqual(c.agent_voice_ledger,())
        self.assertIsNone(c.agent_voice_receipt_ticket)
        c._display.assert_not_called();c._remember.assert_not_called()

    def test_new_onset_during_receipt_advance_keeps_only_unverified_history(self):
        from skydive_assist.live_guidance import LiveUserEvent
        h=fixture.TalkAndActDispatchTests()
        c,panel=h.controller()
        h.queue_turn(c,"Scroll down");h.route(c,"desktop_task");c._review_agent_voice_route()
        ticket=c.agent_voice_receipt_ticket
        c._display.reset_mock();c._remember.reset_mock()
        original=advance_voice_history
        interrupted=[False]
        def compute_then_correct(*args,**kwargs):
            value=original(*args,**kwargs)
            if not interrupted[0]:
                interrupted[0]=True
                c._on_user_event(c.media_lease,LiveUserEvent("onset"))
            return value
        with patch("skydive_assist.agent_voice_intent.advance_voice_history",side_effect=compute_then_correct):
            self.assertFalse(c._accept_agent_voice_result((ticket,"failed",ConversationReceipt(1,"scroll",False))))
        self.assertEqual(c.agent_voice_ledger[-1][1].status,"unverified")
        self.assertIsNone(c.agent_voice_ledger[-1][1].receipt)
        c._display.assert_not_called();c._remember.assert_not_called()

    def test_late_accept_after_end_cannot_create_new_ledger(self):
        h=fixture.TalkAndActDispatchTests()
        c,panel=h.controller()
        h.queue_turn(c,"Inspect the section");h.route(c,"desktop_task")
        def late_accept(**options):
            c._clear_agent_voice_turns(end=True)
            return True
        panel.ask.side_effect=late_accept
        c._review_agent_voice_route()
        self.assertIsNone(c.agent_voice_history)
        self.assertEqual(c.agent_voice_ledger,())
        self.assertIsNone(c.agent_voice_receipt_ticket)

    def test_pending_revoked_before_new_turn_and_stale_result_rejected(self):
        first=VoiceTaskContext("First","pending")
        second=VoiceTaskContext("Second","pending")
        history=advance_voice_history((),1,first)
        history=advance_voice_history(history,3,second)
        self.assertEqual(history[0][1].status,"unverified")
        self.assertIsNone(history[0][1].receipt)
        for revision,context in [(1,VoiceTaskContext("First","failed",ConversationReceipt(1,"scroll",False))),
            (3,VoiceTaskContext("Wrong objective","failed",ConversationReceipt(1,"scroll",False))),
            (4,VoiceTaskContext("Third","failed",ConversationReceipt(1,"scroll",False))),
            (4,None)]:
            with self.subTest(revision=revision,context=context), self.assertRaises(Rejected):
                advance_voice_history(history,revision,context)
        final=advance_voice_history(history,3,VoiceTaskContext("Second","cancelled",ConversationReceipt(1,"scroll",False)))
        self.assertEqual(voice_context_fields(VoiceTaskHistory(final))["previous_task_status"],"cancelled")
        with self.assertRaises(Rejected):
            advance_voice_history(final,3,VoiceTaskContext("Second","failed",ConversationReceipt(1,"scroll",False)))

    def test_malformed_history_fails_closed(self):
        pending=VoiceTaskContext("A","pending")
        for entries in ((), ((1,pending),(2,pending)), ((1,pending),(1,pending)),
                        ((True,pending),), ((1,None),), ((2,pending),)*5):
            with self.subTest(entries=entries),self.assertRaises(Rejected):
                voice_context_fields(VoiceTaskHistory(entries))

    def test_history_reaches_actual_planner_and_router_wire_without_authority(self):
        from skydive_assist.agent_voice_intent import classify_voice_intent
        from skydive_assist.agent_session import AgentSession,PolicyBroker
        from skydive_assist.agent_runner import run_agent
        from skydive_assist.agent_planner import plan_step
        from tests import test_agent_session as native
        from tests import test_agent_plan as plan
        history=VoiceTaskHistory(((1,VoiceTaskContext("Earlier inspection","failed",ConversationReceipt(1,"scroll",False))),
            (3,VoiceTaskContext("Previous selection","unverified"))))
        current="Expand the currently visible item"
        captured=[]
        def router_transport(url,payload,key):
            captured.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return fixture.response("desktop_task")
        def planner_transport(url,payload,key):
            captured.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
            return plan.answer([plan.stage("selected","expand","tree-item")],"expand",native.EID)
        target=native.TestNative(time.monotonic)
        broker=PolicyBroker(AgentSession(target.identity,current,1,time.monotonic()),target,guard_ok=lambda:True)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-test-key"},clear=True):
            route=classify_voice_intent(current,prior_task=history,remote_consent=True,
                guard_ok=lambda:True,transport=router_transport)
            self.assertEqual(route.route,"desktop_task")
            with self.assertRaises(Rejected):
                run_agent(broker,target.observe(),Mock(),
                    planner=lambda *a,**kw:plan_step(*a,transport=planner_transport,**kw),
                    structured_plan=True,plan_review=lambda *_:False,voice_context=history)
        self.assertFalse(target.executed)
        self.assertEqual(captured[0]["current_utterance"],current)
        self.assertEqual(captured[1]["user_objective"],current)
        for wire in captured:
            self.assertEqual(wire["prior_approved_voice_task"],voice_context_fields(history))
