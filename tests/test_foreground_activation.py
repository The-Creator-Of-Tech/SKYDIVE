import os
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from skydive_assist.desktop_app import _request_selected_activation,_request_scoped_activation
from skydive_assist.session import Rejected

class ActivationTests(unittest.TestCase):
    def test_ordinary_user_initiated_exact_activation(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=44
        activate=Mock()
        foreground=Mock(side_effect=[10,10,44])
        owner=Mock(return_value=123)
        self.assertTrue(_request_selected_activation(target,threading.Event(),foreground,owner,activate,123))
        target._window.assert_called_once()
        activate.assert_called_once_with(44)
    def test_foreground_unrelated_never_steal(self):
        target=Mock()
        target.identity.hwnd=44
        activate=Mock()
        self.assertFalse(_request_selected_activation(target,threading.Event(),lambda:10,lambda _:999,activate,123))
        target._window.assert_not_called()
        activate.assert_not_called()
    def test_intervening_user_focus_cancels(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=44
        activate=Mock()
        self.assertFalse(_request_selected_activation(target,threading.Event(),Mock(side_effect=[10,11]),lambda _:123,activate,123))
        activate.assert_not_called()
    def test_stop_and_identity_rejection(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=45
        activate=Mock()
        with self.assertRaises(Rejected):
            _request_selected_activation(target,threading.Event(),lambda:10,lambda _:123,activate,123)
        stop=threading.Event()
        stop.set()
        with self.assertRaises(Rejected):
            _request_selected_activation(target,stop,lambda:10,lambda _:123,activate,123)
        activate.assert_not_called()

class ScopedActivationTests(unittest.TestCase):
    def pair(self):
        a=Mock(); b=Mock(); a.identity.hwnd=41; b.identity.hwnd=42
        a._window.return_value=41; b._window.return_value=42
        return a,b
    def test_exact_distinct_app_activation_verified(self):
        a,b=self.pair(); fg=[41]; act=Mock(side_effect=lambda hwnd:fg.__setitem__(0,hwnd))
        self.assertTrue(_request_scoped_activation(a,b,threading.Event(),lambda:fg[0],act,lambda:True))
        act.assert_called_once_with(42)
    def test_stop_or_third_window_never_requests_switch(self):
        for cancelled in (False,True):
            a,b=self.pair(); stop=threading.Event();act=Mock()
            if cancelled: stop.set()
            self.assertFalse(_request_scoped_activation(a,b,stop,lambda:41 if cancelled else 99,act,lambda:True))
            act.assert_not_called()
    def test_changed_target_rejects_without_activation(self):
        a,b=self.pair(); b._window.return_value=99;act=Mock()
        with self.assertRaises(Rejected):
            _request_scoped_activation(a,b,threading.Event(),lambda:41,act,lambda:True)
        act.assert_not_called()
    def test_unrelated_foreground_after_request_never_success(self):
        a,b=self.pair(); fg=[41];act=Mock(side_effect=lambda hwnd:fg.__setitem__(0,99))
        self.assertFalse(_request_scoped_activation(a,b,threading.Event(),lambda:fg[0],act,lambda:True))
        act.assert_called_once_with(42)


@unittest.skipUnless(sys.platform=="win32","Actual owned Win32 four-window foreground activation primitive.")
class ActualOwnedScopedActivation(unittest.TestCase):
    def test_real_owned_window_switch_readback_stop_and_third_window(self):
        """Genuine normal SetForegroundWindow on fresh test-owned HWNDs only.

        No external application, user data, injected keys, OS security change,
        or relaxed product target validation. This is a switching primitive
        test, not acceptance of ordinary external multi-app automation.
        """
        import ctypes as C
        from ctypes import wintypes as W
        import secrets
        from skydive_assist import native_popup as popup,win32 as native
        native.set_dpi_awareness()
        ready,stop=threading.Event(),threading.Event();data={}
        name="AeroOwnedActivationFixture_"+secrets.token_hex(8)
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
                    hwnd=popup._CreateWindow(0,name,f"Aero owned activation fixture {i+1}",0x10CF0000,
                                             60+i*40,60+i*40,300,200,None,None,instance,None)
                    if not hwnd:raise RuntimeError("create")
                    windows.append(hwnd);popup._ShowWindow(hwnd,5);popup._UpdateWindow(hwnd)
                # Legitimate initial focus of our own new test windows only.
                activate(windows[0]);data["windows"]=tuple(windows);ready.set();msg=popup._MSG()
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
        def close():stop.set();thread.join(1.5)
        self.addCleanup(close)
        self.assertTrue(ready.wait(3),"Owned activation fixture setup timed out")
        self.assertNotIn("error",data,data.get("error"))
        first,second,third,fourth,unrelated=data["windows"]
        self.assertEqual(len({first,second,third,fourth,unrelated}),5)
        class OwnedWindow:
            def __init__(self,hwnd):self.identity=SimpleNamespace(hwnd=hwnd)
            def _window(self):
                hwnd=self.identity.hwnd
                if (hwnd not in data["windows"] or not native.IsWindow(hwnd)
                        or native.owner(hwnd)!=os.getpid() or native.GetAncestor(hwnd,2)!=hwnd
                        or not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd)):
                    raise Rejected("Exact owned fixture HWND no longer valid.")
                return hwnd
        a,b,c,d,u=(OwnedWindow(w) for w in (first,second,third,fourth,unrelated))
        def read_foreground():return native.GetForegroundWindow()
        def wait_foreground(expected):
            deadline=time.monotonic()+1
            while time.monotonic()<deadline:
                if read_foreground()==expected:return True
                time.sleep(.02)
            return False
        self.assertTrue(wait_foreground(a._window()),"First owned window never became foreground")
        calls=[]
        def request(hwnd):
            self.assertIn(hwnd,(first,second,third,fourth));calls.append(hwnd);return activate(hwnd)
        cancel=threading.Event()
        self.assertTrue(_request_scoped_activation(a,b,cancel,read_foreground,request,lambda:True),
                        "Windows did not normally activate the exact second owned window")
        self.assertEqual(read_foreground(),second);self.assertEqual(calls,[second])
        self.assertTrue(_request_scoped_activation(b,a,cancel,read_foreground,request,lambda:True),
                        "Windows did not normally return to the exact first owned window")
        self.assertEqual(read_foreground(),first);self.assertEqual(calls,[second,first])
        # Exercise the bounded four-approved-window sequence with the same
        # reusable native helper; no special application/script identities.
        expected_calls=[second,first]
        for old,new in ((a,b),(b,c),(c,d),(d,a)):
            self.assertEqual(read_foreground(),old._window())
            self.assertTrue(_request_scoped_activation(old,new,cancel,read_foreground,request,lambda:True),
                            "Windows did not normally activate the next exact owned window")
            expected_calls.append(new._window())
            self.assertEqual(read_foreground(),new.identity.hwnd)
            self.assertEqual(calls,expected_calls)
        cancel.set()
        self.assertFalse(_request_scoped_activation(a,b,cancel,read_foreground,request,lambda:True))
        self.assertEqual(read_foreground(),first);self.assertEqual(calls,expected_calls)
        cancel.clear()
        # Another actual test-owned window gained foreground; the helper
        # must not request a switch from the no-longer-active old window.
        activate(u._window());self.assertTrue(wait_foreground(unrelated))
        self.assertFalse(_request_scoped_activation(a,b,cancel,read_foreground,request,lambda:True))
        self.assertEqual(read_foreground(),unrelated);self.assertEqual(calls,expected_calls)
        # Simulate an intervening user focus change using only our own real
        # fixture windows. The helper's single requested activation occurs,
        # but independently observed third foreground must invalidate it.
        activate(a._window());self.assertTrue(wait_foreground(first))
        def interrupted_request(hwnd):
            request(hwnd);self.assertTrue(wait_foreground(second))
            activate(u._window());self.assertTrue(wait_foreground(unrelated))
        self.assertFalse(_request_scoped_activation(a,b,cancel,read_foreground,interrupted_request,lambda:True))
        self.assertEqual(read_foreground(),unrelated);self.assertEqual(calls,expected_calls+[second])
        close();self.assertFalse(thread.is_alive())
        self.assertTrue(all(not native.IsWindow(hwnd) for hwnd in (first,second,third,fourth,unrelated)))
