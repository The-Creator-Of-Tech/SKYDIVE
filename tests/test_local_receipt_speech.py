"""Fixed local receipt speech. Portable mocks do not verify audio hardware."""
import os
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from skydive_assist import local_receipt_speech as speech


PCM=b"\x01\x00"*2400
STATUS=speech.ReceiptSpeechStatus.VERIFIED_STEPS


class ReceiptSpeechTests(unittest.TestCase):
    def test_fixed_enum_only_no_external_or_arbitrary_text(self):
        with patch.object(speech,"_local_sapi_pcm") as backend:
            for status,language in (("verified_steps","en"),("read my notes","en"),
                                    (STATUS,"<speak>"),(STATUS,"unsupported")):
                receipt=speech.synthesize_receipt(status,threading.Event(),language=language)
                self.assertEqual(receipt.status,"failed")
                self.assertEqual(receipt.pcm,b"")
            backend.assert_not_called()

    def test_pcm_format_bounds_and_nonzero(self):
        for bad in (None,b"",b"\0"*3000,PCM+b"x",b"\x01"*(speech._MAX_BYTES+2),[300]*3000,[True]*3000,
                    b"RIFF\x00\x20\x00\x00WAVE"+PCM,b"RIFX\x00\x20\x00\x00WAVE"+PCM,
                    b"RF64\x00\x20\x00\x00WAVE"+PCM,b"WAVE"+PCM):
            self.assertIsNone(speech._pcm_bytes(bad))
        for good in (PCM,tuple(PCM),list(PCM),bytearray(PCM)):
            self.assertEqual(speech._pcm_bytes(good),PCM)

    def test_local_memory_synthesis_uses_only_plain_async_and_exact_format(self):
        voice=Mock(); voice.Status.LastHResult=0; voice.WaitUntilDone.return_value=True
        stream=Mock();stream.Format.Type=0;stream.GetData.return_value=tuple(PCM)
        receipt=speech._synthesize_memory(voice,stream,speech._PHRASES["en"][STATUS],lambda:False,time.monotonic()+1)
        self.assertEqual(receipt.status,"completed_synthesis")
        self.assertEqual(receipt.pcm,PCM)
        self.assertEqual(stream.Format.Type,26)
        self.assertIs(voice.AudioOutputStream,stream)
        self.assertIs(voice.AllowAudioOutputFormatChangesOnNextSet,False)
        voice.Speak.assert_called_once_with(speech._PHRASES["en"][STATUS],19)
        voice.WaitUntilDone.assert_called_once_with(50)

    def test_cancellation_purges_pending_memory_not_audio(self):
        voice=Mock(); stream=Mock(); stream.Format.Type=26
        cancel=threading.Event()
        def cancel_during_wait(_):cancel.set(); return False
        voice.WaitUntilDone.side_effect=cancel_during_wait
        receipt=speech._synthesize_memory(voice,stream,speech._PHRASES["en"][STATUS],cancel.is_set,time.monotonic()+1)
        self.assertEqual(receipt.status,"cancelled")
        self.assertEqual(receipt.pcm,b"")
        voice.Speak.assert_called_with("",19)
        stream.GetData.assert_not_called()

    def test_wrong_output_format_and_hresult_not_completed(self):
        voice=Mock(); stream=Mock(); stream.Format.Type=26;voice.Status.LastHResult=-1
        voice.WaitUntilDone.return_value=True
        result=speech._synthesize_memory(voice,stream,speech._PHRASES["en"][STATUS],lambda:False,time.monotonic()+1)
        self.assertEqual(result.status,"failed")
        stream.GetData.assert_not_called()

    def test_local_installed_vendor_and_exact_language_selection(self):
        def token(vendor,language):
            return SimpleNamespace(GetAttribute=lambda name:{"Vendor":vendor,"Language":language}[name])
        english=token("Microsoft","409;809"); hindi=token("Microsoft","439"); unknown=token("Third party","439")
        voice=SimpleNamespace(GetVoices=lambda:SimpleNamespace(Count=3,Item=lambda i:[unknown,english,hindi][i]))
        speech._select_voice(voice,"hi")
        self.assertIs(voice.Voice,hindi)
        speech._select_voice(voice,"en")
        self.assertIs(voice.Voice,english)
        voice.GetVoices=lambda:SimpleNamespace(Count=1,Item=lambda _:unknown)
        with self.assertRaises(speech._Unavailable):speech._select_voice(voice,"hi")

    def test_cancelled_hung_worker_detaches_no_concurrent_or_late_pcm(self):
        entered=threading.Event();release=threading.Event();outcomes=[];cancel=threading.Event()
        def backend(*_):
            entered.set();release.wait(2)
            return speech.SpeechReceipt("completed_synthesis",PCM)
        with patch.object(speech,"_local_sapi_pcm",side_effect=backend):
            caller=threading.Thread(target=lambda:outcomes.append(speech.synthesize_receipt(STATUS,cancel)))
            try:
                caller.start();self.assertTrue(entered.wait(1));cancel.set();caller.join(1)
                self.assertFalse(caller.is_alive())
                self.assertEqual(outcomes[0].status,"cancelled")
                self.assertEqual(outcomes[0].pcm,b"")
                self.assertEqual(speech.synthesize_receipt(STATUS,threading.Event()).status,"busy")
            finally:
                release.set();caller.join(1)
                deadline=time.monotonic()+1
                while speech._SLOT.locked() and time.monotonic()<deadline:time.sleep(.01)
        self.assertFalse(speech._SLOT.locked())

    def test_nonwindows_reports_unavailable(self):
        with patch.object(speech.sys,"platform","linux"):
            receipt=speech.synthesize_receipt(STATUS,threading.Event())
        self.assertEqual(receipt.status,"unavailable")
        self.assertEqual(receipt.pcm,b"")


class ActualSapiMemoryTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_LOCAL_RECEIPT_SAPI")=="1",
                         "Opt-in actual Windows SAPI installed English voice synthesis (not playback).")
    def test_actual_english_sapi_memory_pcm(self):
        receipt=speech.synthesize_receipt(STATUS,threading.Event())
        self.assertEqual(receipt.status,"completed_synthesis",receipt.message)
        self.assertIsNotNone(speech._pcm_bytes(receipt.pcm))


if __name__=="__main__":unittest.main()
