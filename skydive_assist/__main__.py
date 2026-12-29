"""User-facing native control console."""
import io
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from PIL import Image, ImageTk, ImageDraw
from .session import Session, Rejected, RequestEpoch, parse_direct
from .win32 import WorkspaceTarget, set_dpi_awareness
from .providers import plan
from .speech import listen
from .notes import load_note, save_note

class Console:
    def __init__(self, root):
        self.root = root
        root.title("Aero Workbench — independent desktop assistant")
        root.geometry("980x800")
        root.minsize(820, 720)
        self.session = Session()
        self.target = self.frame = self.revision = self.proposal = None
        self.worker = None
        self.cancel = threading.Event()
        self.task_epoch = RequestEpoch()
        self.results = queue.Queue()
        self.closed = False
        self.image = None
        self.status = tk.StringVar(value="Stopped • select a harmless practice workspace to begin")
        self.provider = tk.StringVar(value="offline")
        self.model = tk.StringVar(value="gemini-3.5-flash-lite")
        self.voice_model = tk.StringVar()
        self.mic = tk.BooleanVar(value=False)
        self.prompt = tk.StringVar()
        shell = ttk.Frame(root, padding=14)
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="Aero Workbench", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(shell, text="Independent implementation • only the app-owned practice workspace can be controlled").pack(anchor="w", pady=(0,8))
        bar = ttk.Frame(shell)
        bar.pack(fill="x")
        for title, command in [("Select workspace", self.select), ("Capture preview", self.capture),
                               ("Pause / take over", self.pause), ("Resume", self.resume),
                               ("Stop (Esc)", self.stop)]:
            ttk.Button(bar, text=title, command=command).pack(side="left", padx=(0,6))
        files = ttk.Frame(shell)
        files.pack(fill="x", pady=(5,0))
        ttk.Button(files, text="Open text (manual)", command=self.open_text).pack(side="left", padx=(0,6))
        ttk.Button(files, text="Save new text (manual)", command=self.save_text).pack(side="left")
        ttk.Label(files, text="Only you can select files. Never model actions.").pack(side="left", padx=8)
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
        ttk.Label(cfg, text="Remote provider requires confirmation.").pack(side="left", padx=10)
        promptrow = ttk.Frame(shell)
        promptrow.pack(fill="x", pady=5)
        ttk.Label(promptrow,text="Your request").pack(side="left",padx=(0,8))
        self.entry = ttk.Entry(promptrow,textvariable=self.prompt)
        self.entry.pack(side="left",fill="x",expand=True)
        ttk.Button(promptrow,text="Suggest action",command=self.request).pack(side="left",padx=(8,0))
        self.entry.bind("<Return>",lambda event:self.request())
        ttk.Label(shell,text="Offline: ‘click count’, ‘click reset’, or ‘type hello’. AI mode accepts natural language.").pack(anchor="w")
        vrow = ttk.Frame(shell)
        vrow.pack(fill="x",pady=6)
        ttk.Checkbutton(vrow,text="Enable mic",variable=self.mic,command=self.mic_changed).pack(side="left")
        ttk.Button(vrow,text="Select Vosk model",command=self.choose_model).pack(side="left",padx=8)
        ttk.Button(vrow,text="Record 5 sec",command=self.record).pack(side="left")
        ttk.Button(vrow,text="Mute / cancel mic",command=self.mute).pack(side="left",padx=8)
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
        root.bind("<Escape>",lambda event:self.stop())
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(60,self.poll)

    def refresh_review(self, *_):
        self.review.configure(state="normal")
        self.review.delete("1.0","end")
        self.review.insert("1.0",self.details.get())
        self.review.configure(state="disabled")

    def report(self, message):
        self.status.set(str(message))

    def clear(self):
        self.task_epoch.invalidate()
        self.frame=self.revision=self.proposal=None
        self.image=None
        self.preview.config(image="",text="No screen shared.")
        self.details.set("No proposal. Capture the selected app again.")
        self.approve_button.config(state="disabled")

    def _invalidate_ui(self):
        self.cancel.set()
        self.clear()

    def select(self):
        self.stop()
        try:
            if self.target is None or self.target.proc.poll() is not None:
                self.target=WorkspaceTarget()
            self.session.select(self.target)
            self.report("Workspace selected. Click Capture preview to explicitly share its image.")
        except (Rejected,OSError) as exc:
            self.report(str(exc))

    def capture(self):
        if self.worker and self.worker.is_alive():
            self.report("Wait for the active request or pause it first.")
            return
        self.clear()
        try:
            self.frame,self.revision,_=self.session.capture()
            self.render()
            self.report("Workspace-only capture ready. Enter a request.")
        except (Rejected,OSError) as exc:
            self.report(str(exc))

    def render(self, control=None):
        image=Image.open(io.BytesIO(self.frame.png)).convert("RGB")
        if control:
            for name, box in self.frame.regions:
                if name == control:
                    draw=ImageDraw.Draw(image)
                    draw.rectangle(box,outline="#e85d04",width=5)
                    break
        image.thumbnail((790,300))
        self.image=ImageTk.PhotoImage(image)
        self.preview.configure(image=self.image,text="")

    def pause(self):
        self.session.pause()
        self._invalidate_ui()
        self.mic.set(False)
        self.report("Paused. You have manual control. Resume requires a fresh capture.")

    def resume(self):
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
        self.report("Stopped. No actions or mic capture authorized. Workspace remains yours.")

    def reject(self):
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
        if isinstance(result,str):
            self.reject()
            self.details.set("Guidance only: "+result)
            self.report("Guidance displayed; nothing executed.")
            return
        self.proposal=self.session.propose(result,revision,generation)
        self.render(result.control)
        action="Click the "+result.control+" button" if result.kind=="click" else "Replace the ENTIRE note with the following text:\n"+result.text
        self.details.set(action+"\nThis approval expires in 20 seconds and is valid only for this exact capture.")
        self.approve_button.config(state="normal")
        self.report("Review the highlighted native control and approve or reject.")

    def request(self):
        if self.worker and self.worker.is_alive():
            self.report("One request is already running. Pause to invalidate it.")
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
            try:
                self.publish(parse_direct(prompt),revision,generation)
            except Rejected as exc:
                self.report(str(exc))
            return
        model=self.model.get().strip()
        consent=False
        if provider in {"openai", "gemini"}:
            destination = ("generativelanguage.googleapis.com" if provider=="gemini"
                           else "api.openai.com")
            privacy = (" Google's free tier may use submitted content to improve products; "
                       "check Google's eligible free model and quota." if provider=="gemini" else "")
            consent=messagebox.askyesno("Share one screenshot?",
                "Send this exact workspace capture and your request to "+destination+"? "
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
        self.worker=threading.Thread(target=run,daemon=True)
        self.worker.start()
        self.report("Waiting for provider response. Pause/Stop invalidates late replies.")

    def approve(self):
        if not self.proposal:
            return
        token=self.proposal.token
        self.approve_button.config(state="disabled")
        try:
            self.session.approve(token)
            self.clear()
            self.report("Native action completed. Capture again to inspect the actual result.")
        except (Rejected,OSError) as exc:
            self.clear()
            self.report(str(exc))

    def open_text(self):
        if not self.target or self.target.proc.poll() is not None:
            self.report("Select the workspace before opening text.")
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
            self.report("Selected text opened. Resume and capture again when ready.")
        except Rejected as exc:
            self.report(str(exc))

    def save_text(self):
        if not self.target or self.target.proc.poll() is not None:
            self.report("Select a workspace before exporting.")
            return
        self.pause()
        selected = filedialog.asksaveasfilename(title="Save workspace as a NEW text file",
                                                defaultextension=".txt",
                                                filetypes=[("Text files","*.txt")])
        if not selected:
            self.report("Save cancelled; session remains paused.")
            return
        try:
            save_note(selected,self.target.state()["note"])
            self.report("Workspace note saved to your selected new file. Resume to continue.")
        except Rejected as exc:
            self.report(str(exc))

    def choose_model(self):
        model=filedialog.askdirectory(title="Choose an extracted local Vosk model")
        if model:
            self.voice_model.set(model)

    def mic_changed(self):
        if not self.mic.get():
            self.mute()
        else:
            self.report("Microphone enabled, not recording. Press Record 5 sec to start.")

    def mute(self):
        self.mic.set(False)
        self.cancel.set()
        self.task_epoch.invalidate()
        self.report("Mic disabled; pending capture cancelled.")

    def record(self):
        if not self.mic.get():
            self.report("Enable mic explicitly first.")
            return
        if self.worker and self.worker.is_alive():
            self.report("A worker is still active.")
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
                elif kind=="error":
                    self.report(payload)
        except queue.Empty:
            pass
        self.root.after(60,self.poll)

    def close(self):
        self.stop()
        self.closed=True
        if self.target:
            try:
                self.target.close()
            except (Rejected,OSError):
                pass
        self.root.destroy()

def main():
    set_dpi_awareness()
    root=tk.Tk()
    Console(root)
    root.mainloop()

if __name__=="__main__":
    main()
