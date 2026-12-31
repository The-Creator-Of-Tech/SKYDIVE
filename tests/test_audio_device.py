"""Local device selection and production stream wiring; no physical audio or API."""
import json
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from skydive_assist import audio_device as devices
from skydive_assist.live_guidance import _Audio,LiveFailure
from skydive_assist.remote_dictation import record_pcm,MAX_PCM
from skydive_assist.session import Rejected
from skydive_assist.setup_ui import MicrophoneSetup
from skydive_assist.speech import listen


PCM=b"\x00\x10"*(MAX_PCM//2)


def source(name,*,host=0,channels=1,rate=48000.):
    return {"name":name,"hostapi":host,"max_input_channels":channels,"default_samplerate":rate}


class Stream:
    def __init__(self,fixture,kind,**opts):
        self.fixture=fixture
        self.kind=kind
        self.opts=opts
        self.started=False
        self.closed=False
        fixture.streams.append(self)

    def start(self):
        self.started=True
        if self.kind=="input":
            self.opts["callback"](PCM,len(PCM)//2,None,SimpleNamespace(input_overflow=False))

    def __enter__(self):
        self.start()
        return self

    def __exit__(self,*args):
        self.close()

    def abort(self):
        pass

    def close(self):
        self.closed=True


class AudioFixture:
    def __init__(self):
        self.entries=[source("Speaker",channels=0),source("Microphone A"),source("Microphone B")]
        self.hosts=[{"name":"Test host API"}]
        self.streams=[]
        self.query_count=0
        self.input_checks=[]
        self.on_open=lambda:None

    def query_devices(self):
        self.query_count+=1
        return list(self.entries)

    def query_hostapis(self):
        return list(self.hosts)

    def check_output_settings(self,**opts):
        pass

    def check_input_settings(self,**opts):
        self.input_checks.append(opts)

    def RawInputStream(self,**opts):
        result=Stream(self,"input",**opts)
        self.on_open()
        return result

    def RawOutputStream(self,**opts):
        return Stream(self,"output",**opts)

    @property
    def inputs(self):
        return [stream for stream in self.streams if stream.kind=="input"]


class LocalDeviceChoiceTests(unittest.TestCase):
    def setUp(self):
        previous=devices.preferred_input()
        devices.select_input(None)
        self.addCleanup(devices.select_input,previous)
        self.sd=AudioFixture()

    def choose(self,index=2):
        selected=next(choice for choice in devices.list_input_devices(self.sd) if choice.index==index)
        devices.select_input(selected)
        return selected

    def test_default_uses_no_metadata_or_device_override(self):
        self.assertEqual(devices.input_stream_options(self.sd),{})
        self.assertEqual(self.sd.query_count,0)
        self.assertEqual(self.sd.streams,[])

    def test_catalogue_and_choice_metadata_only(self):
        choices=devices.list_input_devices(self.sd)
        self.assertEqual([c.index for c in choices],[1,2])
        self.assertEqual(choices[1].label,"2: Microphone B (Test host API)")
        devices.select_input(choices[1])
        self.assertEqual(devices.input_stream_options(self.sd),{"device":2})
        self.assertEqual(self.sd.streams,[])

    def test_missing_reordered_or_ambiguous_choice_never_falls_back(self):
        chosen=self.choose()
        for entries in ([source("Speaker",channels=0),source("Microphone A")],
                        [source("Speaker",channels=0),source("Microphone B"),source("Microphone A")],
                        [source("Speaker",channels=0),source("Microphone B"),source("Microphone B")]):
            self.sd.entries=entries
            with self.assertRaises(Rejected):
                devices.input_stream_options(self.sd,choice=chosen)
        self.assertEqual(self.sd.streams,[])

    def test_preference_modified_after_snapshot_rejected(self):
        original=self.choose()
        devices.select_input(None)
        with self.assertRaises(Rejected):
            devices.input_stream_options(self.sd,choice=original)

    def test_malformed_unreviewable_metadata_unselectable(self):
        self.sd.entries.extend([None,source("Bad\nname"),source("Bad rate",rate=float("nan")),
                                source("Bad host",host=2),source("Bad channels",channels=True)])
        self.assertEqual([c.index for c in devices.list_input_devices(self.sd)],[1,2])
        with self.assertRaises(Rejected):
            devices.select_input("arbitrary device name")

    def test_explicit_settings_choice_and_default_without_audio(self):
        choice=devices.list_input_devices(self.sd)[1]
        ui=MicrophoneSetup.__new__(MicrophoneSetup)
        ui.choices=(None,choice)
        ui.picker=Mock()
        ui.picker.current.return_value=1
        ui.status=Mock()
        ui.change=Mock()
        ui.close=Mock()
        ui.use()
        self.assertIs(devices.preferred_input(),choice)
        ui.change.assert_called_once()
        ui.close.assert_called_once()
        ui.picker.current.return_value=-1
        ui.use()
        self.assertIs(devices.preferred_input(),choice)
        ui.picker.current.return_value=0
        ui.use()
        self.assertIsNone(devices.preferred_input())
        self.assertEqual(self.sd.streams,[])

    def test_live_uses_exact_mic_for_preflight_and_stream(self):
        self.choose()
        audio=_Audio(self.sd,threading.Event())
        try:
            audio.open()
            self.assertEqual(self.sd.input_checks[0]["device"],2)
            self.assertEqual(self.sd.inputs[0].opts["device"],2)
            self.assertTrue(self.sd.inputs[0].started)
        finally:
            audio.close()

    def test_live_drift_at_stream_open_stops_before_recording(self):
        self.choose()
        self.sd.on_open=lambda:self.sd.entries.pop()
        audio=_Audio(self.sd,threading.Event())
        try:
            with self.assertRaises(LiveFailure):
                audio.open()
            self.assertFalse(self.sd.inputs[0].started)
        finally:
            audio.close()
        self.assertTrue(self.sd.inputs[0].closed)

    def test_remote_dictation_uses_exact_mic(self):
        self.choose()
        result=record_pcm(threading.Event(),device=self.sd)
        self.assertEqual(result,PCM)
        self.assertEqual(self.sd.inputs[0].opts["device"],2)
        self.assertTrue(self.sd.inputs[0].closed)

    def test_remote_dictation_removed_mic_no_recording(self):
        self.choose()
        self.sd.on_open=lambda:self.sd.entries.pop()
        with self.assertRaises(Rejected):
            record_pcm(threading.Event(),device=self.sd)
        self.assertFalse(self.sd.inputs[0].started)
        self.assertTrue(self.sd.inputs[0].closed)

    def _local_vosk(self):
        recognizer=Mock()
        recognizer.AcceptWaveform.return_value=False
        recognizer.FinalResult.return_value=json.dumps({"text":"offline fixture"})
        vosk=SimpleNamespace(Model=Mock(),KaldiRecognizer=Mock(return_value=recognizer),SetLogLevel=Mock())
        return patch.dict(sys.modules,{"sounddevice":self.sd,"vosk":vosk})

    def test_local_vosk_uses_exact_mic(self):
        self.choose()
        with self._local_vosk(),patch("skydive_assist.speech.Path.is_dir",return_value=True),patch(
                "skydive_assist.speech.monotonic",side_effect=[0.,0.,6.]):
            self.assertEqual(listen("synthetic-model",threading.Event()),"offline fixture")
        self.assertEqual(self.sd.inputs[0].opts["device"],2)
        self.assertTrue(self.sd.inputs[0].closed)

    def test_local_vosk_removed_mic_no_recording(self):
        self.choose()
        self.sd.on_open=lambda:self.sd.entries.pop()
        with self._local_vosk(),patch("skydive_assist.speech.Path.is_dir",return_value=True):
            with self.assertRaises(Rejected):
                listen("synthetic-model",threading.Event())
        self.assertFalse(self.sd.inputs[0].started)
        self.assertTrue(self.sd.inputs[0].closed)
