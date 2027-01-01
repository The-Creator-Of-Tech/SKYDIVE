"""Local addressed clip lifecycle: no physical mic, provider or desktop."""
import asyncio
import threading
import unittest
from unittest.mock import patch

from skydive_assist.command_turn import CommandTurn, CommandWireEvent, PCM_BYTES
from skydive_assist import live_guidance as live
from skydive_assist.remote_dictation import COMMAND_TRANSCRIPT_MODEL
from skydive_assist.local_interaction import TypedRoutineCommand
from skydive_assist.session import Rejected

BLOCK=b"\x01\x00"*(PCM_BYTES//2)
CLIP=BLOCK*30


def speak(gate):
    rev=gate.press()
    assert rev is not None
    for _ in range(30):
        gate.capture(BLOCK)
    assert gate.release(rev)
    return rev


class LocalClipTests(unittest.TestCase):
    def test_local_clip_exact_seal_no_wire_or_fake_transport_receipt(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        gate.capture(BLOCK)
        rev=speak(gate)
        self.assertIsNone(gate.next_wire())
        self.assertFalse(gate.sent(CommandWireEvent(rev,"end")))
        gate.capture(BLOCK)
        sealed=gate.take_sealed()
        self.assertEqual(sealed.pcm,CLIP)
        self.assertEqual(sealed.revision,rev)
        self.assertTrue(gate.complete_final(sealed,"Scroll down"))
        self.assertTrue(gate.valid_final(rev,"Scroll down"))
        self.assertIsNone(gate.take_sealed())

    def test_local_clip_needs_release_and_minimum_duration(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        rev=gate.press()
        for _ in range(24):gate.capture(BLOCK)
        self.assertIsNone(gate.take_sealed())
        self.assertFalse(gate.release(rev))
        self.assertIsNone(gate.take_sealed())

    def test_new_hold_and_stop_revoke_previous_exact_clip(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        speak(gate);one=gate.take_sealed()
        speak(gate);two=gate.take_sealed()
        self.assertFalse(gate.complete_final(one,"Scroll down"))
        gate.close()
        self.assertFalse(gate.complete_final(two,"Scroll down"))

    def test_hands_free_requires_exact_current_wake_candidate(self):
        gate=CommandTurn(final_capture=True,hands_free=True,local_clip_only=True)
        rev=gate.begin_handsfree_candidate(gate.handsfree_capture_marker)
        self.assertIsNotNone(rev)
        self.assertFalse(gate.confirm_handsfree_candidate(rev,CLIP,"unknown"))
        self.assertIsNone(gate.take_sealed())
        self.assertTrue(gate.confirm_handsfree_candidate(rev,CLIP,"cloudy"))
        self.assertIsNone(gate.next_wire())
        clip=gate.take_sealed()
        self.assertEqual(clip.wake,"cloudy")
        self.assertEqual(clip.pcm,CLIP)

    def test_typed_turn_is_distinct_and_shared_order(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        rev=speak(gate);clip=gate.take_sealed()
        self.assertTrue(gate.complete_final(clip,"Scroll down"))
        typed=gate.accept_typed_routine("Scroll up")
        self.assertIs(type(typed),TypedRoutineCommand)
        self.assertGreater(typed.revision,rev)
        self.assertTrue(gate.valid_typed_routine(typed))
        self.assertFalse(gate.valid_final(typed.revision,typed.transcript))
        self.assertIsNone(gate.accept_typed_routine("click send"))
        self.assertFalse(gate.valid_typed_routine(TypedRoutineCommand(typed.revision,"scroll left")))
        next_revision=speak(gate)
        self.assertGreater(next_revision,typed.revision)
        self.assertFalse(gate.valid_typed_routine(typed))

    def test_clip_path_rejects_live_frame_arguments(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        with self.assertRaises(Rejected):
            live.run_live(live.MODEL,None,threading.Event(),lambda _:None,
                          command_turn=gate,final_command=lambda _:True,
                          command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True,
                          frame_source=lambda:None)

    def test_two_deliberate_asr_turns_in_one_local_session_without_socket(self):
        gate=CommandTurn(final_capture=True,local_clip_only=True)
        stop=threading.Event()
        events=[]; seen=[]; received=[]
        class Audio:
            def __init__(self,sd,stop,meter,gate,activity,capture):
                self.gate=gate;self.failed=threading.Event()
            def open(self):speak(self.gate)
            def close(self):pass
        def recognize(model,pcm,cancel,*,consent,expected_key):
            seen.append((pcm,consent,model))
            return ("Scroll down","Scroll up")[len(seen)-1]
        def final(dto):
            received.append(dto.transcript)
            if len(received)==1:
                speak(gate)
            else:
                stop.set()
            return True
        with patch.object(live,"get_session_key",return_value="synthetic-key"), \
             patch.object(live,"_audio_module",return_value=object()), \
             patch.object(live,"_Audio",Audio), \
             patch.object(live,"transcribe_command_pcm",side_effect=recognize), \
             patch.object(live,"_connect",side_effect=AssertionError("No Live socket may be opened")) as socket:
            live.run_live(live.MODEL,None,stop,events.append,seconds=2,
                         command_turn=gate,final_command=final,
                         command_model=COMMAND_TRANSCRIPT_MODEL,final_consent=True)
            socket.assert_not_called()
        self.assertEqual(received,["Scroll down","Scroll up"])
        self.assertEqual(seen,[(CLIP,True,COMMAND_TRANSCRIPT_MODEL)]*2)
        self.assertTrue(gate.closed)

