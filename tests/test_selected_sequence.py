"""Selected compound task: real scoped state machine and synthetic model/frames.

Windows-only case additionally verifies normal actual owned HWND focus and
actual exclusive NTFS write/readback in the same reviewed sequence. It is
not a claim of external Notepad/Paint/Calculator, or real Gemini acceptance.
"""
import os
import threading
import time
import unittest
from unittest.mock import patch
from skydive_assist.control_session import selected_sequence_kinds
from skydive_assist.semantic_intent import SemanticPlan,SemanticStep,capabilities_for,canonical_sequence
from skydive_assist.session import Rejected
from tests import test_selected_summary_set as fixture

class SelectedSequenceTests(unittest.TestCase):
    synthetic_output=fixture.SelectedSummarySetTests.synthetic_output
    setup_runner=fixture.SelectedSummarySetTests.setup_runner
    turn=fixture.SelectedSummarySetTests.turn
    commands=("Summarize this screen","Switch to pinned window 1","Summarize this screen",
              "Compare retained summaries","Save combined retained summaries directly as sequence.txt")

    def run_reviewed(self,commands=None,voice=lambda:True,emit=lambda *_:None):
        self.revision+=1
        permit=self.owner.begin_reviewed_sequence(commands or self.commands,self.revision,self.revision,voice_current=voice)
        return self.runner.run(permit,self.cancel,foreground=lambda *_:self.fail("Unrelated activation"),
            guard_ok=lambda:True,bind_broker=lambda _:self.fail("Unexpected structural input"),emit=emit)

    def test_actual_semantic_mapping_and_unified_sequence(self):
        output,backend=self.synthetic_output();self.setup_runner(output,unified=True,named=True,compare=True)
        caps=capabilities_for(self.owner)
        self.assertEqual(caps.selected_sequence,(("pinned window 1","paint"),("current window","notepad")))
        plan=SemanticPlan("ready","Compare both reviewed apps",(
            SemanticStep("summarize",""),SemanticStep("switch_reviewed","pinned window 1"),
            SemanticStep("summarize",""),SemanticStep("compare_retained",""),
            SemanticStep("save_combined","sequence.txt")),"")
        self.assertEqual(canonical_sequence(plan,caps),self.commands)
        result=self.run_reviewed(canonical_sequence(plan,caps))
        self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("switch","direct_save"))
        self.assertEqual(self.owner.active_lane,"selected");self.assertEqual(self.owner.remaining_commands,19)
        self.assertEqual(self.owner.remaining_actions,20)
        self.assertEqual([x[0] for x in self.requests],[104,101])
        self.assertEqual(len(self.comparisons),1);self.assertEqual(backend.create_text.call_count,1)
        text=backend.create_text.call_args.args[1]
        self.assertIn("Summary source 104",text);self.assertIn("Summary source 101",text)
        self.assertIn("Synthetic comparison only.",text);self.assertIn("not independently fact-verified",text)
        self.assertIsNone(self.scope.summary_text)

    def test_controller_sealed_voice_review_and_product_runner(self):
        from tests.test_semantic_controller import SemanticControllerTests
        from tests.test_semantic_intent import response, ready, step
        from skydive_assist.semantic_intent import propose_semantic_intent
        from functools import partial
        from unittest.mock import Mock
        output,backend=self.synthetic_output();self.setup_runner(output,unified=True,named=True,compare=True)
        c,_,dto=SemanticControllerTests().setup_current("Compare current reviewed window and pinned window 1, then save the report as sequence.txt")
        c.control_session=self.owner;c.control_runner=self.runner
        wire=ready(step("summarize",""),step("switch_reviewed","pinned window 1"),
                   step("summarize",""),step("compare_retained",""),step("save_combined","sequence.txt"))
        transport=Mock(return_value=response(wire));guard=Mock(available=True);guard.start.return_value=True
        def start(kind,fn,*args,**kw):
            fn(c.cancel,c.generation);return True
        c._start=Mock(side_effect=start)
        with patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(propose_semantic_intent,transport=transport)), \
             patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            c._dispatch_control_final()
            _,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            c.semantic_pending=value
            with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:
                c._dispatch_semantic_review()
            self.assertIn("pinned window 1 (paint)",review.call_args.args[1]);self.assertIn("Inactive",review.call_args.args[1].replace("inactive","Inactive"))
        transport.assert_called_once()
        _,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"control_result")
        self.assertTrue(value[-1].saved);self.assertEqual(backend.create_text.call_count,1)
        self.assertEqual(self.owner.remaining_commands,19)
        self.assertEqual(self.owner.remaining_actions,20)

    def test_standalone_all_four_sources_with_one_sealed_turn(self):
        output,backend=self.synthetic_output();self.setup_runner(output,compare=True,
            summary_aliases=("current window","pinned window 1","pinned window 2","pinned window 3"))
        commands=("Summarize this screen","Switch to pinned window 1","Summarize this screen",
            "Switch to pinned window 2","Summarize this screen","Switch to pinned window 3","Summarize this screen",
            "Compare retained summaries","Save combined retained summaries directly as four.txt")
        result=self.run_reviewed(commands)
        self.assertTrue(result.saved);self.assertEqual(self.scope.remaining_commands,19);self.assertEqual(self.scope.remaining_actions,16)
        self.assertEqual([x[0] for x in self.requests],[104,101,102,103])
        self.assertEqual(len(self.comparisons[0]),4);self.assertEqual(backend.create_text.call_count,1)

    def test_summary_only_returns_both_and_no_file_or_comparison(self):
        output,backend=self.synthetic_output();self.setup_runner(output)
        result=self.run_reviewed(self.commands[:3])
        self.assertIn("Summary source 104",result.summary);self.assertIn("Summary source 101",result.summary)
        self.assertFalse(result.saved);backend.create_text.assert_not_called();self.assertEqual(self.comparisons,[])

    def test_invalid_dependencies_and_preexisting_file_rejected_before_capture(self):
        output,backend=self.synthetic_output();self.setup_runner(output,compare=True)
        with self.assertRaises(Rejected):self.run_reviewed(("Switch to pinned window 2","Summarize this screen","Summarize this screen"))
        self.assertEqual(self.requests,[]);self.assertEqual(self.switches,[])
        with patch("os.path.lexists",return_value=True):
            with self.assertRaises(Rejected):self.run_reviewed()
        self.assertEqual(self.requests,[]);self.assertEqual(self.switches,[]);backend.create_text.assert_not_called()

    def test_cancel_rejects_pending_and_stale_replay_no_output(self):
        output,backend=self.synthetic_output();self.setup_runner(output,unified=True,compare=True)
        live=[True]
        def emit(_,message):
            if message.startswith("Reviewed window task 3"):live[0]=False
        with self.assertRaises(Rejected):self.run_reviewed(voice=lambda:live[0],emit=emit)
        self.assertEqual(len(self.requests),1);backend.create_text.assert_not_called()
        self.assertIsNone(self.scope.summary_text)
        with self.assertRaises(Rejected):self.owner.begin_reviewed_sequence(self.commands,self.revision,self.revision,voice_current=lambda:True)

    def test_drift_on_target_stops_without_provider_or_file(self):
        output,backend=self.synthetic_output();self.setup_runner(output,compare=True)
        def emit(_,message):
            if message.startswith("Reviewed window task 2"):
                self.targets["pinned window 1"].png=self.targets["current window"].png
        with self.assertRaises(Rejected):self.run_reviewed(emit=emit)
        self.assertEqual([x[0] for x in self.requests],[104]);backend.create_text.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Actual test-owned HWND and pinned NTFS require Windows")
    def test_actual_owned_hwnd_focus_and_ntfs_selected_sequence(self):
        import ctypes as C
        from ctypes import wintypes as W
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import secrets
        from skydive_assist import native_popup as popup,win32 as native
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        native.set_dpi_awareness()
        ready,stop=threading.Event(),threading.Event();data={}
        name="AeroOwnedSequenceFixture_"+secrets.token_hex(8)
        activate=native.bind(native.u,"SetForegroundWindow",W.BOOL,native.HWND)
        @native.WNDPROC
        def wndproc(hwnd,msg,wp,lp):
            if msg==0x0010:stop.set();return 0
            return popup._DefProc(hwnd,msg,wp,lp)
        def worker():
            instance=popup._GetModuleHandle(None);windows=[];registered=False
            try:
                klass=popup._WNDCLASS(0,wndproc,0,0,instance,None,None,None,None,name)
                if not instance or not popup._RegisterClass(C.byref(klass)):raise RuntimeError("register")
                registered=True
                for i in range(5):
                    hwnd=popup._CreateWindow(0,name,f"Aero owned sequence fixture {i+1}",0x10CF0000,60+i*40,60+i*40,300,200,None,None,instance,None)
                    if not hwnd:raise RuntimeError("create")
                    windows.append(hwnd);popup._ShowWindow(hwnd,5);popup._UpdateWindow(hwnd)
                activate(windows[3]);data["windows"]=tuple(windows);ready.set();msg=popup._MSG()
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg),None,0,0,1):break
                        popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except Exception as exc:data["error"]=type(exc).__name__
            finally:
                ready.set()
                for hwnd in reversed(windows):popup._ShowWindow(hwnd,0);popup._DestroyWindow(hwnd)
                if registered:popup._UnregisterClass(name,instance)
        thread=threading.Thread(target=worker,daemon=True);thread.start()
        self.addCleanup(lambda:(stop.set(),thread.join(1.5)))
        self.assertTrue(ready.wait(3));self.assertNotIn("error",data)
        windows=data["windows"]
        def validate(hwnd):
            if hwnd not in windows[:4] or not native.IsWindow(hwnd) or native.owner(hwnd)!=os.getpid() or native.GetAncestor(hwnd,2)!=hwnd or not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd):
                raise Rejected("No exact owned test HWND.")
            return hwnd
        def request(hwnd):
            self.assertIn(hwnd,windows[:4]);return activate(hwnd)
        deadline=time.monotonic()+1
        while native.GetForegroundWindow()!=windows[3] and time.monotonic()<deadline:time.sleep(.02)
        self.assertEqual(native.GetForegroundWindow(),windows[3])
        temp=TemporaryDirectory(prefix="AeroOwnedSequence");self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve(strict=True);output=DirectSummaryOutput(str(folder),confirmed=True);self.addCleanup(output.close)
        self.setup_runner(output,unified=True,named=True,compare=True,owned=(windows,native.GetForegroundWindow,validate,request))
        result=self.run_reviewed()
        self.assertTrue(result.saved);self.assertEqual(native.GetForegroundWindow(),windows[0])
        self.assertEqual(self.switches,[(windows[3],windows[0])])
        text=(folder/"sequence.txt").read_text(encoding="utf-8")
        self.assertIn(f"Summary source {windows[3]}",text);self.assertIn(f"Summary source {windows[0]}",text)
        self.assertIn("Synthetic comparison only.",text)
        self.assertEqual(self.owner.remaining_commands,19);self.assertEqual(self.owner.remaining_actions,20)
        self.assertEqual(list(folder.iterdir()),[folder/"sequence.txt"])

if __name__=="__main__":unittest.main()
