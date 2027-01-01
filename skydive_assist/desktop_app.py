"""Original floating controller for consented real desktop tasks."""
from .provider_credentials import get_session_key
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog,filedialog
from pathlib import Path
from .session import Rejected
from .desktop_broker import DesktopBroker,TaskAuthorization,_same_state
from .desktop_runner import TaskRunner,native_notepad_diagnostic
from .desktop_planner import MODEL
from .floating_bar import FloatingBar
from .setup_ui import ProviderSetup
from .remote_dictation import transcribe
from .audio_meter import AudioMeter
from .emergency_stop import EmergencyHotkey,PanelHotkey,HOTKEY_DESCRIPTION,PANEL_HOTKEY_DESCRIPTION
from .manual_activity import ManualActivityGuard
from .live_guidance import run_live,capture_callback_pending,LiveFailure,MODEL as LIVE_MODEL
from .document_workflow import _selected_path
from .win32 import set_dpi_awareness


def _request_selected_activation(target,cancel,foreground,owner,activate,controller_pid):
    """One ordinary OS activation requested by explicit local user interaction.

    Do not inspect other applications or synthesize focus-bypass input.
    Validate the exact selected native identity immediately before the request;
    recheck the current foreground owner to respect intervening user activity.
    The caller still verifies actual foreground+input quietness before action.
    """
    if cancel.is_set():
        raise Rejected("Stopped before selected-app activation.")
    hwnd=target.identity.hwnd
    current=foreground()
    if current==hwnd:
        return True
    if owner(current)!=controller_pid:
        return False
    if target._window()!=hwnd:
        raise Rejected("Selected native window identity changed.")
    if cancel.is_set() or foreground()!=current or owner(current)!=controller_pid:
        return False
    activate(hwnd)
    return foreground()==hwnd


def _request_scoped_activation(old,new,cancel,foreground,activate,guard_ok,*,clock=time.monotonic):
    """One normal Windows activation across two explicit local task grants.

    No focus bypass, injected ALT, arbitrary process launch or OS security
    changes. If Windows denies activation or a third window takes foreground,
    fail safely. Guard/cancel remains active for the entire switch.
    """
    previous,requested=old.identity.hwnd,new.identity.hwnd
    if previous==requested or cancel.is_set() or guard_ok() is not True or foreground()!=previous:
        return False
    if old._window()!=previous or new._window()!=requested:
        raise Rejected("Exact approved app identity changed before switch.")
    if cancel.is_set() or guard_ok() is not True or foreground()!=previous:
        return False
    activate(requested)
    deadline=clock()+1.0
    while clock()<=deadline and not cancel.is_set() and guard_ok() is True:
        current=foreground()
        if current==requested:
            return new._window()==requested and foreground()==requested and not cancel.is_set() and guard_ok() is True
        if current!=previous:
            return False
        cancel.wait(.025)
    return False


class DesktopController:
    def __init__(self,root):
        self.root=root
        root.title("Aero Workbench — desktop session controls")
        root.geometry("720x550")
        root.minsize(620,430)
        self.target=None
        self.preview_frame=None
        self.retained_receipt=None
        self.worker=None
        self.kind=None
        self.broker=None
        self.cancel=threading.Event()
        self.lock=threading.Lock()
        self.generation=0
        self.stop_requested=False
        self.closing=False
        self.latest=None
        self.events=queue.Queue()
        self.history=[]
        self.meter=None
        self.phase="stopped"
        self.privacy="No screen / mic shared"
        self.setup=None
        self.semantic_panel=None
        self.agent_panel=None
        self.pending_guide=None
        self._terminal_media_status=None
        self.status=tk.StringVar(value="Open a supported app and select it.")
        self.panel_live_status=tk.StringVar(value="Current Live: stopped")
        self.panel_task_status=tk.StringVar(value="Current task: none")
        self.panel_heard_status=tk.StringVar(value="Heard/proposed task: none")
        self.bar=FloatingBar(root,self.submit,self.dictate,self.stop,self.settings,
                             self.show_panel,self.capture,self.start_session,
                             on_select=self.select_app,on_guide=self.show_guide,
                             on_use_heard=getattr(self,"use_heard",None),
                             on_control=getattr(self,"control_toggle",None),
                             on_control_press=getattr(self,"_command_press",None),
                             on_control_release=getattr(self,"_command_release",None),
                             on_control_abort=getattr(self,"_command_abort",None),
                             on_local_mute=getattr(self,"control_local_mute",None),
                             on_hands_free_pause=getattr(self,"control_hands_free_pause",None),
                             on_result_guide=getattr(self,"control_show_result_guide",None))
        self.hotkey=EmergencyHotkey(self.emergency_stop)
        hotkey_ok=self.hotkey.start()
        self.panel_requested=threading.Event()
        self.panel_hotkey=PanelHotkey(self.panel_requested.set)
        panel_hotkey_ok=self.panel_hotkey.start()
        pane=ttk.Frame(root,padding=18)
        pane.pack(fill="both",expand=True)
        ttk.Label(pane,text="Aero Workbench",font=("Segoe UI",18,"bold")).pack(anchor="w")
        ttk.Label(pane,text="Regular accessible controls. Use the local Notepad test to verify real typing and Save As "
                  "without Gemini or a prior preview. The floating bar is optional for this test.",
                  wraplength=620).pack(anchor="w",pady=8)
        ttk.Label(pane,textvariable=self.panel_live_status,wraplength=620).pack(anchor="w",pady=3)
        ttk.Label(pane,textvariable=self.panel_task_status,wraplength=620).pack(anchor="w",pady=3)
        ttk.Label(pane,textvariable=self.status,wraplength=620).pack(anchor="w",pady=6)
        ttk.Label(pane,text=("Emergency stop: "+HOTKEY_DESCRIPTION if hotkey_ok else
                           "Emergency global shortcut unavailable. Desktop task execution is disabled."),
                  wraplength=620).pack(anchor="w",pady=4)
        ttk.Label(pane,text=("Show these controls: "+PANEL_HOTKEY_DESCRIPTION if panel_hotkey_ok else
                           "Controls shortcut unavailable; use the Start menu Aero Workbench Controls entry when closed."),
                  wraplength=620).pack(anchor="w",pady=2)
        row=ttk.Frame(pane)
        row.pack(fill="x",pady=12)
        for text,fn in (("Open floating bar",self.show_bar),("Gemini setup",self.settings),
                        ("Stop",self.stop),("Exit",self.close)):
            ttk.Button(row,text=text,command=fn).pack(side="left",padx=4)
        controls=ttk.Frame(pane)
        controls.pack(fill="x",pady=(0,8))
        for text,fn in (("Target",self.select_app),("View",self.capture),("Start",self.start_session),("Voice chat",self.live),("Mic",self.dictate)):
            button=ttk.Button(controls,text=text,command=fn)
            button.pack(side="left",padx=4)
            if text=="Voice chat":self.panel_voice_chat_button=button
        entry_row=ttk.Frame(pane)
        entry_row.pack(fill="x",pady=(0,8))
        self.panel_entry=ttk.Entry(entry_row,textvariable=self.bar.input_var)
        self.panel_entry.pack(side="left",fill="x",expand=True)
        def submit_panel():
            value=self.bar.input_var.get().strip()
            if value and self.submit(value):
                self.bar.set_input("")
        ttk.Button(entry_row,text="Send",command=submit_panel).pack(side="right",padx=4)
        self.panel_entry.bind("<Return>",lambda _event:submit_panel())
        if hasattr(self,"use_heard"):
            self.panel_review_button=ttk.Button(controls,text="Review heard/proposed task",command=self.use_heard,state="disabled")
            self.panel_review_button.pack(side="left",padx=4)
            ttk.Label(pane,textvariable=self.panel_heard_status,wraplength=660).pack(anchor="w",pady=(0,8))
        if hasattr(self,"_command_press"):
            self.panel_command_button=ttk.Button(pane,text="Hold to command (optional Live mode)",state="disabled")
            self.panel_command_button.pack(anchor="w",pady=(0,6))
            self.panel_command_button.bind("<ButtonPress-1>",lambda _event:self._command_press())
            self.panel_command_button.bind("<ButtonRelease-1>",lambda _event:self._command_release())
            self.panel_command_button.bind("<KeyPress-space>",lambda _event:self._command_press())
            self.panel_command_button.bind("<KeyRelease-space>",lambda _event:self._command_release())
            self.panel_command_button.bind("<FocusOut>",lambda _event:self._command_abort())
        self.panel_native_button=ttk.Button(pane,text="Run local Notepad test (no AI)",command=self.native_check)
        self.panel_native_button.pack(anchor="w",pady=(0,8))
        self.panel_semantic_button=ttk.Button(pane,text="Explore ordinary app (read-only)",command=self.open_semantic)
        self.panel_semantic_button.pack(anchor="w",pady=(0,6))
        self.panel_agent_button=ttk.Button(pane,text="Dynamic scoped desktop agent",command=self.open_agent)
        self.panel_agent_button.pack(anchor="w",pady=(0,6))
        ttk.Label(pane,text="One test: choose a compatible fresh Notepad or launch a new one, choose a new .txt file, "
                  "approve exact synthetic text, then wait for actual verified readback. No prior Target/View required.",
                  wraplength=620).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW",self.show_bar)
        root.withdraw()
        self.bar.show()
        self._display("stopped","Live voice or select an app for a desktop task.",
                      "No screen / mic shared")
        root.after(45,self.poll)

    def _native_pending(self):
        # Standalone voice must not initialize the desktop automation adapter.
        module=sys.modules.get("skydive_assist.desktop_native")
        return bool(module and module.native_operation_pending())

    def _busy(self):
        return bool((self.worker and self.worker.is_alive()) or capture_callback_pending()
                    or self._native_pending())

    def _dialog_parent(self):
        # A regular visible controls window owns its dialogs; do not force
        # the user or accessibility tooling through a floating toolwindow.
        try:
            if self.root.winfo_viewable():
                return self.root
        except tk.TclError:
            pass
        return self.bar.window if self.bar.visible else self.root

    def _display(self,phase,message,privacy=None):
        self.phase=phase
        if privacy is not None:
            self.privacy=privacy
        self.status.set(str(message))
        self.bar.set_status(str(message),phase)
        self.bar.set_privacy(self.privacy)

    def _remember(self,text):
        self.history.append(str(text)[:600])
        self.history=self.history[-16:]
        self.bar.set_history(self.history)

    def _show_error(self,message,privacy="No screen / mic shared"):
        """Keep sanitized diagnostic readable, rather than clipping it in the bar."""
        self._remember(message)
        self._display("error",message,privacy)
        self.bar.show_activity()

    def show_panel(self):
        self.root.deiconify()
        self.root.lift()

    def show_bar(self):
        self.root.withdraw()
        self.bar.show()

    def open_semantic(self):
        if self._busy():
            self._display("paused","SEMANTIC-BUSY: Wait for active native work or cleanup.")
            return False
        if self.semantic_panel and not self.semantic_panel.closed:
            self.semantic_panel.window.lift()
            return True
        from .semantic_panel import SemanticPanel
        self.semantic_panel=SemanticPanel(self)
        return True

    def open_agent(self):
        if self._busy():
            return False
        if self.agent_panel and not self.agent_panel.closed:
            self.agent_panel.window.lift()
            return True
        from .agent_panel import AgentPanel
        self.agent_panel=AgentPanel(self)
        return True

    def settings(self):
        if self._busy():
            self._display(self.phase,"Stop the active task before changing provider setup.")
            return False
        if self.setup and self.setup.dialog.winfo_exists():
            self.setup.dialog.lift()
            return True
        def changed():
            self._display("idle","Provider setup changed. No request sent.", "No screen / mic shared")
        self.setup=ProviderSetup(self._dialog_parent(),changed,mode="settings")
        return True

    def _detach(self):
        if self.target is not None:
            try:
                self.target.close()
            except Exception:
                pass
        self.target=None
        self.preview_frame=None
        self.retained_receipt=None
        self.pending_guide=None
        self.bar.set_guide_available(False)
        self.bar.set_preview(None)

    def select_app(self):
        review_generation=self._review_generation()
        if self._busy():
            return False
        from .desktop_native import DesktopTarget,list_desktop_windows
        try:
            options=list_desktop_windows()
        except Exception as exc:
            self._display("error",str(exc) if isinstance(exc,Rejected) else "Compatible window discovery failed.")
            return False
        parent=self._dialog_parent()
        dialog=tk.Toplevel(parent)
        dialog.title("Select a verified application")
        dialog.transient(parent)
        ttk.Label(dialog,text="Launch a new isolated Microsoft Edge or Google Chrome profile, or select a fresh blank Notepad. "
                  "Personal browser profiles are excluded. No capture or provider transfer occurs from selection alone.",
                  wraplength=410).pack(padx=12,pady=10)
        choices=tk.Listbox(dialog,height=max(2,min(6,len(options))),exportselection=False)
        for option in options:
            choices.insert("end",option.label)
        choices.pack(fill="x",padx=12)
        picked=[]
        def choose():
            indices=choices.curselection()
            if indices:
                picked.append(options[indices[0]])
                dialog.destroy()
        ttk.Button(dialog,text="Select exact window",command=choose).pack(pady=8)
        def launch_edge():
            picked.append("launch_edge")
            dialog.destroy()
        ttk.Button(dialog,text="Launch isolated Microsoft Edge",command=launch_edge).pack(pady=(0,6))
        def launch():
            picked.append("launch_isolated")
            dialog.destroy()
        ttk.Button(dialog,text="Launch isolated Google Chrome",command=launch).pack(pady=(0,6))
        def launch_note():
            picked.append("launch_notepad")
            dialog.destroy()
        ttk.Button(dialog,text="Launch fresh Notepad",command=launch_note).pack(pady=(0,6))
        def semantic():
            picked.append("semantic")
            dialog.destroy()
        ttk.Button(dialog,text="Explore another ordinary app (read-only)",command=semantic).pack(pady=(0,6))
        def agent():
            picked.append("agent")
            dialog.destroy()
        ttk.Button(dialog,text="Dynamic scoped desktop agent",command=agent).pack(pady=(0,6))
        ttk.Button(dialog,text="Cancel",command=dialog.destroy).pack(pady=(0,8))
        dialog.grab_set()
        self.root.wait_window(dialog)
        if not picked or not self._review_valid(review_generation):
            return False
        if picked[0]=="launch_edge":
            return self._confirm_launch_edge()
        if picked[0]=="launch_isolated":
            return self._confirm_launch_chrome()
        if picked[0]=="launch_notepad":
            return self._confirm_launch_notepad()
        if picked[0]=="semantic":
            return self.open_semantic()
        if picked[0]=="agent":
            return self.open_agent()
        return self._install_target(picked[0])

    def _confirm_launch_chrome(self,pending_query=None,*,consent_guard=lambda:True):
        return self._confirm_launch_browser("chrome",pending_query,consent_guard=consent_guard)

    def _confirm_launch_edge(self,pending_query=None,*,consent_guard=lambda:True):
        return self._confirm_launch_browser("edge",pending_query,consent_guard=consent_guard)

    def _confirm_launch_browser(self,engine,pending_query=None,*,consent_guard=lambda:True):
        if engine not in ("chrome","edge"):return False
        label="Microsoft Edge" if engine=="edge" else "Google Chrome"
        review_generation=self._review_generation()
        if self._busy():
            return False
        if not messagebox.askyesno("Launch new isolated "+label+"?",
            "Open the installed signed "+label+" in a new temporary isolated profile with a single blank tab. "
            "No personal browser profile or website is shared. This explicitly launched browser stays open until you close it.",
            parent=self._dialog_parent()):
            return False
        if not self._review_valid(review_generation) or not consent_guard():
            self._display("paused","LOCAL-REVIEW: Stop or changed request invalidated the approval. Review again.")
            return False
        from .desktop_native import launch_fresh_app
        def run(cancel,generation):
            descriptor=launch_fresh_app(engine,cancel=cancel)
            if descriptor.browser_engine!=engine:raise Rejected("Selected browser engine changed; no target accepted.")
            with self.lock:
                if generation==self.generation and not cancel.is_set():
                    self.events.put_nowait((generation,"selected",descriptor))
                    if pending_query:
                        self.events.put_nowait((generation,"transcript",pending_query))
                    return True
        return self._start("launch",run,"acting","Launching verified isolated "+label+". Stop prevents any further action.",
                           "Local app launch only",review_generation=review_generation)

    def _confirm_launch_notepad(self,pending_text=None,*,consent_guard=lambda:True):
        review_generation=self._review_generation()
        if self._busy():
            return False
        if not messagebox.askyesno("Launch fresh Microsoft Notepad?",
            "Open the Windows Notepad application. Only a provably new blank single-tab window may be selected. "
            "If Windows restores older tabs, no document content will be captured or modified; you may need to open a new blank window manually. "
            "No typing or upload until separate task review.",
            parent=self._dialog_parent()):
            return False
        if not self._review_valid(review_generation) or not consent_guard():
            self._display("paused","LOCAL-REVIEW: Stop or changed request invalidated the approval. Review again.")
            return False
        from .desktop_native import launch_fresh_app
        def run(cancel,generation):
            descriptor=launch_fresh_app("notepad",cancel=cancel)
            with self.lock:
                if generation==self.generation and not cancel.is_set():
                    self.events.put_nowait((generation,"selected",descriptor))
                    if pending_text:
                        self.events.put_nowait((generation,"transcript",pending_text))
                    return True
        return self._start("launch",run,"acting","Launching verified fresh Notepad. Stop prevents further action.",
                           "Local app launch only",review_generation=review_generation)

    def _install_target(self,descriptor):
        from .desktop_native import DesktopTarget
        try:
            target=DesktopTarget(descriptor)
            self._detach()
            self.target=target
            label = {"edge":"Microsoft Edge", "chrome":"Google Chrome"}.get(target.identity.browser_engine, target.identity.app)
            self._display("idle","Selected "+label+". Click Capture, then focus the selected app.",
                          "No screen / mic shared")
            return True
        except Exception as exc:
            self._detach()
            self._display("error","TARGET-IDENTITY: "+(str(exc) if isinstance(exc,Rejected) else "Window identity could not be established."))
            return False

    def _foreground(self,target,cancel):
        from . import win32 as native
        import ctypes as C
        from ctypes import wintypes as W
        class LastInput(C.Structure):
            _fields_=[("cbSize",W.UINT),("dwTime",W.DWORD)]
        last=native.bind(native.u,"GetLastInputInfo",W.BOOL,C.POINTER(LastInput))
        ticks=native.bind(native.k,"GetTickCount",W.DWORD)
        set_foreground=native.bind(native.u,"SetForegroundWindow",W.BOOL,W.HWND)
        # This worker follows an explicit user click or task authorization.
        # Only the assistant itself holding foreground may request activation;
        # if the user moved to an unrelated application, never steal its focus.
        def owner(hwnd):
            pid=W.DWORD()
            if hwnd and native.GetPid(hwnd,C.byref(pid)):
                return pid.value
            return None
        _request_selected_activation(target,cancel,native.GetForegroundWindow,
                                     owner,set_foreground,os.getpid())
        deadline=time.monotonic()+12
        # Let the user finish the explicit focus gesture before arming the
        # physical-activity guard. Only inactivity elapsed time is read.
        while time.monotonic()<deadline:
            if cancel.is_set():
                raise Rejected("Stopped before foreground capture.")
            sample=LastInput(C.sizeof(LastInput),0)
            if (native.GetForegroundWindow()==target.identity.hwnd and last(C.byref(sample))
                    and ((ticks()-sample.dwTime)&0xffffffff)>=300):
                return
            cancel.wait(.04)
        raise Rejected("Windows did not activate the selected app. Click its title bar or taskbar, release mouse/keys, then retry Capture. No input sent.")

    def _switch_foreground(self,old,new,cancel,guard_ok):
        from . import win32 as native
        from ctypes import wintypes as W
        activate=native.bind(native.u,"SetForegroundWindow",W.BOOL,W.HWND)
        return _request_scoped_activation(old,new,cancel,native.GetForegroundWindow,activate,guard_ok)

    def _emit(self,generation,phase,message,frame=None):
        with self.lock:
            if generation!=self.generation or self.cancel.is_set():
                return
            if frame is not None:
                self.latest=(generation,frame)
            self.events.put_nowait((generation,phase,str(message)[:800]))

    def _new_cancel(self):
        return threading.Event()

    def _review_generation(self):
        with self.lock:
            return self.generation

    def _review_valid(self,generation):
        """An earlier modal can never grant authority after Stop/redirection."""
        with self.lock:
            return generation==self.generation and not self.stop_requested

    def _start(self,kind,fn,phase,message,privacy,*,review_generation=None):
        if self.closing or self._busy():
            return False
        self.pending_guide=None
        self.bar.set_guide_available(False)
        with self.lock:
            if (self.stop_requested or (review_generation is not None
                    and review_generation!=self.generation)):
                return False
            self.generation+=1
            generation=self.generation
            self.cancel=self._new_cancel()
            cancel=self.cancel
            self.stop_requested=False
            self.latest=None
            self.broker=None
            self.kind=kind
            self._terminal_media_status=None
        def run():
            try:
                fn(cancel,generation)
            except Exception as exc:
                if not cancel.is_set():
                    fallback=("LIVE-INTERNAL: unexpected local Live failure. Check audio/dependencies; no automatic retry."
                              if kind=="live" else "Operation failed safely. Inspect the selected app.")
                    detail=str(exc) if isinstance(exc,Rejected) else fallback
                    if kind=="live" and isinstance(exc,LiveFailure):
                        detail=f"LIVE-{exc.stage.upper()}/{exc.category.upper()}: "+detail
                    self._emit(generation,"error",detail)
            finally:
                with self.lock:
                    if generation==self.generation and self.broker:
                        self.broker.stop()
                        self.broker=None
        self.worker=threading.Thread(target=run,name="aero-desktop-"+kind,daemon=True)
        self.worker.start()
        self._display(phase,message,privacy)
        return True

    def _bind_broker(self,broker,cancel,generation):
        with self.lock:
            if cancel.is_set() or generation!=self.generation:
                broker.stop()
                return False
            self.broker=broker
            return True

    def _manual_takeover(self):
        self.emergency_stop()

    def capture(self):
        if self._busy():
            self._display("paused","VIEW-BUSY: Another task or native cleanup is still active.")
            return False
        if self.target is None:
            self._display("error","VIEW-TARGET: Select a compatible app before capture.")
            return False
        target=self.target
        self.preview_frame=None
        self.bar.set_preview(None)
        def run(cancel,generation):
            try:
                self._foreground(target,cancel)
            except Rejected as exc:
                raise Rejected("VIEW-FOCUS: "+str(exc)) from None
            if cancel.is_set():
                return
            try:
                frame=target.capture()
            except Rejected as exc:
                raise Rejected("VIEW-CAPTURE: "+str(exc)) from None
            if frame.identity!=target.identity:
                raise Rejected("VIEW-IDENTITY: Selected app identity changed.")
            self._emit(generation,"idle","Actual selected-app preview ready. Nothing sent to a provider.",frame)
        return self._start("capture",run,"capturing","Activating selected app. If needed click its title bar within 12 seconds.",
                           "Local capture only")

    def submit(self,objective,*,expected_app=None):
        review_generation=self._review_generation()
        if self._busy() or not isinstance(objective,str) or not objective.strip():
            return False
        launch=re.fullmatch(r"(?:open|launch|start)\s+(?:google\s+)?chrome(?:\s+and\s+(?:search(?:\s+for)?|find)\s+(.{1,200}))?[.!]?",objective.strip(),re.I)
        if launch and expected_app is None:
            return (self._review_local_exact("chrome",launch.group(1)) if launch.group(1)
                    else self._confirm_launch_chrome())
        edge_launch=re.fullmatch(r"(?:open|launch|start)\s+(?:microsoft\s+)?edge(?:\s+and\s+(?:search(?:\s+for)?|find)\s+(.{1,200}))?[.!]?",objective.strip(),re.I)
        if edge_launch and expected_app is None:
            return (self._review_local_exact("edge",edge_launch.group(1)) if edge_launch.group(1)
                    else self._confirm_launch_edge())
        note_launch=re.fullmatch(r"(?:open|launch|start)\s+(?:microsoft\s+)?notepad(?:\s+and\s+(?:type|write)\s+(.{1,1000}))?[.!]?",objective.strip(),re.I)
        if note_launch and expected_app is None:
            return (self._review_local_exact("notepad",note_launch.group(1)) if note_launch.group(1)
                    else self._confirm_launch_notepad())
        if expected_app is None and re.fullmatch(r"(?:save|save as|save document|save to desktop|save kar do)[.!]?",objective.strip(),re.I):
            return self._review_retained_save()
        if self.target is None or self.preview_frame is None:
            self._display("error","Select a fresh app and capture its local preview first.")
            return False
        if expected_app is not None and (self.target.identity.app!=("chrome" if expected_app=="edge" else expected_app)
                or expected_app in ("chrome","edge") and self.target.identity.browser_engine!=expected_app):
            self._display("error","Reviewed task target changed. Select the exact approved app again.")
            return False
        if not self.hotkey.available:
            self._display("error","Global emergency shortcut unavailable. Desktop execution disabled.")
            return False
        if not get_session_key():
            self._display("error","Configure your own Gemini key in Settings before authorizing a task.")
            return False
        parent=self._dialog_parent()
        identity=self.target.identity
        if identity.app=="chrome":
            query=simpledialog.askstring("Authorize public search","Enter the exact public Google search query:",
                                         initialvalue=objective,parent=parent)
            if not query:
                return False
            auth=TaskAuthorization(identity,"chrome_search",query=query,max_actions=4,ttl_seconds=120)
            scope="Perform this public Google search only:\n"+query
        elif identity.app=="notepad":
            dialog=tk.Toplevel(parent)
            dialog.transient(parent)
            dialog.title("Authorize literal fresh Notepad draft")
            ttk.Label(dialog,text="Review the exact non-sensitive text to type into the blank Notepad.",
                      wraplength=440).pack(padx=12,pady=8)
            editor=tk.Text(dialog,width=58,height=8,wrap="word")
            editor.insert("1.0",objective)
            editor.pack(padx=12,pady=5)
            picked=[]
            def accept():
                text=editor.get("1.0","end-1c")
                if text.strip():
                    picked.append(text)
                    dialog.destroy()
            ttk.Button(dialog,text="Use this draft",command=accept).pack(pady=5)
            ttk.Button(dialog,text="Cancel",command=dialog.destroy).pack(pady=(0,8))
            dialog.grab_set()
            self.root.wait_window(dialog)
            if not picked:
                return False
            selected=filedialog.asksaveasfilename(parent=parent,title="Authorize a NEW local .txt output (cancel to draft only)",
                                                  defaultextension=".txt",filetypes=[("Text files","*.txt")])
            path=None
            if selected:
                try:
                    path=str(_selected_path(selected))
                    if Path(path).exists():
                        raise Rejected("Existing file is not an authorized output. Choose a new name.")
                except Rejected as exc:
                    self._display("error",str(exc))
                    return False
            auth=TaskAuthorization(identity,"notepad_draft",draft_text=picked[0],save_path=path,
                                   max_actions=6,ttl_seconds=120)
            scope="Type the exact reviewed draft in this blank Notepad."
            if path:
                scope+="\nPerform native Save As only to this new path:\n"+path
        else:
            return False
        try:
            # Validate authorization locally before requesting any remote consent.
            from .desktop_broker import _validate_authorization
            _validate_authorization(auth)
        except Rejected as exc:
            self._display("error",str(exc))
            return False
        if not messagebox.askyesno("Authorize one selected-app task?",
            scope+"\n\nShare selected app snapshots and approved request content with Google Gemini for up to 120 seconds. "
            "Routine in-scope steps may execute without extra clicks; no unrelated windows, credentials, login, payment, messages, "
            "downloads, shell or existing file overwrite. Non-sensitive synthetic content only. "
            "Google free-tier content may improve products; quota/charges may apply. "
            "During this task, physical keyboard/mouse activity disarms the task; only activity flags are checked, never key content/coordinates logged. "
            "Stop or "+HOTKEY_DESCRIPTION+" disarms new input (already-in-flight input cannot be recalled). Continue?",
            parent=parent):
            return False
        if not self._review_valid(review_generation):
            return False
        target=self.target
        shown_preview=self.preview_frame
        def run(cancel,generation):
            broker=DesktopBroker(auth,target)
            if not self._bind_broker(broker,cancel,generation):
                return
            self._foreground(target,cancel)
            activity=ManualActivityGuard(self._manual_takeover)
            try:
                if not activity.start():
                    broker.stop()
                    raise Rejected("Manual activity guard unavailable; no autonomous desktop input authorized.")
                if cancel.is_set():
                    broker.stop()
                    return
                def on_guide(frame,action):
                    with self.lock:
                        if generation==self.generation and not cancel.is_set():
                            self.events.put_nowait((generation,"guide_ready",(frame,action)))
                runner=TaskRunner(broker,objective,
                    lambda phase,msg,frame=None:self._emit(generation,phase,msg,frame),
                    expected_preview=shown_preview,guard_ok=lambda:activity.available,
                    on_guide=on_guide)
                completed=runner.run()
                if not completed:
                    self._emit(generation,"paused","Task paused for user guidance; native completion not claimed.")
            finally:
                activity.close()
                if activity.pending:
                    self._emit(generation,"stopping","Awaiting passive activity guard cleanup; no new actions.")
                    while activity.pending:
                        time.sleep(.1)
        accepted=self._start("task",run,"capturing","Task authorized. Activating selected app; if needed focus it within 12 seconds.",
                             "Authorized app → Gemini",review_generation=review_generation)
        if accepted:
            self._remember("User task: "+objective)
        return accepted

    def _choose_local_task_target(self,app):
        """Read-only compatible window metadata; final user consent names exact target."""
        from .desktop_native import list_desktop_windows
        logical="chrome" if app=="edge" else app
        options=[item for item in list_desktop_windows() if item.application==logical
                 and (app not in ("chrome","edge") or item.browser_engine==app)]
        current=getattr(self.target,"descriptor",None)
        if current in options:
            return current
        if len(options)==1:
            return options[0]
        if not options:
            return "launch"
        parent=self._dialog_parent()
        dialog=tk.Toplevel(parent)
        dialog.transient(parent)
        dialog.title("Choose exact fresh application")
        ttk.Label(dialog,text="Choose the exact blank application to verify locally, or launch a new one. "
                  "No screen upload or action occurs from selection alone.",wraplength=410).pack(padx=12,pady=10)
        choices=tk.Listbox(dialog,height=min(8,len(options)),exportselection=False)
        for item in options:
            choices.insert("end",item.label)
        choices.pack(fill="x",padx=12)
        picked=[]
        def choose():
            indices=choices.curselection()
            if indices:
                picked.append(options[indices[0]])
                dialog.destroy()
        def launch():
            picked.append("launch")
            dialog.destroy()
        ttk.Button(dialog,text="Use selected window",command=choose).pack(pady=5)
        ttk.Button(dialog,text="Launch new verified blank application",command=launch).pack(pady=5)
        ttk.Button(dialog,text="Cancel",command=dialog.destroy).pack(pady=(0,8))
        dialog.grab_set()
        self.root.wait_window(dialog)
        return picked[0] if picked else None

    def _review_local_exact(self,app,objective,*,diagnostic=False,save_requested=False,consent_guard=lambda:True):
        """One explicit bounded local scope. Fresh observation occurs inside the task."""
        review_generation=self._review_generation()
        if self._busy():
            self._display("paused","LOCAL-BUSY: Another operation is still active or cleaning up. Stop or wait.")
            return False
        if not self.hotkey.available:
            self._display("error","LOCAL-HOTKEY: Emergency shortcut unavailable. No native input authorized.")
            return False
        if app not in {"notepad","chrome","edge"} or not isinstance(objective,str) or not objective.strip():
            self._display("error","LOCAL-SCOPE: Unsupported exact task.")
            return False
        engine=app if app in ("chrome","edge") else ""
        app="chrome" if engine else app
        try:
            from .desktop_broker import _plain
            if app=="notepad" and not _plain(objective,8000,multiline=True):
                raise Rejected("Review a bounded printable literal draft.")
            if app=="chrome" and (not _plain(objective,200) or objective!=objective.strip()):
                raise Rejected("Review a bounded exact public search query.")
        except Rejected as exc:
            self._display("error","LOCAL-SCOPE: "+str(exc))
            return False
        try:
            descriptor=self._choose_local_task_target(engine or app)
        except Rejected as exc:
            self._display("error","LOCAL-TARGET: "+str(exc))
            return False
        except Exception:
            self._display("error","LOCAL-TARGET: Could not enumerate verified compatible apps.")
            return False
        if descriptor is None:
            return False
        if not consent_guard():
            self._display("paused","LOCAL-REVIEW: Heard request changed before authorization.")
            return False
        parent=self._dialog_parent()
        path=None
        if app=="notepad" and (diagnostic or save_requested):
            selected=filedialog.asksaveasfilename(parent=parent,title="Choose a NEW local .txt output",
                                                  defaultextension=".txt",filetypes=[("Text files","*.txt")])
            if not selected:
                return False
            try:
                path=str(_selected_path(selected))
                if Path(path).exists():
                    raise Rejected("Output must be a new file; no overwrite.")
            except Rejected as exc:
                self._display("error","LOCAL-PATH: "+str(exc))
                return False
        target_label=("Launch a new verified blank "+({"edge":"Microsoft Edge","chrome":"Google Chrome"}.get(engine,app)) if descriptor=="launch" else "Use exact selected "+descriptor.label)
        details=("Type exactly this non-sensitive literal text:\n"+objective if app=="notepad"
                 else "Perform this exact public Google search:\n"+objective)
        if path:
            details+="\n\nCreate only this new local .txt using actual Notepad Save As:\n"+path
        if not messagebox.askyesno("Authorize one verified local task?",
            ("Synthetic local hardware diagnostic; not an AI task.\n" if diagnostic else "Reviewed exact spoken task.\n")
            +target_label+"\n\n"+details+
            "\n\nVerify fresh foreground/blank state locally, use actual bounded native actions, and verify the result. "
            "No Gemini planning or screenshot upload for this task. If a voice conversation is active, its separate consent still applies. No existing file overwrite or unrelated app. "
            "Physical input or Stop disarms further actions. Continue?",parent=parent):
            return False
        if not self._review_valid(review_generation) or not consent_guard():
            self._display("paused","LOCAL-REVIEW: Stop or changed request invalidated the approval. Review again.")
            return False
        # The user has now independently authorized the exact local task.
        # A natural Live end cannot revoke it. Native lease, physical input
        # guard and independent Stop still govern every dispatch.
        self._detach()
        def run(cancel,generation):
            from .desktop_native import DesktopTarget,launch_fresh_app
            from .desktop_runner import run_exact_scoped_task
            target=None
            stage="TARGET"
            activity=None
            try:
                if cancel.is_set():
                    return
                if descriptor=="launch":
                    stage="LAUNCH"
                    self._emit(generation,"acting","LOCAL-LAUNCH: Opening verified fresh "+({"edge":"Microsoft Edge","chrome":"Google Chrome"}.get(engine,app))+". No input sent.")
                    selected=launch_fresh_app(engine or app,cancel=cancel)
                else:
                    selected=descriptor
                if cancel.is_set():
                    return
                stage="TARGET"
                target=DesktopTarget(selected)
                if target.identity.app!=app or (engine and target.identity.browser_engine!=engine):
                    raise Rejected("Selected native app or browser engine differs from user-approved type.")
                stage="FOCUS"
                self._emit(generation,"capturing","LOCAL-FOCUS: Activating selected app. If Windows refuses, click its title bar and release input within 12 seconds.")
                self._foreground(target,cancel)
                activity=ManualActivityGuard(self._manual_takeover)
                stage="GUARD"
                if not activity.start():
                    raise Rejected("Manual activity guard unavailable. No native input authorized.")
                if cancel.is_set():
                    return
                stage="CAPTURE"
                self._emit(generation,"capturing","LOCAL-CAPTURE: Verifying actual fresh blank app and local screenshot. No upload.")
                preview=target.capture()
                if cancel.is_set() or not activity.available:
                    return
                if app=="notepad" and (preview.verified_text or preview.saved_path):
                    raise Rejected("Selected Notepad is not fresh blank; no input sent.")
                stage="BROKER"
                auth=TaskAuthorization(target.identity,"notepad_draft" if app=="notepad" else "chrome_search",
                    draft_text=objective if app=="notepad" else None,query=objective if app=="chrome" else None,
                    save_path=path,max_actions=2,ttl_seconds=120)
                broker=DesktopBroker(auth,target)
                if not self._bind_broker(broker,cancel,generation):
                    return
                def progress(phase,msg,frame=None):
                    nonlocal stage
                    if phase=="acting":
                        stage="EXECUTE"
                    self._emit(generation,phase,msg)
                result=run_exact_scoped_task(broker,preview,progress,guard_ok=lambda:activity.available)
                if not result.completed:
                    raise Rejected("Actual native completion was not verified.")
                if diagnostic:
                    if not result.frame.saved_sha256:
                        raise Rejected("No actual file digest verified.")
                    self._emit(generation,"idle","Native Notepad diagnostic PASSED: actual new file SHA-256 "+
                               result.frame.saved_sha256+". No Gemini request was made.")
                elif (app=="chrome" or (app=="notepad" and path is None)) and not cancel.is_set():
                    # Keep only verified local context, not action authority.
                    # UI owns transferred target and exact immutable receipt.
                    with self.lock:
                        if generation==self.generation and not cancel.is_set():
                            self.events.put_nowait((generation,"verified_context",(target,result)))
                            target=None
                return True
            except Rejected as exc:
                raise Rejected("LOCAL-"+stage+": "+str(exc)) from None
            except Exception:
                raise Rejected("LOCAL-"+stage+": unexpected local failure. No further input authorized.") from None
            finally:
                if activity:
                    activity.close()
                    while activity.pending:
                        time.sleep(.1)
                if target:
                    target.close()
        return self._start("native-check" if diagnostic else "exact-task",run,"capturing",
                           "LOCAL-AUTHORIZED: Preparing one exact verified local task.","Local native task • no upload",review_generation=review_generation)

    def _review_retained_save(self,*,consent_guard=lambda:True):
        """Save one previously verified unsaved draft, not an existing arbitrary file."""
        review_generation=self._review_generation()
        from .desktop_broker import DesktopReceipt
        target=self.target
        receipt=getattr(self,"retained_receipt",None)
        if (self._busy() or target is None or target.identity.app!="notepad" or type(receipt) is not DesktopReceipt
                or not receipt.completed or receipt.action.kind!="replace_text"
                or receipt.frame.identity!=target.identity or receipt.frame.saved_path):
            self._display("error","LOCAL-SAVE-CONTEXT: No current independently verified unsaved Notepad draft.")
            return False
        if not self.hotkey.available or not consent_guard():
            self._display("paused","LOCAL-SAVE-REVIEW: Emergency shortcut unavailable or review changed.")
            return False
        parent=self._dialog_parent()
        chosen=filedialog.asksaveasfilename(parent=parent,title="Choose a NEW .txt for the verified draft",
                                            defaultextension=".txt",filetypes=[("Text files","*.txt")])
        if not chosen:
            return False
        try:
            path=str(_selected_path(chosen))
            if Path(path).exists():
                raise Rejected("Choose a new .txt; no overwrite.")
        except Rejected as exc:
            self._display("error","LOCAL-SAVE-PATH: "+str(exc))
            return False
        literal=receipt.frame.verified_text
        if not messagebox.askyesno("Authorize one Save As of the verified draft?",
            "Save the exact previously verified unsaved Notepad draft:\n"+literal+
            "\n\nNew local .txt only:\n"+path+
            "\n\nFresh native verification and actual Save As only. No typing replacement, cloud upload or overwrite. Continue?",
            parent=parent):
            return False
        if not self._review_valid(review_generation) or not consent_guard() or self.target is not target or self.retained_receipt is not receipt:
            self._display("paused","LOCAL-SAVE-REVIEW: Current draft or user review changed.")
            return False
        def run(cancel,generation):
            from .desktop_runner import run_exact_scoped_task
            activity=None
            stage="FOCUS"
            try:
                self._foreground(target,cancel)
                activity=ManualActivityGuard(self._manual_takeover)
                stage="GUARD"
                if not activity.start():
                    raise Rejected("Manual input guard unavailable.")
                if cancel.is_set():
                    return
                stage="CAPTURE"
                preview=target.capture()
                stage="BROKER"
                auth=TaskAuthorization(target.identity,"notepad_save_draft",draft_text=literal,save_path=path,
                                       max_actions=1,ttl_seconds=120)
                broker=DesktopBroker(auth,target,prior_receipt=receipt)
                if not self._bind_broker(broker,cancel,generation):
                    return
                stage="EXECUTE"
                result=run_exact_scoped_task(broker,preview,
                            lambda phase,msg,frame=None:self._emit(generation,phase,msg),
                            guard_ok=lambda:activity.available)
                if not result.completed or not result.frame.saved_sha256:
                    raise Rejected("No verified actual Save As receipt.")
                return True
            except Rejected as exc:
                raise Rejected("LOCAL-SAVE-"+stage+": "+str(exc)) from None
            except Exception:
                raise Rejected("LOCAL-SAVE-"+stage+": unexpected local failure. No further input.") from None
            finally:
                if activity:
                    activity.close()
                    while activity.pending:
                        time.sleep(.1)
                target.close()
                with self.lock:
                    if generation==self.generation and not cancel.is_set():
                        self.events.put_nowait((generation,"detach_verified_context",target))
        accepted=self._start("exact-task",run,"capturing","LOCAL-SAVE: Verifying prior draft and new approved output.","Local native Save As only",review_generation=review_generation)
        if accepted:
            # Single-use actual receipt; even a stopped attempt cannot be
            # replayed via the UI. Fresh draft authorization is required.
            self.retained_receipt=None
        return accepted

    def native_check(self):
        return self._review_local_exact("notepad",
            "Aero Workbench real Notepad diagnostic.\nNative typing and Save As verification.",
            diagnostic=True,save_requested=True)

    def show_guide(self):
        review_generation=self._review_generation()
        if self._busy() or self.pending_guide is None or self.target is None:
            return False
        frame,action=self.pending_guide
        target=self.target
        if frame.identity!=target.identity or action.point is None:
            self._display("error","Selected guide point is stale.")
            return False
        label=action.text if len(action.text)<=60 and action.text.isprintable() else ""
        guide_description=("Show this exact reviewed guide label (may be clipped): "+label+". " if label else "Show a ring-only marker. ")
        if not messagebox.askyesno("Show a temporary native desktop guide?",
            "Highlight the verified suggested location in the selected app only. "+guide_description+
            "No click or text input will occur. Focus the selected app after confirmation; "
            "the highlight disappears on Stop, state change, focus loss or within 4.5 seconds.",
            parent=self._dialog_parent()):
            return False
        if not self._review_valid(review_generation):
            return False
        from .desktop_guide import DesktopGuide
        hwnd=self.bar.window.winfo_id()
        def run(cancel,generation):
            self._foreground(target,cancel)
            fresh=target.capture()
            if cancel.is_set() or not _same_state(frame,fresh):
                raise Rejected("Guide state changed. Request a fresh guide point.")
            guide=DesktopGuide(hwnd,target,fresh,action,cancel=cancel,label=label)
            try:
                guide.show()
                if not guide.visible:
                    raise Rejected("Actual native desktop guide could not be displayed.")
                self._emit(generation,"acting","Actual native guide visible; no input sent.")
                while guide.visible and not cancel.wait(.05):
                    pass
                self._emit(generation,"idle","Native guide dismissed. No input sent.")
            finally:
                guide.close()
                while guide.pending:
                    time.sleep(.05)
        return self._start("guide",run,"capturing","Focus the approved app to show the temporary guide.",
                           "Local guide • no upload",review_generation=review_generation)

    def dictate(self):
        review_generation=self._review_generation()
        if self._busy():
            self.stop()
            return False
        if not get_session_key():
            self._display("error","Configure Gemini in Settings to dictate.")
            return False
        if not messagebox.askyesno("Dictate a request?",
            "Record up to five seconds and send only that microphone audio to Gemini for transcription. "
            "No screen or action is sent. Verify/edit the words before authorizing a desktop task.",
            parent=self._dialog_parent()):
            return False
        if not self._review_valid(review_generation):
            return False
        self.meter=AudioMeter()
        meter=self.meter
        def run(cancel,generation):
            try:
                words=transcribe(MODEL,cancel,meter,consent=True)
                with self.lock:
                    if generation==self.generation and not cancel.is_set():
                        self.events.put_nowait((generation,"transcript",words))
            finally:
                meter.close()
        return self._start("dictation",run,"connecting","Speak your request. Stop cancels transcription.",
                           "Mic audio → Gemini",review_generation=review_generation)

    def start_session(self):
        """Primary Start opens the actual scoped Talk & Act consent path.

        The concurrent controller owns authority and Stop. The base controller
        retains its speech-only path when native concurrent control is absent.
        """
        control=getattr(self,"control_toggle",None)
        return control(simple=True) if callable(control) else self.live()

    def _choose_live_mode(self,screen_available,*,compatibility=False):
        """Explicit microphone consent; screen sharing is optional and off by default."""
        parent=self._dialog_parent()
        dialog=tk.Toplevel(parent)
        dialog.title("Start conversation")
        dialog.transient(parent)
        body=ttk.Frame(dialog,padding=16)
        body.pack(fill="both",expand=True)
        ttk.Label(body,text="Start a conversation",font=("Segoe UI",14,"bold")).pack(anchor="w")
        ttk.Label(body,text=("Talk naturally and ask for tasks. Any proposed desktop work still needs your review; "
                             if compatibility else "Talk naturally and hear spoken replies. ")+
                  "The standard session lasts two minutes and shares microphone audio with Gemini, not your screen. "
                  "Stop ends the session. Use non-sensitive content and headphones. Google quota and data-use terms apply.",
                  wraplength=440).pack(anchor="w",pady=(6,10))
        mode=tk.StringVar(master=dialog,value="audio")
        duration=tk.StringVar(master=dialog,value="120")
        # The normal start has one explicit microphone consent, without
        # requiring a provider-mode or duration choice. Advanced modes
        # remain reachable for users who need them; no screen sharing is
        # selected or started by default.
        advanced=ttk.Frame(body)
        if compatibility:
            ttk.Radiobutton(advanced,text="Voice only — compatibility (no speech transcript)",variable=mode,value="compat").pack(anchor="w",pady=3)
            ttk.Label(advanced,text="Same audio-only setup as v0.3.1. Use this for a controlled voice connection test. Typed tasks remain available; spoken task review is not enabled.",
                      wraplength=435).pack(anchor="w",pady=(0,5))
            ttk.Radiobutton(advanced,text="Voice + reviewed spoken tasks (Gemini task requests)",variable=mode,value="audio").pack(anchor="w",pady=3)
            ttk.Label(advanced,text="Gemini can propose selected-app navigation goals or exact Notepad/public Chrome tasks, not execute them directly. Review and authorize the actual work. No automatic retry or mode switching.",
                      wraplength=435).pack(anchor="w",pady=(0,5))
            ttk.Radiobutton(advanced,text="Hold to command — deliberate microphone turn",variable=mode,value="command").pack(anchor="w",pady=3)
            ttk.Label(advanced,text="Optional manual-VAD mode: microphone audio is sent only while you hold the visible command button. "
                      "Uses strict provider offset checks; an absent or ambiguous transcript stays blocked. Review the exact heard objective before any action. No fallback or ambient command execution.",
                      wraplength=435).pack(anchor="w",pady=(0,5))
            ttk.Radiobutton(advanced,text="Voice + transcript only (diagnostic, no task tool)",variable=mode,value="transcript").pack(anchor="w",pady=3)
        else:
            ttk.Radiobutton(advanced,text="Voice only • no screenshot or desktop action",variable=mode,value="audio").pack(anchor="w",pady=3)
        screen=ttk.Radiobutton(advanced,text="Voice + explicitly reviewed selected-app preview",variable=mode,value="screen")
        screen.pack(anchor="w",pady=3)
        if not screen_available:
            screen.configure(state="disabled")
            ttk.Label(advanced,text="To attach a screen later, Select an app and View its local preview.",
                      wraplength=435).pack(anchor="w",pady=(0,5))
        else:
            ttk.Label(advanced,text="Optional app-only images at most once per second. Focus/state changes stop capture. Separately authorized desktop tasks may share verified frames while running.",
                      wraplength=435).pack(anchor="w",pady=(0,5))
        row=ttk.Frame(advanced)
        row.pack(fill="x",pady=(5,8))
        ttk.Label(row,text="Session maximum:").pack(side="left")
        durations=ttk.Combobox(row,textvariable=duration,values=("30","60","120","180","300"),
                                state="readonly",width=7)
        durations.pack(side="left",padx=7)
        ttk.Label(row,text="seconds (Stop earlier anytime)").pack(side="left")
        def update(*_):
            values=("30","60","120") if mode.get()=="screen" else ("30","60","120","180","300")
            durations.configure(values=values)
            if duration.get() not in values:
                duration.set("120")
        mode.trace_add("write",update)
        picked=[]
        def accept():
            selected=mode.get()
            allowed=(selected=="screen" and screen_available or selected=="audio"
                     or selected in {"compat","transcript","command"} and compatibility)
            limits=(30,60,120) if selected=="screen" else (30,60,120,180,300)
            if not allowed or int(duration.get()) not in limits:
                return
            picked.append((selected,int(duration.get())))
            dialog.destroy()
        buttons=ttk.Frame(body)
        expanded=False
        def toggle_advanced():
            nonlocal expanded
            expanded=not expanded
            if expanded:
                advanced.pack(fill="x",before=buttons,pady=(3,5))
            else:
                # A hidden advanced selection must never silently retain a
                # broader screen/mode or longer session permission.
                mode.set("audio")
                duration.set("120")
                advanced.pack_forget()
            advanced_button.configure(text="Hide advanced" if expanded else "Advanced")
        advanced_button=ttk.Button(body,text="Advanced",command=toggle_advanced)
        advanced_button.pack(anchor="w",pady=(0,4))
        buttons.pack(fill="x",pady=(8,0))
        ttk.Button(buttons,text="Start (consent)",command=accept).pack(side="left")
        ttk.Button(buttons,text="Cancel",command=dialog.destroy).pack(side="right")
        dialog.bind("<Escape>",lambda _event:dialog.destroy())
        dialog.grab_set()
        self.root.wait_window(dialog)
        return picked[0] if picked else None

    def live(self):
        review_generation=self._review_generation()
        if self._busy():
            self.stop()
            return False
        if not get_session_key().strip():
            self._show_error("LIVE-KEY: No Gemini API key configured. Open Settings, enter your own key, then start Live. No microphone or network was opened.")
            return False
        available=(self.target is not None and self.preview_frame is not None
                   and self.preview_frame.identity==self.target.identity)
        choice=self._choose_live_mode(available)
        if choice is None:
            return False
        mode,seconds=choice
        attached=mode=="screen"
        if attached and not available:
            self._show_error("LIVE-SCREEN: No current approved selected-app preview. Use voice only or capture an app first.")
            return False
        if mode not in {"audio","screen"} or type(seconds) is not int or not 1<=seconds<=(120 if attached else 300):
            self._show_error("LIVE-SESSION: Invalid session duration or sharing mode. Try again.")
            return False
        # Voice-only is the default and never touches a desktop target.
        target=self.target if attached else None
        snapshot=self.preview_frame if attached else None
        if not self._review_valid(review_generation):
            return False
        self.meter=AudioMeter()
        meter=self.meter
        def run(cancel,generation):
            try:
                if cancel.is_set():
                    return
                frame_png=None
                frame_source=None
                if attached:
                    try:
                        self._foreground(target,cancel)
                        current=target.capture()
                        if not _same_state(snapshot,current):
                            raise Rejected("Selected app changed after consent.")
                    except Rejected:
                        raise Rejected("LIVE-SCREEN: Approved app changed or lost foreground. Recapture or choose voice only.") from None
                    frame_png=current.png
                    def source():
                        if cancel.is_set():
                            raise Rejected("Live stopped.")
                        frame=target.capture()
                        if frame.identity!=snapshot.identity:
                            raise Rejected("Live selected app changed.")
                        self._emit(generation,"listening","Live selected-app frame refreshed.",frame)
                        return frame.png
                    frame_source=source
                def status(msg):
                    # Protocol stage messages are sanitized by run_live.
                    lower=msg.lower()
                    phase=("idle" if ("stopped" in lower or "session ended" in lower
                                    or "time limit reached" in lower or "guidance reached" in lower)
                           else "listening" if "microphone active" in lower or "guidance active" in lower or "audio active" in lower
                                                or "voice reply received" in lower or "microphone pcm sent" in lower
                           else "connecting")
                    self._emit(generation,phase,msg)
                run_live(LIVE_MODEL,frame_png,cancel,status,
                         seconds=seconds,frame_source=frame_source,meter=meter)
            finally:
                meter.close()
        return self._start("live",run,"connecting",
                           "Focus selected app. Starting consented Live." if attached else "Starting Gemini Live voice only; no screen attached.",
                           "Mic + app → Gemini" if attached else "Mic only → Gemini",review_generation=review_generation)

    def emergency_stop(self):
        """Safe from registered hotkey thread; no Tk or waiting on active OS calls."""
        with self.lock:
            self.cancel.set()
            if self.broker is not None:
                self.broker.stop()
            self.generation+=1
            self.latest=None
            self.stop_requested=True

    def stop(self):
        self.emergency_stop()
        self._invalidate_semantic_scope()
        self.preview_frame=None
        self.pending_guide=None
        self.bar.set_guide_available(False)
        self.bar.set_preview(None)
        self._display("stopping" if self._busy() else "stopped","Stopped; no new input authorized. Waiting for any in-flight cleanup.",
                      "Stopping • no new input" if self._busy() else "No screen / mic shared")

    def _invalidate_semantic_scope(self):
        for name in ("semantic_panel","agent_panel"):
            panel=getattr(self,name,None)
            if panel and not panel.closed:
                panel.invalidate_scope()

    def poll(self):
        if getattr(self,"panel_requested",None) is not None and self.panel_requested.is_set() and not self.closing:
            self.panel_requested.clear()
            self.show_panel()
        if self.closing and not self._busy():
            self._finish_close()
            return
        with self.lock:
            generation=self.generation
            stopped=self.stop_requested
            latest=self.latest
            self.latest=None
        if latest and latest[0]==generation and not stopped and not self.cancel.is_set():
            self.preview_frame=latest[1]
            self.bar.set_preview(latest[1].png)
        while True:
            try:
                gen,phase,message=self.events.get_nowait()
            except queue.Empty:
                break
            if gen!=generation or gen!=self.generation or stopped or self.cancel.is_set():
                if phase=="verified_context":
                    message[0].close()
                continue
            if phase=="verified_context":
                retained,receipt=message
                self._detach()
                self.target=retained
                self.retained_receipt=receipt
                self.preview_frame=receipt.frame
                self.bar.set_preview(receipt.frame.png)
                result_name="unsaved Notepad draft" if retained.identity.app=="notepad" else "public Google search result"
                self._display("idle","Verified "+result_name+" retained locally. New actions require new review; View refreshes current state.",
                              "Verified local context • no upload")
            elif phase=="detach_verified_context":
                if self.target is message:
                    self._detach()
            elif phase=="selected":
                self._install_target(message)
            elif phase=="guide_ready":
                self.pending_guide=message
                self.bar.set_guide_available(True)
                self._remember("A verified guidance point is available. Desktop guide requires a separate explicit display choice.")
            elif phase=="transcript":
                self.bar.set_input(message)
                self._display("idle","Transcript ready. Review/edit it before authorizing a task.")
            else:
                if phase in {"idle","error"} and self.kind in {"dictation","live"}:
                    # Keep a specific duration/no-response diagnosis rather
                    # than replacing it with a generic final "stopped" event.
                    if (phase=="idle" and message=="Live guidance stopped."
                            and self._terminal_media_status is not None):
                        phase,message=self._terminal_media_status
                    self._terminal_media_status=(phase,message)
                    if self._busy():
                        self._display("stopping","Finishing media cleanup. "+message,
                                      "Media cleanup • no new stream")
                    else:
                        self._display(phase,message,"No screen / mic shared")
                    self._remember(message)
                    if phase=="error":
                        self.bar.show_activity()
                else:
                    self._display(phase,message)
                    if phase in {"idle","paused","error"} or "independently verified" in message:
                        self._remember(message)
                    if phase=="error":
                        self.bar.show_activity()
        if stopped:
            self._invalidate_semantic_scope()
            self.preview_frame=None
            self.pending_guide=None
            self.bar.set_guide_available(False)
            self.bar.set_preview(None)
            if self._busy():
                self._display("stopping","Stopped. No new input; waiting for in-flight cleanup.","Stopping • no new input")
            else:
                with self.lock:
                    self.stop_requested=False
                    self.broker=None
                self._detach()
                self._display("stopped","Stopped. Select an app again for a new task.","No screen / mic shared")
        elif (capture_callback_pending() or self._native_pending()) and not (self.worker and self.worker.is_alive()):
            self._display("stopping","Local selected-app capture is still completing; no transmission.","Local cleanup • no upload")
        elif self._busy() and self.kind in {"dictation","live"} and self.meter is not None:
            phase,level,sample=self.meter.reading_sample()
            if self._terminal_media_status is None and phase in {"listening","speaking"}:
                # Meter changes never overwrite the real stage diagnostic.
                self._display(phase,self.status.get())
            self.bar.set_audio_level(level if self._terminal_media_status is None and sample is not None else None,
                                     sample=sample)
        elif not self._busy() and self.kind:
            terminal=self._terminal_media_status
            self._terminal_media_status=None
            self.kind=None
            self.bar.set_audio_level(None)
            self.privacy="Local preview • no transfer" if self.preview_frame else "No screen / mic shared"
            self.bar.set_privacy(self.privacy)
            if terminal:
                self._display(terminal[0],terminal[1],self.privacy)
                if terminal[0]=="error":
                    self.bar.show_activity()
            elif self.phase in {"capturing","connecting","thinking","acting","listening","speaking","stopping"}:
                self._display("idle","Operation ended. Review actual status; no further actions are queued.",self.privacy)
        self.root.after(45,self.poll)

    def close(self):
        if not self.closing:
            self.closing=True
            self.stop()
        if not self._busy():
            self._finish_close()

    def _finish_close(self):
        for name in ("semantic_panel","agent_panel"):
            panel=getattr(self,name,None)
            if panel and not panel.closed:
                panel.close(parent_closing=True)
        self._detach()
        self.hotkey.close()
        self.panel_hotkey.close()
        self.bar.set_status("Stopped","stopped")
        self.bar.close()
        self.root.destroy()

def main(*,controls=False):
    from .provider_credentials import load_remembered_key
    load_remembered_key()
    set_dpi_awareness()
    root=tk.Tk()
    from .concurrent_controller import ConcurrentDesktopController
    controller=ConcurrentDesktopController(root)
    if controls:
        controller.show_panel()
    root.mainloop()
