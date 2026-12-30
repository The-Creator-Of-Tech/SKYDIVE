"""Freefall's adaptive VAD as an independent *revocation-only* local signal.

The upstream VAD retains a short in-memory PCM utterance to track its adaptive
hangover. We neither expose utterance bytes nor transcribe/record them here;
its onset signal can only revoke a pending desktop objective. It cannot prove
human speech, distinguish an authorised speaker, or grant any new action.
Actual speaker playback (plus a short quiet guard) suspends local onset
heuristics because we have not independently validated acoustic echo control.
Provider barge-in/transcription revocation and the physical Stop still apply.
"""
from __future__ import annotations

import re
import threading
import time

from .vendor_freefall_audio.vad import EnergyVAD
from .vendor_freefall_audio.utterance import clean_transcript, is_stop

_PCM_BYTES = 640  # one actual 20 ms 16 kHz mono signed PCM block
_PLAYBACK_QUIET_SECONDS = .4
_MAX_UTTERANCE_SECONDS = 20.0


class LocalVoiceActivity:
    """Bounded per-Live-session signal latch; no new PCM upload or authorization."""
    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._vad = self._make_detector()
        self._pending = False
        self._closed = False
        self._last_playback = float("-inf")
        self._suppressed = False

    @staticmethod
    def _make_detector():
        # Use the real unmodified upstream algorithm: 90 ms start, adaptive
        # 500 ms+ hangover, bounded utterance. No semantic end-check callback.
        return EnergyVAD(rate=16_000, max_utterance_s=_MAX_UTTERANCE_SECONDS,
                         hangover_per_s_ms=800.0, max_hangover_ms=2500)

    def playback(self) -> None:
        """Called only when the device callback actually emits model PCM."""
        with self._lock:
            if self._closed:
                return
            self._last_playback = self._clock()
            if not self._suppressed:
                # Discard any active local utterance; no echo-based authority.
                self._vad = None
                self._suppressed = True

    def feed(self, pcm: bytes) -> None:
        """Process only actual fixed-size mic chunks; malformed bytes fail closed."""
        if type(pcm) is not bytes or len(pcm) != _PCM_BYTES:
            raise ValueError("Invalid local microphone frame.")
        with self._lock:
            if self._closed:
                return
            if self._clock() - self._last_playback < _PLAYBACK_QUIET_SECONDS:
                return
            if self._suppressed or self._vad is None:
                self._vad = self._make_detector()
                self._suppressed = False
            # No speech snapshots/partial text/PCM retained outside detector.
            for event in self._vad.feed(pcm, emit_speech=False):
                if event.kind == "start":
                    self._pending = True

    def take_onset(self) -> bool:
        """Consume a signal once, not a transcript; no authority carried."""
        with self._lock:
            if self._closed or not self._pending:
                return False
            self._pending = False
            return True

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pending = False
            self._vad = None  # discard the upstream utterance buffer at exit


# Additional local romanized Hindi whole-stop words requested by this project;
# upstream already handles Hindi script, English and other languages. This
# normalisation is used only to block/revoke action proposals, not to rewrite
# dictated text or prove speaker intent.
_HINGLISH_STOP = re.compile(r"\s*(?:(?:please|bro|cloudy|aero)\s+)*(?:ruko|ruk jao|bas karo|band karo)(?:\s+(?:please|bro|cloudy|aero))*\s*[.!?]*\s*", re.I)


def is_stop_only(text: str) -> bool:
    """Whole stop utterance is not an actionable new objective."""
    if type(text) is not str or len(text) > 1024:
        return False
    return is_stop(text) or _HINGLISH_STOP.fullmatch(text) is not None


MAX_REVIEW_CHARS = 1000


def append_review_fragment(prior: str, piece: str) -> str | None:
    """Bounded adaptation of Freefall live/gemini.py's `heard += piece`.

    Preserve exact provider fragment spacing (including fragments split across
    words), tolerate an exact cumulative prefix update, and never truncate to
    a suffix. No `finished`/turn-completion flag proves final speech here.
    No text from this function can authorize execution. The caller displays
    the cumulative snapshot for explicit local review.
    """
    if (type(prior) is not str or type(piece) is not str or not piece.strip()
            or not piece.isprintable()):
        return None
    if prior and piece.startswith(prior):
        value = piece  # a cumulative update retains the exact provider prefix
    else:
        value = prior + piece
    return value if len(value.strip()) <= MAX_REVIEW_CHARS and len(value) <= MAX_REVIEW_CHARS+24 else None


def has_review_words(text: str) -> bool:
    """Use the original upstream noise-tag cleaner only as a reject predicate.

    The cleaned/rewritten transcription is never displayed as the user's exact
    words, compared with a requested action, or used as authorization.
    """
    return type(text) is str and bool(clean_transcript(text))
