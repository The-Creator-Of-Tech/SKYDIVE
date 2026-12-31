"""Push-to-talk local microphone transcription using Vosk. No microphone by default."""
import json
import queue
from pathlib import Path
from time import monotonic
from .session import Rejected

def listen(model_path, stop, seconds=5):
    if not 1 <= seconds <= 10:
        raise Rejected("Recording duration must be 1–10 seconds.")
    directory = Path(model_path)
    if not directory.is_dir() or not (directory / "am").is_dir():
        raise Rejected("Select an extracted Vosk model directory.")
    try:
        import sounddevice as sd
        from vosk import Model, KaldiRecognizer, SetLogLevel
    except ImportError:
        raise Rejected("Install the optional local voice dependencies first.") from None
    SetLogLevel(-1)
    try:
        model = Model(str(directory))
        recognizer = KaldiRecognizer(model, 16000)
        samples = queue.Queue(maxsize=20)
        overflow = [False]
        def callback(indata, frames, time_info, status):
            try:
                samples.put_nowait(bytes(indata))
            except queue.Full:
                overflow[0] = True
        parts = []
        end = monotonic() + seconds
        if stop.is_set():
            raise Rejected("Voice capture cancelled.")
        from .audio_device import preferred_input,input_stream_options
        choice=preferred_input()
        options=input_stream_options(sd,choice=choice)
        if stop.is_set():
            raise Rejected("Voice capture cancelled.")
        stream=sd.RawInputStream(samplerate=16000, blocksize=1600, dtype="int16",
                                 channels=1, callback=callback, **options)
        try:
            input_stream_options(sd,choice=choice)
            if stop.is_set():
                raise Rejected("Voice capture cancelled.")
        except Exception:
            stream.close()
            raise
        with stream:
            while not stop.is_set() and monotonic() < end:
                try:
                    data = samples.get(timeout=0.2)
                except queue.Empty:
                    continue
                if recognizer.AcceptWaveform(data):
                    parts.append(json.loads(recognizer.Result()).get("text", ""))
        if stop.is_set():
            raise Rejected("Voice capture cancelled.")
        if overflow[0]:
            raise Rejected("Microphone input overflowed. Try again.")
        parts.append(json.loads(recognizer.FinalResult()).get("text", ""))
        transcript = " ".join(p for p in parts if p).strip()
        if not transcript:
            raise Rejected("No speech recognized. Try again or type.")
        return transcript
    except Rejected:
        raise
    except Exception:
        raise Rejected("Microphone or local recognizer failed. Check device/model.") from None
