"""Single local microphone stream timing and bounded 16 kHz PCM frames.

A PortAudio ADC timestamp is useful for rejecting old input; it is not proof
of acoustic echo cancellation, speaker identity, or device clock accuracy.
Drivers with no clock (both PortAudio times zero) retain callback-receipt
freshness only. Independently identified Windows MME input-only streams can
also report bounded synthetic ADC offsets while currentTime stays zero. This
is not a valid shared clock; it receives the same receipt-only treatment.
Neither profile gains additional wake or action authorization.
No audio is stored persistently or uploaded by this module.
"""
from dataclasses import dataclass, field
import math
import sys
import time


PCM_RATE=16_000
FRAME_SAMPLES=320
FRAME_BYTES=640
FRAME_SECONDS=FRAME_SAMPLES/PCM_RATE
MAX_AUDIO_AGE=.50
MAX_CALLBACK_GAP=.50
MAX_ADC_GAP=.035
MIN_ADC_DELTA=.010
MAX_CLOCK_OFFSET_DRIFT=.10
# MME input-only callback clock is unimplemented upstream; observed buffer
# processor ADC values are small offsets, not a physical capture time.
MME_BUFFER_OFFSET_TOLERANCE=1e-6


def is_verified_mme_input(sd, stream, *, platform=None):
    """Resolve the actual opened input stream, never a default-device guess.

    Only Windows MME with exact current native stream dimensions qualifies.
    Missing/ambiguous metadata leaves the standard strict clock unchanged.
    No device names or audio content are retained or transmitted.
    """
    if (sys.platform if platform is None else platform)!="win32":return False
    try:
        index=stream.device
        if (type(index) is not int or index<0 or stream.channels!=1 or
                stream.blocksize!=FRAME_SAMPLES or stream.samplerate!=PCM_RATE):return False
        device=sd.query_devices(index,kind="input")
        if not isinstance(device,dict) or device.get("index",index)!=index:return False
        host_index=device.get("hostapi")
        if type(host_index) is not int or host_index<0 or device.get("max_input_channels",0)<1:return False
        host=sd.query_hostapis(host_index)
        return isinstance(host,dict) and host.get("name")=="MME"
    except Exception:return False


class InputTimingError(ValueError):
    """The capture cannot safely continue; discard the current speech turn."""


def _finite_seconds(value):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise InputTimingError("Invalid input timing")
    return float(value)


@dataclass(frozen=True)
class TimedPCMFrame:
    sequence: int
    received_at: float
    adc_started_at: float|None
    pcm: bytes=field(repr=False)

    def fresh(self, now):
        """Never deliver a stale queue block or a block dated in the future."""
        try:now=_finite_seconds(now)
        except InputTimingError:return False
        if not 0<=now-self.received_at<=MAX_AUDIO_AGE:return False
        return self.adc_started_at is None or 0<=now-self.adc_started_at<=MAX_AUDIO_AGE


class SingleMicFrameClock:
    """Validate one serialized callback stream; never open another device."""
    def __init__(self,clock=time.monotonic,*,verified_mme_input=False):
        if type(verified_mme_input) is not bool:raise ValueError("Invalid microphone clock profile")
        self._clock=clock
        self._verified_mme_input=verified_mme_input
        self._seq=0
        self._previous_receipt=None
        self._previous_adc=None
        self._previous_current=None
        self._offset=None
        self._timestamp_available=None

    @property
    def timestamp_available(self):return self._timestamp_available is True

    def ingest(self, data, frames, timing):
        if type(frames) is not int or frames!=FRAME_SAMPLES or type(data) is not bytes or len(data)!=FRAME_BYTES:
            raise InputTimingError("Malformed microphone frame")
        now=_finite_seconds(self._clock())
        if self._previous_receipt is not None and not 0<=now-self._previous_receipt<=MAX_CALLBACK_GAP:
            raise InputTimingError("Microphone callback gap")
        # Some PortAudio drivers cannot report an ADC timestamp. Treat their
        # explicit zero values as unavailable, never invent a sample time.
        # None is similarly an unavailable timestamp, useful for test doubles.
        if timing is None:
            adc=current=0.
        else:
            try:
                adc=_finite_seconds(timing.inputBufferAdcTime)
                current=_finite_seconds(timing.currentTime)
            except (AttributeError,TypeError,InputTimingError):
                raise InputTimingError("Invalid microphone device clock") from None
        # PortAudio WMME input-only initializes timeInfo to zero and does not
        # implement ADC/currentTime. Its buffer processor may increment ADC
        # offsets inside a host buffer. Only actual MME has this known profile.
        # See upstream src/hostapi/wmme/pa_win_wmme.c (input-only timeInfo).
        if self._verified_mme_input and current==0:
            # Exact measured paired-buffer profile: only zero or one 20 ms
            # frame offset, with floating-point tolerance. Other driver
            # profiles require separate evidence rather than broad admission.
            if adc<0 or not any(math.isclose(adc,offset,rel_tol=0,abs_tol=MME_BUFFER_OFFSET_TOLERANCE)
                                for offset in (0.,FRAME_SECONDS)):
                raise InputTimingError("Invalid unavailable MME clock offset")
            known=False
        else:
            known=bool(adc or current)
        if self._timestamp_available is not None and self._timestamp_available!=known:
            raise InputTimingError("Microphone device clock changed")
        start=None
        if known:
            age=current-adc
            if not 0<=age<=MAX_AUDIO_AGE:
                raise InputTimingError("Stale or future microphone device time")
            if self._previous_adc is not None:
                delta=adc-self._previous_adc
                if (not MIN_ADC_DELTA<=delta<=MAX_ADC_GAP or current<=self._previous_current):
                    raise InputTimingError("Duplicate, reordered or discontinuous microphone frame")
            # Translate the stream's host clock to monotonic. The minimum
            # observed offset cannot make delayed callbacks look newer.
            offset=now-current
            if self._offset is not None and abs(offset-self._offset)>MAX_CLOCK_OFFSET_DRIFT:
                raise InputTimingError("Microphone clock discontinuity")
            self._offset=offset if self._offset is None else min(offset,self._offset)
            start=adc+self._offset
            if not 0<=now-start<=MAX_AUDIO_AGE:
                raise InputTimingError("Stale microphone sample time")
        self._seq+=1;self._previous_receipt=now;self._timestamp_available=known
        self._previous_adc=adc if known else None;self._previous_current=current if known else None
        return TimedPCMFrame(self._seq,now,start,data)

    def fresh(self,frame):
        return type(frame) is TimedPCMFrame and frame.fresh(self._clock())

    def queued_pcm(self,frame):
        if not self.fresh(frame):
            raise InputTimingError("Stale queued microphone frame")
        return frame.pcm
