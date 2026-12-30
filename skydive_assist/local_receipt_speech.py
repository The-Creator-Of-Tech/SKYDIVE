"""Optional fixed local status-receipt PCM, never independent playback or provider TTS.

SAPI 5.4 SpVoice/SpMemoryStream, SpeechAudioFormatType 26, plain text flags:
https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ee125640(v=vs.85)
https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ee125189(v=vs.85)
https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ee125223(v=vs.85)
The owner of the single authorized audio output must independently verify that
the task/session still matches before playing this PCM. Synthesis is NOT proof
of audible playback, listener comprehension, or a completed desktop action.
"""
from dataclasses import dataclass
from enum import Enum
from queue import Empty, Queue
import sys
import threading
import time


class ReceiptSpeechStatus(Enum):
    VERIFIED_STEPS = "verified_steps"
    SAVED_VERIFIED = "saved_verified"
    CLARIFICATION_NEEDED = "clarification_needed"
    EXPLANATION_READY = "explanation_ready"
    FAILED = "failed"
    CANCELLED = "cancelled"
    COMPLETED_VERIFIED = "completed_verified"


_PHRASES = {
    "en": {
        ReceiptSpeechStatus.VERIFIED_STEPS: "I verified the last step.",
        ReceiptSpeechStatus.SAVED_VERIFIED: "I verified the saved document.",
        ReceiptSpeechStatus.CLARIFICATION_NEEDED: "Please clarify the next step.",
        ReceiptSpeechStatus.EXPLANATION_READY: "An explanation is ready in the Result panel.",
        ReceiptSpeechStatus.FAILED: "I could not verify the task.",
        ReceiptSpeechStatus.CANCELLED: "The task has stopped.",
        ReceiptSpeechStatus.COMPLETED_VERIFIED: "I verified the requested result.",
    },
    "hi": {
        ReceiptSpeechStatus.VERIFIED_STEPS: "मैंने पिछले चरण की पुष्टि की है।",
        ReceiptSpeechStatus.SAVED_VERIFIED: "मैंने सहेजे गए दस्तावेज़ की पुष्टि की है।",
        ReceiptSpeechStatus.CLARIFICATION_NEEDED: "कृपया अगला चरण स्पष्ट करें।",
        ReceiptSpeechStatus.EXPLANATION_READY: "परिणाम पैनल में स्पष्टीकरण तैयार है।",
        ReceiptSpeechStatus.FAILED: "मैं कार्य की पुष्टि नहीं कर पाया।",
        ReceiptSpeechStatus.CANCELLED: "कार्य रुक गया है।",
        ReceiptSpeechStatus.COMPLETED_VERIFIED: "मैंने अनुरोधित परिणाम की पुष्टि की है।",
    },
}
_SLOT = threading.Lock()
_FORMAT = 26  # SAFT24kHz16BitMono
_ASYNC, _PURGE, _NOT_XML = 1, 2, 16
_TIMEOUT = 8.0
_MAX_BYTES = 24000 * 2 * 8
_MIN_BYTES = 24000 * 2 // 20  # ignore missing/truncated <50ms streams


@dataclass(frozen=True)
class SpeechReceipt:
    status: str
    pcm: bytes = b""
    message: str = ""


class _Unavailable(Exception):
    pass


def _receipt(status):
    messages = {
        "cancelled": "Local receipt synthesis stopped; no audio output.",
        "unavailable": "An installed supported local speech voice is unavailable; read the status instead.",
        "failed": "Local receipt synthesis could not be verified; read the status instead.",
        "busy": "Another local receipt synthesis is pending; no audio queued.",
        "timed_out": "Local receipt synthesis timed out; no audio output.",
    }
    return SpeechReceipt(status, b"", messages[status])


def _pcm_bytes(value):
    if type(value) is bytes:
        pcm = value
    elif type(value) in (tuple, list, bytearray):
        if len(value) > _MAX_BYTES or any(type(x) is not int or not 0<=x<=255 for x in value):
            return None
        pcm = bytes(value)
    else:
        return None
    # Synthesis format was separately verified on the actual SAPI memory
    # stream. Do not forward a RIFF/RIFX/RF64/WAVE container as raw samples.
    if pcm[:4] in (b"RIFF",b"RIFX",b"RF64",b"WAVE") or pcm[8:12]==b"WAVE":
        return None
    return pcm if _MIN_BYTES<=len(pcm)<=_MAX_BYTES and len(pcm)%2==0 and any(pcm) else None


def _select_voice(voice, language):
    """Only installed Microsoft SAPI voice tokens; no voice downloads or service fallbacks."""
    tokens = voice.GetVoices()
    if not 1<=tokens.Count<=64:
        raise _Unavailable()
    primary_language = {"en": 9, "hi": 0x39}[language]
    for index in range(tokens.Count):
        token = tokens.Item(index)
        try:
            if token.GetAttribute("Vendor").strip().casefold() != "microsoft":
                continue
            locales=token.GetAttribute("Language").split(";")
            if any(int(locale.strip(),16)&0x3ff==primary_language for locale in locales):
                voice.Voice=token
                return
        except Exception:
            continue
    raise _Unavailable()


def _synthesize_memory(voice, stream, text, cancelled, deadline):
    """COM-owned function. No operation ever sets a speaker/audio endpoint."""
    if cancelled():
        return _receipt("cancelled")
    stream.Format.Type = _FORMAT
    voice.AllowAudioOutputFormatChangesOnNextSet = False
    voice.AudioOutputStream = stream
    if int(stream.Format.Type)!=_FORMAT:
        return _receipt("failed")
    if cancelled():
        return _receipt("cancelled")
    pending=False
    try:
        # This text is chosen only by the fixed enum and supported locale.
        pending=True
        voice.Speak(text,_ASYNC|_PURGE|_NOT_XML)
        while True:
            if cancelled():
                return _receipt("cancelled")
            if time.monotonic()>=deadline:
                return _receipt("timed_out")
            if voice.WaitUntilDone(50):
                pending=False
                break
        if cancelled():
            return _receipt("cancelled")
        if int(voice.Status.LastHResult)!=0 or int(stream.Format.Type)!=_FORMAT:
            return _receipt("failed")
        pcm=_pcm_bytes(stream.GetData())
        if pcm is None or cancelled():
            return _receipt("cancelled" if cancelled() else "failed")
        return SpeechReceipt("completed_synthesis",pcm,"Local receipt PCM synthesized; playback not verified.")
    finally:
        if pending:
            # Best-effort purge on this same COM worker. Never enqueue speech
            # even if the underlying installed voice stalls in a native call.
            try:
                voice.Speak("",_ASYNC|_PURGE|_NOT_XML)
            except Exception:
                pass


def _local_sapi_pcm(status, language, cancelled, deadline):
    if sys.platform!="win32":
        return _receipt("unavailable")
    try:
        import comtypes
        from comtypes.client import CreateObject
    except Exception:
        return _receipt("unavailable")
    initialized=False
    voice=stream=None
    try:
        # The SAPI COM objects, synthesis, validation and release occur on
        # one worker; never marshal raw voice interfaces onto the UI thread.
        comtypes.CoInitializeEx(2)  # STA
        initialized=True
        if cancelled():
            return _receipt("cancelled")
        try:
            voice=CreateObject("SAPI.SpVoice",dynamic=True)
            stream=CreateObject("SAPI.SpMemoryStream",dynamic=True)
        except Exception:
            return _receipt("unavailable")
        _select_voice(voice,language)
        return _synthesize_memory(voice,stream,_PHRASES[language][status],cancelled,deadline)
    except _Unavailable:
        return _receipt("unavailable")
    except Exception:
        return _receipt("failed")
    finally:
        # Drop the voice first, including its reference to the memory stream.
        voice=None
        stream=None
        if initialized:
            comtypes.CoUninitialize()


def synthesize_receipt(status: ReceiptSpeechStatus,cancel: threading.Event,*,language="en"):
    """Bounded fixed status synthesis. Return PCM only, never play or persist it.

    A hung native worker cannot be killed safely; cancellation immediately
    detaches the caller and no further synthesis can accumulate until that
    worker releases the global slot. Stale worker results are never delivered.
    """
    if (type(status) is not ReceiptSpeechStatus or not isinstance(cancel,threading.Event)
            or type(language) is not str or language not in _PHRASES):
        return _receipt("failed")
    if cancel.is_set():
        return _receipt("cancelled")
    if not _SLOT.acquire(blocking=False):
        return _receipt("busy")
    local_cancel=threading.Event()
    deadline=time.monotonic()+_TIMEOUT
    result=Queue(maxsize=1)
    def cancelled():
        return cancel.is_set() or local_cancel.is_set()
    def worker():
        try:
            outcome=_local_sapi_pcm(status,language,cancelled,deadline)
            if cancelled():
                outcome=_receipt("cancelled")
        except Exception:
            outcome=_receipt("failed")
        finally:
            _SLOT.release()
        result.put_nowait(outcome)
    try:
        threading.Thread(target=worker,daemon=True,name="aero-local-receipt-synthesis").start()
    except Exception:
        _SLOT.release()
        return _receipt("failed")
    while True:
        if cancel.is_set():
            local_cancel.set()
            return _receipt("cancelled")
        if time.monotonic()>=deadline:
            local_cancel.set()
            return _receipt("timed_out")
        try:
            outcome=result.get(timeout=.025)
        except Empty:
            continue
        if cancel.is_set():
            local_cancel.set()
            return _receipt("cancelled")
        if time.monotonic()>=deadline:
            local_cancel.set()
            return _receipt("timed_out")
        return outcome
