"""Stop/consent regression: synthetic callbacks, no desktop, network or input."""
import threading
import time
import unittest
from unittest.mock import Mock, patch
from tests.test_control_structural import NativeBoundary
from skydive_assist.control_session import ControlSession
from skydive_assist.control_structural import StructuralControlRunner
from skydive_assist.local_interaction import resolve_routine
from skydive_assist.session import Rejected


class FocusRevocationTests(unittest.TestCase):
    def setUp(self):
        p=patch("skydive_assist.control_structural.AgentNativeTarget", NativeBoundary)
        p.start()
        self.addCleanup(p.stop)
        self.scope=ControlSession(authorized=True, approved_apps=(), approved_hosts=(),
            allow_provider_frames=True, selected_structural=True, max_actions=4)
        self.target=NativeBoundary(time.monotonic)
        self.runner=StructuralControlRunner(self.scope,self.target,self.target.observe())
        self.command=self.scope.begin_command("Scroll down",1,1,voice_current=lambda:True)
        self.cancel=threading.Event()
        self.focus=Mock()
        self.bind=Mock(return_value=True)
        self.guard=Mock(return_value=True)

    def run_command(self):
        return self.runner.run(self.command,self.cancel,foreground=self.focus,
            guard_ok=self.guard,bind_broker=self.bind,emit=lambda *a:None)

    def assert_revoked_without_focus(self):
        with self.assertRaises(Rejected):
            self.run_command()
        self.focus.assert_not_called()
        self.bind.assert_not_called()
        self.assertEqual(self.target.executed,[])

    def test_caller_stop_before_focus(self):
        self.cancel.set()
        self.assert_revoked_without_focus()

    def test_loss_of_guard_before_focus(self):
        self.guard.return_value=False
        self.assert_revoked_without_focus()

    def test_guard_exception_before_focus(self):
        self.guard.side_effect=RuntimeError("unavailable")
        self.assert_revoked_without_focus()

    def test_scope_revoked_after_preflight_before_focus(self):
        def revoked(*args):
            answer=resolve_routine(*args)
            self.scope.revoke_command()
            return answer
        with patch("skydive_assist.control_structural.resolve_routine", side_effect=revoked):
            self.assert_revoked_without_focus()

    def test_existing_authorized_focus_path_unchanged(self):
        result=self.run_command()
        self.focus.assert_called_once_with(self.target,self.command.cancel)
        self.assertEqual(result.verified_actions,("scroll",))
        self.assertEqual(len(self.target.executed),1)
