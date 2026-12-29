"""Protocol, cancellation and resource tests; no live API or microphone use."""
import asyncio
import base64
import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from skydive_assist import live_guidance as live
from skydive_assist.session import Rejected

# The transport is exercised with fixture bytes, never real screen data.
FRAME = live.PNG_MAGIC + b"test fixture"
MIC = b"\x01\x00" * 320
PLAY = b"\x02\x00" * 480
KEY = "unit-test-only"


class FakeStream:
    def __init__(self, sd, kind, **kwargs):
        self.sd, self.kind, self.kwargs = sd, kind, kwargs
        self.started = self.aborted = self.closed = False
        sd.streams.append(self)

    def start(self):
        self.started = True
        if self.kind == "input":
            if self.sd.fail_start:
                raise OSError("fake driver detail")
            self.kwargs["callback"](MIC, 320, None, SimpleNamespace(input_overflow=False))

    def abort(self):
        self.aborted = True

    def close(self):
        self.closed = True

    def playback(self):
        out = bytearray(len(PLAY))
        self.kwargs["callback"](out, len(PLAY) // 2, None, None)
        return bytes(out)


class FakeSD:
    def __init__(self, fail_start=False):
        self.streams = []
        self.fail_start = fail_start

    def RawInputStream(self, **kwargs):
        return FakeStream(self, "input", **kwargs)

    def RawOutputStream(self, **kwargs):
        return FakeStream(self, "output", **kwargs)


class Transport:
    def __init__(self, stop, sd, mode="success"):
        self.stop, self.sd, self.mode = stop, sd, mode
        self.sent = []
        self.entered = self.exited = False
        self.ack_sent = self.playback_sent = False
        self.played = None

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, trace):
        self.exited = True

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    async def recv(self):
        if not self.ack_sent:
            self.ack_sent = True
            if self.mode == "bad_ack":
                return json.dumps({"serverContent": {"turnComplete": True}})
            if self.mode == "stalled_ack":
                await asyncio.sleep(100)
            return json.dumps({"setupComplete": {}})
        if self.mode == "tool":
            return json.dumps({"toolCall": {"functionCalls": [{"name": "never"}]}})
        if self.mode == "raw_error":
            raise RuntimeError("provider detail contains " + KEY)
        if self.mode == "malformed":
            return "not JSON"
        if self.mode == "invalid_audio":
            return json.dumps({"serverContent": {"modelTurn": {"parts": [
                {"inlineData": {"mimeType": "text/plain", "data": "eA=="}}
            ]}}})
        while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
            await asyncio.sleep(0.005)
        if not self.playback_sent:
            self.playback_sent = True
            return json.dumps({"serverContent": {"modelTurn": {"parts": [
                {"inlineData": {"mimeType": "audio/pcm;rate=24000",
                                "data": base64.b64encode(PLAY).decode("ascii")}}
            ]}}})
        # On the next receive, previous playback bytes are already queued.
        self.played = self.sd.streams[0].playback()
        self.stop.set()
        await asyncio.sleep(100)


class LiveGuidanceTests(unittest.TestCase):
    def invoke(self, transport, sd, stop, emit, seconds=1):
        with patch.dict("os.environ", {"GEMINI_API_KEY": KEY}, clear=True), \
                patch.object(live, "_audio_module", return_value=sd), \
                patch.object(live, "_connect", return_value=transport) as connect:
            live.run_live(live.MODEL, FRAME, stop, emit.append, seconds=seconds)
        connect.assert_called_once_with(KEY)

    def test_success_uses_one_approved_png_real_pcm_protocol_and_closes(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd)
        self.invoke(transport, sd, stop, events)
        self.assertTrue(transport.entered and transport.exited)
        self.assertEqual(transport.sent[0]["setup"]["model"], "models/gemini-live-1")
        self.assertNotIn("tools", transport.sent[0]["setup"])
        self.assertEqual(transport.sent[0]["setup"]["generationConfig"],
                         {"responseModalities": ["AUDIO"]})
        self.assertEqual([m["realtimeInput"]["video"]
                          for m in transport.sent if "video" in m.get("realtimeInput", {})],
                         [{"mimeType": "image/png",
                           "data": base64.b64encode(FRAME).decode("ascii")}])
        self.assertIn({"realtimeInput": {"audio": {
            "mimeType": "audio/pcm;rate=16000",
            "data": base64.b64encode(MIC).decode("ascii")}}}, transport.sent)
        self.assertEqual(transport.played, PLAY)
        self.assertEqual([s.kwargs["samplerate"] for s in sd.streams], [24000, 16000])
        self.assertTrue(all(s.started and s.closed and s.aborted for s in sd.streams))
        self.assertEqual(events[-1], "Live guidance stopped.")
        self.assertNotIn(KEY, repr(events))

    def test_already_stopped_never_loads_audio_or_network(self):
        stop = threading.Event()
        stop.set()
        messages = []
        with patch.object(live, "_connect") as connect, \
                patch.object(live, "_audio_module") as audio:
            live.run_live(live.MODEL, FRAME, stop, messages.append)
        connect.assert_not_called()
        audio.assert_not_called()
        self.assertEqual(messages, ["Live guidance stopped."])

    def test_invalid_inputs_never_load_audio(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": KEY}, clear=True), \
                patch.object(live, "_audio_module") as audio:
            for model, frame, seconds in [
                ("https://evil.invalid", FRAME, 1),
                (live.MODEL, b"not png", 1),
                (live.MODEL, live.PNG_MAGIC + bytes(live.MAX_IMAGE_BYTES), 1),
                (live.MODEL, FRAME, 31),
                (live.MODEL, FRAME, True),
            ]:
                with self.subTest(model=model, seconds=seconds), self.assertRaises(Rejected):
                    live.run_live(model, frame, threading.Event(), lambda s: None, seconds)
        audio.assert_not_called()

    def test_missing_key_never_loads_audio_or_network(self):
        with patch.dict("os.environ", {}, clear=True), \
                patch.object(live, "_connect") as connect, \
                patch.object(live, "_audio_module") as audio, self.assertRaises(Rejected):
            live.run_live(live.MODEL, FRAME, threading.Event(), lambda s: None, 1)
        connect.assert_not_called()
        audio.assert_not_called()

    def test_bad_setup_ack_blocks_image_and_audio(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd, "bad_ack")
        with self.assertRaises(Rejected):
            self.invoke(transport, sd, stop, events)
        self.assertEqual(len(transport.sent), 1)
        self.assertEqual(sd.streams, [])
        self.assertTrue(transport.exited)

    def test_stop_during_stalled_ack_never_opens_media(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd, "stalled_ack")
        timer = threading.Timer(0.05, stop.set)
        start = time.monotonic()
        timer.start()
        try:
            self.invoke(transport, sd, stop, events, seconds=3)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(len(transport.sent), 1)
        self.assertEqual(sd.streams, [])
        self.assertTrue(transport.exited)

    def test_stop_during_stalled_handshake(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        entered, cancelled = threading.Event(), threading.Event()

        class Stalled(Transport):
            async def __aenter__(self):
                entered.set()
                try:
                    await asyncio.sleep(100)
                finally:
                    cancelled.set()

        transport = Stalled(stop, sd)
        timer = threading.Timer(0.1, stop.set)
        start = time.monotonic()
        timer.start()
        try:
            self.invoke(transport, sd, stop, events, seconds=3)
        finally:
            timer.cancel()
        self.assertTrue(entered.is_set() and cancelled.is_set())
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(sd.streams, [])
        self.assertEqual(transport.sent, [])

    def test_duration_limit_with_stalled_ack(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd, "stalled_ack")
        start = time.monotonic()
        self.invoke(transport, sd, stop, events, seconds=1)
        self.assertLess(time.monotonic() - start, 1.6)
        self.assertGreaterEqual(time.monotonic() - start, 0.9)
        self.assertTrue(transport.exited)
        self.assertEqual(sd.streams, [])

    def test_unexpected_events_fail_closed_and_release_resources(self):
        for mode in ("tool", "raw_error", "malformed", "invalid_audio"):
            with self.subTest(mode=mode):
                stop, sd, events = threading.Event(), FakeSD(), []
                transport = Transport(stop, sd, mode)
                with self.assertRaises(Rejected) as exc:
                    self.invoke(transport, sd, stop, events)
                self.assertNotIn(KEY, str(exc.exception))
                self.assertNotIn(KEY, repr(events))
                self.assertTrue(transport.exited)
                self.assertEqual(len(sd.streams), 2)
                self.assertTrue(all(s.closed and s.aborted for s in sd.streams))
                self.assertFalse(any("toolResponse" in message for message in transport.sent))

    def test_partial_driver_failure_closes_both_streams(self):
        stop, sd, events = threading.Event(), FakeSD(fail_start=True), []
        transport = Transport(stop, sd)
        with self.assertRaises(Rejected):
            self.invoke(transport, sd, stop, events)
        self.assertTrue(transport.exited)
        self.assertEqual(len(sd.streams), 2)
        self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_callbacks_stop_and_playback_overflow(self):
        stop, sd = threading.Event(), FakeSD()
        audio = live._Audio(sd, stop)
        try:
            audio.open()
            audio.enqueue(PLAY)
            stop.set()
            self.assertEqual(sd.streams[0].playback(), bytes(len(PLAY)))
            stop.clear()
            audio.clear_playback()
            with self.assertRaises(Rejected):
                audio.enqueue(bytes(live.MAX_PLAYBACK_BYTES + 2))
        finally:
            audio.close()
        self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_transport_fixed_tls_endpoint_and_no_redirect(self):
        ws = live._connect(KEY)
        self.assertEqual(ws.uri, live.ENDPOINT)
        self.assertNotIn(KEY, ws.uri)
        self.assertIsNone(ws.proxy)
        self.assertEqual(ws.additional_headers["x-goog-api-key"], KEY)
        self.assertTrue(ws.logger.disabled)
        # A redirect exception would ordinarily be followed by websockets.
        probe = RuntimeError("redirect")
        self.assertIs(ws.process_redirect(probe), probe)


if __name__ == "__main__":
    unittest.main()
