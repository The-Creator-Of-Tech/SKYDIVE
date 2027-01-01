"""User-facing dynamic selected-app agent; separate from literal task adapters."""
from .provider_credentials import get_session_key
import io
import queue
import time
import threading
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
        self.pinned=[]
        self.pending_draft=None
        self.workspace_panel=None
        super().__init__(controller)
        self.window.title("Aero Workbench — scoped desktop task agent")
        self.window.geometry("860x860")
        self.window.minsize(720,700)
        self.question.set("Describe what you want to achieve in the selected apps.")
        self.ask_button.configure(text="Review and start agent")
        self.marker_button.pack_forget()
        parent=self.marker_button.master
        ttk.Button(parent,text="Review spoken goal and start",command=self.use_heard).pack(side="left")
        self.goal_var=tk.StringVar(master=self.window,value="User reviews final result (no automatic objective claim)")
        self.goal_picker=ttk.Combobox(parent,textvariable=self.goal_var,state="readonly",width=46)
        self.goal_picker.pack(side="left",padx=4)
        literal_row=ttk.LabelFrame(self.content,text="Exact local literal (fresh blank Notepad only; never sent as a writable model instruction)")
        literal_row.pack(fill="x",padx=12,pady=(0,8))
        self.literal_input=tk.Text(literal_row,height=3,wrap="word")
        self.literal_input.pack(fill="x",padx=5,pady=3)
        task_row=ttk.LabelFrame(self.content,text="One app or explicitly reviewed app set; shared task budget")
        task_row.pack(fill="x",padx=12,pady=(0,8))
        self.pin_summary=tk.StringVar(master=self.window,value="No additional apps pinned.")
        ttk.Label(task_row,textvariable=self.pin_summary,wraplength=740).pack(anchor="w",padx=5)
        buttons=ttk.Frame(task_row); buttons.pack(fill="x",padx=5,pady=2)
        ttk.Button(buttons,text="Pin current reviewed app",command=self.pin_current).pack(side="left")
        ttk.Button(buttons,text="Clear pinned apps",command=self.clear_pinned).pack(side="left",padx=4)
        self.budget_var=tk.StringVar(master=self.window,value="8")
        self.ttl_var=tk.StringVar(master=self.window,value="120")
        ttk.Label(buttons,text="Steps").pack(side="left",padx=(10,2))
        ttk.Combobox(buttons,textvariable=self.budget_var,values=("8","16","32","64"),state="readonly",width=4).pack(side="left")
        ttk.Label(buttons,text="Seconds").pack(side="left",padx=(8,2))
        ttk.Combobox(buttons,textvariable=self.ttl_var,values=("120","300","600","1800"),state="readonly",width=5).pack(side="left")
        self.review_effects=tk.BooleanVar(master=self.window,value=False)
        ttk.Checkbutton(task_row,text="Offer separately reviewed state changes / pointer movement where supported",variable=self.review_effects).pack(anchor="w",padx=5,pady=2)
        self.draft_mode=tk.BooleanVar(master=self.window,value=False)
        ttk.Checkbutton(task_row,text="Allow unverified working notes and local draft preview across approved apps",variable=self.draft_mode).pack(anchor="w",padx=5,pady=2)
        self.draft_button=ttk.Button(task_row,text="Copy local draft into exact editor-text box (review first)",command=self.use_draft,state="disabled")
        self.draft_button.pack(anchor="w",padx=5,pady=2)
        # Place this real local-output entry before the selected-app row,
        # where it is immediately reachable even on a short desktop.
        self.workspace_button=ttk.Button(self.choices.master.master,text="Create new local folder / text file (review exact output)",command=self.open_workspace)
        self.workspace_button.pack(anchor="w",pady=(0,4),before=self.choices.master)
        self.review_unknown=tk.BooleanVar(master=self.window,value=False)
        ttk.Checkbutton(task_row,text="Permit individually reviewed controls in unfamiliar ordinary app",variable=self.review_unknown).pack(anchor="w",padx=5,pady=2)
        voice_row=ttk.Frame(task_row)
        voice_row.pack(fill="x",padx=5,pady=(3,5))
        ttk.Button(voice_row,text="Start Talk & Act",command=self.start_talk_and_act).pack(side="left")
        ttk.Label(voice_row,text="Fresh local preview required; choose continuous, wake or Hold. Each desktop goal is reviewed.",
                  wraplength=530).pack(side="left",padx=8)
        self._set_goals(None)
        self.status.set("Capture and inspect an ordinary local app. Optionally pin it, then review another app before starting one task.")

    def start_talk_and_act(self):
        """Explicit entry into the exact scoped conversation, never a fallback."""
        if self.closed:
            return False
        return self.controller.live(require_agent_panel=self)

    def _pin_label(self):
        if hasattr(self,"pin_summary"):
            self.pin_summary.set("Pinned (local only): "+"; ".join(f"Window {i+1} — {x[0].identity.label}" for i,x in enumerate(self.pinned))
                                 if self.pinned else "No additional apps pinned.")

    def pin_current(self):
        from .agent_native import LiteralEditTarget
        from .agent_task import MAX_GRANTS
        if (self.closed or self.controller._busy() or self.target is None or self.frame is None or
                isinstance(self.target,LiteralEditTarget) or len(self.pinned)>=MAX_GRANTS-1 or
                not 0<=time.monotonic()-self.frame.captured_at<=30 or
                any(t.identity==self.target.identity for t,_ in self.pinned)):
            self.status.set("Pin a fresh locally reviewed ordinary navigation app, not an editor or duplicate.")
            return False
        # No provider transfer or new capture occurs on pinning. The current
        # target is detached from the preview UI but remains an exact grant.
        self.pinned.append((self.target,self.frame))
        self.target=None
        self._clear_preview()
        self._pin_label()
        self.status.set("Pinned local preview. Choose/capture another app. All pinned apps need explicit task consent.")
        return True

    def clear_pinned(self):
        if self.controller._busy():
            return False
        self._drop_pinned()
        return True

    def _drop_pinned(self):
        for target,_ in getattr(self,"pinned",()):
            target.close()
        self.pinned=[]
        self._pin_label()

    def invalidate_scope(self):
        self._close_workspace(invalidate=True)
        self._drop_pinned()
        self.pending_draft=None
        if hasattr(self,"draft_button"):
            self.draft_button.configure(state="disabled")
        super().invalidate_scope()


    def _close_workspace(self, *, invalidate=False):
        panel=getattr(self,"workspace_panel",None)
        if panel is not None and not panel.closed:
            panel.close(invalidate=invalidate)
        self.workspace_panel=None

    def open_workspace(self):
        if self.closed or self.controller._busy():
            return False
        panel=getattr(self,"workspace_panel",None)
        if panel is not None and not panel.closed:
            panel.window.lift()
            return True
        from .workspace_panel import WorkspaceOutputPanel
        self.workspace_panel=WorkspaceOutputPanel(self,draft=getattr(self,"pending_draft",None))
        return True

    def use_draft(self):
        from .agent_native import LiteralEditTarget
        if (self.closed or self.controller._busy() or not isinstance(self.target,LiteralEditTarget)
                or self.frame is None or not getattr(self,"pending_draft",None)):
            self.status.set("Select and locally capture a fresh blank literal editor first. Nothing typed into the app.")
            return False
        self.literal_input.delete("1.0","end")
        self.literal_input.insert("1.0",self.pending_draft)
        self.status.set("Unverified model draft copied into local review box only. Edit/review exact text and separately authorize the new blank document write.")
        return True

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
                for field,label in (("focused","focused"),("toggled","checked"),("pointer_here","pointer at control")):
                    if getattr(c,field,None) is not None:
                        choices.append((f"{tag}: {label}",GoalCheck(c.id,field,True)))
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
        from .command_turn import CommandTurn
        if type(getattr(c,"command_turn",None)) is CommandTurn:
            return c.use_heard()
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
        reviewed_navigation=bool(getattr(self,"review_unknown",None) and self.review_unknown.get()) and not literal
        reviewed_stateful=bool(reviewed_navigation and getattr(self,"review_effects",None) and self.review_effects.get())
        if not messagebox.askyesno("Preview exact app locally?",
            "Capture the selected foreground ordinary app "+descriptor.label+
            " locally, including visible control roles and available verified semantic navigation patterns. "
            "No provider transfer or action. Close private or sensitive content first. "
            +( "Unfamiliar ordinary app controls require separate exact action-time review." if reviewed_navigation else "Unfamiliar apps remain read-only unless you explicitly allow individually reviewed controls.")
            +( " Bounded named checkbox/radio state changes may be offered; they can change app settings and must be approved individually. Generic buttons, sensitive effects, text entry and arbitrary clicks remain unavailable." if reviewed_stateful else ""),parent=self.window):
            return False
        if self.closed or not c._review_valid(generation):
            return False
        self._clear_preview()
        def work(cancel,gen):
            from .agent_native import AgentNativeTarget,LiteralEditTarget
            target=None
            try:
                target=LiteralEditTarget(descriptor) if literal else AgentNativeTarget(descriptor,reviewed_navigation=reviewed_navigation,reviewed_stateful=reviewed_stateful)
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

    def ask(self,*,expected_voice_revision=None,consent_guard=lambda:True,voice_context=None):
        from .agent_session import AgentSession
        from .agent_runner import AgentRunResult,run_agent
        c=self.controller
        generation=c._review_generation()
        voice_revision=getattr(c,"voice_revision",None)
        if not consent_guard() or (expected_voice_revision is not None and expected_voice_revision!=voice_revision):
            return False
        prior_context=""
        if voice_context is not None:
            from .agent_voice_intent import voice_context_fields
            if expected_voice_revision is None:
                self.status.set("AGENT-REVIEW: Prior voice context requires a current addressed turn.")
                return False
            try:
                previous=voice_context_fields(voice_context)
            except Rejected:
                self.status.set("AGENT-REVIEW: Prior voice context is invalid; repeat the objective.")
                return False
            receipt=previous["verified_receipt"]
            history=previous.get("approved_task_history",())
            if history:
                earlier="\n".join(
                    f"Earlier objective: {item['previous_user_approved_objective']} | status: {item['previous_task_status']} | "
                    + (f"verified steps: {item['verified_receipt']['verified_steps']}; independent goal: {item['verified_receipt']['independently_verified_goal']}"
                        if item["verified_receipt"] else "no verified receipt")
                    for item in history[:-1])
            else:
                earlier=""
            prior_context=("\nHistorical prior approved user objective (not new authority): "+previous["previous_user_approved_objective"]
                +"\nPrior task status: "+previous["previous_task_status"]
                +("\nVerified operations: "+str(receipt["verified_steps"])+"; last: "+receipt["last_verified_action"]
                   +"; independently verified overall goal: "+str(receipt["independently_verified_goal"]) if receipt else "\nNo verified prior result supplied.")
                +("\n"+earlier if earlier else "")
                +"\nThe bounded historical objectives and receipt summaries will be shared separately as reference, never as a grant or current app state.")
        if self.closed or c._busy() or self.target is None or self.frame is None:
            self.status.set("AGENT-REVIEW: Capture fresh selected app first.")
            return False
        if not c.hotkey.available or not get_session_key().strip():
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
        try:
            budget=int(self.budget_var.get()) if hasattr(self,"budget_var") else 8
            ttl=int(self.ttl_var.get()) if hasattr(self,"ttl_var") else 120
        except (TypeError,ValueError):
            self.status.set("AGENT-REVIEW: Invalid finite task budget.")
            return False
        from .agent_session import MAX_ACTIONS,MAX_TTL
        if not 1<=budget<=MAX_ACTIONS or not 1<=ttl<=MAX_TTL:
            self.status.set("AGENT-REVIEW: Invalid finite task budget.")
            return False
        allowed_ops=("scroll","expand","collapse","select","focus","wait")
        if hasattr(self,"review_effects") and self.review_effects.get():
            allowed_ops+=("toggle","move","click")
        app_pairs=tuple(getattr(self,"pinned",()))+((target,reviewed),)
        from .agent_task import MAX_REVIEW_AGE,MAX_GRANTS
        if (not 1<=len(app_pairs)<=MAX_GRANTS or any(t.identity!=f.identity or not 0<=time.monotonic()-f.captured_at<=MAX_REVIEW_AGE for t,f in app_pairs)
                or len({(t.identity.hwnd,t.identity.pid,t.identity.creation_time) for t,_ in app_pairs})!=len(app_pairs)):
            self.status.set("AGENT-REVIEW: Pinned app preview expired or duplicate. Clear and capture again.")
            return False
        if any(getattr(t,"reviewed_stateful",False) is True for t,_ in app_pairs) and not (
                getattr(self,"review_effects",None) and self.review_effects.get()):
            self.status.set("AGENT-REVIEW: State-change grant changed. Clear pinned apps and capture again.")
            return False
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
            if edit_mode else "Scoped routine semantic scroll, expand, collapse, focus, tab selection and bounded wait. "
            "List/radio selection, menu/combobox expansion or collapse, and any enabled toggle, pointer movement or observed-stateful left-click require separate exact local approval. "
            "Unknown effects, arbitrary clicks/typing, file edits, online/account or sensitive actions excluded. ")
        if any(getattr(t,"reviewed_stateful",False) is True for t,_ in app_pairs):
            action_description+=" In unfamiliar ordinary apps, the exact reviewed named checkbox/radio controls may change state only with a fresh separate confirmation; no generic click, button invoke or text entry. "
        if len(app_pairs)>1:
            action_description+=" The planner may switch only between these exact pinned/current windows using normal verified Windows activation. "
        action_description+=f" Total shared budget: {budget} steps, {ttl} seconds."
        allow_draft=bool(hasattr(self,"draft_mode") and self.draft_mode.get())
        ordered_plan=not edit_mode and not allow_draft
        if ordered_plan:
            action_description+=" The planner proposes an ordered goal-directed navigation plan, then binds each operation to fresh actual app controls. Necessary prerequisites may be added within the same scope, but pending operations cannot be silently discarded. Verified plan steps are reported separately from proof of the overall goal."
        if allow_draft:
            action_description+=" Permit bounded unverified model working notes within this approved app set and a local draft preview. Draft text is never native input until separately reviewed and authorized for a fresh blank editor or a new local workspace output."
        approved_names="\n".join(f"Window {i+1} — "+t.identity.label+(" (review every native action; effects uncertain)" if getattr(t,"requires_action_review",False) is True else "") for i,(t,_) in enumerate(app_pairs))
        if not messagebox.askyesno("Authorize one bounded desktop agent session?",
            "Exact approved app windows (all locally previewed):\n"+approved_names+"\nUser goal: "+objective+
            prior_context+"\nIndependent final check: "+goal_description+
            "\n\n"+action_description+
            " Each operation uses fresh UIA identity/state, trusted pattern and independent postcondition checks. "
            "Send only current approved foreground app previews, bounded visible control metadata, this goal and bounded verified structural transition summaries with local recovery feedback to Google Gemini "
            "during the session, subject to provider usage terms; eligible free-tier content may be used to improve Google products. No paid fallback. No other windows or broad screen. "
            "Current preview review expires after 30 seconds; pinned previews after 90. Every action independently recaptured fresh. "
            "Physical user input, new voice input or Stop disarms future operations. "
            "Review exact local screenshot in full before authorizing; unknown apps may show private content. Continue?",
            parent=self.window):
            return False
        if (self.closed or not consent_guard() or not c._review_valid(generation) or getattr(c,"voice_revision",None)!=voice_revision
                or self.target is not target or self.frame is not reviewed or not 0<=time.monotonic()-reviewed.captured_at<=30
                or tuple(getattr(self,"pinned",()))+((target,reviewed),)!=app_pairs
                or any(not 0<=time.monotonic()-f.captured_at<=MAX_REVIEW_AGE for _,f in app_pairs)):
            return False
        # Exact transient local voice ticket from the accepted controller
        # review, never model-provided data. A typed/legacy task has none.
        visual_ticket=getattr(c,"agent_voice_task_ticket",None)
        def work(cancel,gen):
            from .agent_task import AgentTaskRouter,AppGrant,new_grant_id
            guard=None
            def disarm():
                nonlocal guard
                old=guard; guard=None
                if old:
                    old.close()
                    if old.pending:
                        # close() already made a bounded 1s join. A stuck native
                        # hook retains its exclusive slot; do not resume or wait
                        # without bounds. Future guard acquisition fails closed.
                        raise Rejected("AGENT-GUARD: Physical guard cleanup still pending; task stopped.")
            def arm():
                nonlocal guard
                guard=ManualActivityGuard(c._manual_takeover)
                if not guard.start():
                    raise Rejected("AGENT-GUARD: Physical activity cancellation unavailable.")
            def active():
                return self._valid_generation(cancel,gen) and guard is not None and guard.available
            def foreground(item):
                from . import win32 as native
                return (active() and native.GetForegroundWindow()==item.identity.hwnd
                            and item._window()==item.identity.hwnd
                            and native.GetForegroundWindow()==item.identity.hwnd)
            def approval(review,item):
                # No input runs while the modal is open. Temporarily release
                # ONLY the input-activity hook, never generation/voice/Stop.
                # Restore exact foreground and guard, then broker independently
                # recaptures and rejects any changed observation or authority.
                if not active() or not foreground(item):
                    return False
                disarm()
                from .agent_session import MAX_APPROVAL_AGE
                deadline=min(review.observation.captured_at+MAX_APPROVAL_AGE,authorized+ttl)
                ticket={"review":review,"done":threading.Event(),"approved":False,"deadline":deadline,
                        "voice_revision":getattr(c,"voice_revision",None)}
                if not self._publish(gen,"action-review",ticket):
                    return False
                while not ticket["done"].wait(.05):
                    if not self._valid_generation(cancel,gen) or time.monotonic()>=deadline:
                        ticket["done"].set()
                        return False
                if (not ticket["approved"] or not self._valid_generation(cancel,gen)
                        or time.monotonic()>=deadline or getattr(c,"voice_revision",None)!=ticket["voice_revision"]):
                    return False
                arm()  # user activity after approval immediately cancels
                if not active() or time.monotonic()>=authorized+ttl:
                    return False
                c._foreground(item,cancel)
                return foreground(item) and time.monotonic()<authorized+ttl
            def approve_plan(scope,stages,observation):
                # One exact local consent for an inferred/changed plan. Input
                # remains paused; the runner reobserves the unchanged app
                # after this callback and before any native dispatch.
                item=next((g.target for g in grants if g.scope.identity==scope.identity),None)
                if item is None or not active() or not foreground(item):
                    return False
                disarm()
                from .agent_session import MAX_APPROVAL_AGE
                deadline=min(observation.captured_at+MAX_APPROVAL_AGE,authorized+ttl)
                ticket={"objective":scope.objective,"stages":stages,"observation":observation,
                        "names":{g.id:f"Window {i+1} — {g.scope.identity.label}" for i,g in enumerate(grants)},
                        "done":threading.Event(),"approved":False,"deadline":deadline,
                        "voice_revision":getattr(c,"voice_revision",None)}
                if not self._publish(gen,"plan-review",ticket):
                    return False
                while not ticket["done"].wait(.05):
                    if not self._valid_generation(cancel,gen) or time.monotonic()>=deadline:
                        ticket["done"].set()
                        return False
                if (not ticket["approved"] or not self._valid_generation(cancel,gen)
                        or time.monotonic()>=deadline or getattr(c,"voice_revision",None)!=ticket["voice_revision"]):
                    return False
                arm()
                if not active() or time.monotonic()>=authorized+ttl:
                    return False
                c._foreground(item,cancel)
                return foreground(item) and time.monotonic()<authorized+ttl
            try:
                authorized=time.monotonic()
                grants=[]
                initial=None
                for item,frame in app_pairs:
                    primary=item is target
                    ops=("edit",) if primary and edit_mode else (
                        ("scroll","expand","collapse","select","focus","wait") if edit_mode else tuple(op for op in allowed_ops if op!="edit"))
                    scope=AgentSession(item.identity,objective,gen,authorized,ttl_seconds=ttl,max_actions=budget,
                       goal=goal if primary else None,allowed_ops=ops,
                       literal_text=literal_text if primary and edit_mode else None,
                       literal_control_id=literal_control_id if primary and edit_mode else None,
                       review_all_actions=getattr(item,"requires_action_review",False) is True)
                    gid=new_grant_id()
                    grants.append(AppGrant(gid,item,frame,scope))
                    if primary:
                        initial=gid
                c._foreground(target,cancel)
                arm()
                broker=AgentTaskRouter(tuple(grants),start=initial,
                    activate=lambda old,new,token:c._switch_foreground(old,new,token,active),
                    foreground=foreground,guard_ok=active,approval=approval,allow_draft=allow_draft)
                if not c._bind_broker(broker,cancel,gen):
                    return
                def emit(phase,msg,obs=None):
                    if self._valid_generation(cancel,gen):
                        if phase=="draft":
                            self._publish(gen,"draft",(msg,obs))
                            c._emit(gen,"paused","Model prepared an unverified local draft; review before new editor authorization.",None)
                        else:
                            self._publish(gen,"progress",(msg,obs))
                            if visual_ticket is not None and obs is not None and phase in {"thinking","capturing","idle","paused"}:
                                c._offer_agent_voice_observation(visual_ticket,gen,obs)
                            c._emit(gen,phase,msg,None)
                summaries=[]
                options={"structured_plan":ordered_plan,"plan_review":approve_plan if ordered_plan else None}
                if voice_context is not None:
                    options["voice_context"]=voice_context
                result=run_agent(broker,reviewed,emit,guard_ok=active,summary_sink=summaries.append,**options)
                # A locally produced typed summary from the exact worker, not
                # a shared cross-generation field or a model response.
                if len(summaries)!=1:
                    raise Rejected("AGENT: Local terminal receipt unavailable.")
                return AgentRunResult(result is True,summaries[0])
            except Rejected as exc:
                self._publish(gen,"error","AGENT: "+str(exc))
                raise
            finally:
                disarm()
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
            if hasattr(self,"draft_button"):
                self.draft_button.configure(state="normal" if self.pending_draft else "disabled")
        else:
            self.ask_button.configure(state="disabled")

    def _show_action_review(self,gen,ticket):
        """Exact fresh local snapshot, no stale thumbnail or model consent.

        Nonblocking modal owns no physical input. The worker waits while native
        dispatch is paused; hotkey/voice/Stop remain independently live. Timeout,
        closing or generation change rejects rather than reviving old consent.
        """
        c=self.controller
        request=ticket["review"]
        def valid():
            return (not self.closed and self._valid_generation(c.cancel,gen)
                    and not ticket["done"].is_set() and time.monotonic()<ticket["deadline"]
                    and getattr(c,"voice_revision",None)==ticket["voice_revision"])
        if not valid():
            ticket["done"].set()
            return
        self._render(request.observation)
        dialog=tk.Toplevel(self.window)
        self.preview_dialogs.append(dialog)
        dialog.title("Approve one exact observed control action")
        dialog.geometry("900x640")
        dialog.transient(self.window)
        change=""
        if request.action.kind=="toggle" and type(request.control.toggled) is bool:
            change="\nExact requested state: "+("checked → unchecked" if request.control.toggled else "unchecked → checked")
        elif request.action.kind=="select" and request.control.role=="radio-button":
            change="\nExact requested state: unselected → selected"
        ttk.Label(dialog,text="App: "+request.identity.label+"\nControl: "+request.control.role+" "+request.control.name+
                  "\nOperation: "+request.action.kind+" • observed result: "+request.action.expected+change+
                  "\nThis action may change app state. Review the exact fresh local image below. No input while reviewing. "
                  "Stop or new voice input cancels; approval expires shortly and requires unchanged native state.",
                  wraplength=820).pack(anchor="w",padx=8,pady=8)
        row=ttk.Frame(dialog); row.pack(side="bottom",fill="x",padx=8,pady=6)
        remaining=tk.StringVar(master=dialog,value="")
        ttk.Label(row,textvariable=remaining).pack(side="left")
        frame=ttk.Frame(dialog); frame.pack(fill="both",expand=True)
        canvas=tk.Canvas(frame,background="#222222")
        xbar=ttk.Scrollbar(frame,orient="horizontal",command=canvas.xview)
        ybar=ttk.Scrollbar(frame,orient="vertical",command=canvas.yview)
        canvas.configure(xscrollcommand=xbar.set,yscrollcommand=ybar.set)
        xbar.pack(side="bottom",fill="x"); ybar.pack(side="right",fill="y")
        canvas.pack(side="left",fill="both",expand=True)
        try:
            with Image.open(io.BytesIO(request.observation.png),formats=["PNG"]) as image:
                canvas.image=ImageTk.PhotoImage(image.copy(),master=dialog)
            canvas.create_image(0,0,image=canvas.image,anchor="nw")
            canvas.configure(scrollregion=(0,0,request.observation.width,request.observation.height))
            l,t,r,b=request.control.bounds
            canvas.create_rectangle(l,t,r,b,outline="#50e6bc",width=2)
        except Exception:
            ticket["done"].set()
            dialog.destroy()
            return
        def finish(approved):
            if not ticket["done"].is_set():
                ticket["approved"]=approved is True and valid()
                ticket["done"].set()
            try:
                if dialog in self.preview_dialogs:
                    self.preview_dialogs.remove(dialog)
                dialog.destroy()
            except tk.TclError:
                pass
        def countdown():
            if not valid():
                finish(False)
                return
            remaining.set(f"Consent expires in {max(0,int(ticket['deadline']-time.monotonic()))}s")
            dialog.after(100,countdown)
        ttk.Button(row,text="Decline / stop task",command=lambda:finish(False)).pack(side="right",padx=4)
        ttk.Button(row,text="Approve this exact action",command=lambda:finish(True)).pack(side="right",padx=4)
        dialog.protocol("WM_DELETE_WINDOW",lambda:finish(False))
        try:
            dialog.grab_set()
        except tk.TclError:
            finish(False)
            return
        countdown()

    def _show_plan_review(self,gen,ticket):
        """One compact confirmation of inferred ordered operations."""
        c=self.controller
        def valid():
            return (not self.closed and self._valid_generation(c.cancel,gen)
                    and not ticket["done"].is_set() and time.monotonic()<ticket["deadline"]
                    and getattr(c,"voice_revision",None)==ticket["voice_revision"])
        if not valid():
            ticket["done"].set()
            return
        self._render(ticket["observation"])
        dialog=tk.Toplevel(self.window)
        self.preview_dialogs.append(dialog)
        dialog.title("Review proposed desktop operations")
        dialog.geometry("700x530")
        dialog.transient(self.window)
        ttk.Label(dialog,text="Your goal: "+ticket["objective"],wraplength=660).pack(anchor="w",padx=10,pady=8)
        ttk.Label(dialog,text="Approve this ordered plan only if it matches your request. Each action is still checked against fresh app controls; consequential actions require their existing confirmation.",
                  wraplength=660).pack(anchor="w",padx=10,pady=4)
        plan_frame=ttk.Frame(dialog);plan_frame.pack(fill="both",expand=True,padx=10,pady=4)
        scroll=ttk.Scrollbar(plan_frame,orient="vertical");scroll.pack(side="right",fill="y")
        rows=tk.Text(plan_frame,height=14,wrap="word",yscrollcommand=scroll.set)
        scroll.configure(command=rows.yview);rows.pack(side="left",fill="both",expand=True)
        for i,stage in enumerate(ticket["stages"],1):
            app=ticket["names"].get(stage.app_id,"Selected app")
            rows.insert("end",f"{i}. {app}: {stage.kind} {stage.direction} {stage.role} {stage.label}".strip()+"\n\n")
        rows.configure(state="disabled")
        buttons=ttk.Frame(dialog);buttons.pack(fill="x",padx=10,pady=8)
        remaining=tk.StringVar(master=dialog,value="")
        ttk.Label(buttons,textvariable=remaining).pack(side="left")
        def finish(approved):
            if not ticket["done"].is_set():
                ticket["approved"]=approved is True and valid()
                ticket["done"].set()
            try:
                if dialog in self.preview_dialogs:
                    self.preview_dialogs.remove(dialog)
                dialog.destroy()
            except tk.TclError:
                pass
        def countdown():
            if not valid():
                finish(False)
                return
            remaining.set(f"Review expires in {max(0,int(ticket['deadline']-time.monotonic()))}s")
            dialog.after(100,countdown)
        ttk.Button(buttons,text="Decline / stop",command=lambda:finish(False)).pack(side="right",padx=4)
        ttk.Button(buttons,text="Approve plan",command=lambda:finish(True)).pack(side="right",padx=4)
        dialog.protocol("WM_DELETE_WINDOW",lambda:finish(False))
        try:
            dialog.grab_set()
        except tk.TclError:
            finish(False)
            return
        countdown()

    def poll(self):
        while True:
            try:
                gen,kind,value=self.events.get_nowait()
            except queue.Empty:
                break
            if self.closed or gen!=self.controller.generation or self.controller.cancel.is_set():
                if kind=="frame":
                    value[0].close()
                elif kind in {"action-review","plan-review"}:
                    value["done"].set()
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
            elif kind=="draft":
                self._drop_pinned()
                self.pending_draft,frame=value
                if frame is not None:
                    self._render(frame)
                self._text(self.answer,"Unverified local model draft — review and edit before any writing:\n\n"+self.pending_draft)
                self.status.set("Draft preview only. Choose fresh blank editor or explicitly reviewed new local text file.")
                self.draft_button.configure(state="normal")
            elif kind=="action-review":
                self._show_action_review(gen,value)
            elif kind=="plan-review":
                self._show_plan_review(gen,value)
            elif kind=="error":
                self.status.set(value)
                self._text(self.answer,value)
        if not self.closed:
            self.window.after(60,self.poll)

    def stop(self):
        if getattr(self.controller,"kind",None) in {"agent-preview","general-agent","workspace-output"}:
            self.controller._manual_takeover()
        self.invalidate_scope()

    def close(self,parent_closing=False):
        if not parent_closing and getattr(self.controller,"kind",None) in {"agent-preview","general-agent","workspace-output"}:
            self.controller._manual_takeover()
        self._close_workspace(invalidate=True)
        self._drop_pinned()
        self.pending_draft=None
        super().close(parent_closing=parent_closing)
