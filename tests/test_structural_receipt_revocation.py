"""Local receipt readiness regression; synthetic observations, no real desktop."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from tests.test_control_structural import NativeBoundary
from skydive_assist.control_session import ControlSession
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.session import Rejected


class LateReceiptRevocationTests(unittest.TestCase):
    def setUp(self):
        p = patch("skydive_assist.control_structural.AgentNativeTarget", NativeBoundary)
        p.start()
        self.addCleanup(p.stop)
        self.scope = ControlSession(authorized=True, approved_apps=(), approved_hosts=(),
            allow_provider_frames=True, selected_structural=True, max_actions=4)
        self.target = NativeBoundary(time.monotonic)
        self.runner = StructuralControlRunner(self.scope, self.target, self.target.observe())
        self.command = self.scope.begin_command("Scroll down", 1, 1, voice_current=lambda: True)
        self.cancel = threading.Event()
        self.guard = Mock(return_value=True)
        self.paused = False

    def run_command(self, interrupt):
        def emit(phase, message):
            if phase == "paused":
                self.paused = True
                interrupt()
        return self.runner.run(self.command, self.cancel, foreground=Mock(),
            guard_ok=self.guard, bind_broker=lambda _: True, emit=emit)

    def assert_revoked(self, interrupt):
        with self.assertRaisesRegex(Rejected, "receipt|authority"):
            self.run_command(interrupt)
        self.assertTrue(self.paused)
        # The earlier synthetic step was verified, not undone. Only final
        # readiness/receipt is revoked; the old preview stays consumed.
        self.assertEqual(len(self.target.executed), 1)
        self.assertTrue(self.runner._used)

    def test_stop_after_verified_step_before_final_result(self):
        self.assert_revoked(self.cancel.set)

    def test_command_revoked_after_verified_step_before_final_result(self):
        self.assert_revoked(self.scope.revoke_command)

    def test_lost_guard_after_verified_step_before_final_result(self):
        self.assert_revoked(lambda: setattr(self.guard, "return_value", False))

    def test_lost_foreground_after_verified_step_before_final_result(self):
        self.assert_revoked(lambda: setattr(self.target, "_foreground", lambda: 999))

    def test_active_receipt_remains_valid(self):
        answer = self.run_command(lambda: None)
        self.assertTrue(self.paused)
        self.assertEqual(answer.verified_actions, ("scroll",))
        self.assertFalse(self.runner._used)
        self.assertEqual(len(self.target.executed), 1)
