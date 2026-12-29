import queue
import threading
import unittest
from unittest.mock import Mock
from skydive_assist.concurrent_controller import ConcurrentDesktopController
from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
from skydive_assist.live_guidance import LiveUserEvent

class ConcurrentControllerTests(unittest.TestCase):
    def controller(self):
        c=object.__new__(ConcurrentDesktopController)
        c.coordinator=ConcurrentSessionCoordinator()
        c.media_lease=c.coordinator.start("media")
        c.action_lease=c.coordinator.start("action")
        c.cancel=c.action_lease.cancel
        c.lock=threading.Lock()
        c.generation=3
        c.latest=None
        c.correction=False
        c.vision=None
        c.media_cache=None
        c.media_task=False
        c.screen_revoked=False
        c.screen_lock=threading.RLock()
        c.screen_epoch=0
        c.screen_ticket=None
        c.media_events=queue.Queue()
        c.bar=Mock()
        c.submit=Mock(return_value=True)
        c.heard=None
        c.voice_revision=0
        c.scope_voice_revision=None
        c.broker=Mock()
        self.assertTrue(c.coordinator.bind_broker(c.action_lease,c.broker))
        return c
    def test_actual_input_revokes_action_not_voice_and_review_is_not_dispatch(self):
        c=self.controller()
        c._on_user_event(c.media_lease,LiveUserEvent("onset",""))
        self.assertTrue(c.cancel.is_set())
        self.assertFalse(c.media_lease.cancel.is_set())
        self.assertTrue(c.correction)
        self.assertEqual(c.generation,4)
        c.broker.stop.assert_called_once()
        c._on_user_event(c.media_lease,LiveUserEvent("transcript_partial","new objective"))
        lease,kind,c.heard=c.media_events.get_nowait()
        self.assertEqual(kind,"heard")
        c.submit.assert_not_called()
        self.assertTrue(c.use_heard())
        c.bar.set_input.assert_called_once_with("new objective")
        c.submit.assert_called_once_with("new objective")
        self.assertFalse(c.use_heard())
        self.assertTrue(c.action_lease.cancel.is_set())
    def test_manual_takeover_is_action_only_global_stop_both(self):
        c=self.controller()
        c._manual_takeover()
        self.assertTrue(c.cancel.is_set())
        self.assertFalse(c.media_lease.cancel.is_set())
        c.emergency_stop()
        self.assertTrue(c.media_lease.cancel.is_set())
        self.assertTrue(c.stop_requested)
    def test_no_frame_after_screen_revocation(self):
        c=self.controller()
        c._revoke_screen()
        self.assertIsNone(c._frame_source(c.media_lease))
    def test_queued_frame_revoke_and_exact_one_use_delivery(self):
        from unittest.mock import patch
        import time
        c=self.controller()
        target=Mock()
        target.identity.hwnd=44
        c.target=c.media_target=target
        frame=Mock(identity=target.identity,saved_path="",captured_at=time.monotonic(),png=b"approved",revision="r1")
        c._renew_screen()
        epoch=c.screen_epoch
        offered=c._offer_screen(c.media_lease,target,frame,epoch)
        with patch("skydive_assist.win32.GetForegroundWindow",return_value=44,create=True):
            self.assertEqual(offered,b"approved")
            c._revoke_screen()
            self.assertFalse(c._screen_delivery(c.media_lease,offered))
            c._renew_screen()
            self.assertIsNone(c._offer_screen(c.media_lease,target,frame,epoch))
            renewed=c._offer_screen(c.media_lease,target,frame,c.screen_epoch)
            self.assertTrue(c._screen_delivery(c.media_lease,renewed))
            self.assertFalse(c._screen_delivery(c.media_lease,renewed))
    def test_composed_connecting_state_no_invalid_meter_phase(self):
        c=self.controller()
        c.media_worker=Mock()
        c.media_worker.is_alive.return_value=True
        c.worker=None
        c.media_meter=Mock()
        c.media_meter.reading.return_value=("idle",0.)
        c.media_phase="connecting"
        c.media_message="Connecting"
        c.media_target=None
        c._busy=Mock(return_value=False)
        c._compose()
        c.bar.set_media_activity.assert_called_once_with(None,None)
        c.bar.set_status.assert_called_once_with("Connecting","connecting")
        self.assertTrue(c.bar.set_interaction_allowed.call_args.args[0]["submit"])

class LiveModeTests(unittest.TestCase):
    def controller(self, mode):
        c=object.__new__(ConcurrentDesktopController)
        c.coordinator=ConcurrentSessionCoordinator()
        c.media_worker=None
        c.media_events=queue.Queue()
        c.kind=None
        c.target=None
        c.preview_frame=None
        c.vision=None
        c.screen_lock=threading.RLock()
        c.screen_epoch=0
        c.screen_ticket=None
        c.media_cache=None
        c._busy=Mock(return_value=False)
        c._choose_live_mode=Mock(return_value=(mode,30))
        c._dialog_parent=Mock()
        c._compose=Mock()
        return c
    def test_compatibility_actual_controller_sends_no_transcript_or_screen(self):
        from unittest.mock import patch
        c=self.controller("compat")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno") as consent:
            self.assertTrue(c.live())
            c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive())
            c._choose_live_mode.assert_called_once_with(False,compatibility=True)
            self.assertIsNone(run.call_args.args[1])
            self.assertIsNone(run.call_args.kwargs["user_event"])
            self.assertIsNone(run.call_args.kwargs["frame_source"])
            self.assertIsNone(run.call_args.kwargs["screen_guard"])
            consent.assert_not_called()
    def test_spoken_task_mode_requires_consent_and_is_not_silent_fallback(self):
        from unittest.mock import patch
        c=self.controller("audio")
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=False) as consent:
            self.assertFalse(c.live())
            consent.assert_called_once()
            run.assert_not_called()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-a-real-key"}), \
             patch("skydive_assist.concurrent_controller.run_live") as run, \
             patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True):
            self.assertTrue(c.live())
            c.media_worker.join(2)
            self.assertFalse(c.media_worker.is_alive())
            self.assertTrue(callable(run.call_args.kwargs["user_event"]))
            self.assertIsNone(run.call_args.args[1])
            run.assert_called_once()
