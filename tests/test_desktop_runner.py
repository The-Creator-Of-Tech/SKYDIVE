"""Actual broker loop exercised using synthetic adapter/transport test doubles only."""
import threading
import unittest
from skydive_assist.desktop_runner import TaskRunner
from skydive_assist.desktop_broker import DesktopAction
from skydive_assist.session import Rejected
from tests.test_desktop_broker import broker,QUERY,DRAFT,PATH

class RunnerTests(unittest.TestCase):
    def test_model_observes_actual_receipts_not_scripted_fallback(self):
        b,t,_=broker("notepad")
        observed=[]
        def planner(auth,frame,objective,**opts):
            observed.append((frame.verified_text,frame.saved_path,opts["interpret_only"]))
            if opts["interpret_only"]:
                return DesktopAction("done","","The verified file exists.")
            if not frame.verified_text:
                return DesktopAction("replace_text","notepad_edit",DRAFT)
            return DesktopAction("save_as","notepad_save","")
        events=[]
        self.assertTrue(TaskRunner(b,"Synthetic document",lambda *x:events.append(x),expected_preview=b.observe(),planner=planner).run())
        self.assertEqual([a.kind for a in t.issued],["replace_text","save_as"])
        self.assertEqual(t.issued[-1].text,PATH) # local broker injection, not model path
        self.assertEqual(observed,[("", "",False),(DRAFT,"",False)])
    def test_model_done_without_verified_postcondition_fails(self):
        b,t,_=broker()
        def planner(*args,**kwargs):
            return DesktopAction("done","","I did everything")
        with self.assertRaises(Rejected):
            TaskRunner(b,"Public search",lambda *x:None,expected_preview=b.observe(),planner=planner).run()
        self.assertEqual(t.count,0)
    def test_stop_during_model_request_never_dispatches_late_proposal(self):
        b,t,_=broker()
        started=threading.Event()
        release=threading.Event()
        errors=[]
        def planner(*args,**kwargs):
            started.set()
            release.wait(2)
            return DesktopAction("search","chrome_address",QUERY)
        runner=TaskRunner(b,"Public search",lambda *x:None,expected_preview=b.observe(),planner=planner)
        def work():
            try:
                runner.run()
            except Rejected as exc:
                errors.append(str(exc))
        thread=threading.Thread(target=work)
        thread.start()
        self.assertTrue(started.wait(1))
        runner.stop()
        self.assertTrue(b.cancel.is_set())
        release.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(t.count,0)
        self.assertTrue(errors)

    def test_changed_first_frame_prevents_any_provider_upload(self):
        b,t,_=broker()
        shown=b.observe()
        t.state_suffix="changed after local review"
        called=[]
        with self.assertRaises(Rejected):
            TaskRunner(b,"Public search",lambda *x:None,expected_preview=shown,
                       planner=lambda *a,**kw:called.append(True)).run()
        self.assertEqual(called,[])
        self.assertEqual(t.count,0)


    def test_explicit_native_check_requires_actual_two_receipts(self):
        from skydive_assist.desktop_runner import native_notepad_diagnostic
        b,t,_=broker("notepad")
        receipt=native_notepad_diagnostic(b,b.observe(),lambda *a:None)
        self.assertTrue(receipt.completed)
        self.assertEqual([a.kind for a in t.issued],["replace_text","save_as"])
        self.assertEqual(receipt.frame.saved_path,PATH)
