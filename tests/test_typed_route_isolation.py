"""Typed local navigation remains a local-only route even after state changes."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from skydive_assist.command_turn import CommandTurn
from skydive_assist.concurrent_controller import ConcurrentDesktopController
from skydive_assist.local_interaction import TypedRoutineCommand
from skydive_assist.session_coordinator import ConcurrentSessionCoordinator


class TypedRouteIsolationTests(unittest.TestCase):
    def controller(self):
        c = object.__new__(ConcurrentDesktopController)
        c.coordinator = ConcurrentSessionCoordinator()
        c.media_lease = c.coordinator.start("media")
        c.command_turn = CommandTurn(final_capture=True, local_clip_only=True)
        c.control_session = SimpleNamespace(selected_structural=True, remaining_seconds=120)
        c.control_runner = Mock()
        c.control_choices = SimpleNamespace(allow_semantic_intent=True)
        c.stop_requested = False
        c.voice_revision = 4
        c._busy = Mock(return_value=False)
        c._display = Mock()
        c._invalidate_scoped_frames = Mock()
        c._clear_result_guide = Mock()
        c._drop_control_reply = Mock()
        c._current_semantic_objective = Mock(return_value=None)
        c._start_semantic_proposal = Mock()
        c._execute_control_final = Mock()
        command = c.command_turn.accept_typed_routine("Scroll down")
        c.control_final_pending = (c.media_lease, command, c.voice_revision)
        return c, command

    def test_equal_but_not_locally_minted_typed_envelope_is_rejected(self):
        gate = CommandTurn(final_capture=True, local_clip_only=True)
        actual = gate.accept_typed_routine("Scroll down")
        copy = TypedRoutineCommand(actual.revision, actual.transcript)
        self.assertEqual(actual, copy)
        self.assertIsNot(actual, copy)
        self.assertTrue(gate.valid_typed_routine(actual))
        self.assertFalse(gate.valid_typed_routine(copy))
        gate.close()
        self.assertFalse(gate.valid_typed_routine(actual))

    def test_current_selected_typed_routine_routes_only_to_local_execution(self):
        c, command = self.controller()
        pending = c.control_final_pending
        c._dispatch_control_final()
        c._execute_control_final.assert_called_once_with(pending)
        c._start_semantic_proposal.assert_not_called()

    def test_changed_selected_lane_does_not_fall_back_to_provider_planning(self):
        c, command = self.controller()
        c.control_session.selected_structural = False
        c._dispatch_control_final()
        c._start_semantic_proposal.assert_not_called()
        c._execute_control_final.assert_not_called()
        self.assertIsNone(c.control_final_pending)
        c._display.assert_called_once()

    def test_pending_semantic_draft_does_not_receive_typed_routine(self):
        c, command = self.controller()
        c._current_semantic_objective.return_value = object()
        c._dispatch_control_final()
        c._start_semantic_proposal.assert_not_called()
        c._execute_control_final.assert_not_called()
        self.assertIsNone(c.control_final_pending)
        c._display.assert_called_once()

    def test_revoked_typed_evidence_cannot_reach_any_action_or_provider(self):
        c, command = self.controller()
        c.command_turn.close()
        c._dispatch_control_final()
        c._execute_control_final.assert_not_called()
        c._start_semantic_proposal.assert_not_called()
        self.assertIsNone(c.control_final_pending)

    def test_semantic_start_boundary_rejects_typed_envelope_even_if_misrouted(self):
        c, command = self.controller()
        c.control_session.max_commands = 8
        c.control_session.remaining_commands = 8
        c._start = Mock(return_value=True)
        with patch("skydive_assist.semantic_intent.capabilities_for", return_value=object()) as caps:
            ConcurrentDesktopController._start_semantic_proposal(
                c, c.control_final_pending, c.control_session, c.control_runner, c.command_turn)
        c._start.assert_not_called()
        caps.assert_not_called()
        c._display.assert_called_once()

    def test_local_typed_command_is_not_saved_in_provider_semantic_context(self):
        c, command = self.controller()
        c.control_session.begin_command = Mock(return_value=object())
        c._start = Mock(return_value=True)
        c._remember_semantic_user_turn = Mock()
        ConcurrentDesktopController._execute_control_final(c, c.control_final_pending)
        c.control_session.begin_command.assert_called_once()
        c._start.assert_called_once()
        c._remember_semantic_user_turn.assert_not_called()

    def test_late_pending_semantic_objective_blocks_local_admission(self):
        c, command = self.controller()
        c.control_session.begin_command = Mock(return_value=object())
        c._start = Mock(return_value=True)
        c._remember_semantic_user_turn = Mock()
        c._current_semantic_objective.return_value = object()
        ConcurrentDesktopController._execute_control_final(c, c.control_final_pending)
        c.control_session.begin_command.assert_not_called()
        c._start.assert_not_called()
        c._remember_semantic_user_turn.assert_not_called()
