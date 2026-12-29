"""A real harmless Win32 app for exercising bounded desktop actions."""
import sys
import re
import json
import os
import ctypes as C
from ctypes import wintypes as W
from .win32 import ensure_windows, set_dpi_awareness, WINDOW_CLASS, CONTROL_IDS
from .session import MAX_NOTE

def main(nonce):
    ensure_windows()
    if not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("Invalid workspace instance.")
    from .win32 import u, g, k, bind, WNDPROC, LRESULT, HWND, HANDLE, WPARAM, LPARAM
    set_dpi_awareness()
    class WC(C.Structure):
        _fields_ = [("style", W.UINT), ("wndproc", WNDPROC), ("extra_class", C.c_int),
                    ("extra_window", C.c_int), ("instance", HANDLE), ("icon", HANDLE),
                    ("cursor", HANDLE), ("brush", HANDLE),
                    ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]
    GetModuleHandle = bind(k, "GetModuleHandleW", HANDLE, W.LPCWSTR)
    LoadCursor = bind(u, "LoadCursorW", HANDLE, HANDLE, HANDLE)
    RegisterClass = bind(u, "RegisterClassW", W.ATOM, C.POINTER(WC))
    CreateWindow = bind(u, "CreateWindowExW", HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR,
                        W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int, HWND,HANDLE,HANDLE,C.c_void_p)
    DefProc = bind(u, "DefWindowProcW", LRESULT,HWND,W.UINT,WPARAM,LPARAM)
    PostQuitMessage = bind(u, "PostQuitMessage", None,C.c_int)
    SetText = bind(u, "SetWindowTextW",W.BOOL,HWND,W.LPCWSTR)
    ShowWindow = bind(u, "ShowWindow", W.BOOL, HWND, C.c_int)
    UpdateWindow = bind(u, "UpdateWindow", W.BOOL, HWND)
    GetMessage = bind(u, "GetMessageW", C.c_int, C.POINTER(W.MSG), HWND,W.UINT,W.UINT)
    TranslateMessage = bind(u, "TranslateMessage", W.BOOL,C.POINTER(W.MSG))
    DispatchMessage = bind(u, "DispatchMessageW", LRESULT,C.POINTER(W.MSG))
    hf = bind(g, "GetStockObject", HANDLE, C.c_int)(17)  # DEFAULT_GUI_FONT
    SendMessage = bind(u, "SendMessageW", LRESULT, HWND, W.UINT, WPARAM, LPARAM)
    counter = 0
    label = None
    @WNDPROC
    def proc(hwnd, msg, wp, lp):
        nonlocal counter
        if msg == 0x0111:  # WM_COMMAND
            cid, notification = wp & 0xffff, (wp >> 16) & 0xffff
            if notification == 0 and cid in (CONTROL_IDS["count"], CONTROL_IDS["reset"]):
                counter = counter + 1 if cid == CONTROL_IDS["count"] else 0
                if label:
                    SetText(label, f"Count: {counter}")
                return 0
        if msg == 0x0002:
            PostQuitMessage(0)
            return 0
        return DefProc(hwnd,msg,wp,lp)
    instance = GetModuleHandle(None)
    wc=WC(0,proc,0,0,instance,None,LoadCursor(None,HANDLE(32512)),HANDLE(6),None,WINDOW_CLASS)
    if not RegisterClass(C.byref(wc)):
        raise C.WinError(C.get_last_error())
    # Fixed-size, ordinary visible window. Never embeds browser, shell, filesystem or login.
    win=CreateWindow(0,WINDOW_CLASS,"Practice Workspace · "+nonce,0x10CA0000,
                     80,80,590,500,None,None,instance,None)
    if not win:
        raise C.WinError(C.get_last_error())
    def child(cls, txt, styles, x,y,w,h,ident=0,ex=0):
        ctl=CreateWindow(ex,cls,txt,styles|0x50000000,x,y,w,h,win,HANDLE(ident),
                         instance,None)
        if not ctl:
            raise C.WinError(C.get_last_error())
        SendMessage(ctl,0x0030,int(hf),1)  # WM_SETFONT
        return ctl
    child("Static","Independent practice workspace",0,20,20,540,30)
    child("Static","Enter a non-sensitive practice note:",0,20,65,540,20)
    edit=child("Edit","",0x0004|0x0040|0x1000|0x00200000|0x00010000,
               20,94,520,215,CONTROL_IDS["note"],0x00000200)
    SendMessage(edit,0x00C5,MAX_NOTE * 3,0)  # EM_LIMITTEXT
    label=child("Static","Count: 0",0,20,345,220,25,103)
    child("Button","Count +1",0x00010000,250,340,125,35,CONTROL_IDS["count"])
    child("Button","Reset",0x00010000,395,340,125,35,CONTROL_IDS["reset"])
    child("Static","Use the console Open Text / Save New Text buttons for manual document files.",
          0,20,401,540,23)
    ShowWindow(win,5)
    UpdateWindow(win)
    print(json.dumps({"nonce":nonce,"pid":os.getpid(),"hwnd":int(win)}),flush=True)
    message=W.MSG()
    while True:
        status=GetMessage(C.byref(message),None,0,0)
        if status == 0:
            break
        if status == -1:
            raise C.WinError(C.get_last_error())
        TranslateMessage(C.byref(message))
        DispatchMessage(C.byref(message))

if __name__ == "__main__":
    main(sys.argv[1])
