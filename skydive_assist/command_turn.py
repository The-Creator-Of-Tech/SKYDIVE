"""Optional, local hold-to-command capture gate for Gemini Bidi manual VAD.

This is deliberately *not* speaker authentication or task authorization. The
UI may instantiate it only after explicit session/media consent and invoke
``press``/``release`` from trusted local user interaction. Model messages have
no access to those methods. The transport only sends microphone PCM captured
while held; subsequent transcripts are review-only and must belong to the
actual sent audio interval. Documented Bidi transcript offsets are optional;
when a provider omits or resets them, this strict mode rejects the candidate.
No Bidi finality is inferred from offsets or model turn completion. An optional
separately consented sealed-capture lane permits one independent recognition
request over the complete deliberate held PCM, with exact revision binding.
The controller must independently validate the current session/action scope.
"""
from collections import deque
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
import threading
import time

PCM_RATE = 16_000
PCM_BYTES = 640  # 20ms of signed 16-bit 16kHz mono PCM
MAX_PENDING_PCM = 32
MAX_HOLD_SECONDS = 20
PLAYBACK_QUIET_SECONDS = .35
MAX_TEXT = 1000
MIN_FINAL_PCM = PCM_RATE * 2 // 2  # at least 500 ms, not speaker authentication


@dataclass(frozen=True)
class CommandWireEvent:
    revision: int
    kind: str
    pcm: bytes = b""


@dataclass(frozen=True, repr=False)
class SealedCommandAudio:
    """Exact one-use local PCM envelope; never a provider-authored object."""
    revision: int
    token: object
    pcm: bytes


def _samples(value):
    """Parse only documented protobuf Duration strings into exact sample time."""
    if type(value) is not str or re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.[0-9]{1,9})?s", value) is None:
        return None
    try:
        samples = Decimal(value[:-1]) * PCM_RATE
        return int(samples) if samples == samples.to_integral_value() else None
    except (InvalidOperation, ValueError, OverflowError):
        return None


class CommandTurn:
    """One locally initiated, finite capture turn at a time, thread-safe.

    ``press`` never grants desktop authority. The caller should cancel any old
    native objective immediately on the actual local button press, even when
    this capture gate refuses the new recording (e.g. recent playback). A
    successful ``press`` returns a local revision that must match ``release``.
    ``next_wire``/``sent`` are exclusively transport-side; a queued message is
    not considered delivered until ``sent`` confirms the identical event.
    """
    def __init__(self, clock=time.monotonic, *, final_capture=False):
        self._clock = clock
        self._lock = threading.RLock()
        if type(final_capture) is not bool:
            raise ValueError("Invalid deliberate capture mode.")
        self._final_capture = final_capture
        self._final_pcm = bytearray()
        self._sealed = None
        self._final_token = None
        self._final_text = None
        self._state = "idle"
        self._last_playback = float("-inf")
        self._revision = 0
        self._queue = deque()
        self._inflight = None
        self._captured_at = 0.0
        self._captured_samples = 0
        self._sent_samples = 0  # audio time across this exact live connection
        self._start = None
        self._end = None
        self._last_text_end = None
        self._last_fragment = None
        self._claimed = False

    @property
    def failed(self):
        with self._lock:
            return self._state == "failed"

    @property
    def closed(self):
        with self._lock:
            return self._state == "closed"

    @property
    def final_capture(self):
        return self._final_capture

    def _clear_final(self):
        self._final_pcm.clear()
        self._sealed = None
        self._final_token = None
        self._final_text = None

    def _fail(self):
        self._clear_final()
        self._state = "failed"
        self._queue.clear()
        self._inflight = None
        self._last_fragment = None
        self._claimed = True

    def press(self):
        """Called only on explicit local user press; stale/busy/echo fail closed."""
        with self._lock:
            if self._state not in {"idle", "review"}:
                return None
            # Even a refused press abandons an old, not-yet-reviewed objective.
            self._revision += 1
            self._clear_final()
            self._state = "idle"
            self._claimed = True
            self._last_fragment = None
            now = self._clock()
            if now - self._last_playback < PLAYBACK_QUIET_SECONDS:
                return None
            self._state = "held"
            self._captured_at = now
            self._captured_samples = 0
            self._start = self._end = self._last_text_end = None
            self._claimed = False
            self._queue.append(CommandWireEvent(self._revision, "start"))
            return self._revision

    def release(self, revision):
        """Only the exact current local hold can release its microphone turn."""
        with self._lock:
            if type(revision) is not int or revision != self._revision or self._state != "held":
                return False
            if self._clock() - self._captured_at > MAX_HOLD_SECONDS:
                self._fail()
                return False
            self._state = "draining"
            self._queue.append(CommandWireEvent(revision, "end"))
            return True

    def blocks_playback(self):
        with self._lock:
            return self._state in {"held", "draining", "failed", "closed"}

    def provider_playback_revision(self):
        """Final mode provider PCM belongs only to a released local turn."""
        with self._lock:
            return self._revision if self._final_capture and self._state == "review" else None

    def reserve_playback(self, *, revision=None, local=False):
        """Atomically mark imminent device playback before copying PCM.

        A competing local press must see the quiet-period marker and cannot
        open mic capture. A previously held/draining turn wins instead and
        no new audio is submitted. Already delivered driver PCM cannot be
        recalled. Local receipts require a currently recognized final turn.
        """
        with self._lock:
            if self._state in {"held","draining","failed","closed"}:
                return False
            if self._final_capture:
                if type(revision) is not int or self._state != "review" or revision != self._revision:
                    return False
                if local and self._final_text is None:
                    return False
            elif local:
                return False
            self._last_playback = self._clock()
            return True

    def note_playback(self):
        """Called only when the audio callback actually emits model PCM."""
        with self._lock:
            self._last_playback = self._clock()
            if self._state in {"held", "draining"}:
                # A press and audio device callback raced; don't use that turn.
                self._fail()

    def capture(self, pcm):
        """Only actual local microphone callback data, and only while held."""
        with self._lock:
            if self._state != "held":
                return
            if (type(pcm) is not bytes or len(pcm) != PCM_BYTES
                    or self._clock() - self._captured_at > MAX_HOLD_SECONDS
                    or self._captured_samples + PCM_BYTES//2 > PCM_RATE*MAX_HOLD_SECONDS
                    or sum(event.kind == "audio" for event in self._queue) >= MAX_PENDING_PCM):
                self._fail()
                return
            self._captured_samples += PCM_BYTES//2
            if self._final_capture:
                self._final_pcm.extend(pcm)
            self._queue.append(CommandWireEvent(self._revision, "audio", pcm))

    def next_wire(self):
        """Retrieve one held capture event; never overlap transport delivery."""
        with self._lock:
            if self._state == "held" and self._clock() - self._captured_at > MAX_HOLD_SECONDS:
                self._fail()
            if self._state in {"failed", "closed"} or self._inflight is not None or not self._queue:
                return None
            self._inflight = self._queue.popleft()
            return self._inflight

    def sent(self, event):
        """Record exact successfully submitted event. Any unexpected order fails."""
        with self._lock:
            if self._state in {"failed", "closed"}:
                return False
            if event is not self._inflight or event.revision != self._revision:
                self._fail()
                return False
            self._inflight = None
            if event.kind == "start" and self._start is None:
                self._start = self._sent_samples
            elif event.kind == "audio" and self._start is not None and self._end is None:
                self._sent_samples += len(event.pcm)//2
            elif event.kind == "end" and self._state == "draining" and self._start is not None:
                self._end = self._sent_samples
                self._state = "review" if self._end > self._start else "idle"
                if self._final_capture and self._state == "review":
                    # Only after local release and successful transport of
                    # every actual captured PCM block. Never include idle,
                    # playback, provider data or post-release audio.
                    if (len(self._final_pcm) == (self._end - self._start) * 2
                            and MIN_FINAL_PCM <= len(self._final_pcm) <= PCM_RATE * 2 * MAX_HOLD_SECONDS):
                        self._final_token = object()
                        self._sealed = SealedCommandAudio(
                            self._revision, self._final_token, bytes(self._final_pcm))
                    self._final_pcm.clear()
            else:
                self._fail()
                return False
            return True

    def take_sealed(self):
        """Transport-side single-use full local capture; no action authority."""
        with self._lock:
            if not self._final_capture or self._state != "review":
                return None
            sealed = self._sealed
            self._sealed = None
            return sealed

    def pending_final(self, sealed):
        """Every new local press/Stop invalidates any old in-flight result."""
        with self._lock:
            return (type(sealed) is SealedCommandAudio and self._final_capture
                    and self._state == "review" and sealed.revision == self._revision
                    and self._final_token is sealed.token and self._final_text is None
                    and self._sealed is None)

    def complete_final(self, sealed, transcript):
        """Exactly one locally correlated recognition result per released turn."""
        with self._lock:
            if (not self.pending_final(sealed) or type(transcript) is not str
                    or not transcript or transcript != transcript.strip()
                    or len(transcript) > MAX_TEXT or not transcript.isprintable()):
                return False
            self._final_token = None
            self._final_text = transcript
            return True

    def reject_final(self, sealed):
        """Clear only this exact unsuccessful result, keeping later turns."""
        with self._lock:
            if self.pending_final(sealed):
                self._clear_final()
                return True
            return False

    def discard_final(self, revision):
        """A declined or failed local handoff cannot leave unused authority."""
        with self._lock:
            if self.valid_final(revision):
                self._clear_final()
                return True
            return False

    def valid_final(self, revision, transcript=None):
        """Current recognized turn evidence, NOT an app/scope authorization."""
        with self._lock:
            return (self._final_capture and self._state == "review"
                    and type(revision) is int and revision == self._revision
                    and self._final_text is not None
                    and (transcript is None or (
                        type(transcript) is str and transcript == self._final_text)))

    def review_fragment(self, item):
        """Accept bounded provider input text ONLY inside a released sent turn.

        Offsets are documented but optional, so absence/out-of-range/overlap
        rejects rather than accidentally attributing old speech to a new hold.
        We intentionally do not accept interim, model or output transcripts,
        and no accepted fragment is deemed a complete/authenticated utterance.
        Caller still displays a local review before any action authorization.
        """
        with self._lock:
            if self._final_capture or self._state != "review":
                return None
            if self._claimed:
                # A late fragment after the proposal may materially change the
                # objective. Invalidate even a malformed/duplicate fragment;
                # it can revoke, never create or extend local authority.
                self._state = "idle"
                self._revision += 1
                self._last_fragment = None
                return None
            if not isinstance(item, dict):
                return None
            text = item.get("text")
            start, end = _samples(item.get("startOffset")), _samples(item.get("endOffset"))
            if (type(text) is not str or not text.strip() or len(text) > MAX_TEXT
                    or not text.isprintable() or start is None or end is None
                    or not self._start <= start < end <= self._end):
                return None
            if self._last_text_end is not None and start < self._last_text_end:
                return None
            self._last_text_end = end
            self._last_fragment = (start, end)
            return self._revision

    def revoke_review(self):
        """Early VAD/interim/interruption can revoke a review; not capture."""
        with self._lock:
            if self._state != "review":
                return
            self._last_fragment = None
            if self._claimed:
                self._state = "idle"
                self._revision += 1

    def claim_proposal(self, revision):
        """One provider proposal per exact deliberate capture, still review-only."""
        with self._lock:
            if (self._final_capture or self._state != "review" or type(revision) is not int or self._revision != revision
                    or self._last_fragment is None or self._claimed):
                return False
            self._claimed = True
            return True

    def valid_review(self, revision):
        """Local controller checks at scope review/dispatch; no authority itself."""
        with self._lock:
            return (not self._final_capture and self._state == "review" and type(revision) is int
                    and revision == self._revision and self._claimed)

    def close(self):
        with self._lock:
            if self._state == "closed":
                return
            self._state = "closed"
            self._clear_final()
            self._revision += 1
            self._queue.clear()
            self._inflight = None
            self._last_fragment = None
            self._claimed = True
