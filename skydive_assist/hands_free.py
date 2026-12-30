"""Finite local VAD and offline Vosk wake verification, before provider egress.

Uses the existing vendored Freefall MIT EnergyVAD unchanged. Exact first-word
wake matching is not speaker authentication or robust replay detection.
No candidate audio is persisted or sent in this module.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import threading
from .audio_meter import pcm_level
from .command_turn import PCM_BYTES, MAX_WAKE_PCM
from .session import Rejected
from .vendor_freefall_audio.vad import EnergyVAD

WAKE_WORDS=frozenset({"cloudy","aero"})

def strip_wake(transcript,wake):
    """Require independent full final ASR to agree on exact leading wake."""
    if type(transcript) is not str or type(wake) is not str or wake not in WAKE_WORDS:
        return None
    match=re.fullmatch(re.escape(wake)+r"[, :]+([^\r\n]+)",transcript,re.I)
    if match is None:return None
    command=match.group(1).strip()
    return command if command and command.isprintable() else None


def load_wake_model(directory):
    if (type(directory) is not str or not directory or directory.startswith(("\\\\","//"))
            or "\0" in directory):
        raise Rejected("Hands-free requires an explicitly selected offline local Vosk model.")
    path=Path(directory)
    from .installed_wake_model import verify_selected_bundled_path
    verify_selected_bundled_path(directory)
    if not path.is_absolute() or not path.is_dir() or not (path/"am").is_dir():
        raise Rejected("Select an extracted offline local Vosk model directory.")
    try:
        from vosk import Model,SetLogLevel
        SetLogLevel(-1)
        return Model(str(path))
    except Exception:
        raise Rejected("Offline Vosk wake recognizer unavailable. Use Hold mode.") from None


def recognize_wake(model,pcm,cancel):
    """No grammar bias: first independent word must be the actual wake word."""
    try:
        from vosk import KaldiRecognizer
        if cancel.is_set():return None
        recognizer=KaldiRecognizer(model,16000)
        recognizer.SetWords(True)
        words=[]
        def collect(raw):
            result=json.loads(raw)
            entries=result.get("result",[])
            if type(entries) is not list or len(entries)>128:return False
            words.extend(entries)
            return len(words)<=128
        for i in range(0,len(pcm),PCM_BYTES*5):
            if cancel.is_set():return None
            if recognizer.AcceptWaveform(pcm[i:i+PCM_BYTES*5]) and not collect(recognizer.Result()):
                return None
        if not collect(recognizer.FinalResult()) or not words or cancel.is_set():return None
        first=words[0]
        if type(first) is not dict:return None
        wake=first.get("word")
        start=first.get("start")
        confidence=first.get("conf")
        if (type(wake) is not str or wake not in WAKE_WORDS or type(start) not in (int,float)
                or not 0<=start<=.65 or type(confidence) not in (int,float)
                or not .85<=confidence<=1.):
            return None
        return wake
    except Exception:
        return None

@dataclass(frozen=True,repr=False)
class WakeCandidate:
    revision:int
    pcm:bytes

class LocalWakeCapture:
    """Audio callback only local VAD. One completed bounded candidate at once."""
    def __init__(self,gate):
        self.gate=gate
        self.lock=threading.Lock()
        self.vad=None
        self.revision=None
        self.pending=None
        self.onset=None
        self.closed=False
        self.marker=gate.handsfree_capture_marker
        # Upstream VAD can emit an end on its maximum duration or steady
        # noise escape. That is a truncated/ambiguous boundary, not a fresh
        # utterance. Require a genuine post-boundary quiet interval before
        # arming a new candidate, even if the old speech continues loudly.
        self.quiet_rearm=True  # startup has no independently observed physical silence
        self.quiet_blocks=0

    def _reset(self):
        self.vad=None
        self.revision=None
        self.pending=None
        self.onset=None
        # Reset/disable/external epoch changes cannot silently turn a
        # continuing utterance into a new "first word". Quiet observed
        # before the interruption does not count toward this new boundary.
        self.quiet_rearm=True
        self.quiet_blocks=0

    def feed(self,pcm):
        if type(pcm) is not bytes or len(pcm)!=PCM_BYTES:raise ValueError("Invalid local PCM.")
        with self.lock:
            if self.closed:return
            observed=self.gate.handsfree_capture_marker
            if observed!=self.marker:
                self._reset()
                self.marker=observed
            if not self.gate.handsfree_capture_ready():
                self._reset();return
            if self.quiet_rearm:
                if pcm_level(pcm)<.006:
                    self.quiet_blocks+=1
                    if self.quiet_blocks>=25:  # >=500 ms of consecutive 20 ms quiet
                        self.quiet_rearm=False
                        self.quiet_blocks=0
                        self.vad=None
                else:
                    self.quiet_blocks=0
                return
            if self.vad is None:
                self.vad=EnergyVAD(rate=16000,max_utterance_s=12.,
                                   hangover_per_s_ms=800.,max_hangover_ms=2500)
            for event in self.vad.feed(pcm,emit_speech=False):
                if event.kind=="start":
                    self.pending=None
                    self.revision=self.gate.begin_handsfree_candidate(self.marker)
                    if self.revision is None:
                        self._reset();return
                    # Exact known own VAD transition. Do not adopt a
                    # later external pause/playback marker as our own.
                    self.marker=(self.revision,"candidate",self.marker[2])
                    self.onset=self.revision
                elif event.kind=="end":
                    rev=self.revision;self.revision=None
                    if (rev is not None and self.gate.pending_handsfree_candidate(rev)
                            and 16000<=len(event.pcm)<MAX_WAKE_PCM
                            and len(event.pcm)%PCM_BYTES==0
                            # End-on-cap or steady loud-noise escape is not a
                            # clear end of command; require actual quiet tail.
                            and pcm_level(event.pcm[-PCM_BYTES*15:])<.006):
                        self.pending=WakeCandidate(rev,event.pcm)
                    else:
                        if rev is not None and self.gate.reject_handsfree_candidate(rev):
                            self.marker=(rev,"idle",self.marker[2])
                        self.pending=None
                        self.vad=None
                        self.quiet_rearm=True
                        self.quiet_blocks=0
    def take_onset(self):
        with self.lock:
            value=self.onset;self.onset=None;return value
    def take_candidate(self):
        with self.lock:
            value=self.pending;self.pending=None;return value
    def close(self):
        with self.lock:
            self.closed=True;self._reset()
