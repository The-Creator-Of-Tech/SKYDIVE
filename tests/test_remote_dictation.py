import base64
import io
import os
import struct
import threading
import unittest
import wave
from unittest.mock import Mock,patch
from skydive_assist.remote_dictation import transcribe
from skydive_assist.session import Rejected

class DictationTests(unittest.TestCase):
    def test_no_consent_or_key_prevents_capture(self):
        recorder=Mock()
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(Rejected):
                transcribe("gemini-3.5-flash-lite",threading.Event(),recorder=recorder)
            with self.assertRaises(Rejected):
                transcribe("gemini-3.5-flash-lite",threading.Event(),consent=True,recorder=recorder)
        recorder.assert_not_called()
    def test_actual_pcm_wav_payload_no_screen_and_text_only(self):
        pcm=struct.pack('<h',1024)*16000
        recorder=Mock(return_value=pcm)
        transport=Mock(return_value={"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"transcript":"bhai seven plus two"}'}]}}]})
        with patch.dict(os.environ,{"GEMINI_API_KEY":"fake-unit-key"},clear=True):
            value=transcribe("gemini-3.5-flash-lite",threading.Event(),consent=True,recorder=recorder,transport=transport)
        self.assertEqual(value,"bhai seven plus two")
        url,payload,key=transport.call_args.args
        self.assertEqual(url,"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
        parts=payload["contents"][0]["parts"]
        self.assertEqual(len(parts),1)
        self.assertEqual(parts[0]["inlineData"]["mimeType"],"audio/wav")
        with wave.open(io.BytesIO(base64.b64decode(parts[0]["inlineData"]["data"])),"rb") as wav:
            self.assertEqual((wav.getnchannels(),wav.getsampwidth(),wav.getframerate()),(1,2,16000))
            self.assertEqual(wav.readframes(16000),pcm)
    def test_stop_after_capture_blocks_transfer_and_late_text(self):
        stop=threading.Event()
        def record(event,meter):
            event.set()
            return b'xx'
        transport=Mock()
        with patch.dict(os.environ,{"GEMINI_API_KEY":"fake-unit-key"},clear=True):
            with self.assertRaises(Rejected):
                transcribe("gemini-3.5-flash-lite",stop,consent=True,recorder=record,transport=transport)
        transport.assert_not_called()
