"""Synthetic local push-to-talk input integrity; no microphone or provider."""
import json
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from skydive_assist.session import Rejected
from skydive_assist.speech import listen


class LocalVoiceCaptureIntegrity(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.recognizer = Mock()
        self.recognizer.AcceptWaveform.return_value = False
        self.recognizer.FinalResult.return_value = json.dumps({"text": "scroll down"})
        self.status = SimpleNamespace(input_overflow=False, input_underflow=False)
        self.stream = Mock()
        def new_stream(**opts):
            self.stream.__enter__ = Mock(side_effect=lambda: opts["callback"](
                b"\x01\x00" * 1600, 1600, None, self.status))
            self.stream.__exit__ = Mock(return_value=None)
            return self.stream
        modules = {
            "sounddevice": SimpleNamespace(RawInputStream=new_stream),
            "vosk": SimpleNamespace(Model=Mock(), KaldiRecognizer=Mock(return_value=self.recognizer), SetLogLevel=Mock())
        }
        for p in (patch.dict(sys.modules, modules),
                  patch("skydive_assist.speech.Path.is_dir", return_value=True),
                  patch("skydive_assist.speech.monotonic", side_effect=[0., 0., 6.]),
                  patch("skydive_assist.audio_device.preferred_input", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def test_input_overflow_never_returns_partial_command(self):
        self.status.input_overflow = True
        with self.assertRaisesRegex(Rejected, "Microphone input"):
            listen("synthetic-model", self.stop)
        self.recognizer.FinalResult.assert_not_called()

    def test_input_underflow_never_returns_partial_command(self):
        self.status.input_underflow = True
        with self.assertRaisesRegex(Rejected, "Microphone input"):
            listen("synthetic-model", self.stop)
        self.recognizer.FinalResult.assert_not_called()

    def test_late_stop_never_returns_a_transcript(self):
        def final():
            self.stop.set()
            return json.dumps({"text": "scroll down"})
        self.recognizer.FinalResult.side_effect = final
        with self.assertRaisesRegex(Rejected, "cancelled"):
            listen("synthetic-model", self.stop)

    def test_unchanged_clean_input_returns_review_text(self):
        self.assertEqual(listen("synthetic-model", self.stop), "scroll down")


if __name__ == "__main__":
    unittest.main()
