"""Synthetic boundary checks only; optional actual Windows app navigation."""
import os
import sys
import threading
import unittest
from unittest.mock import Mock, patch

from skydive_assist import agent_native as adapter
from skydive_assist.agent_session import AgentControl, NextAction
from skydive_assist.semantic_window import SemanticWindow
from skydive_assist.session import Rejected

CID = "ui-" + "a" * 24


class NativeBoundary(unittest.TestCase):
    def test_unknown_installed_app_has_no_mutation(self):
        with patch.object(adapter.sem.checks, "_system_directory", return_value=r"C:\Windows\System32"):
            self.assertFalse(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Program Files\Vendor\mspaint.exe","X")))
            self.assertTrue(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Windows\System32\mspaint.exe","X")))
            self.assertFalse(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Program Files\App\app.exe","X")))
        element=Mock()
        self.assertEqual(adapter._capabilities(element, Mock(), "tab-item", False), ((),None,None,None,None,{}))
        element.GetCurrentPattern.assert_not_called()

    def test_packaged_calculator_requires_all_os_identity_fields(self):
        root=r"C:\Program Files\WindowsApps\Microsoft.WindowsCalculator_version"
        item=SemanticWindow(1,2,3,root+r"\CalculatorApp.exe","X")
        with patch.object(adapter.sem.checks,"_OpenProcess",return_value=9,create=True), \
             patch.object(adapter.sem.checks,"_CloseHandle",create=True) as closed, \
             patch.object(adapter.native,"_PackageFamily",create=True), \
             patch.object(adapter.native,"_AppId",create=True), \
             patch.object(adapter.native,"_PackageFull",create=True), \
             patch.object(adapter.native,"_PackagePath",create=True), \
             patch.object(adapter.native,"_package_string") as query:
            query.side_effect=[adapter._CALCULATOR_FAMILY,adapter._CALCULATOR_AUMID,"full",root]
            self.assertTrue(adapter._calculator_package(item))
            query.side_effect=[adapter._CALCULATOR_FAMILY,"wrong"]
            self.assertFalse(adapter._calculator_package(item))
            query.side_effect=[adapter._CALCULATOR_FAMILY,adapter._CALCULATOR_AUMID,"full",r"C:\Wrong"]
            self.assertFalse(adapter._calculator_package(item))
            self.assertEqual(closed.call_count,3)

    def test_scroll_uses_only_exact_increments(self):
        p=Mock(CurrentVerticalScrollable=True, CurrentVerticalScrollPercent=30.0)
        c=AgentControl(CID,"pane","",(1,1,100,100),("scroll",),scroll_vertical=30.0)
        adapter._perform(NextAction("scroll",CID,"down",1,"scroll_changed"),c,{"scroll":p},lambda:None)
        p.Scroll.assert_called_once_with(2,4)
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("scroll",CID,"down",2,"scroll_changed"),c,{"scroll":p},lambda:None)
        p.CurrentVerticalScrollPercent=31.0
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("scroll",CID,"down",1,"scroll_changed"),c,{"scroll":p},lambda:None)
        self.assertEqual(p.Scroll.call_count,1)

    def test_stop_prevents_invocation(self):
        p=Mock(CurrentExpandCollapseState=0)
        c=AgentControl(CID,"group","",(1,1,100,100),("expand",),expanded=False)
        def stop(): raise Rejected("Stop")
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("expand",CID,expected="expanded"),c,{"expand":p},stop)
        p.Expand.assert_not_called()

    def test_unexpected_action_or_text_rejected(self):
        p=Mock(CurrentIsSelected=False)
        c=AgentControl(CID,"tab-item","",(1,1,100,100),("select",),selected=False)
        for action in (NextAction("invoke",CID,expected="selected"),
                       NextAction("select",CID,expected="selected",text="payload"),
                       NextAction("select",CID,expected="expanded")):
            with self.assertRaises(Rejected):
                adapter._perform(action,c,{"select":p},lambda:None)
        p.Select.assert_not_called()

    def test_actual_pattern_availability_and_partial_states(self):
        e=Mock()
        e.GetCurrentPropertyValue.return_value=True
        p=e.GetCurrentPattern.return_value.QueryInterface.return_value
        p.CurrentExpandCollapseState=2
        self.assertEqual(adapter._capabilities(e,Mock(),"group",True)[0],())
        p.CurrentExpandCollapseState=0
        self.assertEqual(adapter._capabilities(e,Mock(),"group",True)[0],("expand","collapse"))


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_AGENT_NATIVE")=="1",
                     "Actual Windows benign app navigation requires explicit opt-in.")
class NativeNavigation(unittest.TestCase):
    def test_foreground_selected_app_real_pattern(self):
        # No launch, focus or user-document mutation. Opt-in operator supplies
        # ordinary foreground app with explicitly reviewed synthetic view.
        windows=[w for w in adapter.list_agent_windows() if
                 w.hwnd==adapter.native._Foreground() and adapter._navigation_app(w)]
        if len(windows)!=1:
            self.skipTest("No verified benign foreground app available.")
        target=adapter.AgentNativeTarget(windows[0])
        try:
            before=target.observe()
            candidate=next((c for c in before.controls if "expand" in c.capabilities and c.expanded is False),None)
            if candidate is None:
                self.skipTest("Selected native app exposes no verified collapsed control.")
            target.execute(NextAction("expand",candidate.id,expected="expanded"),before,threading.Event())
            after=target.observe()
            actual=next((c for c in after.controls if c.id==candidate.id),None)
            self.assertIsNotNone(actual)
            self.assertIs(actual.expanded, True)
        finally:
            target.close()


class LiteralBoundary(unittest.TestCase):
    def setUp(self):
        import time
        from skydive_assist.desktop_broker import DesktopIdentity, DesktopFrame, DesktopAffordance
        self.Frame, self.Affordance = DesktopFrame, DesktopAffordance
        self.descriptor=adapter.native.DesktopWindow("notepad",1,2,3,r"C:\Windows\Notepad.exe","Notepad","package")
        self.native_id=DesktopIdentity("notepad",1,2,3,self.descriptor.executable,"a"*32)
        self.target=Mock(identity=self.native_id,_tab_id=(1,2,3))
        self.target.capture.side_effect=lambda: self.Frame(
            self.native_id,"a"*32,time.monotonic(),"b"*64,b"synthetic",10,10,
            (self.Affordance("notepad_edit",(1,1,9,9),self.text),),False,self.text)
        self.text=""
        self.patches=[patch.object(adapter,"list_literal_windows",return_value=(self.descriptor,)),
                      patch.object(adapter.native,"DesktopTarget",return_value=self.target),
                      patch.object(adapter.native,"_prove_new_notepad_blank",return_value=self.descriptor)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.wrapper=adapter.LiteralEditTarget(self.descriptor)

    def test_exact_literal_guard_and_readback_only(self):
        from hashlib import sha256
        before=self.wrapper.observe()
        self.assertEqual(before.controls[0].text_length,0)
        cid=before.controls[0].id
        event=threading.Event()
        with self.assertRaises(Rejected):
            self.wrapper.execute_literal(NextAction("edit",cid,expected="literal_verified",text="model text"),before,"approved",event)
        self.target.execute.assert_not_called()
        self.wrapper.execute_literal(NextAction("edit",cid,expected="literal_verified"),before,"approved",event)
        self.assertEqual(self.target.execute.call_args.args[0].text,"approved")
        self.text="approved"
        after=self.wrapper.observe()
        self.assertEqual(after.controls[0].id,cid)
        self.assertEqual(after.controls[0].capabilities,())
        self.assertEqual(after.controls[0].text_sha256,sha256(b"approved").hexdigest())
        self.assertEqual(after.controls[0].text_length,8)
        with self.assertRaises(Rejected):
            self.wrapper.execute_literal(NextAction("edit",cid,expected="literal_verified"),after,"different",event)
        self.assertEqual(self.target.execute.call_count,1)

    def test_nonblank_rejected_without_dispatch(self):
        self.text="unexpected"
        with self.assertRaises(Rejected):
            self.wrapper.observe()
        self.target.execute.assert_not_called()


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_AGENT_LITERAL")=="1",
                     "Actual fresh blank Notepad literal edit requires operator opt-in.")
class NativeLiteral(unittest.TestCase):
    def test_actual_selected_blank_notepad(self):
        from hashlib import sha256
        windows=[w for w in adapter.list_literal_windows() if w.hwnd==adapter.native._Foreground()]
        if len(windows)!=1:
            self.skipTest("No verified foreground modern Notepad candidate.")
        wrapper=adapter.LiteralEditTarget(windows[0])
        try:
            before=wrapper.observe()
            literal="Synthetic verified literal navigation test."
            cid=before.controls[0].id
            wrapper.execute_literal(NextAction("edit",cid,expected="literal_verified"),before,literal,threading.Event())
            after=wrapper.observe()
            self.assertEqual(after.controls[0].text_sha256,sha256(literal.encode()).hexdigest())
            self.assertEqual(after.controls[0].text_length,len(literal))
        finally:
            wrapper.close()
