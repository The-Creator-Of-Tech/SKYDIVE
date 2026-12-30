import ctypes as C
from ctypes import wintypes as W
import os
import secrets
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from skydive_assist.manual_activity import ManualActivityGuard
from skydive_assist.input_provenance import OUR_TAG,own_injected_event
from skydive_assist import desktop_native as native


class ManualActivityTests(unittest.TestCase):
    def test_only_local_os_marked_injection_is_ignored(self):
        self.assertGreater(OUR_TAG,0)
        self.assertLess(OUR_TAG,1<<(C.sizeof(C.c_size_t)*8))
        for flag in (0x10,0x01):
            self.assertTrue(own_injected_event(flag,flag,OUR_TAG))
            self.assertFalse(own_injected_event(flag|0x02,flag,OUR_TAG))
            self.assertFalse(own_injected_event(0,flag,OUR_TAG))
            self.assertFalse(own_injected_event(flag,flag,OUR_TAG^1))
            self.assertFalse(own_injected_event(flag,flag,0))
        for event in ((0,0x10,OUR_TAG),(0,0x01,0),(0x10,0x10,0),
                      (0x01,0x01,OUR_TAG^1),(0x12,0x10,OUR_TAG),
                      (0x03,0x01,OUR_TAG)):
            with self.subTest(event=(event[0],event[1])):
                signal=Mock()
                guard=ManualActivityGuard(signal)
                guard._physical(0x10,0x10,OUR_TAG)
                guard._physical(0x01,0x01,OUR_TAG)
                signal.assert_not_called()
                guard._physical(*event)
                guard._physical(0,0x01,0)
                signal.assert_called_once_with()
                guard.close()

    def test_invalid_provenance_domains_fail_closed_without_exception(self):
        invalid=((-16,0x10,OUR_TAG),(2**32+0x10,0x10,OUR_TAG),
                 (0x01,True,OUR_TAG),(0x10,16.0,OUR_TAG),(0x10,0x10,-1),
                 (0x10,0x10,1<<(C.sizeof(C.c_size_t)*8)),(True,0x01,OUR_TAG),
                 (0x10,0x10,True),("16",0x10,OUR_TAG),(None,0x10,OUR_TAG))
        for event in invalid:
            with self.subTest(event=event[:2]):
                self.assertFalse(own_injected_event(*event))
                signal=Mock(); guard=ManualActivityGuard(signal)
                guard._physical(*event)
                signal.assert_called_once_with()
                guard.close()

    def test_existing_scoped_native_constructors_tag_every_event(self):
        class Input:pass
        with patch.object(native,"_Input",Input,create=True),patch.object(
                native,"_Keyboard",side_effect=lambda *a:a,create=True),patch.object(
                native,"_Mouse",side_effect=lambda *a:a,create=True):
            key=native._keyboard(0x09,flags=0)
            release=native._keyboard(0x09,flags=2)
            mouse=native._mouse(0xC001,12,34)
            mouse_release=native._mouse(4)
            self.assertEqual((key.kind,key.keyboard),(1,(9,0,0,0,OUR_TAG)))
            self.assertEqual((release.kind,release.keyboard),(1,(9,0,2,0,OUR_TAG)))
            self.assertEqual((mouse.kind,mouse.mouse),(0,(12,34,0,0xC001,0,OUR_TAG)))
            self.assertEqual((mouse_release.kind,mouse_release.mouse),(0,(0,0,0,4,0,OUR_TAG)))

    @unittest.skipUnless(sys.platform=="win32","Native hook registration on Windows")
    def test_actual_passive_hook_register_and_unregister(self):
        guard=ManualActivityGuard(lambda:None)
        try:
            self.assertTrue(guard.start(),"Manual-activity guard did not register")
            self.assertTrue(guard.available)
        finally:
            guard.close()
        self.assertFalse(guard.available)

    @unittest.skipUnless(sys.platform=="win32","Actual Windows owned native input attribution test")
    def test_actual_owned_mouse_keyboard_and_unknown_injection(self):
        """Actual hook sees own and foreign-tag SendInput on an owned fixture.

        This does not broaden the product's input API or authorize arbitrary
        input. Test-only blank native root owns keyboard focus; movements
        remain in that exact test window and no mouse click is sent.
        """
        from skydive_assist import native_popup as popup,win32 as win
        win.set_dpi_awareness()
        ready,stop=threading.Event(),threading.Event()
        result={}
        name="AeroOwnedAttribution_"+secrets.token_hex(8)
        @win.WNDPROC
        def proc(hwnd,msg,wp,lp):
            if msg==0x0010:
                stop.set()
                return 0
            return popup._DefProc(hwnd,msg,wp,lp)
        def run():
            root=None
            registered=False
            stage="REGISTER"
            instance=popup._GetModuleHandle(None)
            try:
                klass=popup._WNDCLASS(0,proc,0,0,instance,None,None,None,None,name)
                if not instance or not popup._RegisterClass(C.byref(klass)):
                    raise RuntimeError(stage)
                registered=True
                stage="ROOT"
                root=popup._CreateWindow(0,name,"Aero owned attribution test",0x10CF0000,
                                         80,80,320,220,None,None,instance,None)
                if not root:
                    raise RuntimeError(stage)
                stage="FOCUS"
                popup._ShowWindow(root,5)
                win.bind(win.u,"SetForegroundWindow",W.BOOL,win.HWND)(root)
                win.bind(win.u,"SetFocus",win.HWND,win.HWND)(root)
                popup._UpdateWindow(root)
                result["root"]=root
                ready.set()
                stage="PUMP"
                msg=popup._MSG()
                translate=win.bind(win.u,"TranslateMessage",W.BOOL,C.POINTER(popup._MSG))
                while not stop.is_set():
                    for _ in range(64):
                        if not popup._PeekMessage(C.byref(msg),None,0,0,1):
                            break
                        translate(C.byref(msg))
                        popup._DispatchMessage(C.byref(msg))
                    stop.wait(.005)
            except BaseException as exc:
                result["error"]="OWNED-ATTRIBUTION-"+stage+" ("+type(exc).__name__+")"
            finally:
                ready.set()
                if root:
                    popup._ShowWindow(root,0)
                    popup._DestroyWindow(root)
                if registered:
                    popup._UnregisterClass(name,instance)
        thread=threading.Thread(target=run,daemon=True)
        thread.start()
        def cleanup():
            stop.set()
            thread.join(1.5)
        self.addCleanup(cleanup)
        self.assertTrue(ready.wait(3),"Owned attribution fixture timed out")
        self.assertNotIn("error",result,result.get("error"))
        hwnd=result["root"]
        self.assertEqual(win.GetForegroundWindow(),hwnd)
        self.assertEqual(win.owner(hwnd),os.getpid())
        geometry=native._geometry(hwnd)
        x,y,w,h=geometry
        candidates=((x+w//3,y+h//3),(x+2*w//3,y+2*h//3),(x+w//2,y+h//2))
        self.assertEqual(len(set(candidates)),3,"Owned fixture needs distinct client points")
        desktop=tuple(native._SystemMetrics(metric) for metric in (76,77,78,79))
        def cursor():
            point=W.POINT()
            self.assertTrue(native._GetCursorPos(C.byref(point)),"Actual native cursor readback unavailable")
            return point.x,point.y
        def await_cursor(target):
            deadline=time.monotonic()+.6
            while cursor()!=target and time.monotonic()<deadline:
                time.sleep(.01)
            return cursor()==target
        class GuiInfo(C.Structure):
            _fields_=[("size",W.DWORD),("flags",W.DWORD),("active",win.HWND),
                      ("focus",win.HWND),("capture",win.HWND),("menu",win.HWND),
                      ("move",win.HWND),("caret",win.HWND),("rect",W.RECT)]
        get_gui=win.bind(win.u,"GetGUIThreadInfo",W.BOOL,W.DWORD,C.POINTER(GuiInfo))
        pid=W.DWORD()
        tid=win.GetPid(hwnd,C.byref(pid))
        self.assertTrue(tid)
        self.assertEqual(pid.value,os.getpid())
        def scope(point=None):
            self.assertEqual(win.GetForegroundWindow(),hwnd)
            self.assertEqual(win.owner(hwnd),os.getpid())
            self.assertTrue(native._geometry(hwnd)==geometry,"Owned client geometry changed")
            info=GuiInfo()
            info.size=C.sizeof(info)
            self.assertTrue(get_gui(tid,C.byref(info)))
            self.assertEqual(info.active,hwnd)
            self.assertEqual(info.focus,hwnd)
            native._modifiers_released()
            if point is not None:
                self.assertTrue(tuple(native._SystemMetrics(m) for m in (76,77,78,79))==desktop,
                                "Owned virtual desktop changed")
                hit=native._WindowFromPoint(W.POINT(*point))
                self.assertTrue(hit)
                self.assertEqual(native._Ancestor(hit,2),hwnd)

        cancelled=threading.Event()
        own_mouse,own_key,foreign=threading.Event(),threading.Event(),threading.Event()
        counters={kind+"_"+field:0 for kind in ("mouse","keyboard")
                  for field in ("seen","injected","marker","low32","signextended","zero","other","lower","own")}
        counts_lock=threading.Lock()
        class ProbeGuard(ManualActivityGuard):
            def _physical(self,flags,injected_flag,extra=0):
                # Test records only classification counters, not native event
                # payload, pointer coordinates, keys, timestamps or raw tags.
                kind="keyboard" if injected_flag==0x10 else "mouse"
                owned=own_injected_event(flags,injected_flag,extra)
                low=OUR_TAG & 0xFFFFFFFF
                sign=(low|0xFFFFFFFF00000000 if C.sizeof(C.c_size_t)==8 and low&0x80000000 else low)
                matched=extra==OUR_TAG
                zero=extra==0
                lowmatch=not matched and not zero and OUR_TAG!=low and extra==low
                signmatch=not matched and not zero and not lowmatch and sign!=low and extra==sign
                with counts_lock:
                    counters[kind+"_seen"]+=1
                    counters[kind+"_injected"]+=int(bool(flags&injected_flag))
                    counters[kind+"_marker"]+=int(matched)
                    counters[kind+"_low32"]+=int(lowmatch)
                    counters[kind+"_signextended"]+=int(signmatch)
                    counters[kind+"_zero"]+=int(zero)
                    counters[kind+"_other"]+=int(not (matched or zero or lowmatch or signmatch))
                    counters[kind+"_lower"]+=int(bool(flags&0x02))
                    counters[kind+"_own"]+=int(owned)
                if owned:
                    (own_key if injected_flag==0x10 else own_mouse).set()
                elif flags & injected_flag and extra==0:
                    foreign.set()
                super()._physical(flags,injected_flag,extra)
        guard=ProbeGuard(cancelled.set)
        def diagnostic(target=None):
            with counts_lock:
                summary=" ".join(k+"="+str(v) for k,v in counters.items())
            try:
                at_target=str(cursor()==target) if target is not None else "not_checked"
            except Exception:
                at_target="unavailable"
            return (summary+" cancelled="+str(cancelled.is_set())+
                    " hook_available="+str(guard.available)+" cursor_at_target="+at_target+
                    " pointer_bits="+str(C.sizeof(C.c_size_t)*8)+
                    " input_size="+str(C.sizeof(native._Input))+
                    " mouse_size="+str(C.sizeof(native._Mouse))+
                    " mouse_extra_offset="+str(native._Mouse.extra.offset)+
                    " keyboard_size="+str(C.sizeof(native._Keyboard))+
                    " keyboard_extra_offset="+str(native._Keyboard.extra.offset)+
                    " marker_has_high32="+str(OUR_TAG>0xFFFFFFFF))
        try:
            # Do not assume initial cursor position on the hosted desktop:
            # choose two owned, distinct interior points before registration,
            # then recheck current cursor immediately before input.
            initial=cursor()
            first=next(p for p in candidates if p!=initial)
            second=next(p for p in candidates if p!=first)
            scope(first)
            scope(second)
            self.assertTrue(guard.start(),"Actual input attribution hook unavailable")
            self.assertFalse(cancelled.is_set(),"Unexpected input before owned test "+diagnostic())
            if cursor()==first:
                first,second=second,first
            scope(first)
            self.assertTrue(cursor()!=first,"Owned synthetic move would not change cursor position")
            dx,dy=native._absolute_point(*first,desktop)
            move=(native._Input*1)(native._mouse(0xC001,dx,dy))
            self.assertTrue(move[0].mouse.extra==OUR_TAG,"Owned native input marker missing before dispatch")
            self.assertEqual(native._SendInput(1,move,C.sizeof(native._Input)),1)
            self.assertTrue(own_mouse.wait(1.5),"Actual own mouse provenance absent "+diagnostic(first))
            self.assertTrue(await_cursor(first),"Actual owned mouse did not reach verified point "+diagnostic(first))
            self.assertFalse(cancelled.is_set(),"Own mouse incorrectly stopped the task "+diagnostic(first))
            # Real paired key sequence into the exact blank owned root.
            scope()
            self.assertFalse(native._KeyState(0x09)&0x8000)
            keys=(native._Input*2)(native._keyboard(0x09),native._keyboard(0x09,flags=2))
            self.assertTrue(all(key.keyboard.extra==OUR_TAG for key in keys),
                            "Owned native keyboard marker missing before dispatch")
            sent=native._SendInput(2,keys,C.sizeof(native._Input))
            if sent==1:
                release=(native._Input*1)(native._keyboard(0x09,flags=2))
                self.assertEqual(native._SendInput(1,release,C.sizeof(native._Input)),1,
                                 "Owned fixture partial key release failed")
            self.assertEqual(sent,2)
            self.assertTrue(own_key.wait(1.5),"Actual own keyboard provenance absent "+diagnostic(first))
            self.assertFalse(cancelled.is_set(),"Own keyboard incorrectly stopped the task "+diagnostic(first))
            scope(second)
            self.assertTrue(cursor()!=second,"Owned foreign synthetic move would not change cursor position")
            dx,dy=native._absolute_point(*second,desktop)
            event=native._mouse(0xC001,dx,dy)
            # Test-only nonlocal attribution; no product route exposes this.
            event.mouse.extra=0
            unknown=(native._Input*1)(event)
            self.assertEqual(native._SendInput(1,unknown,C.sizeof(native._Input)),1)
            self.assertTrue(foreign.wait(1.5),"Actual unknown injected event not seen "+diagnostic(second))
            self.assertTrue(cancelled.wait(1.5),"Unknown injected event did not cancel "+diagnostic(second))
            self.assertTrue(await_cursor(second),"Actual owned foreign mouse did not reach verified point "+diagnostic(second))
        finally:
            guard.close()
        self.assertFalse(guard.available)
        cleanup()
        self.assertFalse(thread.is_alive())
        self.assertFalse(win.IsWindow(hwnd))


if __name__=="__main__":
    unittest.main()
