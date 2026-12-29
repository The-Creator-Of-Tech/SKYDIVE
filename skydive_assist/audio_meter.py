"""Bounded scalar audio activity only; no recording, invented waveform or transcript."""
from array import array
from math import sqrt
from time import monotonic
import sys
import threading

def pcm_level(pcm):
    """Actual signed little-endian PCM16 RMS, normalized to [0,1]."""
    if not isinstance(pcm,(bytes,bytearray,memoryview)) or not pcm or len(pcm)%2:
        return 0.0
    data=array("h")
    data.frombytes(bytes(pcm))
    if sys.byteorder!="little":
        data.byteswap()
    return min(1.,sqrt(sum(float(sample)*sample for sample in data)/len(data))/32768)

class AudioMeter:
    """One task's scalar level; stale samples automatically expire."""
    def __init__(self,clock=monotonic):
        self.clock=clock
        self.lock=threading.Lock()
        self.samples={}
        self.closed=False

    def observe(self,source,pcm):
        if source not in {"mic","speaker"}:
            return
        level=pcm_level(pcm)
        with self.lock:
            if not self.closed:
                self.samples[source]=(self.clock(),level)

    def reading(self):
        with self.lock:
            now=self.clock()
            mic=self.samples.get("mic")
            speaker=self.samples.get("speaker")
            if self.closed:
                return "idle",0.
            if speaker and now-speaker[0] <= .2 and speaker[1]>.006:
                return "speaking",speaker[1]
            if mic and now-mic[0] <= .2:
                return "listening",mic[1]
            return "idle",0.

    def close(self):
        with self.lock:
            self.closed=True
            self.samples.clear()
