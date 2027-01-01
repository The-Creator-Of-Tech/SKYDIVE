"""Synthetic boundary checks only; optional actual Windows app navigation."""
import os
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, PropertyMock, patch

from skydive_assist import agent_native as adapter
from skydive_assist.agent_session import AgentControl, NextAction, Observation
from skydive_assist.semantic_window import SemanticWindow
from skydive_assist.session import Rejected

CID = "ui-" + "a" * 24


class NativeBoundary(unittest.TestCase):
    def test_known_classic_paint_navigation_labels_only(self):
        paint=SemanticWindow(1,2,3,r"C:\Windows\System32\mspaint.exe","X")
        notepad=SemanticWindow(1,2,3,r"C:\Windows\System32\notepad.exe","X")
        impostor=SemanticWindow(1,2,3,r"C:\Temp\mspaint.exe","X")
        parent=Mock(CurrentControlType=50018,CurrentProcessId=2,CurrentIsPassword=False,CurrentIsOffscreen=False,CurrentIsEnabled=True)
        item=Mock(CurrentControlType=50019,CurrentProcessId=2,CurrentIsPassword=False,CurrentIsOffscreen=False,CurrentIsEnabled=True)
        getter=PropertyMock(return_value="Home")
        type(item).CurrentName=getter
        walker=Mock();walker.GetParentElement.return_value=parent
        with patch.object(adapter.sem.checks,"_system_directory",return_value=r"C:\Windows\System32"):
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"Home")
            getter.return_value="View"
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"View")
            getter.return_value="private-document.txt"
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            for value in ("view","View\n"," Home","https://private.example","Home\u200b"):
                getter.return_value=value
                self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            getter.reset_mock();getter.return_value="Home"
            for identity,known in ((notepad,True),(impostor,True),(paint,False)):
                self.assertEqual(adapter._navigation_label(item,50019,identity,walker,known),"")
            item.CurrentIsOffscreen=True
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            item.CurrentIsOffscreen=False;item.CurrentProcessId=999
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            item.CurrentProcessId=2;parent.CurrentIsPassword=True
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            parent.CurrentIsPassword=False;parent.CurrentControlType=50033
            self.assertEqual(adapter._navigation_label(item,50019,paint,walker,True),"")
            getter.assert_not_called()

    def test_unknown_installed_app_has_no_mutation(self):
        with patch.object(adapter.sem.checks, "_system_directory", return_value=r"C:\Windows\System32"):
            self.assertFalse(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Program Files\Vendor\mspaint.exe","X")))
            self.assertTrue(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Windows\System32\mspaint.exe","X")))
            self.assertFalse(adapter._navigation_app(SemanticWindow(1,2,3,r"C:\Program Files\App\app.exe","X")))
        element=Mock()
        self.assertEqual(adapter._capabilities(element, Mock(), "tab-item", False), ((),None,None,None,None,None,None,{}))
        element.GetCurrentPattern.assert_not_called()

    def test_unknown_ordinary_opt_in_requires_strict_review_and_structural_only(self):
        identity=SemanticWindow(1,2,3,r"C:\Program Files\App\app.exe","X")
        def construct(obj, descriptor):
            obj.identity=descriptor
            obj._closed=False
        with patch.object(adapter.sem.SemanticWindowTarget,"__init__",autospec=True,side_effect=construct),patch.object(
                adapter,"_navigation_app",return_value=False):
            self.assertFalse(adapter.AgentNativeTarget(identity).requires_action_review)
            chosen=adapter.AgentNativeTarget(identity,reviewed_navigation=True)
            self.assertTrue(chosen.requires_action_review)
            with self.assertRaises(AttributeError):
                chosen.requires_action_review=False
            with self.assertRaises(Rejected):
                adapter.AgentNativeTarget(identity,reviewed_navigation="yes")
        checkbox=Mock(CurrentIsKeyboardFocusable=True,CurrentHasKeyboardFocus=False)
        checkbox.GetCurrentPropertyValue.return_value=True
        self.assertEqual(adapter._capabilities(checkbox,Mock(),"checkbox",True,structural_only=True)[0],())
        radio=Mock(CurrentIsKeyboardFocusable=True,CurrentHasKeyboardFocus=False)
        radio.GetCurrentPropertyValue.return_value=True
        self.assertEqual(adapter._capabilities(radio,Mock(),"radio-button",True,structural_only=True)[0],())
        tab=Mock(CurrentIsKeyboardFocusable=True,CurrentHasKeyboardFocus=False)
        tab.GetCurrentPropertyValue.return_value=True
        tab.GetCurrentPattern.return_value.QueryInterface.return_value.CurrentIsSelected=False
        self.assertEqual(adapter._capabilities(tab,Mock(),"tab-item",True,structural_only=True)[0],("select","focus"))


    def test_reviewed_unknown_named_options_use_only_semantic_state_patterns(self):
        identity=SemanticWindow(1,2,3,r"C:\Program Files\App\app.exe","X")
        def construct(obj,descriptor):obj.identity=descriptor;obj._closed=False
        with patch.object(adapter.sem.SemanticWindowTarget,"__init__",autospec=True,side_effect=construct),patch.object(
                adapter,"_navigation_app",return_value=False):
            chosen=adapter.AgentNativeTarget(identity,reviewed_navigation=True,reviewed_stateful=True)
            self.assertTrue(chosen.requires_action_review)
            self.assertTrue(chosen.reviewed_stateful)
            with self.assertRaises(Rejected):
                adapter.AgentNativeTarget(identity,reviewed_stateful=True)
        element=Mock()
        element.GetCurrentPropertyValue.return_value=True
        pattern=element.GetCurrentPattern.return_value.QueryInterface.return_value
        pattern.CurrentToggleState=0
        pattern.CurrentIsSelected=False
        caps=adapter._capabilities(element,Mock(),"checkbox",True,structural_only=True,reviewed_stateful=True,label="Show grid")[0]
        self.assertEqual(caps,("toggle",))
        caps=adapter._capabilities(element,Mock(),"radio-button",True,structural_only=True,reviewed_stateful=True,label="Compact view")[0]
        self.assertEqual(caps,("select",))
        for role,label in (("checkbox",""),("checkbox","Delete original files"),("checkbox","Enable remote sync"),
                           ("checkbox","Save password"),("radio-button","Payment"),
                           ("list-item","Local file"),("button","Show grid"),("checkbox","भुगतान")):
            with self.subTest(role=role,label=label):
                element.GetCurrentPattern.reset_mock()
                self.assertEqual(adapter._capabilities(element,Mock(),role,True,structural_only=True,
                    reviewed_stateful=True,label=label)[0],())
                element.GetCurrentPattern.assert_not_called()

    def test_explicit_unknown_stateful_toggle_reaches_native_dispatch(self):
        identity=SemanticWindow(1,2,3,r"C:\Program Files\App\app.exe","X")
        frame=Observation(identity,"a"*32,time.monotonic(),"b"*64,b"",100,100,(
            AgentControl(CID,"checkbox","Show grid",(0,0,20,20),("toggle",),toggled=False),))
        action=NextAction("toggle",CID,expected="toggled")
        def construct(obj,descriptor):obj.identity=descriptor;obj._closed=False
        with patch.object(adapter.sem.SemanticWindowTarget,"__init__",autospec=True,side_effect=construct),patch.object(
                adapter,"_navigation_app",return_value=False):
            for settings in ({},{"reviewed_navigation":True}):
                target=adapter.AgentNativeTarget(identity,**settings)
                target._last=frame
                with patch.object(adapter.native,"_run_uia") as worker, self.assertRaises(Rejected):
                    target.execute(action,frame,threading.Event())
                worker.assert_not_called()
            target=adapter.AgentNativeTarget(identity,reviewed_navigation=True,reviewed_stateful=True)
            target._last=frame
            with patch.object(adapter.native,"_run_uia") as worker,patch.object(target,"_foreground",return_value=1):
                target.execute(action,frame,threading.Event())
                worker.assert_called_once()
            self.assertIsNone(target._last)
            target._last=frame
            cancel=threading.Event();cancel.set()
            with patch.object(adapter.native,"_run_uia") as worker,self.assertRaises(Rejected):
                target.execute(action,frame,cancel)
            worker.assert_not_called()

    def test_menu_combo_expandcollapse_not_invoke_or_selection(self):
        for role in ("combobox","menu-item"):
            e=Mock(CurrentIsKeyboardFocusable=False)
            e.GetCurrentPropertyValue.return_value=True
            p=e.GetCurrentPattern.return_value.QueryInterface.return_value
            p.CurrentExpandCollapseState=0
            caps,expanded,*_,patterns=adapter._capabilities(e,Mock(),role,True,structural_only=True)
            self.assertEqual(caps,("expand","collapse"))
            self.assertIs(expanded,False)
            c=AgentControl(CID,role,"",(1,1,100,100),caps,expanded=False)
            adapter._perform(NextAction("expand",CID,expected="expanded"),c,patterns,lambda:None)
            p.Expand.assert_called_once()
            p.Invoke.assert_not_called()
            p.CurrentExpandCollapseState=1
            with self.assertRaises(Rejected):
                adapter._perform(NextAction("expand",CID,expected="expanded"),c,patterns,lambda:None)
            p.CurrentExpandCollapseState=3
            self.assertEqual(adapter._capabilities(e,Mock(),role,True,structural_only=True)[0],())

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
        p=SimpleNamespace(CurrentVerticallyScrollable=True,CurrentVerticalScrollPercent=30.0,
                          CurrentHorizontallyScrollable=True,CurrentHorizontalScrollPercent=40.0,Scroll=Mock())
        c=AgentControl(CID,"pane","",(1,1,100,100),("scroll",),scroll_vertical=30.0)
        adapter._perform(NextAction("scroll",CID,"down",1,"scroll_changed"),c,{"scroll":p},lambda:None)
        p.Scroll.assert_called_once_with(2,4)
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("scroll",CID,"down",2,"scroll_changed"),c,{"scroll":p},lambda:None)
        p.CurrentVerticalScrollPercent=31.0
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("scroll",CID,"down",1,"scroll_changed"),c,{"scroll":p},lambda:None)
        self.assertEqual(p.Scroll.call_count,1)
        horizontal=AgentControl(CID,"pane","",(1,1,100,100),("scroll",),scroll_horizontal=40.0)
        adapter._perform(NextAction("scroll",CID,"right",1,"scroll_changed"),horizontal,{"scroll":p},lambda:None)
        p.Scroll.assert_called_with(4,2)
        p.CurrentHorizontalScrollPercent=41.0
        with self.assertRaises(Rejected):adapter._perform(NextAction("scroll",CID,"right",1,"scroll_changed"),horizontal,{"scroll":p},lambda:None)
        self.assertEqual(p.Scroll.call_count,2)

    def test_scroll_exact_com_properties_no_scroll_and_unsupported_fail_closed(self):
        pattern=SimpleNamespace(CurrentVerticallyScrollable=True,CurrentVerticalScrollPercent=25.,
                                CurrentHorizontallyScrollable=False)
        self.assertEqual(adapter._percent(pattern,"Vertical"),25.)
        self.assertIsNone(adapter._percent(pattern,"Horizontal"))
        pattern.CurrentHorizontallyScrollable=True;pattern.CurrentHorizontalScrollPercent=75.
        self.assertEqual(adapter._percent(pattern,"Horizontal"),75.)
        for invalid in (None,float("nan"),float("inf"),True,-1.,101.,"50"):
            pattern.CurrentHorizontalScrollPercent=invalid
            with self.assertRaises(Rejected):adapter._percent(pattern,"Horizontal")
        with self.assertRaises(Rejected):adapter._percent(SimpleNamespace(CurrentVerticalScrollable=True,CurrentVerticalScrollPercent=50.),"Vertical")
        with self.assertRaises(Rejected):adapter._percent(pattern,"Diagonal")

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

    def test_focus_and_toggle_exact_control_readback_preconditions(self):
        elem=Mock(CurrentIsKeyboardFocusable=True, CurrentHasKeyboardFocus=False)
        c=AgentControl(CID,"checkbox","", (1,1,100,100),("focus","toggle"),focused=False,toggled=False)
        adapter._perform(NextAction("focus", CID, expected="focused"),c,{"focus":elem},lambda:None)
        elem.SetFocus.assert_called_once_with()
        elem.CurrentHasKeyboardFocus=True
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("focus",CID,expected="focused"),c,{"focus":elem},lambda:None)
        elem.SetFocus.assert_called_once_with()
        p=Mock(CurrentToggleState=0)
        adapter._perform(NextAction("toggle",CID,expected="toggled"),c,{"toggle":p},lambda:None)
        p.Toggle.assert_called_once_with()
        for state in (1,2,-1):
            p.CurrentToggleState=state
            with self.assertRaises(Rejected):
                adapter._perform(NextAction("toggle",CID,expected="toggled"),c,{"toggle":p},lambda:None)
        p.Toggle.assert_called_once_with()
        p.CurrentToggleState=0
        def cancelled(): raise Rejected("Stop")
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("toggle",CID,expected="toggled"),c,{"toggle":p},cancelled)
        p.Toggle.assert_called_once_with()

    def test_checkbox_discovery_rejects_indeterminate_and_unknown(self):
        e=Mock(CurrentIsKeyboardFocusable=True, CurrentHasKeyboardFocus=False)
        e.GetCurrentPropertyValue.return_value=True
        p=e.GetCurrentPattern.return_value.QueryInterface.return_value
        p.CurrentToggleState=0
        result=adapter._capabilities(e,Mock(),"checkbox",True)
        self.assertEqual(result[0],("focus","toggle"))
        self.assertIs(result[5],False)
        self.assertIs(result[6],False)
        p.CurrentToggleState=2
        self.assertEqual(adapter._capabilities(e,Mock(),"checkbox",True)[0],("focus",))
        self.assertEqual(adapter._capabilities(e,Mock(),"checkbox",False)[0],())

    def test_selectionitem_reusable_for_radio_and_list(self):
        for role in ("radio-button","list-item","tab-item"):
            e=Mock(CurrentIsKeyboardFocusable=False)
            e.GetCurrentPropertyValue.return_value=True
            p=e.GetCurrentPattern.return_value.QueryInterface.return_value
            p.CurrentIsSelected=False
            caps,_,selected,_,_,_,_,patterns=adapter._capabilities(e,Mock(),role,True)
            self.assertEqual(caps,("select",))
            c=AgentControl(CID,role,"",(1,1,100,100),caps,selected=selected)
            adapter._perform(NextAction("select",CID,expected="selected"),c,patterns,lambda:None)
            p.Select.assert_called_once_with()

    def test_pointer_center_exact_target_single_move_and_cancel(self):
        c=AgentControl(CID,"checkbox","",(10,20,30,40),("move",),pointer_here=False)
        geometry=(-200,-100,300,200)
        desk=(-400,-200,1200,800)
        self.assertEqual(adapter._control_center(c.bounds,geometry),(-181,-71))
        with patch.object(adapter,"_cursor_position",return_value=(0,0)), patch.object(
                adapter,"_virtual_desktop",return_value=desk), patch.object(
                adapter.native,"_modifiers_released"), patch.object(
                adapter,"_control_hit") as hit, patch.object(adapter,"_insert_move") as insert:
            guard=Mock()
            elem=Mock()
            adapter._move_control(None,None,elem,c,11,12,geometry,guard)
            self.assertEqual(hit.call_count,2)
            hit.assert_called_with(None,None,elem,11,12,(-181,-71))
            dx,dy=adapter.native._absolute_point(-181,-71,desk)
            insert.assert_called_once_with(dx,dy)
            guard.side_effect=Rejected("Stop")
            with self.assertRaises(Rejected):
                adapter._move_control(None,None,elem,c,11,12,geometry,guard)
            insert.assert_called_once_with(dx,dy)
            guard.side_effect=None
            hit.side_effect=Rejected("Covered")
            with self.assertRaises(Rejected):
                adapter._move_control(None,None,elem,c,11,12,geometry,guard)
            insert.assert_called_once_with(dx,dy)
        runner=Mock()
        adapter._perform(NextAction("move",CID,expected="pointer_here"),c,{"move":runner},lambda:None)
        runner.assert_called_once()

    def test_cursor_center_requires_exact_ui_hit_for_postcondition(self):
        bounds=(10,20,30,40)
        geometry=(100,200,300,200)
        with patch.object(adapter,"_control_hit") as hit:
            self.assertFalse(adapter._pointer_here(None,None,None,1,2,bounds,geometry,(0,0)))
            hit.assert_called_once()
            self.assertTrue(adapter._pointer_here(None,None,None,1,2,bounds,geometry,(119,229)))
            self.assertEqual(hit.call_count,2)
            hit.side_effect=Rejected("Covered")
            self.assertIsNone(adapter._pointer_here(None,None,None,1,2,bounds,geometry,(119,229)))
            self.assertIsNone(adapter._pointer_here(None,None,None,1,2,bounds,geometry,(0,0)))

    def test_click_rechecks_real_state_after_hover_and_cancel(self):
        control=AgentControl(CID,"checkbox","",(10,20,30,40),("click",),
                             toggled=False,pointer_here=False)
        geometry=(100,200,300,200); center=(119,229)
        p=Mock(CurrentToggleState=0); elem=Mock()
        with patch.object(adapter,"_cursor_position",side_effect=[(0,0),center,center,center]), patch.object(
                adapter,"_control_hit") as hit, patch.object(adapter,"_move_control") as move, patch.object(
                adapter.native,"_modifiers_released"), patch.object(adapter,"_insert_left_click") as insert:
            adapter._click_control(None,None,elem,control,p,1,2,geometry,lambda:None)
            move.assert_called_once()
            self.assertEqual(hit.call_count,3)
            insert.assert_called_once()
        p.CurrentToggleState=0
        def hover(*_):p.CurrentToggleState=1
        with patch.object(adapter,"_cursor_position",side_effect=[(0,0),center]), patch.object(
                adapter,"_control_hit"), patch.object(adapter,"_move_control",side_effect=hover), patch.object(
                adapter.native,"_modifiers_released"), patch.object(adapter,"_insert_left_click") as insert:
            with self.assertRaises(Rejected):
                adapter._click_control(None,None,elem,control,p,1,2,geometry,lambda:None)
            insert.assert_not_called()
        p.CurrentToggleState=0
        with patch.object(adapter,"_cursor_position",return_value=center), patch.object(adapter,"_control_hit"), patch.object(
                adapter.native,"_modifiers_released"), patch.object(adapter,"_insert_left_click") as insert:
            def stop(): raise Rejected("Stop")
            with self.assertRaises(Rejected):
                adapter._click_control(None,None,elem,control,p,1,2,geometry,stop)
            insert.assert_not_called()
        runner=Mock()
        adapter._perform(NextAction("click",CID,expected="clicked_verified"),control,{"click":runner},lambda:None)
        runner.assert_called_once()
        arbitrary=AgentControl(CID,"button","",(10,20,30,40),("click",),pointer_here=False)
        with self.assertRaises(Rejected):
            adapter._perform(NextAction("click",CID,expected="clicked_verified"),arbitrary,{"click":runner},lambda:None)
        runner.assert_called_once()

    def test_partial_left_click_releases_only_inserted_down_no_retry(self):
        import ctypes as C
        class TestEvent(C.Structure):
            _fields_=[("flags",C.c_int)]
        with patch.object(adapter.native,"_Input",TestEvent,create=True),patch.object(
                adapter.native,"_mouse",side_effect=TestEvent) as mouse,patch.object(
                adapter.native,"_SendInput",side_effect=[1,1],create=True) as send:
            with self.assertRaisesRegex(Rejected,"part of the scoped click"):
                adapter._insert_left_click()
            self.assertEqual(send.call_count,2)
            first,second=send.call_args_list
            self.assertEqual(first.args[0],2)
            self.assertEqual([event.flags for event in first.args[1]],[2,4])
            self.assertEqual(second.args[0],1)
            self.assertEqual([event.flags for event in second.args[1]],[4])
            self.assertEqual([call.args[0] for call in mouse.call_args_list],[2,4,4])

    def test_actual_pattern_availability_and_partial_states(self):
        e=Mock(CurrentIsKeyboardFocusable=False)
        e.GetCurrentPropertyValue.return_value=True
        p=e.GetCurrentPattern.return_value.QueryInterface.return_value
        p.CurrentExpandCollapseState=2
        self.assertEqual(adapter._capabilities(e,Mock(),"group",True)[0],())
        p.CurrentExpandCollapseState=0
        self.assertEqual(adapter._capabilities(e,Mock(),"group",True)[0],("expand","collapse"))


@unittest.skipUnless(sys.platform=="win32", "Actual owned Win32/UIA primitive test")
class OwnedNativePatternPrimitiveTests(unittest.TestCase):
    def test_real_owned_checkbox_focus_toggle_click_and_readback(self):
        """Actual UIA on a fresh test-owned HWND, NOT external app acceptance.

        This does not alter product identity/token guards or call the product
        AgentNativeTarget with an ineligible process. Direct primitive testing
        is deliberately limited to a local test fixture we create and own.
        """
        import ctypes as C
        from ctypes import wintypes as W
        import secrets
        from skydive_assist import native_popup as popup, win32 as win
        win.set_dpi_awareness()
        ready,stop=threading.Event(),threading.Event()
        results={}
        @win.WNDPROC
        def proc(hwnd,msg,wp,lp):
            if msg==0x0010:
                stop.set()
                return 0
            return popup._DefProc(hwnd,msg,wp,lp)
        name="AeroOwnedActionPrimitiveTest_"+secrets.token_hex(8)
        def run():
            instance=popup._GetModuleHandle(None)
            klass=popup._WNDCLASS(0,proc,0,0,instance,None,None,None,None,name)
            window=None
            registered=False
            setup_stage="REGISTER"
            try:
                if not instance or not popup._RegisterClass(C.byref(klass)):
                    raise RuntimeError("REGISTER")
                registered=True
                setup_stage="CREATE-ROOT"
                window=popup._CreateWindow(0,name,"Aero owned native primitive",0x10CF0000,
                                            80,80,420,360,None,None,instance,None)
                if not window:
                    raise RuntimeError("CREATE-ROOT")
                setup_stage="CREATE-CONTROLS"
                checkbox=popup._CreateWindow(0,"BUTTON","Synthetic checkbox",0x50010003,
                                               24,30,200,34,window,win.HANDLE(42),instance,None)
                other=popup._CreateWindow(0,"BUTTON","Synthetic focus origin",0x50010000,
                                            24,88,200,34,window,win.HANDLE(43),instance,None)
                combo=popup._CreateWindow(0,"COMBOBOX","",0x50210003,
                                            24,140,200,135,window,win.HANDLE(44),instance,None)
                if not checkbox or not other or not combo:
                    raise RuntimeError("CREATE-CONTROLS")
                for option in ("Synthetic One","Synthetic Two"):
                    value=C.create_unicode_buffer(option)
                    if win.send(combo,0x0143,0,C.cast(value,C.c_void_p).value)<0:
                        raise RuntimeError("COMBO-ADD-ITEM")
                win.send(combo,0x014E,0) # CB_SETCURSEL

                # Legitimate TEST-owned GUI setup only. No product foreground
                # spoof or external application manipulation.
                setup_stage="FOCUS"
                popup._ShowWindow(window,5)
                foreground=win.bind(win.u,"SetForegroundWindow",W.BOOL,win.HWND)
                setfocus=win.bind(win.u,"SetFocus",win.HWND,win.HWND)
                foreground(window)
                setfocus(other)
                popup._UpdateWindow(window)
                results.update(window=window,checkbox=checkbox,other=other,combo=combo)
                ready.set()
                setup_stage="PUMP"
                msg=popup._MSG()
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg),None,0,0,1):
                            break
                        popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except BaseException as exc:
                results["error"]="NATIVE-FIXTURE-"+setup_stage+" ("+type(exc).__name__+")"
            finally:
                ready.set()
                if window:
                    popup._ShowWindow(window,0)
                    popup._DestroyWindow(window)
                if registered:
                    popup._UnregisterClass(name,instance)
        thread=threading.Thread(target=run,daemon=True)
        thread.start()
        def close():
            stop.set()
            thread.join(1.5)
        self.addCleanup(close)
        self.assertTrue(ready.wait(3.0),"Owned native window setup timed out")
        self.assertNotIn("error",results,results.get("error"))
        hwnd,child,other,combo=(results[k] for k in ("window","checkbox","other","combo"))
        self.assertTrue(win.IsWindow(hwnd) and win.IsWindow(child))
        self.assertEqual(win.owner(hwnd),os.getpid())
        self.assertEqual(win.owner(child),os.getpid())
        self.assertEqual(win.GetAncestor(child,2),hwnd)
        self.assertEqual(win.GetForegroundWindow(),hwnd,
                         "Actual test-owned root never became foreground")
        self.assertEqual(win.send(child,0x00F0),0)  # BM_GETCHECK native readback

        class GUIThreadInfo(C.Structure):
            _fields_=[("size",W.DWORD),("flags",W.DWORD),("active",win.HWND),
                      ("focus",win.HWND),("capture",win.HWND),("menu",win.HWND),
                      ("move",win.HWND),("caret",win.HWND),("rect",W.RECT)]
        getgui=win.bind(win.u,"GetGUIThreadInfo",W.BOOL,W.DWORD,C.POINTER(GUIThreadInfo))
        pid=W.DWORD()
        tid=win.GetPid(hwnd,C.byref(pid))
        self.assertTrue(tid)
        self.assertEqual(pid.value,os.getpid())
        def real_focus():
            data=GUIThreadInfo()
            data.size=C.sizeof(data)
            if not getgui(tid,C.byref(data)):
                raise Rejected("Owned fixture keyboard focus could not be read.")
            return data.focus
        self.assertEqual(real_focus(),other)

        stage=["UIA-SETUP"]
        def work(uia,module,cancelled):
            try:
                return exercise(uia,module,cancelled)
            except Rejected:
                raise
            except Exception as exc:
                # Test-only exception class; preserve failure and fixed stage
                # without disclosing native COM payloads.
                raise Rejected("OWNED-FIXTURE-"+stage[0]+" ("+type(exc).__name__+")") from None
        def exercise(uia,module,cancelled):
            elem=uia.ElementFromHandle(child)
            runtime=adapter.native._runtime(elem)
            geometry=adapter.native._geometry(hwnd)
            bounds=adapter.native._bounds(elem,geometry)
            def guard():
                if (cancelled() or stop.is_set() or not win.IsWindow(child)
                        or win.owner(child)!=os.getpid() or win.GetAncestor(child,2)!=hwnd
                        or win.GetForegroundWindow()!=hwnd or elem.CurrentNativeWindowHandle!=child
                        or adapter.native._geometry(hwnd)!=geometry or adapter.native._bounds(elem,geometry)!=bounds
                        or elem.CurrentProcessId!=os.getpid()
                        or adapter.native._runtime(elem)!=runtime
                        or adapter.sem._uia_bool(elem.CurrentIsPassword)
                        or not adapter.sem._uia_bool(elem.CurrentIsEnabled)):
                    raise Rejected("Owned fixture exact native scope changed.")
            guard()
            self.assertEqual(elem.CurrentControlType,50002)
            caps,_,_,_,_,focused,toggled,patterns=adapter._capabilities(elem,module,"checkbox",True)
            self.assertIn("focus",caps)
            self.assertIn("toggle",caps)
            self.assertIs(focused,False)
            self.assertIs(toggled,False)
            control=AgentControl(CID,"checkbox","",bounds,caps,focused=focused,toggled=toggled)
            stage[0]="FOCUS"
            adapter._perform(NextAction("focus",CID,expected="focused"),control,patterns,guard)
            guard()
            self.assertIs(adapter.sem._uia_bool(elem.CurrentHasKeyboardFocus),True)
            self.assertEqual(adapter.native._runtime(uia.GetFocusedElement()),runtime)
            self.assertEqual(real_focus(),child)
            stage[0]="TOGGLE"
            # Exercise the new unfamiliar-app reviewed capability path on
            # the actual test-owned checkbox; no raw click or app identity bypass.
            ucaps,_,_,_,_,_,ustate,upatterns=adapter._capabilities(
                elem,module,"checkbox",True,structural_only=True,reviewed_stateful=True,label=elem.CurrentName)
            self.assertEqual(ucaps,("toggle",))
            self.assertIs(ustate,False)
            reviewed_control=AgentControl(CID,"checkbox",elem.CurrentName,bounds,ucaps,toggled=ustate)
            adapter._perform(NextAction("toggle",CID,expected="toggled"),reviewed_control,upatterns,guard)
            guard()
            self.assertEqual(patterns["toggle"].CurrentToggleState,1)
            self.assertEqual(win.send(child,0x00F0),1)  # independent actual Win32 checkbox state
            # Actual scoped left-click on the same OWNED checkbox; prove
            # native pointer hit/position and real checkbox change back to
            # Off. This tests the Win32 input primitive, not an external
            # modeled task or any relaxed product identity/token guard.
            stage[0]="CLICK-POINT"
            # Assert exact hit explicitly so failures retain the fixed
            # native diagnostic instead of capability discovery's None.
            adapter._control_hit(uia,module,elem,hwnd,os.getpid(),adapter._control_center(bounds,geometry))
            pointer=adapter._pointer_here(uia,module,elem,hwnd,os.getpid(),bounds,geometry,
                                          adapter._cursor_position())
            if type(pointer) is not bool:
                raise Rejected("OWNED-CLICK-POINT: Exact current hit could not be verified.")
            stage[0]="CLICK-DISPATCH"
            clicked=AgentControl(CID,"checkbox","",bounds,("click",),toggled=True,pointer_here=pointer)
            adapter._perform(NextAction("click",CID,expected="clicked_verified"),clicked,
                             {"click":lambda final_guard:adapter._click_control(
                                 uia,module,elem,clicked,patterns["toggle"],hwnd,os.getpid(),geometry,final_guard)},guard)
            guard()
            stage[0]="CLICK-READBACK"
            deadline=time.monotonic()+.75
            while win.send(child,0x00F0)!=0:
                guard()
                if time.monotonic()>=deadline:
                    raise Rejected("OWNED-CLICK-READBACK: Native checkbox did not change.")
                time.sleep(.015)
            self.assertEqual(patterns["toggle"].CurrentToggleState,0)
            stage[0]="CLICK-HIT"
            self.assertTrue(adapter._pointer_here(uia,module,elem,hwnd,os.getpid(),bounds,geometry,
                                                 adapter._cursor_position()))
            # Independent true Win32 CB_GETDROPPEDSTATE readback of the
            # actual UIA ExpandCollapsePattern on a separate owned control.
            # No generic Invoke, input injection or selecting combo contents.
            stage[0]="COMBO-NATIVE"
            combo_elem=uia.ElementFromHandle(combo)
            combo_runtime=adapter.native._runtime(combo_elem)
            def combo_guard():
                if (cancelled() or stop.is_set() or not win.IsWindow(combo)
                        or win.owner(combo)!=os.getpid() or win.GetAncestor(combo,2)!=hwnd
                        or win.GetForegroundWindow()!=hwnd
                        or combo_elem.CurrentNativeWindowHandle!=combo
                        or combo_elem.CurrentProcessId!=os.getpid()
                        or adapter.native._runtime(combo_elem)!=combo_runtime
                        or adapter.sem._uia_bool(combo_elem.CurrentIsPassword)
                        or not adapter.sem._uia_bool(combo_elem.CurrentIsEnabled)):
                    raise Rejected("Owned combo exact native scope changed.")
            combo_guard()
            self.assertEqual(combo_elem.CurrentControlType,50003)
            self.assertEqual(win.send(combo,0x0157),0) # CB_GETDROPPEDSTATE
            ccaps,cexp,*_,cpatterns=adapter._capabilities(combo_elem,module,"combobox",True,structural_only=True)
            self.assertEqual(ccaps,("expand","collapse"))
            self.assertIs(cexp,False)
            combo_control=AgentControl(CID,"combobox","",adapter.native._bounds(combo_elem,geometry),ccaps,expanded=False)
            adapter._perform(NextAction("expand",CID,expected="expanded"),combo_control,cpatterns,combo_guard)
            self.assertEqual(win.send(combo,0x0157),1)
            stage[0]="COMBO-COLLAPSE"
            ccaps,cexp,*_,cpatterns=adapter._capabilities(combo_elem,module,"combobox",True,structural_only=True)
            self.assertIs(cexp,True)
            combo_control=AgentControl(CID,"combobox","",adapter.native._bounds(combo_elem,geometry),ccaps,expanded=True)
            adapter._perform(NextAction("collapse",CID,expected="collapsed"),combo_control,cpatterns,combo_guard)
            self.assertEqual(win.send(combo,0x0157),0)
            self.assertEqual(win.send(combo,0x0147),0) # selection was not changed
            return True
        try:
            self.assertIs(adapter.native._run_uia(work),True)
        except Rejected as exc:
            self.fail("Actual owned test primitive stage "+stage[0]+": "+str(exc))
        close()
        self.assertFalse(thread.is_alive(),"Owned fixture worker did not stop")
        self.assertFalse(win.IsWindow(hwnd),"Owned fixture HWND was not destroyed")


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_OWNED_SCROLL")=="1",
                     "Opt-in actual test-owned Win32 LISTBOX UIA ScrollPattern and independent scroll readback.")
class OwnedNativeScrollTests(unittest.TestCase):
    def test_actual_owned_scroll_both_axes(self):
        # A fresh standard Win32 listbox with synthetic entries and both
        # scrollbars. No external app/document, copied private data, or
        # relaxed product identity/token guard. Once opted in, no skip.
        import ctypes as C
        from ctypes import wintypes as W
        import secrets
        from skydive_assist import native_popup as popup,win32 as win
        win.set_dpi_awareness()
        ready=threading.Event();stop=threading.Event();data={}
        name="AeroOwnedScrollPrimitive_"+secrets.token_hex(8)
        @win.WNDPROC
        def wndproc(hwnd,msg,wp,lp):
            if msg==0x0010:stop.set();return 0
            return popup._DefProc(hwnd,msg,wp,lp)
        def worker():
            instance=popup._GetModuleHandle(None);window=None;registered=False
            try:
                klass=popup._WNDCLASS(0,wndproc,0,0,instance,None,None,None,None,name)
                if not instance or not popup._RegisterClass(C.byref(klass)):raise RuntimeError("register")
                registered=True
                window=popup._CreateWindow(0,name,"Aero owned scroll fixture",0x10CF0000,80,80,420,300,None,None,instance,None)
                if not window:raise RuntimeError("window")
                # WS_CHILD|VISIBLE|VSCROLL|HSCROLL|TABSTOP|LBS_NOTIFY.
                box=popup._CreateWindow(0,"LISTBOX","",0x50310001,24,24,300,180,window,win.HANDLE(44),instance,None)
                if not box:raise RuntimeError("listbox")
                for i in range(80):
                    label=C.create_unicode_buffer(f"Synthetic row {i:03d} "+"abcdefghij"*15)
                    result=win.send(box,0x0180,0,C.cast(label,C.c_void_p).value)  # LB_ADDSTRING
                    if result!=i:raise RuntimeError("add fixture row")
                win.send(box,0x0194,1600,0)  # LB_SETHORIZONTALEXTENT
                popup._ShowWindow(window,5)
                win.bind(win.u,"SetForegroundWindow",W.BOOL,win.HWND)(window)
                popup._UpdateWindow(window)
                data.update(window=window,box=box);ready.set();msg=popup._MSG()
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg),None,0,0,1):break
                        popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except Exception as exc:data["error"]=type(exc).__name__
            finally:
                ready.set()
                if window:popup._ShowWindow(window,0);popup._DestroyWindow(window)
                if registered:popup._UnregisterClass(name,instance)
        thread=threading.Thread(target=worker,daemon=True);thread.start()
        def close():stop.set();thread.join(1.5)
        self.addCleanup(close)
        self.assertTrue(ready.wait(3));self.assertNotIn("error",data,data.get("error"))
        hwnd,box=data["window"],data["box"]
        self.assertEqual(win.GetForegroundWindow(),hwnd);self.assertEqual(win.owner(box),os.getpid())
        getscroll=win.bind(win.u,"GetScrollPos",C.c_int,win.HWND,C.c_int)
        def work(uia,module,cancelled):
            elem=uia.ElementFromHandle(box);runtime=adapter.native._runtime(elem);geometry=adapter.native._geometry(hwnd)
            bounds=adapter.native._bounds(elem,geometry)
            def guard():
                if (cancelled() or stop.is_set() or win.GetForegroundWindow()!=hwnd or not win.IsWindow(box)
                        or win.owner(box)!=os.getpid() or win.GetAncestor(box,2)!=hwnd
                        or elem.CurrentNativeWindowHandle!=box or elem.CurrentProcessId!=os.getpid()
                        or adapter.native._runtime(elem)!=runtime or adapter.native._geometry(hwnd)!=geometry
                        or adapter.native._bounds(elem,geometry)!=bounds or elem.CurrentIsPassword):
                    raise Rejected("Exact owned scroll fixture scope changed.")
            guard();self.assertEqual(elem.CurrentControlType,50008)
            caps,_,_,vertical,horizontal,_,_,patterns=adapter._capabilities(elem,module,"list",True)
            self.assertIn("scroll",caps);self.assertIsNotNone(vertical);self.assertIsNotNone(horizontal)
            for direction,axis in (("down","Vertical"),("right","Horizontal")):
                previous=adapter._percent(patterns["scroll"],axis)
                independent=(lambda:win.send(box,0x018E)) if axis=="Vertical" else (lambda:getscroll(box,0))
                before=independent()
                control=AgentControl(CID,"list","",bounds,caps,scroll_vertical=previous if axis=="Vertical" else None,
                                     scroll_horizontal=previous if axis=="Horizontal" else None)
                adapter._perform(NextAction("scroll",CID,direction,1,"scroll_changed"),control,patterns,guard)
                deadline=time.monotonic()+1
                while True:
                    guard()
                    if independent()>before and adapter._percent(patterns["scroll"],axis)>previous:break
                    if time.monotonic()>=deadline:raise Rejected("Actual owned scroll did not change both UIA and Win32 position.")
                    time.sleep(.015)
            return True
        self.assertIs(adapter.native._run_uia(work),True)
        # Exercise the *same* ordered planner, ledger and PolicyBroker against
        # the real test-owned Win32 listbox. Transport and PNG are synthetic;
        # every action/control and both independent scroll readbacks are real.
        # This is not installed-app, microphone or paid-provider acceptance.
        import json
        from io import BytesIO
        from hashlib import sha256
        from PIL import Image
        from skydive_assist.agent_session import AgentSession,Observation,PolicyBroker
        from skydive_assist.agent_planner import plan_step
        from skydive_assist.agent_runner import run_agent
        class OwnedTarget:
            identity=SemanticWindow(hwnd,os.getpid(),1,sys.executable,name)
            def __init__(self):self.positions=[];self.runtime=None
            def _scope(self,uia,module,cancelled):
                elem=uia.ElementFromHandle(box)
                runtime=adapter.native._runtime(elem)
                if self.runtime is None:self.runtime=runtime
                geometry=adapter.native._geometry(hwnd)
                bounds=adapter.native._bounds(elem,geometry)
                def guard():
                    if (cancelled() or stop.is_set() or win.GetForegroundWindow()!=hwnd
                            or not win.IsWindow(box) or win.owner(box)!=os.getpid()
                            or win.GetAncestor(box,2)!=hwnd or elem.CurrentNativeWindowHandle!=box
                            or elem.CurrentProcessId!=os.getpid() or adapter.native._runtime(elem)!=self.runtime
                            or adapter.native._geometry(hwnd)!=geometry or adapter.native._bounds(elem,geometry)!=bounds
                            or elem.CurrentIsPassword):
                        raise Rejected("Exact owned ordered-plan scroll scope changed.")
                guard()
                caps,_,_,v,h,_,_,patterns=adapter._capabilities(elem,module,"list",True)
                if "scroll" not in caps or v is None or h is None:raise Rejected("Owned fixture scroll unavailable.")
                return AgentControl(CID,"list","",bounds,("scroll",),scroll_vertical=v,scroll_horizontal=h),patterns,guard,geometry
            def observe(self):
                def capture(uia,module,cancelled):
                    control,_,guard,geometry=self._scope(uia,module,cancelled);guard()
                    w,h=geometry[2:]
                    png=BytesIO();Image.new("RGB",(w,h),"white").save(png,format="PNG")
                    pos=(win.send(box,0x018E),getscroll(box,0))
                    return Observation(self.identity,secrets.token_hex(16),time.monotonic(),
                        sha256(repr((control,pos)).encode()).hexdigest(),png.getvalue(),w,h,(control,))
                return adapter.native._run_uia(capture)
            def execute(self,action,observed,cancel):
                def act(uia,module,cancelled):
                    control,patterns,guard,_=self._scope(uia,module,cancelled)
                    if control!=observed.controls[0]:raise Rejected("Owned fixture changed before actual dispatch.")
                    axis=0 if action.direction=="down" else 1
                    read=lambda:(win.send(box,0x018E),getscroll(box,0))
                    before=read()
                    adapter._perform(action,control,patterns,guard)
                    deadline=time.monotonic()+1
                    while time.monotonic()<deadline:
                        guard();after=read()
                        if after[axis]>before[axis]:
                            self.positions.append((before,after));return True
                        time.sleep(.015)
                    raise Rejected("Owned fixture native scroll did not change position.")
                if adapter.native._run_uia(act,cancel) is not True:raise Rejected("Owned fixture operation not verified.")
        target=OwnedTarget()
        review=target.observe()
        scope=AgentSession(target.identity,"Inspect both directions in this test-owned list",1,time.monotonic(),
                           max_actions=2,allowed_ops=("scroll",))
        broker=PolicyBroker(scope,target,guard_ok=lambda:win.GetForegroundWindow()==hwnd and not stop.is_set())
        stages=[dict(app_id="selected",kind="scroll",role="list",label="",direction=d) for d in ("down","right")]
        transport_calls=[]
        def transport(url,payload,key):
            index=len(transport_calls);transport_calls.append(payload)
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps({
                "remaining_plan":stages[index:],"action":{"kind":"scroll","control_id":CID,
                    "direction":stages[index]["direction"],"amount":1,"expected":"scroll_changed","text":""}})}]}}]}
        receipts=[]
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-fixture-only"}):
            self.assertFalse(run_agent(broker,review,Mock(),planner=lambda *a,**kw:plan_step(
                *a,transport=transport,**kw),structured_plan=True,summary_sink=receipts.append,plan_review=lambda *a:True))
        self.assertEqual(len(transport_calls),2);self.assertEqual(len(target.positions),2)
        self.assertEqual(receipts[0].verified_steps,2)
        self.assertFalse(receipts[0].independently_verified_goal)
        self.assertGreater(target.positions[0][1][0],target.positions[0][0][0])
        self.assertGreater(target.positions[1][1][1],target.positions[1][0][1])
        close();self.assertFalse(thread.is_alive());self.assertFalse(win.IsWindow(hwnd))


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


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_PAINT_TAB_NAVIGATION")=="1",
                     "Actual classic Paint named navigation requires an authorized ordinary-user foreground test app.")
class ActualClassicPaintTabNavigation(unittest.TestCase):
    def test_actual_named_tab_selection(self):
        # Explicit opt-in requires a blank, nonsensitive foreground classic
        # Paint instance. Failure is not skipped once enabled; this test does
        # not establish modern packaged Paint compatibility.
        from skydive_assist.agent_session import verify_transition
        windows=[w for w in adapter.list_agent_windows() if w.hwnd==adapter.native._Foreground()
                 and adapter.ntpath.basename(w.executable).casefold()=="mspaint.exe" and adapter._navigation_app(w)]
        self.assertEqual(len(windows),1,"No verified ordinary foreground classic Paint test app.")
        target=adapter.AgentNativeTarget(windows[0])
        try:
            before=target.observe()
            names={label:[c for c in before.controls if c.role=="tab-item" and c.name==label]
                   for label in ("Home","View")}
            self.assertTrue(all(len(items)==1 for items in names.values()),"Classic Paint Home/View ribbon tab identities not verified.")
            candidates=[c for items in names.values() for c in items if c.selected is False and "select" in c.capabilities]
            self.assertEqual(len(candidates),1,"Expected a unique inactive known navigation tab.")
            action=NextAction("select",candidates[0].id,expected="selected")
            target.execute(action,before,threading.Event())
            self.assertTrue(verify_transition(action,before,target.observe()))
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
