"""User-facing dynamic selected-app agent; separate from literal task adapters."""
import io
import queue
import time
import os
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import Image,ImageTk
from .semantic_panel import SemanticPanel
from .session import Rejected
from .manual_activity import ManualActivityGuard

class AgentPanel(SemanticPanel):
    """Reuse only the presentation and local preview lifecycle, not read-only policy."""
    def __init__(self,controller):
        self.agent_mode=True
        self.goals=()
        self.literal_choices=()
        super().__init__(controller)
        self.window.title("Aero Workbench — scoped semantic desktop agent")
        self.window.geometry("820x760")
        self.window.minsize(680,650)
        self.question.set("Navigate the selected application toward my goal.")
        self.ask_button.configure(text="Review and start agent")
        self.marker_button.pack_forget()
        parent=self.marker_button.master
        ttk.Button(parent,text="Review spoken goal and start",command=self.use_heard).pack(side="left")
        self.goal_var=tk.StringVar(master=self.window,value="User reviews final result (no automatic objective claim)")
        self.goal_picker=ttk.Combobox(parent,textvariable=self.goal_var,state="readonly",width=46)
        self.goal_picker.pack(side="left",padx=4)
        literal_row=ttk.LabelFrame(self.window,text="Exact local literal (fresh blank Notepad only; never sent as a writable model instruction)")
        literal_row.pack(fill="x",padx=12,pady=(0,8))
        self.literal_input=tk.Text(literal_row,height=3,wrap="word")
        self.literal_input.pack(fill="x",padx=5,pady=3)
        self._set_goals(None)
        self.status.set("Select a compatible ordinary local app; preview first, then approve one bounded navigation task.")

    def _clear_preview(self):
        super()._clear_preview()
        if hasattr(self,"goal_picker"):
            self._set_goals(None)
        if hasattr(self,"literal_input"):
            self.literal_input.delete("1.0","end")

    def _set_goals(self,frame):
        from .agent_session import GoalCheck
        choices=[("User reviews final result (no automatic objective claim)",None)]
        if frame:
            for c in frame.controls:
                tag=f"{c.role} {c.name or c.id[-8:]}"
                if c.expanded is not None:
                    for value in (True,False):
                        choices.append((f"{tag}: {'expanded' if value else 'collapsed'}",GoalCheck(c.id,"expanded",value)))
                if c.selected is not None:
                    choices.append((f"{tag}: selected",GoalCheck(c.id,"selected",True)))
                for field,label in (("scroll_vertical","vertical"),("scroll_horizontal","horizontal")):
                    if getattr(c,field) is not None:
                        for value in (0.,100.):
                            choices.append((f"{tag}: {label} {int(value)}%",GoalCheck(c.id,field,value)))
        self.goals=tuple(choices)
        self.goal_picker.configure(values=tuple(x[0] for x in choices))
        self.goal_picker.current(0)

    def refresh(self):
        if self.closed or self.controller._busy():
            return
        from .agent_native import list_agent_windows,list_literal_windows
        try:
            self.literal_choices=list_literal_windows()
            self.options=tuple(list_agent_windows())+tuple(self.literal_choices)
            self.choices.delete(0,"end")
            for d in self.options:
                self.choices.insert("end",("Fresh literal editor: " if d in self.literal_choices else "Navigation: ")+d.label)
            self.status.set("Select one verified compatible ordinary application."
                if self.options else "AGENT-TARGET: No verified compatible ordinary application.")
        except Exception:
            self.status.set("AGENT-TARGET: Compatibility enumeration failed.")

    def use_heard(self):
        """Actual provider-input transcript, reviewed as text, not model authority."""
        c=self.controller
        if self.closed or c._busy() or not getattr(c,"heard",None) or not getattr(c,"media_lease",None):
            self.status.set("AGENT-VOICE: No current heard input ready for review.")
            return False
        voice_revision=c.voice_revision
        try:
            value=c.coordinator.reviewed_text(c.media_lease,c.heard.revision)
        except Rejected:
            self.status.set("AGENT-VOICE: Heard input changed. Speak again.")
            return False
        if voice_revision!=c.voice_revision:
            return False
        self.question.set(value)
        self.status.set("Review the actual heard goal in the authorization dialog. Nothing has executed.")
        # The same exact scoped review handles typed or heard objectives; no
        # second copy/send action and no direct authority from transcription.
        return self.ask(expected_voice_revision=voice_revision)

    def capture(self):
        c=self.controller
        generation=c._review_generation()
        if self.closed or c._busy():
            return False
        selected=self.choices.curselection()
        if not selected or selected[0]>=len(self.options):
            self.status.set("AGENT-TARGET: Choose exact compatible app.")
            return False
        descriptor=self.options[selected[0]]
        literal=descriptor in self.literal_choices
        if not messagebox.askyesno("Preview exact app locally?",
            "Capture the selected foreground ordinary app "+descriptor.label+
            " locally, including visible control roles and available verified semantic navigation patterns. "
            "No provider transfer or action. Close private or sensitive content first.",parent=self.window):
            return False
        if self.closed or not c._review_valid(generation):
            return False
        self._clear_preview()
        def work(cancel,gen):
            from .agent_native import AgentNativeTarget,LiteralEditTarget
            target=None
            try:
                target=LiteralEditTarget(descriptor) if literal else AgentNativeTarget(descriptor)
                c._foreground(target,cancel)
                if not self._valid_generation(cancel,gen):
                    return
                observation=target.observe()
                from .agent_session import validate_observation
                validate_observation(observation,target.identity)
                if self._publish(gen,"frame",(target,observation)):
                    target=None
                c._emit(gen,"idle","Actual selected-app navigation preview ready locally.",None)
            finally:
                if target:
                    target.close()
        return c._start("agent-preview",work,"capturing","Observing selected app locally.","Local preview • no upload",review_generation=generation)

    def ask(self,*,expected_voice_revision=None,consent_guard=lambda:True):
        from .agent_session import AgentSession,PolicyBroker
        from .agent_runner import run_agent
        c=self.controller
        generation=c._review_generation()
        voice_revision=getattr(c,"voice_revision",None)
        if not consent_guard() or (expected_voice_revision is not None and expected_voice_revision!=voice_revision):
            return False
        if self.closed or c._busy() or self.target is None or self.frame is None:
            self.status.set("AGENT-REVIEW: Capture fresh selected app first.")
            return False
        if not c.hotkey.available or not os.environ.get("GEMINI_API_KEY","").strip():
            self.status.set("AGENT-SETUP: Emergency hotkey and own Gemini key are required.")
            return False
        target,reviewed=self.target,self.frame
        objective=self.question.get().strip()
        if not objective or len(objective)>1000 or not objective.isprintable():
            self.status.set("AGENT-REVIEW: Enter a bounded non-sensitive goal.")
            return False
        if reviewed.identity!=target.identity or not 0<=time.monotonic()-reviewed.captured_at<=30:
            self.status.set("AGENT-REVIEW: Local preview expired (30 seconds). Capture again.")
            return False
        from .agent_native import LiteralEditTarget
        edit_mode=isinstance(target,LiteralEditTarget)
        literal_text=""
        literal_control_id=None
        allowed_ops=("scroll","expand","collapse","select")
        if edit_mode:
            literal_text=self.literal_input.get("1.0","end-1c")
            editors=[x for x in reviewed.controls if "edit" in x.capabilities]
            if (not literal_text.strip() or len(literal_text)>1000
                    or any(not c.isprintable() and c not in "\n\t" for c in literal_text) or len(editors)!=1):
                self.status.set("AGENT-EDIT: Enter exact non-sensitive literal text and select a proven fresh blank editor.")
                return False
            literal_control_id=editors[0].id
            allowed_ops=("edit",)
        index=self.goal_picker.current()
        goal=self.goals[index][1] if 0<=index<len(self.goals) else None
        goal_description=self.goals[index][0] if 0<=index<len(self.goals) else "User review only"
        if edit_mode:
            goal=None
            goal_description="Exact independently read-back authorized literal"
        action_description=("One exact fresh blank local editor write:\n"+literal_text+
            "\nThe separate exact literal box is not sent; the goal and initial reviewed image are sent, so do not include private text in the goal. The planner may only propose the verified editor operation. "
            "No Save As, existing document edit, other control, or second write."
            if edit_mode else "Up to 8 routine semantic scroll, expand, collapse or tab selection operations over 120 seconds in this one app. "
            "Unknown controls, input, file edits, arbitrary clicks, online/account/sensitive actions and app switching are excluded. ")
        if not messagebox.askyesno("Authorize one bounded desktop agent session?",
            "Exact app: "+target.identity.label+"\nUser goal: "+objective+
            "\nIndependent final check: "+goal_description+
            "\n\n"+action_description+
            " Each operation uses fresh UIA identity/state, trusted pattern and independent postcondition checks. "
            "Send selected-app previews, bounded visible control metadata and this goal to Google Gemini "
            "during the session, subject to provider usage terms; eligible free-tier content may be used to improve Google products. No paid fallback. No other windows or broad screen. "
            "Local preview review is limited to 30 seconds; every action is independently recaptured fresh. "
            "Physical user input, new voice input or Stop disarms future operations. "
            "Review exact local screenshot in full before authorizing; unknown apps may show private content. Continue?",
            parent=self.window):
            return False
        if (self.closed or not consent_guard() or not c._review_valid(generation) or getattr(c,"voice_revision",None)!=voice_revision
                or self.target is not target or self.frame is not reviewed or not 0<=time.monotonic()-reviewed.captured_at<=30):
            return False
        def work(cancel,gen):
            guard=None
            try:
                scope=AgentSession(target.identity,objective,gen,time.monotonic(),goal=goal,allowed_ops=allowed_ops,
                                   max_actions=1 if edit_mode else 8,
                                   literal_text=literal_text if edit_mode else None,literal_control_id=literal_control_id)
                c._foreground(target,cancel)
                guard=ManualActivityGuard(c._manual_takeover)
                if not guard.start():
                    raise Rejected("AGENT-GUARD: Physical activity cancellation unavailable.")
                def active():
                    if not self._valid_generation(cancel,gen) or not guard.available:
                        return False
                    from . import win32 as native
                    return (native.GetForegroundWindow()==target.identity.hwnd
                            and target._window()==target.identity.hwnd
                            and native.GetForegroundWindow()==target.identity.hwnd)
                broker=PolicyBroker(scope,target,guard_ok=active)
                if not c._bind_broker(broker,cancel,gen):
                    return
                def emit(phase,msg,obs=None):
                    if self._valid_generation(cancel,gen):
                        self._publish(gen,"progress",(msg,obs))
                        c._emit(gen,phase,msg,None)
                return run_agent(broker,reviewed,emit,guard_ok=active)
            except Rejected as exc:
                self._publish(gen,"error","AGENT: "+str(exc))
                raise
            finally:
                if guard:
                    guard.close()
                    while guard.pending:
                        time.sleep(.05)
        if hasattr(c,"scope_voice_revision"):
            c.scope_voice_revision=voice_revision
        try:
            return c._start("general-agent",work,"acting","Authorized bounded navigation session.","Selected app → Gemini",review_generation=generation)
        finally:
            if hasattr(c,"scope_voice_revision"):
                c.scope_voice_revision=None

    def _render(self,frame,*,initial=False):
        self.frame=frame
        with Image.open(io.BytesIO(frame.png),formats=["PNG"]) as im:
            im.thumbnail((420,275))
            self.image=ImageTk.PhotoImage(im.copy(),master=self.window)
        self.preview.configure(image=self.image,text="")
        self._text(self.controls,"\n".join(f"{c.id}: {c.role} {c.name} [{', '.join(c.capabilities)}]" for c in frame.controls))
        self.full_button.configure(state="normal")
        if initial:
            self.ask_button.configure(state="normal")
            self._set_goals(frame)
        else:
            self.ask_button.configure(state="disabled")

    def poll(self):
        while True:
            try:
                gen,kind,value=self.events.get_nowait()
            except queue.Empty:
                break
            if self.closed or gen!=self.controller.generation or self.controller.cancel.is_set():
                if kind=="frame":
                    value[0].close()
                continue
            if kind=="frame":
                self.target,frame=value
                self._render(frame,initial=True)
                self.status.set("Actual local preview ready. Review scope and exact full image before start.")
            elif kind=="progress":
                msg,frame=value
                if frame is not None:
                    self._render(frame)
                self._text(self.answer,msg)
                self.status.set(msg)
            elif kind=="error":
                self.status.set(value)
                self._text(self.answer,value)
        if not self.closed:
            self.window.after(60,self.poll)

    def stop(self):
        if getattr(self.controller,"kind",None) in {"agent-preview","general-agent"}:
            self.controller._manual_takeover()
        self.invalidate_scope()

    def close(self,parent_closing=False):
        if not parent_closing and getattr(self.controller,"kind",None) in {"agent-preview","general-agent"}:
            self.controller._manual_takeover()
        super().close(parent_closing=parent_closing)
