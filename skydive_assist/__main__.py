"""User-facing native control console."""
import io
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from PIL import Image, ImageTk, ImageDraw
from .session import Session, Rejected, RequestEpoch, parse_direct
from .win32 import WorkspaceTarget, set_dpi_awareness
from .classic_notepad import ClassicNotepadTarget
from .read_only_window import ReadOnlyWindowTarget, list_guidance_windows
from .providers import plan, compose_request, VisualGuidance
from .speech import listen
from .notes import load_note, save_note
from .document_workflow import DocumentWorkflow, _selected_path, _parent_snapshot, _verify_saved_bytes
from .setup_ui import ProviderSetup
from .guide_overlay import GuideOverlay
from .live_guidance import run_live, capture_callback_pending, MODEL as LIVE_MODEL

class Console:
    def __init__(self, root):
        self.root = root
        root.title("Aero Workbench — independent desktop assistant")
        root.geometry("980x800")
        root.minsize(820, 720)
        self.session = Session()
        self.target = self.frame = self.revision = self.proposal = None
        self.workspace_target = self.notepad_target = self.guidance_target = None
        self.workflow = None
        self.setup_dialog = None
        self.overlay = self.guide_point = None
        self.worker = None
        self.worker_kind = None
        self.worker_cancel_pending = False
        self.closing = False
        self.live_streaming = False
        self.live_preview_lock = threading.Lock()
        self.live_preview = None
        self.cancel = threading.Event()
        self.task_epoch = RequestEpoch()
        self.results = queue.Queue()
        self.closed = False
        self.image = None
        self.status = tk.StringVar(value="Stopped • select a harmless practice workspace to begin")
        self.workflow_status=tk.StringVar(value="No verified document task active.")
        self.media_status = tk.StringVar(value="Microphone idle • Live inactive")
        self.provider = tk.StringVar(value="offline")
        self.model = tk.StringVar(value="gemini-3.5-flash-lite")
        self.voice_model = tk.StringVar()
        self.mic = tk.BooleanVar(value=False)
        self.stream_screen = tk.BooleanVar(value=False)
        self.prompt = tk.StringVar()
        self.preferences = tk.StringVar()
        shell = ttk.Frame(root, padding=14)
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="Aero Workbench", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(shell, text="Independent implementation • selected practice workspace or new compatible classic Notepad only").pack(anchor="w", pady=(0,8))
        bar = ttk.Frame(shell)
        bar.pack(fill="x")
        for title, command in [("Select workspace", self.select), ("Capture preview", self.capture),
                               ("Pause / take over", self.pause), ("Resume", self.resume),
                               ("Stop (Esc)", self.stop)]:
            ttk.Button(bar, text=title, command=command).pack(side="left", padx=(0,6))
        files = ttk.Frame(shell)
        files.pack(fill="x", pady=(5,0))
        ttk.Button(files, text="New classic Notepad", command=self.select_notepad).pack(side="left", padx=(0,6))
        ttk.Button(files, text="Guide selected app", command=self.select_guidance).pack(side="left", padx=(0,6))
        ttk.Button(files, text="Open text (manual)", command=self.open_text).pack(side="left", padx=(0,6))
        ttk.Button(files, text="Save new text (manual)", command=self.save_text).pack(side="left")
        ttk.Label(files, text="Manual targets/files only.").pack(side="left", padx=8)
        tasks=ttk.Frame(shell)
        tasks.pack(fill="x",pady=(4,0))
        ttk.Button(tasks,text="New document task",command=self.new_document).pack(side="left",padx=(0,6))
        ttk.Button(tasks,text="End document task",command=self.cancel_document).pack(side="left",padx=(0,8))
        ttk.Label(tasks,textvariable=self.workflow_status,wraplength=600).pack(side="left")
        ttk.Label(shell, textvariable=self.status, wraplength=910).pack(anchor="w", pady=7)
        frame = ttk.LabelFrame(shell, text="Selected application capture — no full-screen recording")
        frame.pack(fill="both", expand=True)
        self.preview = ttk.Label(frame, text="No screen shared.", anchor="center")
        self.preview.pack(fill="both", expand=True, padx=8, pady=8)
        cfg = ttk.Frame(shell)
        cfg.pack(fill="x", pady=(10,3))
        ttk.Label(cfg, text="Provider").pack(side="left", padx=(0,5))
        ttk.Combobox(cfg, textvariable=self.provider, state="readonly",
                     values=("offline", "gemini", "ollama", "openai"), width=12).pack(side="left")
        ttk.Label(cfg, text="Vision model").pack(side="left", padx=(12,5))
        ttk.Entry(cfg, textvariable=self.model, width=30).pack(side="left")
        ttk.Button(cfg,text="Gemini key setup",command=self.provider_setup).pack(side="left",padx=8)
        ttk.Label(cfg, text="Remote consent required.").pack(side="left", padx=8)
        promptrow = ttk.Frame(shell)
        promptrow.pack(fill="x", pady=5)
        ttk.Label(promptrow,text="Your request").pack(side="left",padx=(0,8))
        self.entry = ttk.Entry(promptrow,textvariable=self.prompt)
        self.entry.pack(side="left",fill="x",expand=True)
        ttk.Button(promptrow,text="Suggest action",command=self.request).pack(side="left",padx=(8,0))
        self.entry.bind("<Return>",lambda event:self.request())
        ttk.Label(shell,text="Offline: ‘click count’, ‘click reset’, or ‘type hello’. AI mode accepts natural language.").pack(anchor="w")
        pref_row=ttk.Frame(shell)
        pref_row.pack(fill="x",pady=3)
        ttk.Label(pref_row,text="Session guidance preferences (optional)").pack(side="left",padx=(0,8))
        ttk.Entry(pref_row,textvariable=self.preferences).pack(side="left",fill="x",expand=True)
        vrow = ttk.Frame(shell)
        vrow.pack(fill="x",pady=6)
        ttk.Checkbutton(vrow,text="Enable mic",variable=self.mic,command=self.mic_changed).pack(side="left")
        ttk.Button(vrow,text="Select Vosk model",command=self.choose_model).pack(side="left",padx=8)
        ttk.Button(vrow,text="Record 5 sec",command=self.record).pack(side="left")
        ttk.Button(vrow,text="Mute / cancel mic",command=self.mute).pack(side="left",padx=8)
        ttk.Button(vrow,text="Gemini Live guidance (30 sec)",command=self.start_live).pack(side="left")
        media_row=ttk.Frame(shell)
        media_row.pack(fill="x",pady=(0,3))
        ttk.Label(media_row,textvariable=self.media_status,foreground="#975400").pack(side="left")
        self.stream_toggle=ttk.Checkbutton(media_row,text="Live app screen updates (~1 FPS)",
                                          variable=self.stream_screen)
        self.stream_toggle.pack(side="right")
        confirm=ttk.LabelFrame(shell,text="Review one proposed action")
        confirm.pack(fill="x",pady=(4,0))
        self.details=tk.StringVar(value="No proposal. Nothing is executed without approval.")
        body=ttk.Frame(confirm)
        body.pack(fill="x",padx=8,pady=6)
        scroll=ttk.Scrollbar(body)
        scroll.pack(side="right",fill="y")
        self.review=tk.Text(body,height=5,wrap="word",yscrollcommand=scroll.set)
        self.review.pack(fill="x",expand=True)
        scroll.config(command=self.review.yview)
        self.details.trace_add("write",self.refresh_review)
        self.refresh_review()
        line=ttk.Frame(confirm)
        line.pack(fill="x",padx=8,pady=(0,6))
        self.approve_button=ttk.Button(line,text="Approve exactly this action",command=self.approve,state="disabled")
        self.approve_button.pack(side="left")
        ttk.Button(line,text="Reject",command=self.reject).pack(side="left",padx=8)
        ttk.Button(line,text="Show desktop guide",command=self.show_desktop_guide).pack(side="left")
        root.bind("<Escape>",lambda event:self.stop())
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(60,self.poll)

    def provider_setup(self, mode="settings"):
        if self._block_conflict():
            return
        if self.setup_dialog and self.setup_dialog.dialog.winfo_exists():
            self.setup_dialog.dialog.lift()
            return
        import os
        def changed():
            if os.environ.get("GEMINI_API_KEY"):
                self.provider.set("gemini")
                self.model.set("gemini-3.5-flash-lite")
                self.report("Gemini key available for this process. No request was sent.")
            else:
                self.provider.set("offline")
                self.report("Gemini key removed from this process. Offline actions available.")
        self.setup_dialog=ProviderSetup(self.root,changed,mode=mode)

    def _task_active(self):
        return self.workflow is not None and self.workflow.progress.stage not in {"saved","cancelled"}

    def _update_workflow(self):
        if self.workflow is None:
            self.workflow_status.set("No verified document task active.")
            return
        p=self.workflow.progress
        self.workflow_status.set(p.context.purpose+" • "+p.stage+" • revision "+str(p.revision)
                                 +" • "+str(p.note_chars)+" characters")

    def cancel_document(self):
        if self._block_conflict():
            return
        if self.workflow:
            self.workflow.cancel()
            self.workflow=None
        self.session.reject()
        self.clear()
        self._update_workflow()
        self.report("Document task ended. Native note remains open; no content was deleted.")

    def new_document(self):
        if self._block_conflict():
            return
        purpose=simpledialog.askstring("New document task","What document are you preparing?",
                                       parent=self.root,initialvalue="New text document")
        if purpose is None:
            return
        if not purpose.strip():
            self.report("Enter a short document purpose.")
            return
        if not messagebox.askyesno("Start a new blank workspace?",
            "This starts a new verified document task in the owned workspace. The previous "
            "ephemeral workspace is closed; save its note first if needed. Continue?"):
            self.report("New document cancelled; current workspace unchanged.")
            return
        try:
            self.start_document_workflow(purpose,confirmed=True)
        except (Rejected,OSError) as exc:
            self.report(str(exc))

    def start_document_workflow(self,purpose,*,confirmed=False):
        """Start a real blank native document only after a human confirmation."""
        if confirmed is not True:
            raise Rejected("Confirm creating the new blank document first.")
        if self._block_conflict():
            raise Rejected("Finish stopping the active worker first.")
        if not isinstance(purpose,str) or not 1<=len(purpose.strip())<=160 or not purpose.isprintable():
            raise Rejected("Use a short plain-text document purpose.")
        self.stop()
        if self.workflow:
            self.workflow.cancel()
            self.workflow=None
        if self.guidance_target:
            self.guidance_target.close()
            self.guidance_target=None
        # Launch and verify the new target before closing the previous one so
        # a failed startup does not destroy the previous draft.
        previous=self.workspace_target
        fresh=WorkspaceTarget()
        try:
            workflow=DocumentWorkflow.begin(fresh,confirmed=True,purpose=purpose)
        except BaseException:
            fresh.close()
            raise
        if previous:
            previous.close()
        self.workspace_target=fresh
        self.target=fresh
        self.workflow=workflow
        self.session.select(fresh)
        self._update_workflow()
        self.report("New blank document verified. Capture its preview, request a draft, then approve exactly the edit.")
        return workflow.progress

    def refresh_review(self, *_):
        self.review.configure(state="normal")
        self.review.delete("1.0","end")
        self.review.insert("1.0",self.details.get())
        self.review.configure(state="disabled")

    def report(self, message):
        self.status.set(str(message))

    def _hide_overlay(self):
        overlay=getattr(self,"overlay",None)
        if overlay is not None:
            overlay.close()
        self.overlay=self.guide_point=None

    def clear(self):
        self._hide_overlay()
        self.task_epoch.invalidate()
        if getattr(self,"live_preview_lock",None) is not None:
            with self.live_preview_lock:
                self.live_preview=None
        self.frame=self.revision=self.proposal=None
        self.image=None
        self.preview.config(image="",text="No screen shared.")
        self.details.set("No proposal. Capture the selected app again.")
        self.approve_button.config(state="disabled")

    def _invalidate_ui(self):
        self.cancel.set()
        self.clear()

    def _busy(self):
        return self.worker is not None and self.worker.is_alive()

    def _block_conflict(self):
        if not self._busy():
            return False
        if self.worker_kind == "live":
            self.report("Live voice is active or stopping. Stop/Mute and wait for cleanup before changing the session.")
        else:
            self.report("A worker is active or stopping. Stop and wait before starting another operation.")
        return True

    def _cancel_status(self, message):
        self.cancel.set()
        self.worker_cancel_pending=self._busy()
        if self.worker_cancel_pending:
            if self.worker_kind in {"live","voice"}:
                message += " Waiting for audio worker cleanup."
            else:
                message += " Waiting for worker cleanup."
        self.report(message)

    def select(self):
        if self._block_conflict():
            return
        self.stop()
        if self.guidance_target:
            self.guidance_target.close()
            self.guidance_target=None
        try:
            if self.workspace_target is None or self.workspace_target.proc.poll() is not None:
                self.workspace_target=WorkspaceTarget()
            self.target=self.workspace_target
            self.session.select(self.target)
            self.report("Practice workspace selected. Click Capture preview to explicitly share its image.")
        except (Rejected,OSError) as exc:
            self.target=None
            self.report(str(exc))

    def select_notepad(self):
        if self._block_conflict():
            return
        if not messagebox.askyesno("Launch a new blank classic Notepad?",
            "Only an English classic Notepad with a new blank Edit control is supported. "
            "Modern/packaged/localized Notepad may be unavailable. The editor remains under your "
            "control and is never automatically saved or closed. Do not use Notepad Open/New/Save while attached; "
            "Stop or select the workspace first. No existing document is attached."):
            return
        self.stop()
        if self.guidance_target:
            self.guidance_target.close()
            self.guidance_target=None
        if self.workflow:
            self.workflow.cancel()
            self.workflow=None
            self._update_workflow()
        if self.notepad_target:
            self.notepad_target.close()
        try:
            self.notepad_target=ClassicNotepadTarget()
            self.target=self.notepad_target
            self.session.select(self.target)
            self.report("New classic Notepad blank draft selected. Capture its preview before asking for a note replacement.")
        except (Rejected,OSError) as exc:
            self.target=None
            self.notepad_target=None
            self.report(str(exc))

    def select_guidance(self):
        if self._block_conflict():
            return
        try:
            candidates=list_guidance_windows()
        except Rejected as exc:
            self.report(str(exc))
            return
        if not candidates:
            self.report("No compatible visible classic Paint/Calculator window. Modern packaged or other apps are unsupported.")
            return
        dialog=tk.Toplevel(self.root)
        dialog.title("Select one read-only guidance window")
        dialog.transient(self.root)
        ttk.Label(dialog,text="Select only a non-sensitive compatible blank Paint or Calculator window. "
                  "No screenshot is taken by selection.",wraplength=420).pack(padx=12,pady=8)
        choices=tk.Listbox(dialog,height=min(6,len(candidates)),exportselection=False)
        for candidate in candidates:
            choices.insert("end",candidate.label)
        choices.pack(fill="x",padx=12)
        selected=[]
        def choose():
            index=choices.curselection()
            if index:
                selected.append(candidates[index[0]])
                dialog.destroy()
        ttk.Button(dialog,text="Select read-only window",command=choose).pack(pady=8)
        dialog.grab_set()
        self.root.wait_window(dialog)
        if not selected:
            self.report("Read-only selection cancelled.")
            return
        self.stop()
        if self.workflow:
            self.workflow.cancel()
            self.workflow=None
            self._update_workflow()
        if self.guidance_target:
            self.guidance_target.close()
        try:
            self.guidance_target=ReadOnlyWindowTarget(selected[0])
            self.target=self.guidance_target
            self.session.select(self.target)
            self.report("Read-only "+selected[0].label+" selected. Capture preview explicitly; no actions are available.")
        except Rejected as exc:
            self.target=None
            self.guidance_target=None
            self.report(str(exc))

    def capture(self):
        if self._block_conflict():
            return
        if capture_callback_pending():
            self.report("Previous screen capture is still completing; no new capture started.")
            return
        self.clear()
        try:
            self.frame,self.revision,_=self.session.capture()
            self.render()
            self.report("Workspace-only capture ready. Enter a request.")
        except (Rejected,OSError) as exc:
            self.report(str(exc))

    def render(self, control=None):
        self.render_png(self.frame.png,control,self.frame.regions)

    def render_png(self,png,control=None,regions=(),point=None):
        image=Image.open(io.BytesIO(png)).convert("RGB")
        if control:
            for name, box in regions:
                if name == control:
                    draw=ImageDraw.Draw(image)
                    draw.rectangle(box,outline="#e85d04",width=5)
                    break
        if point is not None:
            x=round(point[0]*(image.width-1))
            y=round(point[1]*(image.height-1))
            radius=max(14,min(image.width,image.height)//20)
            ImageDraw.Draw(image).ellipse((x-radius,y-radius,x+radius,y+radius),
                                          outline="#e85d04",width=5)
        image.thumbnail((790,300))
        self.image=ImageTk.PhotoImage(image)
        self.preview.configure(image=self.image,text="")

    def pause(self):
        self.session.pause()
        self._invalidate_ui()
        self.mic.set(False)
        self._cancel_status("Paused. Action approvals revoked. Resume requires a fresh capture.")

    def resume(self):
        if self._block_conflict():
            return
        self.worker_cancel_pending=False
        try:
            self.session.resume()
            self.clear()
            self.report("Resumed. Capture a fresh preview.")
        except Rejected as exc:
            self.report(str(exc))

    def stop(self):
        self.session.stop()
        self._invalidate_ui()
        self.mic.set(False)
        self._cancel_status("Stopped. Action approvals revoked; no new microphone capture authorized.")

    def reject(self):
        if self._block_conflict():
            return
        self._hide_overlay()
        self.task_epoch.invalidate()
        self.cancel.set()
        self.session.reject()
        self.proposal=None
        self.approve_button.config(state="disabled")
        self.details.set("Proposal rejected.")
        if self.frame:
            self.render()

    def publish(self,result,revision,generation):
        if generation != self.session.generation or revision != self.revision:
            return
        if isinstance(result,(str,VisualGuidance)):
            self.reject()
            if isinstance(result,VisualGuidance):
                self.render_png(self.frame.png,point=result.point)
                self.guide_point=(self.target,self.frame,revision,generation,result.point)
                self.details.set("AI guidance point (unverified): "+result.message+"\nDesktop guide optional on the owned workspace only.")
            else:
                self.details.set("Guidance only: "+result)
            self.report("Guidance displayed; nothing executed.")
            return
        if self._task_active() and result.kind!="type":
            self.reject()
            self.report("The active document task accepts note edits only. End the task for other actions.")
            return
        self.proposal=self.session.propose(result,revision,generation)
        self.render(result.control)
        action="Click the "+result.control+" button" if result.kind=="click" else "Replace the ENTIRE note with the following text:\n"+result.text
        self.details.set(action+"\nThis approval expires in 20 seconds and is valid only for this exact capture.")
        self.approve_button.config(state="normal")
        self.report("Review the highlighted native control and approve or reject.")

    def show_desktop_guide(self):
        if self._block_conflict():
            return
        selected=getattr(self,"guide_point",None)
        if not selected or type(self.target) is not WorkspaceTarget:
            self.report("Request a guidance point on the owned workspace first.")
            return
        target,frame,revision,generation,point=selected
        if not messagebox.askyesno("Show a temporary desktop guide?",
            "Show a non-clicking highlight on the exact selected owned workspace for up to five seconds? "
            "The point is an AI suggestion and may be wrong. No mouse action is performed."):
            return
        try:
            if (capture_callback_pending() or target is not self.target or frame is not self.frame
                    or revision != self.revision or generation != self.session.generation
                    or selected is not self.guide_point):
                raise Rejected("Guidance is stale. Capture again.")
            current=target.capture()
            if current.target != frame.target or current.approval_digest != frame.approval_digest:
                raise Rejected("Workspace changed. Capture again.")
            if self.overlay is not None:
                self.overlay.close()
            self.overlay=GuideOverlay(self.root,target)
            self.overlay.show(point,"Look here")
            self.report("Temporary desktop guide displayed. It cannot perform clicks.")
        except (Rejected,OSError) as exc:
            self._hide_overlay()
            self.report(str(exc))

    def request(self):
        if self._block_conflict():
            return
        if not self.frame:
            self.report("Capture the selected workspace first.")
            return
        self.reject()
        prompt=self.prompt.get()
        if not prompt.strip():
            self.report("Enter a request.")
            return
        revision,generation=self.revision,self.session.generation
        provider=self.provider.get()
        if provider=="offline":
            if not self.frame.controls:
                self.report("Offline commands do not understand read-only images. Choose Gemini or another vision provider for guidance.")
                return
            try:
                self.publish(parse_direct(prompt),revision,generation)
            except Rejected as exc:
                self.report(str(exc))
            return
        model=self.model.get().strip()
        try:
            prompt=compose_request(prompt,self.preferences.get())
        except Rejected as exc:
            self.report(str(exc))
            return
        consent=False
        if provider in {"openai", "gemini"}:
            destination = ("generativelanguage.googleapis.com" if provider=="gemini"
                           else "api.openai.com")
            privacy = (" Google's free tier may use submitted content to improve products; "
                       "check Google's eligible free model and quota." if provider=="gemini" else "")
            consent=messagebox.askyesno("Share one screenshot?",
                 "Send this exact selected app capture, request and optional session preferences to "+destination+"? "
                "API charges may apply depending on your account. No full-screen image or audio is sent. "
                "Use non-sensitive practice data only."+privacy)
            if not consent:
                self.report("Remote transfer cancelled.")
                return
        frame=self.frame
        self.cancel=threading.Event()
        cancel=self.cancel
        epoch=self.task_epoch.invalidate()
        def run():
            try:
                result=plan(provider,model,prompt,frame,remote_consent=consent)
                if not cancel.is_set():
                    self.results.put(("plan",epoch,revision,generation,result))
            except Exception as exc:
                if not cancel.is_set():
                    self.results.put(("error",epoch,revision,generation,
                                      str(exc) if isinstance(exc,Rejected) else "Provider failed."))
        self.worker_kind="plan"
        self.worker_cancel_pending=False
        self.worker=threading.Thread(target=run,daemon=True)
        self.worker.start()
        self.report("Waiting for provider response. Pause/Stop invalidates late replies.")

    def approve(self):
        if self._block_conflict():
            return
        if not self.proposal:
            return
        token=self.proposal.token
        self.approve_button.config(state="disabled")
        try:
            if self._task_active():
                progress=self.workflow.apply_approved_edit(self.target,self.session,self.proposal)
                self.clear()
                self._update_workflow()
                self.report("Native document "+progress.stage+" verified. Capture again to revise, or select Save new text.")
            else:
                self.session.approve(token)
                self.clear()
                self.report("Native action completed. Capture again to inspect the actual result.")
        except (Rejected,OSError) as exc:
            self.clear()
            self.report(str(exc))

    def open_text(self):
        if self._block_conflict():
            return
        if self._task_active():
            self.report("End the verified document task before manual import, or approve a revised note.")
            return
        if not isinstance(self.target,WorkspaceTarget) or self.target.proc.poll() is not None:
            self.report("Select an editable practice workspace or supported blank Notepad before opening text.")
            return
        self.pause()
        selected = filedialog.askopenfilename(title="Open non-sensitive UTF-8 text",
                                              filetypes=[("Text files","*.txt")])
        if not selected:
            self.report("Open cancelled; session remains paused.")
            return
        try:
            content = load_note(selected)
            if not messagebox.askyesno("Replace workspace document?",
                "Open this selected text file in the workspace? The current note will be replaced. "
                "Only use non-sensitive documents if you may send a provider screenshot."):
                self.report("Open cancelled; note unchanged.")
                return
            self.target.import_note_by_user(content)
            self.report("Selected text opened. Resume if paused, or select the workspace again if stopped, then capture.")
        except Rejected as exc:
            self.report(str(exc))

    def save_text(self):
        if self._block_conflict():
            return
        if not isinstance(self.target,WorkspaceTarget) or self.target.proc.poll() is not None:
            self.report("Select an editable workspace before exporting.")
            return
        self.pause()
        selected = filedialog.asksaveasfilename(title="Save workspace as a NEW text file",
                                                defaultextension=".txt",
                                                filetypes=[("Text files","*.txt")])
        if not selected:
            self.report("Save cancelled; session remains paused.")
            return
        try:
            self.save_selected_text(selected)
        except Rejected as exc:
            self.report(str(exc))

    def save_selected_text(self,path):
        """Called only after the user's Save New Text path selection, not by a model."""
        if self._task_active():
            result=self.workflow.save_verified(path,self.target)
            self._update_workflow()
            self.report("Document saved and independently read back: "+str(result.bytes_written)
                        +" bytes, SHA-256 "+result.sha256[:16]+"…")
            return result
        selected=_selected_path(path)
        parents=_parent_snapshot(selected)
        text=self.target.state()["note"]
        if _parent_snapshot(selected)!=parents:
            raise Rejected("Output directory changed before creation.")
        save_note(selected,text)
        _verify_saved_bytes(selected,text.encode("utf-8"),parents)
        self.report("Workspace note saved and read back. Resume if paused, or select the workspace again if stopped.")
        return None

    def start_live(self):
        if self._block_conflict():
            return
        if capture_callback_pending():
            self.report("Previous screen capture is still completing; no new Live session started.")
            return
        if not self.mic.get():
            self.report("Enable mic explicitly before starting voice guidance.")
            return
        if not self.frame or type(self.target) not in {WorkspaceTarget,ClassicNotepadTarget,ReadOnlyWindowTarget}:
            self.report("Capture an approved app preview before starting Live guidance.")
            return
        stream_var=getattr(self,"stream_screen",None)
        continuous=bool(stream_var and stream_var.get())
        if continuous and type(self.target) is not WorkspaceTarget:
            self.report("Continuous screen updates are limited to the app-owned workspace. Uncheck them for static guidance.")
            return
        scope=("Send this initial preview and updated selected workspace images at most once per second. "
               "Focus outside the approved workspace or console, target or layout changes stop updates. "
               if continuous else "Send only this exact selected app image. ")
        if not messagebox.askyesno("Start Gemini Live voice guidance?",
            "For up to 30 seconds, "+scope+"Send live microphone audio to Google Gemini Live "
            "and play its spoken responses. Use non-sensitive content only. Eligible free-tier "
            "content may be used to improve products; account charges and limits may apply. "
            "No autonomous actions, other-window capture or recording files. Use headphones to avoid "
            "speaker echo. Continue?"):
            self.report("Live guidance cancelled. No media was sent.")
            return
        snapshot=self.frame
        frame=snapshot.png
        try:
            raw_source=(self.target.live_source(snapshot,self.root.winfo_id()) if continuous else None)
        except Rejected as exc:
            self.report(str(exc))
            return
        # Live is guidance only: invalidate every action approval and suspend the action session.
        self.session.pause()
        self.cancel.set()
        self.clear()
        self.cancel=threading.Event()
        cancel=self.cancel
        self.live_streaming=continuous
        epoch=self.task_epoch.invalidate()
        revision,generation=self.revision,self.session.generation
        done=threading.Event()
        if getattr(self,"preview",None) is not None:
            self.render_png(frame)
        def frame_source():
            png=raw_source()
            if not cancel.is_set() and not done.is_set():
                with self.live_preview_lock:
                    if not cancel.is_set() and not done.is_set():
                        self.live_preview=(epoch,generation,png)
            return png
        def emit(message):
            if not cancel.is_set():
                self.results.put(("live_status",epoch,revision,generation,message))
        def run():
            try:
                run_live(LIVE_MODEL,frame,cancel,emit,seconds=30,
                         frame_source=frame_source if continuous else None)
            except Exception as exc:
                if not cancel.is_set():
                    self.results.put(("error",epoch,revision,generation,
                                      str(exc) if isinstance(exc,Rejected) else "Live guidance failed."))
            finally:
                done.set()
                if not cancel.is_set():
                    self.results.put(("live_end",epoch,revision,generation,None))
        self.worker_kind="live"
        self.worker_cancel_pending=False
        self.worker=threading.Thread(target=run,daemon=True)
        self.worker.start()
        self.report("Connecting to Live guidance. Actions are paused; Stop/Mute cancels audio.")

    def choose_model(self):
        if self._block_conflict():
            return
        model=filedialog.askdirectory(title="Choose an extracted local Vosk model")
        if model:
            self.voice_model.set(model)

    def mic_changed(self):
        if not self.mic.get():
            self.mute()
        else:
            if self._block_conflict():
                self.mic.set(False)
                return
            self.report("Microphone enabled, not recording. Press Record 5 sec or Live guidance to start.")

    def mute(self):
        self.mic.set(False)
        self.cancel.set()
        self.task_epoch.invalidate()
        self._cancel_status("Mic disabled; cancellation requested.")

    def record(self):
        if not self.mic.get():
            self.report("Enable mic explicitly first.")
            return
        if self._block_conflict():
            return
        model=self.voice_model.get()
        if not model:
            self.report("Select a local Vosk model first.")
            return
        self.reject()
        self.cancel=threading.Event()
        cancel=self.cancel
        epoch=self.task_epoch.invalidate()
        revision,generation=self.revision,self.session.generation
        def run():
            try:
                transcript=listen(model,cancel)
                if not cancel.is_set():
                    self.results.put(("voice",epoch,revision,generation,transcript))
            except Exception as exc:
                if not cancel.is_set():
                    self.results.put(("error",epoch,revision,generation,
                                      str(exc) if isinstance(exc,Rejected) else "Voice failed."))
        self.worker_kind="voice"
        self.worker_cancel_pending=False
        self.worker=threading.Thread(target=run,daemon=True)
        self.worker.start()
        self.report("Mic active: recording up to five seconds locally (or loading the model).")

    def poll(self):
        if self.closed:
            return
        try:
            while True:
                kind,epoch,revision,generation,payload=self.results.get_nowait()
                if (self.cancel.is_set() or not self.task_epoch.accepts(epoch)
                        or generation != self.session.generation or revision != self.revision):
                    continue
                if kind=="plan":
                    try:
                        self.publish(payload,revision,generation)
                    except Rejected as exc:
                        self.report(str(exc))
                elif kind=="voice":
                    self.prompt.set(payload)
                    self.report("Transcript ready for editing; click Suggest action when satisfied.")
                elif kind=="live_status":
                    self.report(payload)
                elif kind=="live_end":
                    self.mic.set(False)
                    self.details.set("Live ended. Action session remains paused. Resume and capture again.")
                elif kind=="error":
                    self.report(payload)
        except queue.Empty:
            pass
        if self.worker_cancel_pending and not self._busy():
            self.worker_cancel_pending=False
            self.worker_kind=None
            self.worker=None
            self.mic.set(False)
            self.live_streaming=False
            self.report("Cancelled worker has closed. Resume or select a workspace and capture again.")
        if getattr(self,"live_preview_lock",None) is not None:
            with self.live_preview_lock:
                preview=self.live_preview
                self.live_preview=None
            if (preview and self._busy() and self.worker_kind=="live"
                    and not self.cancel.is_set() and self.task_epoch.accepts(preview[0])
                    and preview[1]==self.session.generation):
                self.render_png(preview[2])
        if getattr(self,"stream_toggle",None) is not None:
            self.stream_toggle.configure(state="disabled" if self._busy() else "normal")
        # A persistent, separate media indicator cannot be overwritten by a
        # blocked action, file dialog, or provider status message.
        if getattr(self,"media_status",None) is not None:
            if self._busy() and self.worker_kind in {"live","voice"}:
                if self.cancel.is_set():
                    label="Stopping audio • waiting for resource cleanup"
                elif self.worker_kind=="live":
                    label=("Live mic + selected app screen updates consented" if self.live_streaming
                           else "Gemini Live consented • microphone may be streaming")
                else:
                    label="Local microphone worker active"
            else:
                label=("Microphone idle • previous local capture still finishing (no transmission)"
                       if capture_callback_pending() else "Microphone idle • Live inactive")
            self.media_status.set(label)
        self.root.after(60,self.poll)

    def close(self):
        # Do not hide a still-running media worker behind a closed window.
        if not self.closing:
            self.closing=True
            self.stop()
        if self._busy():
            self.report("Closing when the cancelled worker releases its resources.")
            self.root.after(100,self.close)
            return
        if self._task_active() and self.workflow.progress.stage in {"drafted","revised"}:
            if not messagebox.askyesno("Unsaved document task","Close without saving this verified draft?"):
                self.closing=False
                self.report("Closing cancelled. You can save the native draft.")
                return
        self.closed=True
        for target in (self.workspace_target,self.notepad_target,self.guidance_target):
            if target:
                try:
                    target.close()
                except (Rejected,OSError):
                    pass
        self.root.destroy()

def main():
    # Original pilot Console remains only for regression tests; the real
    # selected-desktop task controller is now the user-facing entrypoint.
    from .desktop_app import main as desktop_main
    desktop_main()

if __name__=="__main__":
    main()
