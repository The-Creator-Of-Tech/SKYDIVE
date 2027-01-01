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
from .command_turn import PCM_BYTES, MAX_WAKE_PCM, canonical_follow_up
from .session import Rejected
from .vendor_freefall_audio.vad import EnergyVAD

WAKE_WORDS=frozenset({"cloudy","aero"})

def strip_wake(transcript,wake):
    """Require independent full final ASR to agree on exact leading wake."""
    if type(transcript) is not str or type(wake) is not str or wake not in WAKE_WORDS:
        return None
    # A full stop followed by a space is valid transcript sentence
    # punctuation after the same exact addressed word, not a missing wake.
    # Do not accept a bare wake, a different wake, or a prefix substring.
    match=re.fullmatch(re.escape(wake)+r"(?:[, :]+|\. +)([^\r\n]+)",transcript,re.I)
    if match is None:return None
    command=match.group(1).strip()
    from .voice_activity import has_review_words
    return command if command and command.isprintable() and any(c.isalnum() for c in command) and has_review_words(command) else None


def _validate_local_model_tree(path):
    """Bounded ordinary local tree; never follow user-selected reparse links."""
    import sys
    import stat
    from .installed_wake_model import _safe_stat
    if sys.platform=="win32":
        import ctypes
        drive_type=ctypes.windll.kernel32.GetDriveTypeW
        drive_type.argtypes=[ctypes.c_wchar_p]
        drive_type.restype=ctypes.c_uint
        if not re.fullmatch(r"[A-Za-z]:",path.drive) or int(drive_type(path.drive+"\\")) not in {2,3}:
            raise Rejected("Offline Vosk model must be on a local fixed or removable drive.")
    try:
        for directory in (*reversed(path.parents),path):
            _safe_stat(directory,directory=True)
        stack=[(path,0)]
        count=0;total=0
        while stack:
            directory,depth=stack.pop()
            if depth>16:raise Rejected("Offline model directory depth exceeds bounds.")
            _safe_stat(directory,directory=True)
            for child in directory.iterdir():
                count+=1
                if count>1024:raise Rejected("Offline model file count exceeds bounds.")
                info=child.lstat()
                if stat.S_ISDIR(info.st_mode):
                    _safe_stat(child,directory=True)
                    stack.append((child,depth+1))
                else:
                    info=_safe_stat(child)
                    total+=info.st_size
                    if total>4*1024*1024*1024:
                        raise Rejected("Offline model size exceeds its local bound.")
    except OSError:
        raise Rejected("Offline model must be an ordinary local file tree.") from None

def load_wake_model(directory):
    if (type(directory) is not str or not directory or directory.startswith(("\\\\","//"))
            or "\0" in directory):
        raise Rejected("Hands-free requires an explicitly selected offline local Vosk model.")
    path=Path(directory)
    from .installed_wake_model import verify_selected_bundled_path
    if not path.is_absolute():
        raise Rejected("Select an extracted offline local Vosk model directory.")
    _validate_local_model_tree(path)
    verify_selected_bundled_path(directory)
    if not (path/"am").is_dir():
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

def recognize_follow_up(model,pcm,cancel):
    """Entire finite reply must be one exact high-confidence read-only phrase.

    This is a separate narrow local reject gate, not speaker authentication.
    No grammar bias, partial text, missing word timing/confidence or mixed
    action is accepted. No data leaves this function.
    """
    try:
        from vosk import KaldiRecognizer
        if cancel.is_set():return None
        recognizer=KaldiRecognizer(model,16000)
        recognizer.SetWords(True)
        words=[]
        previous_end=0.
        def collect(raw):
            nonlocal previous_end
            result=json.loads(raw)
            entries=result.get("result",[])
            text=result.get("text")
            if type(entries) is not list or type(text) is not str or len(entries)>16:return False
            segment=[]
            for item in entries:
                if type(item) is not dict:return False
                word=item.get("word");start=item.get("start");end=item.get("end");conf=item.get("conf")
                if (type(word) is not str or re.fullmatch(r"[a-z]+",word) is None
                        or type(start) not in (int,float) or type(end) not in (int,float)
                        or not previous_end<=start<end<=len(pcm)/32000+.1
                        or type(conf) not in (int,float) or not .85<=conf<=1.
                        or (not words and not segment and start>.65)):
                    return False
                previous_end=end
                segment.append(word)
            if " ".join(segment)!=text.strip():return False
            words.extend(segment)
            return len(words)<=16
        for i in range(0,len(pcm),PCM_BYTES*5):
            if cancel.is_set():return None
            if recognizer.AcceptWaveform(pcm[i:i+PCM_BYTES*5]) and not collect(recognizer.Result()):
                return None
        if not collect(recognizer.FinalResult()) or cancel.is_set():return None
        return canonical_follow_up(" ".join(words))
    except Exception:
        return None

@dataclass(frozen=True,repr=False)
class WakeCandidate:
    revision:int
    pcm:bytes
    was_follow_up:bool=False

class LocalWakeCapture:
    """Audio callback only local VAD. One completed bounded candidate at once."""
    def __init__(self,gate):
        self.gate=gate
        self.lock=threading.Lock()
        self.vad=None
        self.revision=None
        self.pending=None
        self.onset=None
        self.onset_follow_up=False
        self.rejected_reply=None
        self.closed=False
        self.marker=gate.handsfree_capture_marker
        self.reply_revision=gate.follow_up_pending_revision
        self.reply_ack_marker=gate.follow_up_ack_marker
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
        self.onset_follow_up=False
        self.rejected_reply=None
        # Reset/disable/external epoch changes cannot silently turn a
        # continuing utterance into a new "first word". Quiet observed
        # before the interruption does not count toward this new boundary.
        self.quiet_rearm=True
        self.quiet_blocks=0

    def feed(self,pcm,*,captured_at=None):
        if type(pcm) is not bytes or len(pcm)!=PCM_BYTES:raise ValueError("Invalid local PCM.")
        with self.lock:
            if self.closed:return
            observed=self.gate.handsfree_capture_marker
            reply=self.gate.follow_up_pending_revision
            ack=self.gate.follow_up_ack_marker
            if observed!=self.marker or reply!=self.reply_revision or ack!=self.reply_ack_marker:
                self._reset()
                self.marker=observed
                self.reply_revision=reply
                self.reply_ack_marker=ack
            if not self.gate.handsfree_capture_ready(captured_at):
                self._reset();return
            if self.quiet_rearm:
                if pcm_level(pcm)<.006:
                    self.quiet_blocks+=1
                    if self.quiet_blocks>=25:  # >=500 ms of consecutive 20 ms quiet
                        self.quiet_rearm=False
                        self.quiet_blocks=0
                        self.vad=None
                        # Initial quiet may only expose countdown. A distinct
                        # visible-ack epoch resets VAD and requires another
                        # full 500ms actual quiet before wake-free capture.
                        if not self.gate.mark_follow_up_post_ack_quiet(self.marker,self.reply_ack_marker):
                            self.gate.mark_follow_up_ready(self.marker,self.reply_ack_marker)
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
                    self.reply_revision=None # our own begin consumed the slot
                    self.onset=self.revision
                    self.onset_follow_up=self.gate.candidate_was_follow_up(self.revision)
                elif event.kind=="end":
                    rev=self.revision;self.revision=None
                    if (rev is not None and self.gate.pending_handsfree_candidate(rev)
                            and 16000<=len(event.pcm)<MAX_WAKE_PCM
                            and len(event.pcm)%PCM_BYTES==0
                            # End-on-cap or steady loud-noise escape is not a
                            # clear end of command; require actual quiet tail.
                            and pcm_level(event.pcm[-PCM_BYTES*15:])<.006):
                        self.pending=WakeCandidate(rev,event.pcm,self.gate.candidate_was_follow_up(rev))
                    else:
                        if rev is not None and self.gate.candidate_was_follow_up(rev):
                            self.rejected_reply=rev
                        if rev is not None and self.gate.reject_handsfree_candidate(rev):
                            self.marker=(rev,"idle",self.marker[2])
                        self.pending=None
                        self.vad=None
                        self.quiet_rearm=True
                        self.quiet_blocks=0
    def take_onset_info(self):
        with self.lock:
            value=(self.onset,self.onset_follow_up)
            self.onset=None;self.onset_follow_up=False
            return value
    def take_onset(self):
        return self.take_onset_info()[0]
    def take_rejected_reply(self):
        with self.lock:
            value=self.rejected_reply;self.rejected_reply=None;return value
    def take_candidate(self):
        with self.lock:
            value=self.pending;self.pending=None;return value
    def close(self):
        with self.lock:
            self.closed=True;self._reset()
