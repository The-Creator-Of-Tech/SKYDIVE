"""Opt-in per-task physical activity cancellation, not a key logger.

Only low-level injected flags are read. No key codes, text, coordinates,
buttons, timestamps or raw events are stored or exposed. Hooks never block
input and are installed only during an explicitly authorized desktop task.
"""
import ctypes as C
from ctypes import wintypes as W
import sys
import threading

_GUARD_SLOT=threading.Lock()

class ManualActivityGuard:
    def __init__(self,signal):
        self.signal=signal
        self.ready=threading.Event()
        self.closing=threading.Event()
        self._registered=False
        self._thread=None
        self._thread_id=0
        self._post=None
        self._triggered=threading.Event()
        self._ever_registered=False

    @property
    def available(self):
        return self._registered and not self.closing.is_set()

    def start(self):
        if sys.platform!="win32" or self._thread is not None:
            return False
        if not _GUARD_SLOT.acquire(blocking=False):
            return False
        def worker():
            try:
                self._run()
            finally:
                self._registered=False
                self.ready.set()
                _GUARD_SLOT.release()
                if self._ever_registered and not self.closing.is_set() and not self._triggered.is_set():
                    self._triggered.set()
                    self.signal()  # unexpected loss of the activity-only guard disarms task
        self._thread=threading.Thread(target=worker,name="aero-human-priority",daemon=True)
        try:
            self._thread.start()
        except BaseException:
            _GUARD_SLOT.release()
            raise
        self.ready.wait(1.5)
        return self.available

    @property
    def pending(self):
        return bool(self._thread and self._thread.is_alive())

    def _physical(self,flags,injected_flag):
        # Read only whether an event is injected. One signal per consented task.
        if not flags & injected_flag and not self._triggered.is_set() and not self.closing.is_set():
            self._triggered.set()
            self.signal()

    def _run(self):
        from . import win32 as native
        # Layout includes native fields solely to access flags; no other
        # fields are read, retained, logged or sent.
        class KeyboardEvent(C.Structure):
            _fields_=[("vkCode",W.DWORD),("scanCode",W.DWORD),("flags",W.DWORD),
                      ("time",W.DWORD),("extra",C.c_size_t)]
        class MouseEvent(C.Structure):
            _fields_=[("pt",W.POINT),("mouseData",W.DWORD),("flags",W.DWORD),
                      ("time",W.DWORD),("extra",C.c_size_t)]
        HOOKPROC=C.WINFUNCTYPE(C.c_ssize_t,C.c_int,W.WPARAM,W.LPARAM)
        sethook=native.bind(native.u,"SetWindowsHookExW",W.HANDLE,C.c_int,HOOKPROC,W.HMODULE,W.DWORD)
        unhook=native.bind(native.u,"UnhookWindowsHookEx",W.BOOL,W.HANDLE)
        next_hook=native.bind(native.u,"CallNextHookEx",C.c_ssize_t,W.HANDLE,C.c_int,W.WPARAM,W.LPARAM)
        get_message=native.bind(native.u,"GetMessageW",C.c_int,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT)
        peek=native.bind(native.u,"PeekMessageW",W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
        self._post=native.bind(native.u,"PostThreadMessageW",W.BOOL,W.DWORD,W.UINT,W.WPARAM,W.LPARAM)
        get_thread=native.bind(native.k,"GetCurrentThreadId",W.DWORD)
        get_module=native.bind(native.k,"GetModuleHandleW",W.HMODULE,W.LPCWSTR)
        @HOOKPROC
        def keyboard(code,wparam,lparam):
            try:
                if code>=0 and lparam:
                    self._physical(C.cast(lparam,C.POINTER(KeyboardEvent)).contents.flags,0x10)
            except Exception:
                pass
            return next_hook(None,code,wparam,lparam)
        @HOOKPROC
        def mouse(code,wparam,lparam):
            try:
                if code>=0 and lparam:
                    self._physical(C.cast(lparam,C.POINTER(MouseEvent)).contents.flags,0x01)
            except Exception:
                pass
            return next_hook(None,code,wparam,lparam)
        khook=mhook=None
        try:
            msg=W.MSG()
            self._thread_id=get_thread()
            peek(C.byref(msg),None,0,0,0)
            if not self.closing.is_set():
                module=get_module(None)
                khook=sethook(13,keyboard,module,0)  # WH_KEYBOARD_LL
                mhook=sethook(14,mouse,module,0)    # WH_MOUSE_LL
                self._registered=bool(khook and mhook)
                self._ever_registered=self._registered
            self.ready.set()
            if not self._registered:
                return
            while not self.closing.is_set():
                if get_message(C.byref(msg),None,0,0)<=0:
                    break
        finally:
            self._registered=False
            if khook:
                unhook(khook)
            if mhook:
                unhook(mhook)
            self.ready.set()

    def close(self):
        self.closing.set()
        if self._thread_id and self._post is not None:
            self._post(self._thread_id,0x0012,0,0)
        if self._thread:
            self._thread.join(1.0)
