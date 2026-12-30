"""Synthetic boundary checks only; optional actual Windows app navigation."""
import os
import sys
import threading
import time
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

    def test_tab_direction_and_fresh_adjacency_guard_no_arbitrary_input(self):
        source_id="ui-"+"b"*24
        destination=AgentControl(CID,"checkbox","Target",(10,20,30,40),("focus","tab_focus"),
            focused=False,tab_forward_from=source_id)
        run=Mock()
        adapter._perform(NextAction("tab_focus",CID,"forward",1,"tab_focused"),destination,
                         {"tab_focus":run},lambda:None)
        run.assert_called_once()
        for direction in ("backward","left",""):
            with self.assertRaises(Rejected):
                adapter._perform(NextAction("tab_focus",CID,direction,1,"tab_focused"),
                                 destination,{"tab_focus":run},lambda:None)
        run.assert_called_once()
        source=(Mock(),Mock(),(1,),11)
        target=(Mock(),Mock(),(2,),22)
        with patch.object(adapter,"_tab_relation",side_effect=[44,Rejected("Layout changed")]),patch.object(
                adapter,"_tab_keys_released"),patch.object(adapter,"_insert_tab") as insert:
            with self.assertRaisesRegex(Rejected,"Layout changed"):
                adapter._tab_control(None,None,source,target,1,2,(0,0,300,200),"forward",lambda:None)
            insert.assert_not_called()
        with patch.object(adapter,"_tab_relation",return_value=44),patch.object(
                adapter,"_tab_keys_released"),patch.object(adapter,"_insert_tab") as insert:
            guard=Mock(side_effect=[None,None,Rejected("Stopped")])
            with self.assertRaisesRegex(Rejected,"Stopped"):
                adapter._tab_control(None,None,source,target,1,2,(0,0,300,200),"forward",guard)
            insert.assert_not_called()

    def test_partial_shift_tab_releases_only_own_inserted_keys_no_retry(self):
        import ctypes as C
        class TestEvent(C.Structure):
            _fields_=[("vk",C.c_int),("flags",C.c_int)]
        self.assertEqual(adapter._tab_key_sequence("forward"),((9,0),(9,2)))
        self.assertEqual(adapter._tab_key_sequence("backward"),((16,0),(9,0),(9,2),(16,2)))
        for inserted,release in ((1,[(16,2)]),(2,[(9,2),(16,2)]),(3,[(16,2)])):
            with self.subTest(inserted=inserted),patch.object(adapter.native,"_Input",TestEvent,create=True),patch.object(
                    adapter.native,"_keyboard",side_effect=lambda vk,flags:TestEvent(vk,flags)),patch.object(
                    adapter.native,"_SendInput",side_effect=[inserted,len(release)],create=True) as send:
                with self.assertRaisesRegex(Rejected,"partial tab input"):
                    adapter._insert_tab("backward")
                first,second=send.call_args_list
                self.assertEqual([(e.vk,e.flags) for e in first.args[1]],[(16,0),(9,0),(9,2),(16,2)])
                self.assertEqual([(e.vk,e.flags) for e in second.args[1]],release)
        with patch.object(adapter.native,"_Input",TestEvent,create=True),patch.object(
                adapter.native,"_keyboard",side_effect=lambda vk,flags:TestEvent(vk,flags)),patch.object(
                adapter.native,"_SendInput",return_value=0,create=True) as send:
            with self.assertRaises(Rejected):
                adapter._insert_tab("forward")
            send.assert_called_once()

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
                                            80,80,420,200,None,None,instance,None)
                if not window:
                    raise RuntimeError("CREATE-ROOT")
                setup_stage="CREATE-CONTROLS"
                checkbox=popup._CreateWindow(0,"BUTTON","Synthetic checkbox",0x50010003,
                                               24,30,200,34,window,win.HANDLE(42),instance,None)
                other=popup._CreateWindow(0,"BUTTON","Synthetic focus origin",0x50010000,
                                            24,88,200,34,window,win.HANDLE(43),instance,None)
                if not checkbox or not other:
                    raise RuntimeError("CREATE-CONTROLS")
                # Legitimate TEST-owned GUI setup only. No product foreground
                # spoof or external application manipulation.
                setup_stage="FOCUS"
                popup._ShowWindow(window,5)
                foreground=win.bind(win.u,"SetForegroundWindow",W.BOOL,win.HWND)
                setfocus=win.bind(win.u,"SetFocus",win.HWND,win.HWND)
                foreground(window)
                setfocus(other)
                popup._UpdateWindow(window)
                results.update(window=window,checkbox=checkbox,other=other)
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
        hwnd,child,other=(results[k] for k in ("window","checkbox","other"))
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
            adapter._perform(NextAction("toggle",CID,expected="toggled"),control,patterns,guard)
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
            return True
        try:
            self.assertIs(adapter.native._run_uia(work),True)
        except Rejected as exc:
            self.fail("Actual owned test primitive stage "+stage[0]+": "+str(exc))
        close()
        self.assertFalse(thread.is_alive(),"Owned fixture worker did not stop")
        self.assertFalse(win.IsWindow(hwnd),"Owned fixture HWND was not destroyed")


@unittest.skipUnless(sys.platform=="win32","Actual owned Win32 physical Tab primitive test")
class OwnedNativeTabTests(unittest.TestCase):
    def test_actual_forward_backward_tab_and_changed_adjacency_rejected(self):
        """Real native SendInput and dialog keyboard navigation on owned HWNDs."""
        import ctypes as C
        from ctypes import wintypes as W
        import struct
        from skydive_assist import native_popup as popup,win32 as win
        win.set_dpi_awareness()
        ready,stop=threading.Event(),threading.Event()
        result={"tab_down":0,"tab_up":0,"dialog_consumed":0,"nextdlgctl":0}
        dlgproc_type=C.WINFUNCTYPE(C.c_ssize_t,win.HWND,W.UINT,win.WPARAM,win.LPARAM)
        @dlgproc_type
        def proc(hwnd,msg,wp,lp):
            if msg==0x0028:  # WM_NEXTDLGCTL; observe only, let system dialog handle it
                result["nextdlgctl"]+=1
            if msg==0x0010:  # owned test window only
                stop.set()
                return 1
            # A genuine standard modeless dialog's default procedure
            # performs navigation (including WM_NEXTDLGCTL). An ordinary
            # custom WNDPROC's DefWindowProc does not supply that contract.
            return 0
        def run():
            stage="DIALOG"
            root=None
            instance=popup._GetModuleHandle(None)
            try:
                # Standard DLGTEMPLATE packed as documented, no menu,
                # default system dialog class, UTF-16 title, zero template
                # items. Add actual child checkboxes before showing.
                style=0x80C80080  # WS_POPUP|WS_CAPTION|WS_SYSMENU|DS_MODALFRAME
                raw=(struct.pack("<IIHhhhh",style,0,0,30,30,300,180)
                     +struct.pack("<HH",0,0)
                     +"Aero native Tab fixture\0".encode("utf-16-le"))
                template=C.create_string_buffer(raw)
                create_dialog=win.bind(win.u,"CreateDialogIndirectParamW",win.HWND,
                    W.HANDLE,C.c_void_p,win.HWND,dlgproc_type,win.LPARAM)
                if not instance:
                    raise RuntimeError(stage)
                root=create_dialog(instance,C.cast(template,C.c_void_p),None,proc,0)
                if not root:
                    raise RuntimeError(stage)
                stage="CONTROLS"
                first=popup._CreateWindow(0,"BUTTON","Synthetic first checkbox",0x50010003,
                    24,20,240,34,root,win.HANDLE(61),instance,None)
                middle=popup._CreateWindow(0,"BUTTON","Synthetic intervening checkbox",0x40010003,
                    24,70,240,34,root,win.HANDLE(62),instance,None)  # initially hidden
                last=popup._CreateWindow(0,"BUTTON","Synthetic last checkbox",0x50010003,
                    24,120,240,34,root,win.HANDLE(63),instance,None)
                if not first or not middle or not last:
                    raise RuntimeError(stage)
                stage="FOCUS"
                popup._ShowWindow(root,5)
                win.bind(win.u,"SetForegroundWindow",W.BOOL,win.HWND)(root)
                win.bind(win.u,"SetFocus",win.HWND,win.HWND)(first)
                popup._UpdateWindow(root)
                is_dialog=win.bind(win.u,"IsDialogMessageW",W.BOOL,win.HWND,C.POINTER(popup._MSG))
                translate=win.bind(win.u,"TranslateMessage",W.BOOL,C.POINTER(popup._MSG))
                result.update(root=root,first=first,middle=middle,last=last)
                ready.set()
                stage="PUMP"
                msg=popup._MSG()
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg),None,0,0,1):
                            break
                        # Actual Win32 dialog navigation, not fixture-specific
                        # keyboard event emulation or a direct focus change.
                        is_tab=msg.message in (0x0100,0x0101) and msg.wparam==0x09
                        if is_tab:
                            result["tab_down" if msg.message==0x0100 else "tab_up"]+=1
                        consumed=is_dialog(root,C.byref(msg))
                        if is_tab and consumed:
                            result["dialog_consumed"]+=1
                        if not consumed:
                            translate(C.byref(msg))
                            popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except BaseException as exc:
                result["error"]="OWNED-TAB-"+stage+" ("+type(exc).__name__+")"
            finally:
                ready.set()
                if root:
                    popup._ShowWindow(root,0)
                    popup._DestroyWindow(root)
        thread=threading.Thread(target=run,daemon=True)
        thread.start()
        def close():
            stop.set()
            thread.join(1.5)
        self.addCleanup(close)
        self.assertTrue(ready.wait(3),"Owned Tab fixture timed out")
        self.assertNotIn("error",result,result.get("error"))
        hwnd,first,middle,last=(result[k] for k in ("root","first","middle","last"))
        self.assertEqual(win.GetForegroundWindow(),hwnd)
        cls=C.create_unicode_buffer(64)
        self.assertTrue(win.GetClassName(hwnd,cls,len(cls)))
        self.assertEqual(cls.value,"#32770")
        for handle in (first,middle,last):
            self.assertEqual(win.owner(handle),os.getpid())
            self.assertEqual(win.GetAncestor(handle,2),hwnd)
            self.assertEqual(win.send(handle,0x00F0),0)
        self.assertFalse(win.IsWindowVisible(middle))
        stage=["UIA-SETUP"]
        def work(uia,module,cancelled):
            try:
                return exercise(uia,module,cancelled)
            except Rejected as exc:
                if stage[0] in {"FORWARD","BACKWARD"}:
                    # Test-owned diagnostics only; actual dialog messages and
                    # focus classifications, never provider contents/handles.
                    try:
                        names={first:"first",middle:"middle",last:"last"}
                        gui=names.get(adapter._tab_gui_focus(hwnd,os.getpid())[1],"other")
                        focus=uia.GetFocusedElement()
                        automation=names.get(focus.CurrentNativeWindowHandle,"other")
                    except Exception:
                        gui=automation="unavailable"
                    counts=" ".join(k+"="+str(result[k]) for k in
                        ("tab_down","tab_up","dialog_consumed","nextdlgctl"))
                    raise Rejected(str(exc)+" Owned fixture "+counts+" native="+gui+" uia="+automation) from None
                raise
            except Exception as exc:
                raise Rejected("OWNED-TAB-"+stage[0]+" ("+type(exc).__name__+")") from None
        def exercise(uia,module,cancelled):
            from hashlib import sha256
            geometry=adapter.native._geometry(hwnd)
            def guard():
                if (cancelled() or stop.is_set() or win.GetForegroundWindow()!=hwnd
                        or win.owner(hwnd)!=os.getpid() or adapter.native._geometry(hwnd)!=geometry):
                    raise Rejected("Owned Tab fixture scope changed.")
            def record(handle):
                element=uia.ElementFromHandle(handle)
                runtime=adapter.native._runtime(element)
                self.assertEqual(element.CurrentControlType,50002)
                cap,_,_,_,_,focused,toggled,_=adapter._capabilities(element,module,"checkbox",True)
                self.assertIs(toggled,False)
                cid="ui-"+sha256(repr(runtime).encode("ascii")).hexdigest()[:24]
                control=AgentControl(cid,"checkbox",adapter.sem._label(element,50002),
                    adapter.native._bounds(element,geometry),cap,focused=focused,toggled=toggled)
                return control,element,runtime,handle
            def check_focus(handle):
                self.assertEqual(adapter._tab_gui_focus(hwnd,os.getpid())[1],handle)
                self.assertEqual(uia.GetFocusedElement().CurrentNativeWindowHandle,handle)
            def step(src,dst,direction):
                controls=[src[0],dst[0]]
                resolved={r[0].id:r[:3]+({},) for r in (src,dst)}
                handles={r[0].id:r[3] for r in (src,dst)}
                actual=adapter._tab_links(uia,module,controls,resolved,handles,hwnd,os.getpid(),geometry,guard)
                self.assertIn(direction,actual[dst[0].id])
                self.assertEqual(actual[dst[0].id][direction][0][3],src[3])
                from dataclasses import replace
                dest=replace(dst[0],capabilities=dst[0].capabilities+("tab_focus",),
                     tab_forward_from=src[0].id if direction=="forward" else None,
                     tab_backward_from=src[0].id if direction=="backward" else None)
                adapter._perform(NextAction("tab_focus",dest.id,direction,1,"tab_focused"),dest,
                    {"tab_focus":lambda d,g:adapter._tab_control(uia,module,src,dst,hwnd,os.getpid(),geometry,d,g)},guard)
            check_focus(first)
            source,destination=record(first),record(last)
            stage[0]="FORWARD"
            self.assertEqual(adapter._tab_adjacent(hwnd,first,"forward"),last)
            step(source,destination,"forward")
            check_focus(last)
            stage[0]="BACKWARD"
            self.assertEqual(adapter._tab_adjacent(hwnd,last,"backward"),first)
            step(record(last),record(first),"backward")
            check_focus(first)
            stage[0]="STALE-ADJACENCY"
            source,destination=record(first),record(last)
            for direction in ("forward","backward"):
                self.assertEqual(adapter._tab_adjacent(hwnd,first,direction),last)
            # A real layout change: expose a previously hidden tab stop.
            # Source/destination remain the same visible, exact controls.
            # Derive which native direction changed, independent of the
            # window manager's insertion order for dynamically made children.
            popup._ShowWindow(middle,8)  # SW_SHOWNA, owned fixture only
            self.assertTrue(win.IsWindowVisible(middle))
            by_direction={d:adapter._tab_adjacent(hwnd,first,d) for d in ("forward","backward")}
            self.assertEqual(set(by_direction.values()),{middle,last})
            changed=next(d for d,h in by_direction.items() if h==middle)
            with patch.object(adapter,"_insert_tab",wraps=adapter._insert_tab) as insert:
                with self.assertRaisesRegex(Rejected,"adjacent control"):
                    adapter._tab_control(uia,module,source,destination,hwnd,os.getpid(),geometry,changed,guard)
                insert.assert_not_called()
            check_focus(first)
            guard()
            for handle in (first,middle,last):
                self.assertEqual(win.send(handle,0x00F0),0)
            return True
        try:
            self.assertIs(adapter.native._run_uia(work),True)
        except Rejected as exc:
            self.fail("Actual owned native Tab stage "+stage[0]+": "+str(exc))
        close()
        self.assertFalse(thread.is_alive())
        self.assertFalse(win.IsWindow(hwnd))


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
