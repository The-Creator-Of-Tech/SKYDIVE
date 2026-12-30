"""Synthetic output callback/interlock tests; no device or synthesis claim."""
import asyncio
import threading
import time
import unittest
from unittest.mock import Mock
from skydive_assist.command_turn import CommandTurn,PCM_BYTES
from skydive_assist.live_guidance import (_Audio,_local_receipts,
        LocalReceiptRequest, _receipt_current, run_live, MODEL)
from skydive_assist.local_receipt_speech import ReceiptSpeechStatus as S,SpeechReceipt
from skydive_assist.session import Rejected

MIC=b"\x01\x10"*(PCM_BYTES//2)
PROVIDER=b"\x10\x20"*2400
LOCAL=b"\x02\x30"*2400
def turn(gate):
    revision=gate.press()
    assert revision is not None
    for _ in range(25):gate.capture(MIC)
    assert gate.release(revision)
    while (evt:=gate.next_wire()) is not None:assert gate.sent(evt)
    sealed=gate.take_sealed()
    assert gate.complete_final(sealed,"Chrome kholo")
    return revision

def receipt(revision,status=S.VERIFIED_STEPS,deadline=None):
    return LocalReceiptRequest(revision,status,threading.Event(),
          time.monotonic()+5 if deadline is None else deadline)

def play(audio):
    out=bytearray(960)
    audio._speaker_callback(out,480,None,None)
    return bytes(out)

class LocalOutputTests(unittest.TestCase):
    def make(self):
        self.clock=0.
        gate=CommandTurn(clock=lambda:self.clock,final_capture=True)
        rev=turn(gate);stop=threading.Event();audio=_Audio(None,stop,command_turn=gate)
        return gate,rev,stop,audio
    def test_single_output_no_overlap_or_provider_interrupt(self):
        gate,rev,stop,audio=self.make();request=receipt(rev)
        audio.enqueue(PROVIDER)
        self.assertTrue(audio.reserve_receipt(request))
        self.assertEqual(play(audio),b"\0"*960)
        audio.enqueue(PROVIDER)
        self.assertTrue(audio.enqueue_receipt(request,LOCAL))
        audio.clear_playback(provider_only=True)
        self.assertEqual(play(audio),LOCAL[:960])
        self.assertFalse(audio.reserve_receipt(request))
        audio.enqueue(PROVIDER)
        self.assertEqual(play(audio),LOCAL[:960])
    def test_same_reserved_receipt_pcm_is_one_use_even_after_drain(self):
        gate,rev,stop,audio=self.make();request=receipt(rev)
        self.assertTrue(audio.reserve_receipt(request))
        self.assertTrue(audio.enqueue_receipt(request,LOCAL))
        self.assertFalse(audio.enqueue_receipt(request,LOCAL))
        self.assertEqual(len(audio.output),len(LOCAL))
        for _ in range(len(LOCAL)//960):self.assertEqual(play(audio),LOCAL[:960])
        self.assertEqual(len(audio.output),0)
        self.assertFalse(audio.enqueue_receipt(request,LOCAL))
        self.assertEqual(play(audio),b"\0"*960)

    def test_new_press_refused_due_recent_playback_revokes_remaining(self):
        gate,rev,stop,audio=self.make();request=receipt(rev)
        self.assertTrue(audio.reserve_receipt(request))
        self.assertTrue(audio.enqueue_receipt(request,LOCAL))
        self.assertEqual(play(audio),LOCAL[:960])
        self.assertIsNone(gate.press())  # competing local deliberate press cannot hear its own receipt
        self.assertFalse(gate.valid_final(rev))
        audio.enqueue(PROVIDER)
        self.assertEqual(play(audio),b"\0"*960)
        self.clock=1.
        rev2=turn(gate);self.assertGreater(rev2,rev)
        audio.enqueue(PROVIDER)
        self.assertEqual(play(audio),PROVIDER[:960])
    def test_new_accepted_hold_before_local_playback_drops_queue(self):
        gate,rev,stop,audio=self.make();request=receipt(rev)
        audio.reserve_receipt(request);audio.enqueue_receipt(request,LOCAL)
        self.assertIsNotNone(gate.press())
        self.assertEqual(play(audio),b"\0"*960)
        self.assertFalse(gate.valid_final(rev))
    def test_mute_stop_expiry_wrong_revision_and_unsupported_status(self):
        for mode in ("mute","stop","expired","wrong","unsupported"):
            gate,rev,stop,audio=self.make()
            request=receipt(rev if mode!="wrong" else rev+1,
                S.COMPLETED_VERIFIED if mode=="unsupported" else S.VERIFIED_STEPS,
                time.monotonic()-1 if mode=="expired" else None)
            if mode in {"expired","wrong","unsupported"}:
                self.assertFalse(audio.reserve_receipt(request))
            else:
                self.assertTrue(audio.reserve_receipt(request))
                self.assertTrue(audio.enqueue_receipt(request,LOCAL))
                (request.cancel if mode=="mute" else stop).set()
                audio.enqueue(PROVIDER)
            self.assertEqual(play(audio),b"\0"*960)
    def test_provider_pcm_refused_after_old_turn_press(self):
        gate,rev,stop,audio=self.make()
        audio.enqueue(PROVIDER)
        self.assertEqual(play(audio),PROVIDER[:960])
        self.assertIsNone(gate.press())
        audio.enqueue(PROVIDER)
        self.assertEqual(play(audio),b"\0"*960)
    def test_receipt_cannot_reserve_imminent_playback_during_capture(self):
        gate,rev,stop,audio=self.make()
        gate.press()
        self.assertFalse(gate.reserve_playback(revision=rev,local=True))
        self.assertFalse(audio.reserve_receipt(receipt(rev)))

class LocalReceiptWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_status_one_call_and_actual_callback(self):
        gate=CommandTurn(final_capture=True);rev=turn(gate)
        stop=threading.Event();audio=_Audio(None,stop,command_turn=gate);req=receipt(rev)
        source=Mock(side_effect=[req,req]+[None]*100)
        synthesis=Mock(return_value=SpeechReceipt("completed_synthesis",LOCAL))
        task=asyncio.create_task(_local_receipts(audio,gate,stop,source,lambda _:None,synthesis))
        try:
            await asyncio.sleep(.15)
            self.assertEqual(synthesis.call_count,1)
            self.assertEqual(synthesis.call_args.args[0],S.VERIFIED_STEPS)
            self.assertEqual(play(audio),LOCAL[:960])
        finally:
            stop.set();await asyncio.wait_for(task,1)
    async def test_late_synthesis_cancelled_before_enqueue(self):
        gate=CommandTurn(final_capture=True);rev=turn(gate)
        stop=threading.Event();audio=_Audio(None,stop,command_turn=gate);req=receipt(rev)
        started=threading.Event();finish=threading.Event()
        def synth(status,cancel,**kwargs):
            started.set();finish.wait(.5);return SpeechReceipt("completed_synthesis",LOCAL)
        task=asyncio.create_task(_local_receipts(audio,gate,stop,lambda:req,lambda _:None,synth))
        try:
            for _ in range(100):
                if started.is_set():break
                await asyncio.sleep(.01)
            self.assertTrue(started.is_set());req.cancel.set();finish.set()
            await asyncio.sleep(.1)
            self.assertEqual(play(audio),b"\0"*960)
        finally:
            finish.set();stop.set();await asyncio.wait_for(task,1)
    async def test_bad_source_does_not_complete_live_worker(self):
        gate=CommandTurn(final_capture=True);rev=turn(gate)
        stop=threading.Event();audio=_Audio(None,stop,command_turn=gate)
        def broken():raise RuntimeError("private detail")
        events=[]
        task=asyncio.create_task(_local_receipts(audio,gate,stop,broken,events.append))
        try:
            await asyncio.sleep(.15)
            self.assertFalse(task.done())
            self.assertNotIn("private detail",repr(events))
        finally:
            stop.set();await asyncio.wait_for(task,1)
    def test_optional_source_not_enabled_outside_final_control(self):
        with self.assertRaises(Rejected):
            run_live(MODEL,None,threading.Event(),lambda _:None,local_receipt=lambda:None)
