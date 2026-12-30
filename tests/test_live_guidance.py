"""Protocol, cancellation and resource tests; no live API or microphone use."""
import asyncio
import base64
import json
import ssl
from io import BytesIO
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from skydive_assist import live_guidance as live
from skydive_assist.session import Rejected

# The transport is exercised with synthetic images, never real screen data.
def png(color):
    from PIL import Image
    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format="PNG")
    return output.getvalue()


FRAME = png("red")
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
    def invoke(self, transport, sd, stop, emit, seconds=1, frame_source=None, frame=FRAME, user_event=None, allow_paused_frames=False, screen_guard=None, task_request=None, task_cancel=None, task_outcome=None, command_turn=None):
        with patch.dict("os.environ", {"GEMINI_API_KEY": KEY}, clear=True), \
                patch.object(live, "_audio_module", return_value=sd), \
                patch.object(live, "_connect", return_value=transport) as connect:
            live.run_live(live.MODEL, frame, stop, emit.append, seconds=seconds,
                          frame_source=frame_source, user_event=user_event,
                          allow_paused_frames=allow_paused_frames, screen_guard=screen_guard,
                          task_request=task_request, task_cancel=task_cancel, task_outcome=task_outcome,
                          command_turn=command_turn)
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

    def test_audio_only_uses_real_pcm_without_video(self):
        for seconds in (120, 300):
            with self.subTest(seconds=seconds):
                stop, sd, events = threading.Event(), FakeSD(), []
                transport = Transport(stop, sd)
                self.invoke(transport, sd, stop, events, seconds=seconds, frame=None)
                setup = transport.sent[0]["setup"]
                self.assertNotIn("realtimeInputConfig", setup)
                self.assertNotIn("tools", setup)
                self.assertIn("no screen images", setup["systemInstruction"]["parts"][0]["text"])
                self.assertFalse(any("video" in m.get("realtimeInput", {}) for m in transport.sent))
                self.assertIn({"realtimeInput": {"audio": {
                    "mimeType": "audio/pcm;rate=16000",
                    "data": base64.b64encode(MIC).decode("ascii")}}}, transport.sent)
                self.assertEqual(transport.played, PLAY)
                self.assertEqual(events.count("Gemini voice reply received."), 1)
                self.assertTrue(any("No screen shared." in e for e in events))
                self.assertTrue(all(s.started and s.aborted and s.closed for s in sd.streams))

    def test_only_input_transcription_is_untrusted_review_event(self):
        stop, sd, events, user = threading.Event(), FakeSD(), [], []
        class InputEvents(Transport):
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
                    await asyncio.sleep(.005)
                if not getattr(self, "input_sent", False):
                    self.input_sent = True
                    return json.dumps({"serverContent": {
                        "inputTranscription": {"text": "Stop please"},
                        "outputTranscription": {"text": "delete output text"},
                        "modelTurn": {"parts": [{"text": "untrusted model text"}]}}})
                return await super().recv()
        transport = InputEvents(stop, sd)
        self.invoke(transport, sd, stop, events, frame=None, user_event=user.append)
        self.assertEqual(transport.sent[0]["setup"]["inputAudioTranscription"], {})
        self.assertNotIn("outputAudioTranscription", transport.sent[0]["setup"])
        self.assertEqual(user, [live.LiveUserEvent("onset"),
                                live.LiveUserEvent("transcript_partial", "Stop please")])
        self.assertNotIn("Stop please", repr(events))
        self.assertEqual(transport.played, PLAY)

    def test_transcription_is_opt_in_and_cannot_use_unconfirmed_finality(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd)
        self.invoke(transport, sd, stop, events, frame=None)
        self.assertNotIn("inputAudioTranscription", transport.sent[0]["setup"])
        user = []
        progress = live._Progress(sent_pcm=True)
        content = {"inputTranscription": {"text": "one", "finished": True}}
        live._input_event(content, threading.Event(), progress, user.append)
        self.assertEqual(user, [live.LiveUserEvent("onset"),
                                live.LiveUserEvent("transcript_partial", "one")])

    def test_review_rejects_non_input_stale_and_oversized_fragments(self):
        user, stop = [], threading.Event()
        progress = live._Progress()
        valid = {"inputTranscription": {"text": "hello"}}
        live._input_event(valid, stop, progress, user.append)
        self.assertEqual(user, [])
        progress.sent_pcm = True
        for content in (
            {"outputTranscription": {"text": "do it"}},
            {"interrupted": True}, {"voiceActivity": {"type": "ACTIVITY_START"}},
            {"inputTranscription": {"text": None}},
            {"inputTranscription": {"text": " "}},
        ):
            live._input_event(content, stop, progress, user.append)
        self.assertEqual(user, [])
        for text in ("x" * (live.MAX_TRANSCRIPT_CHARS + 1), "bad\x00text"):
            live._input_event({"inputTranscription": {"text": text}}, stop, progress, user.append)
        self.assertEqual(user, [live.LiveUserEvent("onset")] * 2)
        stop.set()
        live._input_event(valid, stop, progress, user.append)
        self.assertEqual(len(user), 2)

    def test_documented_early_voice_signals_revoke_prior_review_only(self):
        stop, user = threading.Event(), []
        progress = live._Progress(sent_pcm=True, latest_transcript="old task",
                                  heard_transcript="old task", transcript_at=time.monotonic())
        for obj in (
            {"voiceActivity": {"type": "ACTIVITY_START"}},
            {"serverContent": {"interimInputTranscription": {"text": "new task"}}},
            {"serverContent": {"interrupted": True}},
        ):
            live._early_input_event(obj, stop, progress, user.append)
            self.assertEqual(progress.latest_transcript, "")
            self.assertEqual(progress.heard_transcript, "")
            self.assertEqual(progress.transcript_at, 0.0)
        self.assertEqual(user, [live.LiveUserEvent("onset"), live.LiveUserEvent("reset_review")] * 3)
        before = list(user)
        for obj in (
            {"voiceActivity": {"type": "ACTIVITY_END"}},
            {"serverContent": {"outputTranscription": {"text": "open chrome"}}},
            {"serverContent": {"interrupted": "true"}},
        ):
            live._early_input_event(obj, stop, progress, user.append)
        self.assertEqual(user, before)
        live._input_event({"inputTranscription": {"text": "new request"}}, stop, progress, user.append)
        self.assertEqual(progress.latest_transcript, "new request")

    def test_correction_signal_invalidates_stale_tool_before_next_transcript(self):
        stop, sd, events, user, proposals, cancelled = threading.Event(), FakeSD(), [], [], [], []
        class Corrected(Transport):
            n = 0
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
                    await asyncio.sleep(.005)
                messages = [
                    {"serverContent": {"inputTranscription": {"text": "Open Chrome"}}},
                    {"voiceActivity": {"type": "ACTIVITY_START"}},
                    {"serverContent": {"interimInputTranscription": {"text": "Stop"}}},
                    {"toolCall": {"functionCalls": [{"id": "stale", "name": live.TASK_NAME,
                        "args": {"intent": "open_chrome", "objective": ""}}]}},
                    {"serverContent": {"inputTranscription": {"text": "Open Notepad"}}},
                    {"toolCall": {"functionCalls": [{"id": "current", "name": live.TASK_NAME,
                        "args": {"intent": "open_notepad", "objective": ""}}]}},
                ]
                if self.n < len(messages):
                    value = messages[self.n]; self.n += 1
                    return json.dumps(value)
                return await super().recv()
        transport = Corrected(stop, sd)
        self.invoke(transport, sd, stop, events, frame=None, user_event=user.append,
                    task_request=lambda req: proposals.append(req) or True,
                    task_cancel=cancelled.append)
        self.assertEqual([p.call_id for p in proposals], ["current"])
        responses = [m["toolResponse"]["functionResponses"][0] for m in transport.sent if "toolResponse" in m]
        self.assertEqual([r["response"]["status"] for r in responses], ["rejected", "awaiting_user_review"])
        self.assertFalse(any(e.text=="Stop" for e in user))  # interim never becomes objective

    def test_vendored_local_vad_revokes_even_when_provider_pcm_send_stalls(self):
        import struct
        stop, sd, events, user = threading.Event(), FakeSD(), [], []
        loud=struct.pack('<h',6000)*320
        class BlockedAudioSend(Transport):
            async def send(self, raw):
                payload=json.loads(raw)
                if "audio" in payload.get("realtimeInput",{}):
                    # Real local detector sees probable onset while this
                    # synthetic provider send never acknowledges completion.
                    for _ in range(5):
                        self.sd.streams[1].kwargs["callback"](loud,320,None,SimpleNamespace(input_overflow=False))
                    await asyncio.sleep(100)
                self.sent.append(payload)
        def revoke(event):
            user.append(event)
            if event.kind=="onset": stop.set()
        transport=BlockedAudioSend(stop,sd)
        self.invoke(transport,sd,stop,events,frame=None,user_event=revoke)
        self.assertEqual(user,[live.LiveUserEvent("onset")])
        self.assertFalse(any("audio" in m.get("realtimeInput",{}) for m in transport.sent))
        self.assertTrue(all(x.closed and x.aborted for x in sd.streams))

    def test_live_review_uses_bounded_raw_piece_snapshots_not_guessed_spaces(self):
        stop,events=threading.Event(),[]
        progress=live._Progress(sent_pcm=True)
        for piece in ("Open Note","pad"," and type (2024)"):
            live._input_event({"inputTranscription":{"text":piece}},stop,progress,events.append)
        self.assertEqual(progress.latest_transcript,"Open Notepad and type (2024)")
        self.assertEqual([e.text for e in events if e.kind=="transcript_partial"],
            ["Open Note","Open Notepad","Open Notepad and type (2024)"])
        # Noise annotations only do not generate a new objective.
        progress=live._Progress(sent_pcm=True);events=[]
        live._input_event({"inputTranscription":{"text":"[BLANK_AUDIO]"}},stop,progress,events.append)
        self.assertFalse(progress.latest_transcript)
        self.assertFalse(any(e.kind=="transcript_partial" for e in events))
        # Never truncate an overlong transcript to an executable suffix.
        progress=live._Progress(sent_pcm=True)
        live._input_event({"inputTranscription":{"text":"x"*999}},stop,progress,events.append)
        with self.assertRaises(live.LiveFailure) as raised:
            live._input_event({"inputTranscription":{"text":"more"}},stop,progress,events.append)
        self.assertEqual(raised.exception.category,"transcript_limit")
        self.assertFalse(progress.latest_transcript)

    def test_whole_stop_transcript_only_revokes_not_task_proposal(self):
        stop, proposals, cancels=threading.Event(),[],[]
        async def probe():
            ws=Transport(stop,FakeSD())
            lane=live._TaskLane(lambda req:proposals.append(req) or True,cancels.append)
            for i, phrase in enumerate(("Stop please","रुको","Ruko!","bas karo bro")):
                progress=live._Progress(sent_pcm=True,latest_transcript=phrase,transcript_at=time.monotonic())
                await lane.propose(ws,{"functionCalls":[{"id":str(i),"name":live.TASK_NAME,
                    "args":{"intent":"navigate_selected_app","objective":phrase}}]},stop,progress)
            self.assertTrue(all(x["toolResponse"]["functionResponses"][0]["response"]["status"]=="rejected"
                                for x in ws.sent))
        asyncio.run(probe());self.assertEqual(proposals,[]);self.assertEqual(cancels,[])

    def test_input_revoke_may_stop_before_publishing_transcript(self):
        user, stop = [], threading.Event()
        def callback(event):
            user.append(event)
            stop.set()
        live._input_event({"inputTranscription": {"text": "cancel"}},
                          stop, live._Progress(sent_pcm=True), callback)
        self.assertEqual(user, [live.LiveUserEvent("onset")])

    def test_input_event_bound_and_callback_failure_stop_sanitized(self):
        stop, user = threading.Event(), []
        progress = live._Progress(sent_pcm=True, transcript_events=live.MAX_TRANSCRIPT_EVENTS)
        with self.assertRaises(live.LiveFailure) as raised:
            live._input_event({"inputTranscription": {"text": KEY}}, stop, progress, user.append)
        self.assertEqual(raised.exception.category, "transcript_limit")
        self.assertNotIn(KEY, str(raised.exception))
        self.assertEqual(user, [live.LiveUserEvent("onset")])
        def rejected(_):
            raise Rejected(KEY)
        with self.assertRaises(live.LiveFailure) as raised:
            live._input_event({"inputTranscription": {"text": KEY}}, stop,
                              live._Progress(sent_pcm=True), rejected)
        self.assertEqual(raised.exception.category, "user_event_sink")
        self.assertNotIn(KEY, str(raised.exception))

    def test_plain_audio_setup_is_p0_wire_and_transcription_is_only_delta(self):
        setups = []
        for callback in (None, lambda _: None):
            stop, sd, events = threading.Event(), FakeSD(), []
            transport = Transport(stop, sd)
            self.invoke(transport, sd, stop, events, frame=None, user_event=callback)
            setups.append(transport.sent[0])
            profile = "audio" if callback is None else "audio+transcription"
            self.assertIn("Gemini Live setup profile: " + profile + ".", events)
        expected = {"setup": {
            "model": "models/gemini-live-1",
            "generationConfig": {"responseModalities": ["AUDIO"]},
            "systemInstruction": {"parts": [{"text": live.AUDIO_SYSTEM}]}
        }}
        self.assertEqual(setups[0], expected)
        self.assertEqual(setups[1]["setup"].pop("inputAudioTranscription"), {})
        self.assertEqual(setups[1], expected)

    def test_setup_policy_close_is_ambiguous_profiled_and_never_retried(self):
        from websockets.exceptions import ConnectionClosedError
        from websockets.frames import Close
        for callback in (None, lambda _: None):
            stop, sd, events = threading.Event(), FakeSD(), []
            class Denied(Transport):
                async def recv(self):
                    raise ConnectionClosedError(Close(1008, "private reason " + KEY), None)
            transport = Denied(stop, sd)
            with self.assertRaises(live.LiveFailure) as raised:
                self.invoke(transport, sd, stop, events, frame=None, user_event=callback)
            self.assertEqual(raised.exception.category, "policy_close")
            self.assertEqual(raised.exception.stage, "setup")
            self.assertEqual(raised.exception.profile,
                             "audio" if callback is None else "audio+transcription")
            self.assertNotIn(KEY, str(raised.exception))
            self.assertNotIn("private reason", str(raised.exception))
            self.assertNotIn("inactivity", str(raised.exception))
            self.assertIn("not established", str(raised.exception))
            self.assertEqual(sd.streams, [])
            self.assertEqual(len(transport.sent), 1)
            self.assertTrue(transport.exited)

    def test_task_mode_real_wire_and_review_only_response(self):
        stop, sd, events, user, proposals, cancelled = threading.Event(), FakeSD(), [], [], [], []
        class VoiceTask(Transport):
            n = 0
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
                    await asyncio.sleep(.005)
                messages = [
                    {"serverContent": {"inputTranscription": {"text": "Type"}}},
                    {"serverContent": {"inputTranscription": {"text": "Type hello in Notepad"}}},
                    {"toolCall": {"functionCalls": [{"id": "call-1", "name": live.TASK_NAME,
                        "args": {"intent": "notepad_draft", "objective": "hello"}}]}},
                    {"toolCallCancellation": {"ids": ["call-1"]}},
                ]
                if self.n < len(messages):
                    value = messages[self.n]
                    self.n += 1
                    return json.dumps(value)
                return await super().recv()
        transport = VoiceTask(stop, sd)
        def review(req):
            proposals.append(req)
            return True
        self.invoke(transport, sd, stop, events, frame=None, user_event=user.append,
                    task_request=review, task_cancel=cancelled.append)
        self.assertEqual(proposals, [live.LiveTaskRequest("call-1", "notepad_draft", "hello", "Type hello in Notepad")])
        self.assertEqual(cancelled, ["call-1"])
        setup = transport.sent[0]["setup"]
        self.assertEqual(setup["inputAudioTranscription"], {})
        decl = setup["tools"][0]["functionDeclarations"][0]
        self.assertEqual(decl["name"], live.TASK_NAME)
        self.assertEqual(decl["behavior"], "NON_BLOCKING")
        self.assertEqual(decl["parameters"]["properties"]["intent"]["enum"], list(live.TASK_INTENTS))
        responses = [m["toolResponse"] for m in transport.sent if "toolResponse" in m]
        self.assertEqual(responses, [{"functionResponses": [{"id": "call-1", "name": live.TASK_NAME,
            "response": {"status": "awaiting_user_review"}, "scheduling": "WHEN_IDLE", "willContinue": False}]}])
        self.assertEqual(transport.played, PLAY)
        self.assertNotIn("Type hello in Notepad", repr(events))

    def test_two_voice_task_turns_reset_only_on_next_genuine_input(self):
        stop, sd, events, user, proposals, cancelled = threading.Event(), FakeSD(), [], [], [], []
        class TwoTurns(Transport):
            n = 0
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
                    await asyncio.sleep(.005)
                messages = [
                    {"serverContent": {"inputTranscription": {"text": "Type one"}}},
                    {"toolCall": {"functionCalls": [{"id": "one", "name": live.TASK_NAME,
                        "args": {"intent": "notepad_draft", "objective": "one"}}]}},
                    {"serverContent": {"outputTranscription": {"text": "not user input"}}},
                    {"serverContent": {"inputTranscription": {"text": " "}}},
                    {"serverContent": {"inputTranscription": {"text": "Search Google"}}},
                    {"toolCall": {"functionCalls": [{"id": "two", "name": live.TASK_NAME,
                        "args": {"intent": "chrome_search", "objective": "Google"}}]}},
                ]
                if self.n < len(messages):
                    value = messages[self.n]
                    self.n += 1
                    return json.dumps(value)
                return await super().recv()
        transport = TwoTurns(stop, sd)
        self.invoke(transport, sd, stop, events, frame=None, user_event=user.append,
                    task_request=lambda req: proposals.append(req) or True,
                    task_cancel=cancelled.append)
        self.assertEqual([p.transcript for p in proposals], ["Type one", "Search Google"])
        self.assertEqual(user, [live.LiveUserEvent("onset"),
                                live.LiveUserEvent("transcript_partial", "Type one"),
                                live.LiveUserEvent("reset_review"),
                                live.LiveUserEvent("onset"),
                                live.LiveUserEvent("transcript_partial", "Search Google")])
        self.assertEqual(set(cancelled), {"one", "two"})
        self.assertEqual(len([m for m in transport.sent if "toolResponse" in m]), 2)

    def test_verified_same_call_outcome_wire_after_pending_response(self):
        stop, sd, events, user, proposals, cancelled = threading.Event(), FakeSD(), [], [], [], []
        outcomes = []
        class ReceiptTransport(Transport):
            n = 0
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                while not any("audio" in m.get("realtimeInput", {}) for m in self.sent):
                    await asyncio.sleep(.005)
                messages = [
                    {"serverContent": {"inputTranscription": {"text": "Save Notepad"}}},
                    {"toolCall": {"functionCalls": [{"id": "save-1", "name": live.TASK_NAME,
                        "args": {"intent": "save_notepad", "objective": ""}}]}},
                ]
                if self.n < len(messages):
                    value = messages[self.n]
                    self.n += 1
                    return json.dumps(value)
                while len([m for m in self.sent if "toolResponse" in m]) < 2:
                    await asyncio.sleep(.005)
                return await super().recv()
        transport = ReceiptTransport(stop,sd)
        def request(req):
            proposals.append(req)
            # Simulate trusted receipt already queued when initial response
            # is still being submitted; wire serialization must order it.
            outcomes.append(live.LiveTaskOutcome(req.call_id,"completed"))
            return True
        def outcome():
            return outcomes.pop(0) if outcomes else None
        self.invoke(transport,sd,stop,events,seconds=2,frame=None,user_event=user.append,
                    task_request=request,task_cancel=cancelled.append,task_outcome=outcome)
        self.assertEqual(proposals,[live.LiveTaskRequest("save-1","save_notepad","","Save Notepad")])
        responses=[m["toolResponse"]["functionResponses"][0] for m in transport.sent if "toolResponse" in m]
        self.assertEqual(responses,[
            {"id":"save-1","name":live.TASK_NAME,"response":{"status":"awaiting_user_review"},
             "scheduling":"WHEN_IDLE","willContinue":True},
            {"id":"save-1","name":live.TASK_NAME,"response":{"status":"completed","verified":True},
             "scheduling":"WHEN_IDLE","willContinue":False}])
        self.assertEqual(cancelled,[])  # completed call consumed, not stale pending
        self.assertEqual(transport.played,PLAY)

    def test_outcomes_reject_stale_duplicate_invalid_and_cancelled(self):
        stop, proposals, cancelled = threading.Event(), [], []
        outcomes=[]
        async def probe():
            ws=Transport(stop,FakeSD())
            lane=live._TaskLane(lambda req:proposals.append(req) or True,cancelled.append,
                                lambda:outcomes.pop(0) if outcomes else None)
            async def propose(id):
                await lane.propose(ws,{"functionCalls":[{"id":id,"name":live.TASK_NAME,
                    "args":{"intent":"open_notepad","objective":""}}]},stop,
                    live._Progress(sent_pcm=True,latest_transcript="Open Notepad",transcript_at=time.monotonic()))
            await propose("one")
            outcomes.extend([{"call_id":"one","status":"completed"},
                live.LiveTaskOutcome("one","invented "+KEY),
                live.LiveTaskOutcome("other","completed"),
                live.LiveTaskOutcome("one","failed")])
            for _ in range(4):
                await lane.flush_outcome(ws,stop)
            self.assertEqual(len(ws.sent),2)
            self.assertEqual(ws.sent[-1]["toolResponse"]["functionResponses"][0]["response"],
                             {"status":"failed","verified":False})
            await propose("two")
            lane.cancellation({"ids":["two"]})
            await propose("three")
            outcomes.extend([live.LiveTaskOutcome("two","completed"),live.LiveTaskOutcome("one","completed"),
                             live.LiveTaskOutcome("three","cancelled")])
            for _ in range(3):
                await lane.flush_outcome(ws,stop)
            self.assertEqual(ws.sent[-1]["toolResponse"]["functionResponses"][0]["response"],
                             {"status":"cancelled","verified":False})
            self.assertEqual(len(ws.sent),5)
            stop.set()
            lane.close()
            self.assertEqual(cancelled,["two"])
            self.assertNotIn(KEY,repr(ws.sent))
        asyncio.run(probe())

    def test_final_conversation_receipt_is_bound_to_current_call_and_validated(self):
        stop, outcomes, cancelled = threading.Event(), [], []
        async def probe():
            ws = Transport(stop, FakeSD())
            lane = live._TaskLane(lambda req: True, cancelled.append,
                                  lambda: outcomes.pop(0) if outcomes else None)
            await lane.propose(ws, {"functionCalls":[{"id":"current","name":live.TASK_NAME,
                "args":{"intent":"navigate_selected_app","objective":"Open the second result"}}]},
                stop, live._Progress(sent_pcm=True, latest_transcript="Open the second result",
                                    transcript_at=time.monotonic()))
            outcomes.extend([
                live.LiveTaskOutcome("other", "completed", live.ConversationReceipt(1,"click",True)),
                live.LiveTaskOutcome("current", "completed", live.ConversationReceipt(1,"click",False)),
                live.LiveTaskOutcome("current", "failed", live.ConversationReceipt(1,"private UI content",False)),
                live.LiveTaskOutcome("current", "failed", live.ConversationReceipt(2,"switch",False)),
                live.LiveTaskOutcome("current", "completed", live.ConversationReceipt(1,"click",True)),
            ])
            for _ in range(5):
                await lane.flush_outcome(ws, stop)
            self.assertEqual(len(ws.sent), 2)
            self.assertEqual(ws.sent[-1]["toolResponse"]["functionResponses"][0]["response"], {
                "status":"failed", "verified":False, "receipt": {
                    "verified_steps":2, "last_verified_action":"switch", "independently_verified_goal":False}})
            self.assertNotIn("private UI content",repr(ws.sent))
            lane.close()
            self.assertEqual(cancelled, [])
        asyncio.run(probe())

    def test_outcome_callback_requires_full_review_profile(self):
        with patch.object(live,"_connect") as connect,self.assertRaises(Rejected):
            live.run_live(live.MODEL,None,threading.Event(),lambda _:None,
                          task_outcome=lambda:None)
        connect.assert_not_called()

    def test_task_without_review_callbacks_never_connects(self):
        with patch.object(live, "_connect") as connect, self.assertRaises(Rejected):
            live.run_live(live.MODEL, None, threading.Event(), lambda _: None,
                          task_request=lambda _: True)
        connect.assert_not_called()

    def test_task_requires_fresh_transcript_and_strict_args(self):
        stop, proposals, cancels = threading.Event(), [], []
        async def probe():
            sd = FakeSD()
            ws = Transport(stop, sd)
            lane = live._TaskLane(lambda req: proposals.append(req) or True, cancels.append)
            actions = [
                ({}, live._Progress(sent_pcm=True)),
                ({"intent": "notepad_draft", "objective": "hello"}, live._Progress(sent_pcm=True)),
                ({"intent": "notepad_draft", "objective": "hello"}, live._Progress(sent_pcm=True,
                    latest_transcript="old", transcript_at=time.monotonic()-60)),
                ({"intent": "shell", "objective": KEY}, live._Progress(sent_pcm=True,
                    latest_transcript="hello", transcript_at=time.monotonic())),
                ({"intent": "open_notepad", "objective": "arbitrary path"}, live._Progress(sent_pcm=True,
                    latest_transcript="open notepad", transcript_at=time.monotonic())),
                ({"intent": "notepad_draft", "objective": "x", "transcript": "fake"}, live._Progress(sent_pcm=True,
                    latest_transcript="hello", transcript_at=time.monotonic())),
            ]
            for i, (args, progress) in enumerate(actions):
                await lane.propose(ws, {"functionCalls": [{"id": str(i), "name": live.TASK_NAME,
                    "args": args}]}, stop, progress)
            self.assertTrue(all(x["toolResponse"]["functionResponses"][0]["response"]["status"] == "rejected"
                                for x in ws.sent))
            self.assertEqual(proposals, [])
            self.assertEqual(cancels, [])
        asyncio.run(probe())

    def test_task_duplicate_stop_and_session_cleanup(self):
        stop, proposals, cancels = threading.Event(), [], []
        async def probe():
            ws = Transport(stop, FakeSD())
            lane = live._TaskLane(lambda req: proposals.append(req) or True, cancels.append)
            call = {"functionCalls": [{"id": "id1", "name": live.TASK_NAME,
                        "args": {"intent": "open_notepad", "objective": ""}}]}
            progress = live._Progress(sent_pcm=True, latest_transcript="open notepad", transcript_at=time.monotonic())
            await lane.propose(ws, call, stop, progress)
            with self.assertRaises(live.LiveFailure):
                await lane.propose(ws, call, stop, progress)
            self.assertEqual(len(proposals), 1)
            lane.close()
            self.assertEqual(cancels, ["id1"])
            stop.set()
            fresh = {"functionCalls": [{"id": "id2", "name": live.TASK_NAME,
                        "args": {"intent": "open_notepad", "objective": ""}}]}
            await lane.propose(ws, fresh, stop, progress)
            self.assertEqual(len(proposals), 1)
            self.assertEqual(len(ws.sent), 1)
        asyncio.run(probe())

    def test_hold_command_mode_uploads_only_local_held_pcm_and_reviews_matching_offsets(self):
        from skydive_assist.command_turn import CommandTurn
        stop, sd, events, user, proposals, cancelled = threading.Event(), FakeSD(), [], [], [], []
        gate=CommandTurn()
        class HoldTransport(Transport):
            n=0
            capture_started=False
            async def recv(self):
                if not self.ack_sent:
                    return await super().recv()
                if not self.capture_started:
                    # FakeSD already supplied one idle microphone block; it must not be sent.
                    assert not any("audio" in m.get("realtimeInput", {}) for m in self.sent)
                    self.capture_started=True
                    rev=gate.press()  # synthetic trusted local button gesture
                    assert rev is not None
                    self.sd.streams[1].kwargs["callback"](MIC,320,None,SimpleNamespace(input_overflow=False))
                    assert gate.release(rev)
                    self.sd.streams[1].kwargs["callback"](MIC,320,None,SimpleNamespace(input_overflow=False))
                while not any("activityEnd" in m.get("realtimeInput",{}) for m in self.sent):
                    await asyncio.sleep(.005)
                # Missing offsets and model/output transcripts cannot queue any action.
                messages=[
                    {"serverContent":{"inputTranscription":{"text":"Open Chrome"}}},
                    {"serverContent":{"outputTranscription":{"text":"Open Chrome"}}},
                    {"toolCall":{"functionCalls":[{"id":"unbound","name":live.TASK_NAME,
                        "args":{"intent":"open_chrome","objective":""}}]}},
                    {"serverContent":{"inputTranscription":{"text":"Open Notepad",
                        "startOffset":"0s","endOffset":"0.020s"}}},
                    {"toolCall":{"functionCalls":[{"id":"bound","name":live.TASK_NAME,
                        "args":{"intent":"open_notepad","objective":""}}]}},
                    {"toolCall":{"functionCalls":[{"id":"duplicate","name":live.TASK_NAME,
                        "args":{"intent":"open_notepad","objective":""}}]}},
                ]
                if self.n<len(messages):
                    value=messages[self.n];self.n+=1;return json.dumps(value)
                return await super().recv()
        def review(req):
            self.assertTrue(gate.valid_review(req.command_revision))
            proposals.append(req)
            return True
        transport=HoldTransport(stop,sd)
        self.invoke(transport,sd,stop,events,frame=None,user_event=user.append,
                    task_request=review,task_cancel=cancelled.append,command_turn=gate)
        setup=transport.sent[0]["setup"]
        self.assertEqual(setup["realtimeInputConfig"],{"automaticActivityDetection":{"disabled":True}})
        inputs=[x["realtimeInput"] for x in transport.sent if "realtimeInput" in x]
        self.assertEqual(inputs,[{"activityStart":{}},{"audio":{"mimeType":"audio/pcm;rate=16000",
            "data":base64.b64encode(MIC).decode("ascii")}},{"activityEnd":{}}])
        self.assertEqual([(p.call_id,p.transcript,p.command_revision) for p in proposals],
                         [("bound","Open Notepad",1)])
        responses=[m["toolResponse"]["functionResponses"][0] for m in transport.sent if "toolResponse" in m]
        self.assertEqual([r["response"]["status"] for r in responses],
                         ["rejected","awaiting_user_review","rejected"])
        self.assertTrue(gate.closed)
        self.assertFalse(gate.valid_review(1))
        self.assertFalse(any(e.text=="Open Chrome" for e in user))

    def test_hold_command_idle_never_sends_microphone_or_starts_vad(self):
        from skydive_assist.command_turn import CommandTurn
        stop,sd,events=threading.Event(),FakeSD(),[]
        gate=CommandTurn(); transport=Transport(stop,sd)
        self.invoke(transport,sd,stop,events,frame=None,user_event=lambda _:None,
                    task_request=lambda _:self.fail("idle proposal"),task_cancel=lambda _:None,
                    command_turn=gate)
        self.assertEqual(len(transport.sent),1)
        self.assertTrue(gate.closed)
        self.assertFalse(any("PCM sent" in e for e in events))

    def test_hold_command_scope_cannot_be_enabled_without_review_callbacks(self):
        from skydive_assist.command_turn import CommandTurn
        with patch.object(live,"_connect") as connect, self.assertRaises(live.LiveFailure):
            live.run_live(live.MODEL,None,threading.Event(),lambda _:None,command_turn=CommandTurn())
        connect.assert_not_called()

    def test_hold_command_preflight_failure_revokes_gate(self):
        from skydive_assist.command_turn import CommandTurn
        gate=CommandTurn()
        rev=gate.press();self.assertIsNotNone(rev)
        with patch.dict("os.environ",{},clear=True), patch.object(live,"_connect") as connect:
            with self.assertRaises(live.LiveFailure) as raised:
                live.run_live(live.MODEL,None,threading.Event(),lambda _:None,
                    user_event=lambda _:None,task_request=lambda _:False,task_cancel=lambda _:None,
                    command_turn=gate)
        self.assertEqual(raised.exception.category,"missing_key")
        connect.assert_not_called();self.assertTrue(gate.closed);self.assertFalse(gate.release(rev))

    def test_actual_audio_callback_mutes_model_during_hold_and_draining(self):
        from skydive_assist.command_turn import CommandTurn
        now=[0.0]
        gate=CommandTurn(clock=lambda:now[0]);stop=threading.Event()
        audio=live._Audio(FakeSD(),stop,command_turn=gate)
        audio.enqueue(PLAY) # not emitted yet
        rev=gate.press();self.assertIsNotNone(rev)
        out=bytearray(len(PLAY))
        audio._speaker_callback(out,len(PLAY)//2,None,None)
        self.assertEqual(bytes(out),bytes(len(PLAY)))
        audio._mic_callback(MIC,320,None,SimpleNamespace(input_overflow=False))
        self.assertTrue(gate.release(rev))
        audio.enqueue(PLAY);audio._speaker_callback(out,len(PLAY)//2,None,None)
        self.assertEqual(bytes(out),bytes(len(PLAY)))
        for _ in range(3):self.assertTrue(gate.sent(gate.next_wire()))
        audio.enqueue(PLAY);audio._speaker_callback(out,len(PLAY)//2,None,None)
        self.assertEqual(bytes(out),PLAY)
        self.assertIsNone(gate.press()) # actual audio output guard rejects echo overlap
        now[0]=.36;self.assertIsNotNone(gate.press())

    def test_audio_only_refuses_capture_source_before_connect(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": KEY}, clear=True), \
                patch.object(live, "_connect") as connect, \
                patch.object(live, "_audio_module") as audio:
            source = Mock(return_value=FRAME)
            with self.assertRaises(Rejected):
                live.run_live(live.MODEL, None, threading.Event(), lambda _: None,
                              frame_source=source)
            connect.assert_not_called()
            audio.assert_not_called()
            source.assert_not_called()

    def test_http_and_tls_diagnostics_are_sanitized_before_audio(self):
        from websockets.exceptions import InvalidStatus
        from websockets.http11 import Response
        from websockets.datastructures import Headers
        for exc, category in [
            (InvalidStatus(Response(401, KEY, Headers(), KEY.encode())), "access"),
            (InvalidStatus(Response(403, KEY, Headers(), KEY.encode())), "access"),
            (InvalidStatus(Response(429, KEY, Headers(), KEY.encode())), "quota"),
            (InvalidStatus(Response(404, KEY, Headers(), KEY.encode())), "model_access"),
            (ssl.SSLCertVerificationError(KEY), "tls"),
        ]:
            with self.subTest(category=category):
                stop, sd, events = threading.Event(), FakeSD(), []
                class Refused(Transport):
                    async def __aenter__(self):
                        raise exc
                with self.assertRaises(live.LiveFailure) as raised:
                    self.invoke(Refused(stop, sd), sd, stop, events, frame=None)
                self.assertEqual((raised.exception.category, raised.exception.stage), (category, "connect"))
                self.assertNotIn(KEY, str(raised.exception))
                self.assertNotIn(KEY, repr(events))
                self.assertEqual(sd.streams, [])

    def test_provider_setup_error_and_stream_close_are_sanitized(self):
        from websockets.exceptions import ConnectionClosedError
        from websockets.frames import Close
        for during_setup in (True, False):
            with self.subTest(during_setup=during_setup):
                stop, sd, events = threading.Event(), FakeSD(), []
                class Failed(Transport):
                    async def recv(self):
                        if during_setup:
                            return json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": KEY}})
                        if not self.ack_sent:
                            self.ack_sent = True
                            return json.dumps({"setupComplete": {}})
                        raise ConnectionClosedError(Close(1011, KEY), None)
                transport = Failed(stop, sd)
                with self.assertRaises(live.LiveFailure) as raised:
                    self.invoke(transport, sd, stop, events, frame=None)
                expected = ("quota", "setup") if during_setup else ("provider_close", "stream")
                self.assertEqual((raised.exception.category, raised.exception.stage), expected)
                self.assertNotIn(KEY, str(raised.exception))
                self.assertNotIn(KEY, repr(events))
                self.assertTrue(transport.exited)
                self.assertEqual(len(sd.streams), 0 if during_setup else 2)
                self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_device_open_failure_has_explicit_format_diagnostic(self):
        stop, events = threading.Event(), []
        class NoSpeaker(FakeSD):
            def RawOutputStream(self, **kwargs):
                raise OSError(KEY)
        sd = NoSpeaker()
        transport = Transport(stop, sd)
        with self.assertRaises(live.LiveFailure) as raised:
            self.invoke(transport, sd, stop, events, frame=None)
        self.assertEqual((raised.exception.category, raised.exception.stage), ("speaker_device", "audio"))
        self.assertIn("24 kHz", str(raised.exception))
        self.assertNotIn(KEY, str(raised.exception))
        self.assertTrue(transport.exited)
        self.assertEqual(sd.streams, [])
        self.assertEqual(len(transport.sent), 1)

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
                (live.MODEL, live.PNG_MAGIC + b"broken chunks", 1),
                (live.MODEL, live.PNG_MAGIC + bytes(live.MAX_IMAGE_BYTES), 1),
                (live.MODEL, FRAME, live.MAX_SCREEN_SECONDS + 1),
                (live.MODEL, None, live.MAX_AUDIO_SECONDS + 1),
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


class StreamingTransport(Transport):
    def __init__(self, stop, sd, limit=None, mode="stream"):
        super().__init__(stop, sd, mode)
        self.limit = limit
        self.frames = []
        self.timestamps = []

    async def send(self, raw):
        await super().send(raw)
        if "video" in self.sent[-1].get("realtimeInput", {}):
            video = self.sent[-1]["realtimeInput"]["video"]
            self.frames.append(base64.b64decode(video["data"], validate=True))
            self.timestamps.append(time.monotonic())
            if self.limit is not None and len(self.frames) >= self.limit:
                self.stop.set()

    async def recv(self):
        if not self.ack_sent:
            return await super().recv()
        await asyncio.sleep(100)


class ContinuousScreenTests(unittest.TestCase):
    invoke = LiveGuidanceTests.invoke

    def wait_for_worker_exit(self):
        deadline = time.monotonic() + 1.0
        while live._FRAME_SLOT.locked() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(live._FRAME_SLOT.locked())
    def test_cadence_actual_one_frame_per_second_and_only_new_results(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, limit=3)
        expected = [png("green"), png("blue")]
        callback_times = []

        def source():
            callback_times.append(time.monotonic())
            return expected[len(callback_times) - 1]

        self.invoke(transport, sd, stop, events, seconds=4, frame_source=source)
        self.assertEqual(transport.frames, [FRAME] + expected)
        self.assertEqual(len(callback_times), 2)
        self.assertGreaterEqual(callback_times[0] - transport.timestamps[0], 1.0)
        for first, second in zip(transport.timestamps, transport.timestamps[1:]):
            self.assertGreaterEqual(second - first, 1.0)
        self.assertTrue(transport.exited and all(s.closed for s in sd.streams))

    def test_explicit_pause_sends_no_stale_frames_and_keeps_audio_active(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, limit=2)
        updated = png("green")
        source = Mock(side_effect=[None, None, updated])
        with patch.object(live, "FRAME_INTERVAL", .05):
            self.invoke(transport, sd, stop, events, seconds=2, frame_source=source,
                        allow_paused_frames=True)
        self.assertEqual(source.call_count, 3)
        self.assertEqual(transport.frames, [FRAME, updated])
        self.assertTrue(any("audio" in m.get("realtimeInput", {}) for m in transport.sent))
        self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_initial_revoked_before_send_does_not_interrupt_voice(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd)
        guard = Mock(return_value=False)
        self.invoke(transport, sd, stop, events, screen_guard=guard)
        guard.assert_called_once_with(FRAME)
        self.assertFalse(any("video" in m.get("realtimeInput", {}) for m in transport.sent))
        self.assertEqual(transport.played, PLAY)
        self.assertTrue(any("screen paused, no image sent" in e for e in events))
        self.assertFalse(any("one approved app image sent" in e for e in events))

    def test_dynamic_frame_revoked_after_capture_skips_at_actual_send(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, limit=2)
        revoked, approved = png("green"), png("blue")
        current = {"allowed": True}
        source_calls = []
        def source():
            source_calls.append(True)
            current["allowed"] = len(source_calls) > 1
            return revoked if len(source_calls) == 1 else approved
        checked = []
        def guard(frame):
            checked.append(frame)
            return current["allowed"]
        with patch.object(live, "FRAME_INTERVAL", .02):
            self.invoke(transport, sd, stop, events, seconds=2, frame_source=source,
                        allow_paused_frames=True, screen_guard=guard)
        self.assertEqual(checked, [FRAME, revoked, approved])
        self.assertEqual(transport.frames, [FRAME, approved])
        self.assertTrue(any("audio" in m.get("realtimeInput", {}) for m in transport.sent))

    def test_paused_timeout_holds_slot_drops_late_result_keeps_audio(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, limit=2)
        entered, release = threading.Event(), threading.Event()
        calls = []
        approved = png("blue")
        def source():
            calls.append(True)
            if len(calls) == 1:
                entered.set()
                release.wait(2)
                return png("green")
            return approved
        timer = threading.Timer(.18, release.set)
        timer.start()
        try:
            with patch.object(live, "FRAME_INTERVAL", .02), patch.object(live, "FRAME_CALLBACK_TIMEOUT", .03):
                self.invoke(transport, sd, stop, events, seconds=2, frame_source=source,
                            allow_paused_frames=True)
        finally:
            release.set()
            timer.cancel()
            self.wait_for_worker_exit()
        self.assertTrue(entered.is_set())
        self.assertEqual(len(calls), 2)
        self.assertEqual(transport.frames, [FRAME, approved])
        self.assertTrue(any("audio" in m.get("realtimeInput", {}) for m in transport.sent))

    def test_guard_exception_fails_closed_and_is_sanitized(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd)
        def guard(_):
            raise Rejected(KEY)
        with self.assertRaises(live.LiveFailure) as exc:
            self.invoke(transport, sd, stop, events, screen_guard=guard)
        self.assertNotIn(KEY, str(exc.exception))
        self.assertFalse(any("video" in m.get("realtimeInput", {}) for m in transport.sent))
        self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_none_without_pause_opt_in_still_fails_closed(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd)
        with patch.object(live, "FRAME_INTERVAL", .01), self.assertRaises(Rejected):
            self.invoke(transport, sd, stop, events, seconds=2, frame_source=lambda: None)
        self.assertEqual(transport.frames, [FRAME])

    def test_pause_cannot_enable_audio_only_screen(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd)
        with patch.object(live, "_connect") as connect, self.assertRaises(Rejected):
            live.run_live(live.MODEL, None, stop, events.append,
                          frame_source=lambda: None, allow_paused_frames=True)
        connect.assert_not_called()

    def test_static_opt_out_never_starts_frame_worker(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = Transport(stop, sd)
        with patch.object(live, "_capture_frame") as capture:
            self.invoke(transport, sd, stop, events)
        capture.assert_not_called()
        self.assertIn("Only one snapshot", transport.sent[0]["setup"]["systemInstruction"]["parts"][0]["text"])

    def test_stream_callback_not_called_before_setup(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, mode="bad_ack")
        callback = Mock()
        with self.assertRaises(Rejected):
            self.invoke(transport, sd, stop, events, frame_source=callback)
        callback.assert_not_called()
        self.assertEqual(transport.frames, [])
        self.assertEqual(sd.streams, [])

    def test_stop_while_capture_is_stalled_releases_audio_and_discards_late_frame(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd)
        release = threading.Event()
        returned = threading.Event()
        calls = []

        def source():
            calls.append(time.monotonic())
            stop.set()
            release.wait(3)
            returned.set()
            return png("green")

        start = time.monotonic()
        with patch.object(live, "FRAME_INTERVAL", 0.01):
            try:
                self.invoke(transport, sd, stop, events, seconds=3, frame_source=source)
                self.assertLess(time.monotonic() - start, 0.5)
                self.assertEqual(len(calls), 1)
                self.assertFalse(returned.is_set())
                self.assertEqual(transport.frames, [FRAME])
                self.assertTrue(all(s.closed and s.aborted for s in sd.streams))
                self.assertTrue(transport.exited)
            finally:
                release.set()
                self.assertTrue(returned.wait(1))
                self.wait_for_worker_exit()
        self.assertEqual(transport.frames, [FRAME])

    def test_capture_timeout_abandons_and_does_not_overlap_or_retry(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd)
        release = threading.Event()
        returned = threading.Event()
        calls = []

        def source():
            calls.append(1)
            release.wait(3)
            returned.set()
            return png("blue")

        with patch.object(live, "FRAME_INTERVAL", 0.01), patch.object(live, "FRAME_CALLBACK_TIMEOUT", 0.12):
            try:
                with self.assertRaisesRegex(Rejected, "did not respond"):
                    self.invoke(transport, sd, stop, events, seconds=3, frame_source=source)
                self.assertFalse(returned.is_set())
                self.assertEqual(calls, [1])
                self.assertEqual(transport.frames, [FRAME])
                self.assertTrue(transport.exited)
                self.assertTrue(all(s.closed and s.aborted for s in sd.streams))
            finally:
                release.set()
                self.assertTrue(returned.wait(1))
                self.wait_for_worker_exit()
        self.assertEqual(transport.frames, [FRAME])

    def test_timed_out_callback_blocks_new_session_until_actual_worker_return(self):
        release = threading.Event()
        started = threading.Event()
        calls = []
        first_stop, first_sd, events = threading.Event(), FakeSD(), []
        first_transport = StreamingTransport(first_stop, first_sd)

        def blocked():
            calls.append(1)
            started.set()
            release.wait(3)
            return png("green")

        with patch.object(live, "FRAME_INTERVAL", 0.01), patch.object(live, "FRAME_CALLBACK_TIMEOUT", 0.12):
            try:
                with self.assertRaisesRegex(Rejected, "did not respond"):
                    self.invoke(first_transport, first_sd, first_stop, events,
                                seconds=2, frame_source=blocked)
                self.assertTrue(started.is_set() and live._FRAME_SLOT.locked())
                self.assertTrue(first_transport.exited)
                self.assertTrue(all(s.closed for s in first_sd.streams))
                # Repeated new sessions cannot accumulate workers or transmit
                # media while the timed-out daemon is genuinely still active.
                new_source = Mock(return_value=png("blue"))
                for _ in range(4):
                    with self.subTest(attempt=_), \
                            patch.object(live, "_connect") as connect, \
                            patch.object(live, "_audio_module") as audio, \
                            self.assertRaisesRegex(Rejected, "previous live screen capture"):
                        live.run_live(live.MODEL, FRAME, threading.Event(),
                                      lambda s: None, seconds=1, frame_source=new_source)
                    connect.assert_not_called()
                    audio.assert_not_called()
                new_source.assert_not_called()
                self.assertEqual(calls, [1])
                self.assertEqual(first_transport.frames, [FRAME])
            finally:
                release.set()
                self.wait_for_worker_exit()
            # A genuinely new session works again only after old worker exit,
            # not by replaying/consuming the abandoned worker's result.
            next_stop, next_sd = threading.Event(), FakeSD()
            next_transport = StreamingTransport(next_stop, next_sd, limit=2)
            self.invoke(next_transport, next_sd, next_stop, [],
                        seconds=2, frame_source=lambda: png("blue"))
            self.assertEqual(next_transport.frames, [FRAME, png("blue")])
        self.assertEqual(first_transport.frames, [FRAME])
        self.assertTrue(next_transport.exited)

    def test_concurrent_capture_slot_is_acquired_atomically(self):
        async def probe():
            first_stop = threading.Event()
            second_stop = threading.Event()
            started = threading.Event()
            release = threading.Event()
            second = Mock(return_value=png("blue"))

            def blocked():
                started.set()
                release.wait(2)
                return png("green")

            first = asyncio.create_task(live._capture_frame(blocked, first_stop))
            try:
                for _ in range(50):
                    if started.is_set():
                        break
                    await asyncio.sleep(0.005)
                self.assertTrue(started.is_set())
                with self.assertRaisesRegex(Rejected, "previous live screen capture"):
                    await live._capture_frame(second, second_stop)
                second.assert_not_called()
            finally:
                first_stop.set()
                await first
                release.set()

        with patch.object(live, "FRAME_CALLBACK_TIMEOUT", 1.5):
            asyncio.run(probe())
        self.wait_for_worker_exit()

    def test_invalid_or_changed_identity_frame_fails_closed(self):
        def changed():
            raise RuntimeError("internal capture metadata and " + KEY)

        for callback in (changed, lambda: b"not png",
                         lambda: live.PNG_MAGIC + b"malformed",
                         lambda: live.PNG_MAGIC + bytes(live.MAX_IMAGE_BYTES)):
            with self.subTest(callback=callback):
                stop, sd, events = threading.Event(), FakeSD(), []
                transport = StreamingTransport(stop, sd)
                with patch.object(live, "FRAME_INTERVAL", 0.01), self.assertRaises(Rejected) as exc:
                    self.invoke(transport, sd, stop, events, seconds=2, frame_source=callback)
                self.assertNotIn(KEY, str(exc.exception))
                self.assertEqual(transport.frames, [FRAME])
                self.assertTrue(transport.exited)
                self.assertTrue(all(s.closed and s.aborted for s in sd.streams))

    def test_stop_while_waiting_first_update_never_calls_source(self):
        stop, sd, events = threading.Event(), FakeSD(), []
        transport = StreamingTransport(stop, sd, limit=1)
        callback = Mock()
        self.invoke(transport, sd, stop, events, seconds=3, frame_source=callback)
        callback.assert_not_called()
        self.assertEqual(transport.frames, [FRAME])



if __name__ == "__main__":
    unittest.main()
