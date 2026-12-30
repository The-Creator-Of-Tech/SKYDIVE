"""Local-only new-file output; no model or media authority is exposed here."""
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from .session import Rejected


class WorkspaceOutputPanel:
    """The user chooses the exact local destination and reviews one new item."""
    def __init__(self, parent, draft=None):
        self.parent = parent
        self.controller = parent.controller
        self.closed = False
        self.events = queue.Queue()
        self.window = tk.Toplevel(parent.window)
        self.window.title("Aero Workbench — new local workspace output")
        self.window.geometry("730x580")
        self.window.minsize(600, 480)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        shell = ttk.Frame(self.window, padding=12)
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="Create a new local item", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(shell, text="Choose an existing local workspace. Only a new folder or UTF-8 .txt file can be created. No overwrite, move, delete or provider upload. Each destination and exact body must be reviewed locally.", wraplength=690).pack(anchor="w", pady=6)
        self.root_path = None
        self.root_label = tk.StringVar(master=self.window, value="No workspace selected")
        ttk.Button(shell, text="Choose existing workspace folder…", command=self.choose_root).pack(anchor="w")
        ttk.Label(shell, textvariable=self.root_label, wraplength=690).pack(anchor="w", pady=4)
        self.kind = tk.StringVar(master=self.window, value="text")
        kind_row = ttk.Frame(shell); kind_row.pack(fill="x", pady=4)
        ttk.Radiobutton(kind_row, text="New .txt file", value="text", variable=self.kind, command=self._update_kind).pack(side="left")
        directory_button=ttk.Radiobutton(kind_row, text="New folder" if sys.platform=="win32" else "New folder (Windows only)", value="directory", variable=self.kind, command=self._update_kind)
        directory_button.pack(side="left", padx=8)
        if sys.platform!="win32":
            directory_button.configure(state="disabled")
        ttk.Label(shell, text="Relative destination (e.g. Learning/summary.txt; parent directories must already exist)").pack(anchor="w")
        self.relative = tk.StringVar(master=self.window)
        ttk.Entry(shell, textvariable=self.relative).pack(fill="x", pady=4)
        ttk.Label(shell, text="Exact local text — model draft (if supplied) is unverified; review/edit before creating.").pack(anchor="w")
        self.body = tk.Text(shell, height=10, wrap="word", undo=True)
        self.body.pack(fill="both", expand=True, pady=4)
        if isinstance(draft, str) and draft:
            self.body.insert("1.0", draft)
        row = ttk.Frame(shell); row.pack(fill="x", pady=4)
        self.create_button = ttk.Button(row, text="Review one creation…", command=self.create, state="disabled")
        self.create_button.pack(side="left")
        ttk.Button(row, text="Stop & close", command=self.close).pack(side="right")
        self.status = tk.StringVar(master=self.window, value="No file operation or provider call has occurred.")
        ttk.Label(shell, textvariable=self.status, wraplength=690).pack(anchor="w", pady=4)
        self.window.after(60, self.poll)

    def _update_kind(self):
        self.body.configure(state="normal" if self.kind.get() == "text" else "disabled")

    def choose_root(self):
        c = self.controller
        if self.closed or c._busy():
            return False
        generation = c._review_generation()
        path = filedialog.askdirectory(parent=self.window, title="Choose an existing local workspace", mustexist=True)
        if not path or self.closed or c._busy() or not c._review_valid(generation):
            return False
        self.root_path = path
        self.root_label.set(path)
        self.create_button.configure(state="normal")
        self.status.set("Workspace selected locally; an exact one-item review is still required.")
        return True

    def create(self):
        # Lazy native backend: merely opening the panel confers no file authority.
        from .workspace_output import WorkspaceOutput
        c = self.controller
        if self.closed or c._busy() or not self.root_path:
            return False
        generation = c._review_generation()
        voice_revision = getattr(c, "voice_revision", None)
        if not c.hotkey.available:
            self.status.set("Local emergency Stop is unavailable; no new output authorized.")
            return False
        output = None
        handed_off = False
        try:
            # Pin the selected identity BEFORE confirmation; not a pathname-only grant.
            output = WorkspaceOutput(self.root_path)
            kind = self.kind.get()
            relative = self.relative.get()
            body = self.body.get("1.0", "end-1c") if kind == "text" else ""
            review = output.prepare(kind, relative, body)
            if not self.review_exact(review):
                if not self.closed:
                    self.status.set("Declined; no item created.")
                return False
            if (self.closed or c._busy() or not c._review_valid(generation)
                    or getattr(c, "voice_revision", None) != voice_revision):
                return False
            approval = output.approve(review, confirmed=True)
            def work(cancel, gen):
                def cancelled():
                    return self.closed or cancel.is_set() or gen != c.generation or getattr(c, "voice_revision", None) != voice_revision
                try:
                    receipt = output.execute(review, approval, cancelled=cancelled)
                    if not cancelled():
                        self.events.put((gen, "verified", receipt))
                        c._emit(gen, "idle", "Local item created and independently verified; no provider upload.", None)
                        return True
                    return False
                except Rejected as exc:
                    if not cancelled():
                        self.events.put((gen, "error", str(exc)))
                    raise
                finally:
                    output.close()
            self.create_button.configure(state="disabled")
            c.scope_voice_revision = voice_revision
            try:
                handed_off = c._start("workspace-output", work, "acting", "Creating one exactly reviewed new local item.", "Local output • no upload", review_generation=generation)
            finally:
                c.scope_voice_revision = None
            if not handed_off:
                self.create_button.configure(state="normal")
                return False
            # A stale provider/voice cancellation may suppress the wrapped
            # worker before its function is called; close the pinned output
            # after that exact controller thread exits even in this case.
            worker = c.worker
            def release():
                worker.join()
                output.close()
            threading.Thread(target=release, name="aero-output-cleanup", daemon=True).start()
            if not self.closed:
                self.status.set("Creating reviewed item; Stop blocks new operations but already-created bytes may remain.")
            return True
        except Rejected as exc:
            if not self.closed:
                self.status.set(str(exc))
            return False
        except (OSError, tk.TclError):
            if not self.closed:
                self.status.set("Could not start new local output. Inspect selected workspace; no automatic retry.")
            return False
        finally:
            if output is not None and not handed_off:
                output.close()

    def review_exact(self, review):
        """Separate scrollable review displays the exact destination AND body."""
        dialog = tk.Toplevel(self.window)
        dialog.title("Authorize exactly one new local item")
        dialog.geometry("700x510")
        dialog.transient(self.window)
        frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Create only this new item — no overwrite", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        detail=(f"{review.size} UTF-8 bytes; SHA-256 {review.sha256}" if review.kind=="text" else "New folder; no text payload")
        ttk.Label(frame, text=review.root+" / "+" / ".join(review.parts)+"\n"+detail, wraplength=650).pack(anchor="w", pady=7)
        ttk.Label(frame, text="Exact text to write (UTF-8); review the full body. Folder creation has no body.", wraplength=650).pack(anchor="w")
        text_area = tk.Text(frame, wrap="none", height=12)
        text_area.insert("1.0", review.text)
        text_area.configure(state="disabled")
        y = ttk.Scrollbar(frame, orient="vertical", command=text_area.yview)
        x = ttk.Scrollbar(frame, orient="horizontal", command=text_area.xview)
        text_area.configure(xscrollcommand=x.set, yscrollcommand=y.set)
        row = ttk.Frame(frame); row.pack(side="bottom", fill="x", pady=4)
        x.pack(side="bottom", fill="x"); y.pack(side="right", fill="y"); text_area.pack(fill="both", expand=True)
        accepted = [False]
        def finish(value):
            accepted[0] = value
            dialog.destroy()
        ttk.Button(row, text="Create this exact new item", command=lambda:finish(True)).pack(side="left")
        ttk.Button(row, text="Cancel", command=lambda:finish(False)).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", lambda:finish(False))
        try:
            dialog.grab_set()
            self.window.wait_window(dialog)
        except tk.TclError:
            return False
        return accepted[0] is True

    def poll(self):
        if self.closed:
            return
        c = self.controller
        while True:
            try:
                gen, kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if gen != c.generation or c.cancel.is_set():
                continue
            if kind == "verified":
                detail=(f" ({value.size} bytes; SHA-256 {value.sha256})" if value.kind=="text" else " (exclusive directory identity verified)")
                self.status.set("Verified new "+value.kind+": "+" / ".join(value.parts)+detail)
            else:
                self.status.set(value)
        if not c._busy() and self.root_path:
            self.create_button.configure(state="normal")
        self.window.after(60, self.poll)

    def close(self, *, invalidate=False):
        if self.closed:
            return
        self.closed = True
        if not invalidate and getattr(self.controller, "kind", None) == "workspace-output" and self.controller._busy():
            self.controller._manual_takeover()
        try:
            self.window.destroy()
        except tk.TclError:
            pass
