"""User-entered provider credentials are session-only; no secret persistence."""
import os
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
                  "No request is sent by this setup wizard.",
                  wraplength=455,justify="left").pack(anchor="w")
        row=ttk.Frame(body)
        row.pack(fill="x",pady=(15,0))
        self.use_button=ttk.Button(row,text="Use key for this session",command=self.use)
        self.use_button.pack(side="left")
        ttk.Button(row,text="Forget key locally",command=self.forget).pack(side="left",padx=8)
        self.offline_button=ttk.Button(row,text="Continue offline / close",command=self.offline)
        self.offline_button.pack(side="right")
        self.dialog.bind("<Escape>",lambda _event:self.offline())
        self.dialog.grab_set()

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
