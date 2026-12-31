"""Local, session-only microphone choice; no capture, device-name egress or fallback.

PortAudio provides an index and descriptive device metadata, not a persistent
hardware identity. Pin the exact currently advertised metadata and reject a
disappeared, reordered, changed or ambiguous explicit choice on each new input
stream. The system default is preserved unless the user selects a device.
"""
from dataclasses import dataclass
import math
import threading

from .session import Rejected


_MAX_DEVICES=256
_MAX_HOSTS=64
_LOCK=threading.Lock()
_preferred=None
_CURRENT=object()


def _label(value):
    return "".join(c if c.isprintable() else " " for c in value).strip()[:120]


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    host_index: int
    host_name: str
    channels: int
    sample_rate: float

    @property
    def identity(self):
        return self.name,self.host_index,self.host_name,self.channels,self.sample_rate

    @property
    def label(self):
        return f"{self.index}: {_label(self.name)} ({_label(self.host_name)})"


def _valid_name(value):
    return (type(value) is str and bool(value.strip()) and len(value)<=120
            and all(c.isprintable() for c in value))


def list_input_devices(sd):
    """Local metadata only. Skip malformed, output-only and ambiguous entries."""
    try:
        devices=sd.query_devices()
        hosts=sd.query_hostapis()
        if len(devices)>_MAX_DEVICES or len(hosts)>_MAX_HOSTS:
            raise ValueError
        choices=[]
        for index,info in enumerate(devices):
            if not isinstance(info,dict):
                continue
            name=info.get("name")
            host=info.get("hostapi")
            channels=info.get("max_input_channels")
            rate=info.get("default_samplerate")
            if (not _valid_name(name) or type(host) is not int or not 0<=host<len(hosts)
                    or type(channels) is not int or not 1<=channels<=256
                    or type(rate) not in (int,float) or not math.isfinite(rate)
                    or not 1_000<=rate<=768_000
                    or "index" in info and (type(info["index"]) is not int or info["index"]!=index)):
                continue
            if not isinstance(hosts[host],dict):
                continue
            host_name=hosts[host].get("name")
            if not _valid_name(host_name):
                continue
            choices.append(InputDevice(index,name,host,host_name,channels,float(rate)))
        # Equal descriptive identities cannot prove which physical endpoint was
        # intended. Do not offer a misleadingly unique numbered alias.
        return tuple(choice for choice in choices
                     if sum(other.identity==choice.identity for other in choices)==1)
    except Exception:
        raise Rejected("Microphone device list unavailable. Check Windows sound settings.") from None


def preferred_input():
    with _LOCK:
        return _preferred


def select_input(choice):
    """Record one explicit UI choice in process memory, never open a stream."""
    if choice is not None and type(choice) is not InputDevice:
        raise Rejected("Choose a listed microphone or the system default.")
    global _preferred
    with _LOCK:
        _preferred=choice


def input_stream_options(sd, *, choice=_CURRENT):
    """Resolve an exact preference just before each new native input stream."""
    current=preferred_input()
    if choice is _CURRENT:
        choice=current
    if current is not choice:
        raise Rejected("Microphone selection changed. Restart voice after reviewing Settings.")
    if choice is None:
        return {}  # No enumeration or driver override for the OS default.
    if choice not in list_input_devices(sd):
        raise Rejected("The selected microphone changed or is unavailable. Re-select it in Settings or choose the system default.")
    if preferred_input() is not choice:
        raise Rejected("Microphone selection changed. Restart voice after reviewing Settings.")
    return {"device":choice.index}
