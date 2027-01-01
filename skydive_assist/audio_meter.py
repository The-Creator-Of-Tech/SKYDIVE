"""Bounded scalar audio activity only; no recording, invented waveform or transcript."""
from array import array
from dataclasses import dataclass
from math import sqrt
from time import monotonic
import sys
import threading

# Meter work is bounded independently of transport/audio playback. A large
# valid chunk only contributes its freshest samples; no PCM is retained.
MAX_METER_BYTES = 128 * 1024


def pcm_level(pcm):
    """Actual signed little-endian PCM16 RMS, normalized to [0,1]."""
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        return 0.0
    try:
        raw = memoryview(pcm).cast("B")
        if not raw or len(raw) % 2:
            return 0.0
        data = array("h")
        data.frombytes(raw[-MAX_METER_BYTES:])
    except (TypeError, ValueError, BufferError):
        return 0.0
    if sys.byteorder!="little":
        data.byteswap()
    return min(1.,sqrt(sum(float(sample)*sample for sample in data)/len(data))/32768)

@dataclass(frozen=True)
class MeterStamp:
    """Local-only identity of one actually observed PCM callback."""
    stream: object
    sequence: int
    sampled_at: float


class AudioMeter:
    """One task's scalar level; stale samples automatically expire."""
    def __init__(self,clock=monotonic):
        self.clock=clock
        self.lock=threading.Lock()
        self.samples={}
        self.closed=False
        self._stream=object()
        self._sequence=0

    def observe(self,source,pcm):
        if source not in {"mic","speaker"}:
            return
        # A malformed/empty callback is not a measured audio sample.
        if not isinstance(pcm,(bytes,bytearray,memoryview)):
            return
        try:
            raw=memoryview(pcm).cast("B")
            if not raw or len(raw)%2:
                return
        except (TypeError, ValueError, BufferError):
            return
        level=pcm_level(raw)
        with self.lock:
            if not self.closed:
                self._sequence+=1
                stamp=MeterStamp(self._stream,self._sequence,self.clock())
                self.samples[source]=(stamp,level)

    def reading(self):
        """Backward-compatible phase/level view."""
        return self.reading_sample()[:2]

    def reading_sample(self):
        """Poll a real sample with stable identity; polling never creates one."""
        with self.lock:
            now=self.clock()
            mic=self.samples.get("mic")
            speaker=self.samples.get("speaker")
            if self.closed:
                return "idle",0.,None
            if speaker and 0<=now-speaker[0].sampled_at <= .2 and speaker[1]>.006:
                return "speaking",speaker[1],speaker[0]
            if mic and 0<=now-mic[0].sampled_at <= .2:
                return "listening",mic[1],mic[0]
            return "idle",0.,None

    def close(self):
        with self.lock:
            self.closed=True
            self.samples.clear()
