"""User-entered provider credentials are session-only; no secret persistence."""
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk
from .session import Rejected

def configure_session_key(key, environment=None):
    """Validate local input only; never transmit, log or write a key."""
    environment = os.environ if environment is None else environment
    if not isinstance(key,str):
        raise Rejected("Enter your own Gemini API key.")
    key=key.strip()
    if not 8<=len(key)<=512 or not key.isascii() or any(not c.isprintable() or c.isspace() for c in key):
        raise Rejected("Enter a valid key without spaces. You can continue offline.")
    environment["GEMINI_API_KEY"]=key

def clear_session_key(environment=None):
    environment = os.environ if environment is None else environment
    environment.pop("GEMINI_API_KEY",None)

class ProviderSetup:
    """Visible local wizard. It takes no action except the user's key choice."""
    def __init__(self, root, on_change=None, mode="welcome"):
        self.root=root
        self.change=on_change or (lambda:None)
        self.dialog=tk.Toplevel(root)
        self.dialog.title("Aero Workbench · provider setup")
        self.dialog.transient(root)
        self.dialog.protocol("WM_DELETE_WINDOW",self.offline)
        body=ttk.Frame(self.dialog,padding=20)
        body.pack(fill="both",expand=True)
        ttk.Label(body,text="Welcome to Aero Workbench" if mode=="welcome" else "Gemini provider setup",
                  font=("Segoe UI",16,"bold")).pack(anchor="w")
        ttk.Label(body,text="Use offline mode without an account, or configure your own Google "
                  "Gemini API key for optional visual inference and Live guidance. "
                  "Your key is kept in this process only and is never written to disk by this app.",
                  wraplength=455,justify="left").pack(anchor="w",pady=8)
        self.status=tk.StringVar()
        self._refresh()
        ttk.Label(body,textvariable=self.status,wraplength=455).pack(anchor="w",pady=4)
        self.key=tk.StringVar()
        self.entry=ttk.Entry(body,textvariable=self.key,show="*",width=56)
        self.entry.pack(fill="x",pady=(5,8))
        ttk.Label(body,text="Get your own key at aistudio.google.com/api-keys. "
                  "Model access, free-tier quota and privacy terms depend on your Google project. "
                  "Entering a key is local. Check access explicitly sends a single model metadata request; it is not a Live voice test.",
                  wraplength=455,justify="left").pack(anchor="w")
        row=ttk.Frame(body)
        row.pack(fill="x",pady=(15,0))
        self.use_button=ttk.Button(row,text="Use key for this session",command=self.use)
        self.use_button.pack(side="left")
        ttk.Button(row,text="Forget key locally",command=self.forget).pack(side="left",padx=8)
        self.offline_button=ttk.Button(row,text="Continue offline / close",command=self.offline)
        self.offline_button.pack(side="right")
        self.access_status=tk.StringVar(value="")
        self.access_button=ttk.Button(body,text="Check configured key access (no audio)",command=self.check_access)
        self.access_button.pack(anchor="w",pady=(10,4))
        ttk.Label(body,textvariable=self.access_status,wraplength=455,justify="left").pack(anchor="w")
        self.dialog.bind("<Escape>",lambda _event:self.offline())
        self.dialog.grab_set()

    def check_access(self):
        """An explicit click is the only trigger for the metadata request."""
        from .live_access import check_live_access
        self.access_button.configure(state="disabled")
        self.access_status.set("Checking Google model metadata. No microphone, prompt or Live session.")
        outcome=queue.Queue(maxsize=1)
        def worker():
            try:
                outcome.put_nowait(check_live_access())
            except Exception:
                outcome.put_nowait("ACCESS-LOCAL: Metadata check failed safely. No Live session was opened.")
        try:
            threading.Thread(target=worker,name="aero-access-ui",daemon=True).start()
        except Exception:
            self.access_status.set("ACCESS-LOCAL: Could not start metadata check.")
            self.access_button.configure(state="normal")
            return
        def poll():
            try:
                if not self.dialog.winfo_exists():
                    return
                result=outcome.get_nowait()
            except queue.Empty:
                self.root.after(75,poll)
                return
            except tk.TclError:
                return
            self.access_status.set(result)
            self.access_button.configure(state="normal")
        self.root.after(75,poll)

    def _refresh(self):
        self.status.set("Gemini key available in this process." if os.environ.get("GEMINI_API_KEY")
                        else "No key configured. Offline actions remain available.")

    def use(self):
        try:
            configure_session_key(self.key.get())
            self.key.set("")
            self._refresh()
            self.change()
            self.dialog.destroy()
        except Rejected as exc:
            self.key.set("")
            self.status.set(str(exc))

    def forget(self):
        clear_session_key()
        self.key.set("")
        self._refresh()
        self.change()

    def offline(self):
        self.key.set("")
        self.dialog.destroy()
