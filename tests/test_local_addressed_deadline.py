"""Deterministic consent-deadline tests; no real device, provider or desktop."""
import asyncio
import threading
import time
import unittest
from unittest.mock import patch

from skydive_assist import live_guidance as live
from skydive_assist.command_turn import CommandTurn
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL


class AddressedDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.gate = CommandTurn(final_capture=True, local_clip_only=True)
        self.stop = threading.Event()
        self.messages = []
        self.real_monotonic = time.monotonic
        self.offset = 0.

    def clock(self):
        return self.real_monotonic() + self.offset

    def run_session(self):
        live.run_live(live.MODEL, None, self.stop, self.messages.append,
                      seconds=2, command_turn=self.gate, final_consent=True,
                      final_command=lambda _: self.fail("Unexpected command handoff"),
                      command_model=COMMAND_TRANSCRIPT_MODEL)

    def test_device_callback_guard_stops_at_consent_deadline_even_during_open(self):
        outer = self
        status = []
        class Audio:
            def __init__(self, sd, stop, meter, gate, activity, capture):
                self.stop = stop
                self.failed = threading.Event()
            def open(self):
                status.append(self.stop.is_set())
                outer.offset += 3.
                # A driver callback arriving while opening devices must not
                # admit new samples simply because its watcher isn't running.
                status.append(self.stop.is_set())
            def close(self):
                status.append(True)
        with patch.object(live, "get_session_key", return_value="synthetic-key"), \
             patch.object(live, "_audio_module", return_value=object()), \
             patch.object(live, "_Audio", Audio), \
             patch.object(live.time, "monotonic", side_effect=self.clock):
            self.run_session()
        self.assertEqual(status, [False, True, True])
        self.assertTrue(self.gate.closed)

    def test_recognition_worker_checks_deadline_without_waiting_for_async_watcher(self):
        outer = self
        status = []
        class Audio:
            def __init__(self, *args):
                self.failed = threading.Event()
            def open(self):
                pass
            def close(self):
                pass
        async def recognition(gate, stop, emit, callback, model, key, **kwargs):
            status.append(stop.is_set())
            outer.offset += 3.
            status.append(stop.is_set())
        with patch.object(live, "get_session_key", return_value="synthetic-key"), \
             patch.object(live, "_audio_module", return_value=object()), \
             patch.object(live, "_Audio", Audio), \
             patch.object(live, "_final_commands", side_effect=recognition), \
             patch.object(live.time, "monotonic", side_effect=self.clock):
            self.run_session()
        self.assertEqual(status, [False, True])
        self.assertTrue(self.gate.closed)

    def test_external_stop_is_immediate_inside_worker(self):
        outer = self
        status = []
        class Audio:
            def __init__(self, *args):
                self.failed = threading.Event()
            def open(self):
                pass
            def close(self):
                pass
        async def recognition(gate, stop, emit, callback, model, key, **kwargs):
            status.append(stop.is_set())
            outer.stop.set()
            status.append(stop.is_set())
        with patch.object(live, "get_session_key", return_value="synthetic-key"), \
             patch.object(live, "_audio_module", return_value=object()), \
             patch.object(live, "_Audio", Audio), \
             patch.object(live, "_final_commands", side_effect=recognition):
            self.run_session()
        self.assertEqual(status, [False, True])
        self.assertTrue(self.gate.closed)

    def test_audio_cleanup_error_still_cancels_and_awaits_recognition_worker(self):
        started = asyncio.Event()
        finished = asyncio.Event()
        class Audio:
            def __init__(self, *args):
                self.failed = threading.Event()
            def open(self):
                pass
            def close(self):
                raise OSError("synthetic audio close failure")
        async def recognition(*args, **kwargs):
            started.set()
            try:
                await asyncio.sleep(60)
            finally:
                finished.set()
        async def end(*args, **kwargs):
            await started.wait()
        async def exercise():
            try:
                with patch.object(live, "_Audio", Audio), \
                     patch.object(live, "_final_commands", side_effect=recognition), \
                     patch.object(live, "_stopper", side_effect=end):
                    with self.assertRaises(OSError):
                        await live._run_addressed(
                            self.gate, "synthetic-key", self.stop,
                            self.messages.append, 2, object(), None,
                            lambda _: False, COMMAND_TRANSCRIPT_MODEL)
                self.assertTrue(self.gate.closed)
                self.assertTrue(finished.is_set())
            finally:
                tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
                for t in tasks:
                    t.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
        asyncio.run(exercise())
