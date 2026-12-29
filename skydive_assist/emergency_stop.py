"""Register one explicit system-wide stop shortcut; never hook or log keys."""
import ctypes as C
from ctypes import wintypes as W
import sys
import threading

HOTKEY_DESCRIPTION="Ctrl+Alt+Shift+Esc"
PANEL_HOTKEY_DESCRIPTION="Ctrl+Alt+Shift+O"
_ID=0xA371
_WM_HOTKEY=0x0312
_WM_QUIT=0x0012
_MODIFIERS=0x0002|0x0001|0x0004|0x4000  # control, alt, shift, no repeat
_VK_ESCAPE=0x1B

class EmergencyHotkey:
    def __init__(self,callback,*,virtual_key=_VK_ESCAPE,hotkey_id=_ID,thread_name="aero-emergency-stop"):
        self.callback=callback
        self.virtual_key=virtual_key
        self.hotkey_id=hotkey_id
        self.thread_name=thread_name
        self.ready=threading.Event()
        self.stopped=threading.Event()
        self._registered=False
        self._id=0
        self._thread=None
        self._post=None

    @property
    def available(self):
        return self._registered and not self.stopped.is_set()

    def start(self):
        if sys.platform!="win32" or self._thread is not None:
            return False
        self._thread=threading.Thread(target=self._run,name=self.thread_name,daemon=True)
        self._thread.start()
        self.ready.wait(1.5)
        return self.available

    def _run(self):
        from . import win32 as native
        try:
            user=native.u
            kernel=native.k
            register=native.bind(user,"RegisterHotKey",W.BOOL,W.HWND,C.c_int,W.UINT,W.UINT)
            unregister=native.bind(user,"UnregisterHotKey",W.BOOL,W.HWND,C.c_int)
            getmsg=native.bind(user,"GetMessageW",C.c_int,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT)
            peek=native.bind(user,"PeekMessageW",W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
            self._post=native.bind(user,"PostThreadMessageW",W.BOOL,W.DWORD,W.UINT,W.WPARAM,W.LPARAM)
            getid=native.bind(kernel,"GetCurrentThreadId",W.DWORD)
            message=W.MSG()
            self._id=getid()
            peek(C.byref(message),None,0,0,0)
            if not self.stopped.is_set():
                self._registered=bool(register(None,self.hotkey_id,_MODIFIERS,self.virtual_key))
            self.ready.set()
            if not self._registered:
                return
            try:
                while not self.stopped.is_set():
                    result=getmsg(C.byref(message),None,0,0)
                    if result<=0:
                        break
                    if message.message==_WM_HOTKEY and int(message.wParam)==self.hotkey_id:
                        try:
                            self.callback()
                        except Exception:
                            # Never expose arbitrary callback content on a system
                            # message thread. A controller callback only signals stop.
                            pass
            finally:
                unregister(None,self.hotkey_id)
        finally:
            self._registered=False
            self.ready.set()

    def close(self):
        self.stopped.set()
        if self._id and self._post is not None:
            self._post(self._id,_WM_QUIT,0,0)
        if self._thread is not None:
            self._thread.join(1.)


class PanelHotkey(EmergencyHotkey):
    """An explicit shortcut to show ordinary accessible controls, no key hook."""
    def __init__(self,callback):
        super().__init__(callback,virtual_key=0x4F,hotkey_id=0xA372,thread_name="aero-controls-open")
