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


    def test_real_planner_point_format_correction_fresh_same_scope_once(self):
        import json,os
        from functools import partial
        from unittest.mock import patch
        from skydive_assist.desktop_planner import plan
        b,t,_=broker();calls=[];events=[]
        exact={"kind":"search","target":"chrome_address","text":QUERY}
        replies=iter(({**exact,"point":None},exact,{"kind":"done","target":"","text":"Verified results."}))
        def transport(_url,payload,key):
            calls.append((payload,key,t.captures,t.count))
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(next(replies))}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-key"}):
            self.assertTrue(TaskRunner(b,"Search public topic",lambda *x:events.append(x),expected_preview=b.observe(),planner=partial(plan,transport=transport)).run())
        self.assertEqual(len(calls),3)  # initial rejection, one correction, read-only verified explanation
        self.assertEqual([call[3] for call in calls],[0,0,1])
        self.assertGreater(calls[1][2],calls[0][2])
        self.assertEqual(calls[0][1],calls[1][1]);self.assertEqual(t.issued,[DesktopAction("search","chrome_address",QUERY)])
        self.assertEqual(calls[0][0]["contents"],calls[1][0]["contents"])
        self.assertIn("previous proposal was rejected",calls[1][0]["systemInstruction"]["parts"][0]["text"])
        self.assertNotIn("point\": null",json.dumps(calls[1][0]))
        self.assertTrue(any("one corrected proposal" in msg for _,msg,*_ in events))

    def test_format_correction_never_dispatches_wrong_scope_repeated_point_or_changed_state(self):
        import json,os
        from functools import partial
        from unittest.mock import patch
        from skydive_assist.desktop_planner import plan
        exact={"kind":"search","target":"chrome_address","text":QUERY,"point":[.2,.3]}
        for scenario in ("wrong query","wrong target","unknown action","extra field","repeated point","changed state","stop","key changed"):
            with self.subTest(scenario=scenario):
                b,t,_=broker();calls=[]
                response=dict(exact)
                if scenario=="wrong query":response["text"]="not authorized"
                elif scenario=="wrong target":response["target"]="other"
                elif scenario=="unknown action":response["kind"]="click"
                elif scenario=="extra field":response["command"]="unapproved"
                def transport(_url,payload,key):
                    calls.append(payload)
                    if scenario=="changed state":t.state_suffix="changed"
                    elif scenario=="stop":b.stop()
                    elif scenario=="key changed":os.environ["GEMINI_API_KEY"]="changed-test-key"
                    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(response)}]}}]}
                with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-key"}):
                    with self.assertRaises(Rejected):TaskRunner(b,"Search public topic",lambda *x:None,expected_preview=b.observe(),planner=partial(plan,transport=transport)).run()
                self.assertEqual(t.count,0)
                self.assertEqual(len(calls),2 if scenario=="repeated point" else 1)

    def test_correction_cannot_revive_a_preview_invalidated_by_transient_state(self):
        b,t,clock=broker();old=b.observe()
        t.state_suffix="changed";clock.advance(1);self.assertIsNotNone(b.preview())
        t.state_suffix="";clock.advance(1)
        with self.assertRaisesRegex(Rejected,"changed during rejected proposal"):
            b.refresh_proposal(old)
        self.assertEqual(t.count,0)

    def test_explicit_native_check_requires_actual_two_receipts(self):
        from skydive_assist.desktop_runner import native_notepad_diagnostic
        b,t,_=broker("notepad")
        receipt=native_notepad_diagnostic(b,b.observe(),lambda *a:None)
        self.assertTrue(receipt.completed)
        self.assertEqual([a.kind for a in t.issued],["replace_text","save_as"])
        self.assertEqual(receipt.frame.saved_path,PATH)
