"""Explicit provider setup with optional Windows current-user secure storage."""
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk
from .session import Rejected
from .provider_credentials import (get_session_key, set_session_key, clear_session_key as clear_runtime_key,
                                   remember_key, forget_key, credential_status)

def configure_session_key(key, environment=None):
    """Validate local input only; never transmit, log or write a key."""
    if environment is None:
        return set_session_key(key)
    if not isinstance(key,str):
        raise Rejected("Enter your own Gemini API key.")
    key=key.strip()
    if not 8<=len(key)<=512 or not key.isascii() or any(not c.isprintable() or c.isspace() for c in key):
        raise Rejected("Enter a valid key without spaces. You can continue offline.")
    environment["GEMINI_API_KEY"]=key

def clear_session_key(environment=None):
    if environment is None:
        return clear_runtime_key()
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
                  "Secure remember saves only in Windows Credential Manager for your user account. Session-only use is available below; no key is stored in app files or environment.",
                  wraplength=455,justify="left").pack(anchor="w",pady=8)
        self._access_generation=0
        self._access_cancel=None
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
        self.use_button=ttk.Button(row,text="Save key securely",command=self.save)
        self.use_button.pack(side="left")
        ttk.Button(row,text="Forget key locally",command=self.forget).pack(side="left",padx=8)
        self.offline_button=ttk.Button(row,text="Close setup" if get_session_key()
                                       else "Continue offline",command=self.offline)
        self.offline_button.pack(side="right")
        ttk.Button(body,text="Advanced: use key for this session only",command=self.use).pack(anchor="w",pady=(4,0))
        ttk.Label(body,text="Session-only use leaves any previously remembered key unchanged. Forget removes the app credential.",wraplength=455).pack(anchor="w")
        self.access_status=tk.StringVar(value="")
        self.access_button=ttk.Button(body,text="Check configured key access (no audio)",command=self.check_access)
        self.access_button.pack(anchor="w",pady=(10,4))
        ttk.Label(body,textvariable=self.access_status,wraplength=455,justify="left").pack(anchor="w")
        self.microphone_setup=None
        self.microphone_status=tk.StringVar()
        self._refresh_microphone_status()
        ttk.Label(body,textvariable=self.microphone_status,wraplength=455,justify="left").pack(anchor="w",pady=(12,0))
        ttk.Button(body,text="Microphone settings (local)",command=self._manage_microphone).pack(anchor="w",pady=(4,0))
        self.dialog.bind("<Escape>",lambda _event:self.offline())
        self.dialog.grab_set()

    def _refresh_microphone_status(self):
        from .audio_device import preferred_input
        choice=preferred_input()
        self.microphone_status.set("Microphone: "+(choice.label+" (checked at voice startup)" if choice else "System default"))

    def _manage_microphone(self):
        if self.microphone_setup is not None and not self.microphone_setup.closed:
            self.microphone_setup.dialog.lift()
            return
        self.microphone_setup=MicrophoneSetup(self.dialog,self._refresh_microphone_status)

    def _invalidate_access(self):
        """Forget a stale diagnostic without treating cancellation as a network receipt."""
        self._access_generation+=1
        if self._access_cancel is not None:
            self._access_cancel.set()
        self._access_cancel=None
        self.access_status.set("")
        self.access_button.configure(state="normal")

    def check_access(self):
        """An explicit click is the only trigger for the metadata request."""
        from .live_access import check_live_access
        # Snapshot the exact currently configured key at the explicit click.
        # An async worker must not switch to a subsequently configured key.
        self._invalidate_access()
        generation=self._access_generation
        cancel=threading.Event()
        self._access_cancel=cancel
        key=get_session_key()
        self.access_button.configure(state="disabled")
        self.access_status.set("Checking Google model metadata. No microphone, prompt or Live session.")
        outcome=queue.Queue(maxsize=1)
        def worker():
            try:
                outcome.put_nowait(check_live_access(key=key,cancel=cancel))
            except Exception:
                outcome.put_nowait("ACCESS-LOCAL: Metadata check failed safely. No Live session was opened.")
        try:
            threading.Thread(target=worker,name="aero-access-ui",daemon=True).start()
        except Exception:
            self._invalidate_access()
            self.access_status.set("ACCESS-LOCAL: Could not start metadata check.")
            return
        def poll():
            try:
                if not self.dialog.winfo_exists() or cancel.is_set() or generation!=self._access_generation:
                    return
                # Never display a success for a key that has been changed or
                # forgotten even if an earlier metadata request completed.
                if get_session_key()!=key:
                    self._invalidate_access()
                    self._refresh()
                    return
                result=outcome.get_nowait()
            except queue.Empty:
                self.root.after(75,poll)
                return
            except tk.TclError:
                return
            self._access_cancel=None
            self.access_status.set(result)
            self.access_button.configure(state="normal")
        self.root.after(75,poll)

    def _refresh(self):
        base="Gemini key available in this process." if get_session_key() else "No key configured. Offline actions remain available."
        self.status.set(base+(" "+credential_status() if credential_status() else ""))
        if hasattr(self,"offline_button"):
            self.offline_button.configure(text="Close setup" if get_session_key() else "Continue offline")

    def use(self):
        self._invalidate_access()
        try:
            configure_session_key(self.key.get())
            self.key.set("")
            self._refresh()
            self.change()
            self.dialog.destroy()
        except Rejected as exc:
            self.key.set("")
            self.status.set(str(exc))

    def save(self):
        self._invalidate_access()
        try:
            remember_key(self.key.get())
            self.key.set("")
            self._refresh()
            self.change()
            self.dialog.destroy()
        except Rejected as exc:
            self.key.set("")
            self.status.set(str(exc)+" Enter it again for session-only use.")

    def forget(self):
        self._invalidate_access()
        self.key.set("")
        try:
            forget_key()
            self._refresh()
        except Rejected:
            # Forget clears runtime credentials even if Windows cannot
            # confirm deleting the saved entry. Preserve both the actual
            # offline state and the separately recorded truthful warning.
            self._refresh()
        self.change()

    def offline(self):
        self._invalidate_access()
        self.key.set("")
        self.dialog.destroy()



class MicrophoneSetup:
    """Explicit local metadata chooser. Selecting a microphone never records."""

    def __init__(self,parent,on_change):
        from .audio_device import preferred_input
        self.parent=parent
        self.change=on_change
        self.closed=False
        self.choices=(None,)
        self.dialog=tk.Toplevel(parent)
        self.dialog.title("Aero Workbench · microphone settings")
        self.dialog.transient(parent)
        self.dialog.protocol("WM_DELETE_WINDOW",self.close)
        self.dialog.bind("<Escape>",lambda _event:self.close())
        body=ttk.Frame(self.dialog,padding=16)
        body.pack(fill="both",expand=True)
        choice=preferred_input()
        ttk.Label(body,text="Choose microphone for this process",font=("Segoe UI",14,"bold")).pack(anchor="w")
        ttk.Label(body,text="Current choice: "+(choice.label if choice else "System default"),
                  wraplength=480,justify="left").pack(anchor="w",pady=(8,3))
        ttk.Label(body,text="This lists local device metadata only. No microphone samples, provider connection, "
                  "device names sent online or persistent setting. The selected device is checked again when voice starts; "
                  "a missing or changed explicit device is not silently replaced.",
                  wraplength=480,justify="left").pack(anchor="w",pady=(0,8))
        self.picker=ttk.Combobox(body,values=("System default",),state="readonly",width=66)
        if choice is None:
            self.picker.current(0)
        else:
            self.picker.set("")  # Opening settings cannot silently reset the current selection.
        self.picker.pack(fill="x")
        self.status=tk.StringVar(value="Choose System default or refresh the available local input devices.")
        ttk.Label(body,textvariable=self.status,wraplength=480,justify="left").pack(anchor="w",pady=8)
        row=ttk.Frame(body)
        row.pack(fill="x")
        self.refresh_button=ttk.Button(row,text="Refresh devices",command=self.refresh)
        self.refresh_button.pack(side="left")
        self.use_button=ttk.Button(row,text="Use chosen microphone",command=self.use)
        self.use_button.pack(side="left",padx=8)
        ttk.Button(row,text="Cancel",command=self.close).pack(side="right")
        self.dialog.grab_set()

    def refresh(self):
        from .audio_device import list_input_devices,preferred_input
        self.refresh_button.configure(state="disabled")
        self.use_button.configure(state="disabled")
        self.status.set("Reading local microphone device metadata; no recording.")
        outcome=queue.Queue(maxsize=1)

        def worker():
            try:
                import sounddevice as sd
                outcome.put_nowait(list_input_devices(sd))
            except Exception:
                outcome.put_nowait(None)
        try:
            threading.Thread(target=worker,name="aero-mic-device-list",daemon=True).start()
        except Exception:
            outcome.put_nowait(None)

        def poll():
            if self.closed:
                return
            try:
                if not self.dialog.winfo_exists():
                    return
                devices=outcome.get_nowait()
            except queue.Empty:
                self.dialog.after(75,poll)
                return
            except tk.TclError:
                return
            self.choices=(None,)+tuple(devices or ())
            self.picker.configure(values=("System default",)+tuple(d.label for d in self.choices[1:]))
            current=preferred_input()
            if current in self.choices:
                self.picker.current(self.choices.index(current))
            else:
                self.picker.set("")
            self.status.set("Device metadata unavailable; current setting unchanged. Choose System default explicitly to reset."
                            if devices is None else
                            "Choose a listed device or System default, then Use chosen microphone. No recording has started.")
            self.refresh_button.configure(state="normal")
            self.use_button.configure(state="normal")
        self.dialog.after(75,poll)

    def use(self):
        from .audio_device import select_input
        index=self.picker.current()
        if not 0<=index<len(self.choices):
            self.status.set("Select a listed microphone or System default first.")
            return
        # No microphone capture here. The exact advertised choice is checked
        # again by the local audio backend before opening a stream.
        select_input(self.choices[index])
        self.change()
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed=True
        self.dialog.destroy()
        try:
            if self.parent.winfo_exists():
                self.parent.grab_set()
        except tk.TclError:
            pass
