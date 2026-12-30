"""Ordinary-window read-only selected-app exploration UI.

No desktop action authority is attached to this panel. Every local selection,
capture, external explanation and optional guide marker is user initiated.
"""
import io
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import Image,ImageTk
from .session import Rejected


class SemanticPanel:
    def __init__(self,controller):
        self.controller=controller
        self.target=None
        self.frame=None
        self.explanation=None
        self.image=None
        self.closed=False
        self.events=queue.Queue()
        self.event_lock=threading.Lock()
        self.options=()
        self.preview_dialogs=[]
        self.window=tk.Toplevel(controller.root)
        self.window.title("Aero Workbench — read-only app explorer")
        self.window.geometry("780x650")
        self.window.minsize(650,540)
        self.window.protocol("WM_DELETE_WINDOW",self.close)
        self.status=tk.StringVar(master=self.window,value="Select one ordinary non-sensitive application. No input or upload.")
        if getattr(self,"agent_mode",False):
            # The scoped agent grows beyond a single monitor's height. One
            # scrolling content surface ensures its local controls remain
            # reachable instead of clipping late packed rows on Windows.
            host=ttk.Frame(self.window); host.pack(fill="both",expand=True)
            self.content_canvas=tk.Canvas(host,borderwidth=0,highlightthickness=0)
            yscroll=ttk.Scrollbar(host,orient="vertical",command=self.content_canvas.yview)
            self.content_canvas.configure(yscrollcommand=yscroll.set)
            yscroll.pack(side="right",fill="y")
            self.content_canvas.pack(side="left",fill="both",expand=True)
            self.content=ttk.Frame(self.content_canvas)
            canvas_window=self.content_canvas.create_window((0,0),window=self.content,anchor="nw")
            self.content.bind("<Configure>",lambda _event:self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all")))
            self.content_canvas.bind("<Configure>",lambda event:self.content_canvas.itemconfigure(canvas_window,width=event.width))
        else:
            self.content=self.window
        shell=ttk.Frame(self.content,padding=12)
        shell.pack(fill="both",expand=True)
        ttk.Label(shell,text="Scoped dynamic semantic agent" if getattr(self,"agent_mode",False) else "Explore an ordinary app",font=("Segoe UI",16,"bold")).pack(anchor="w")
        ttk.Label(shell,text=("Explicit locally reviewed ordinary app windows; one verified foreground app at a time. " if getattr(self,"agent_mode",False) else "Read-only selected foreground window. No model mouse/keyboard actions. ")
                  +"Close private material and review the exact local preview before consenting to Gemini.",
                  wraplength=730).pack(anchor="w",pady=4)
        row=ttk.Frame(shell)
        row.pack(fill="x")
        self.choices=tk.Listbox(row,height=4,exportselection=False)
        self.choices.pack(side="left",fill="x",expand=True)
        buttons=ttk.Frame(row)
        buttons.pack(side="right",padx=6)
        ttk.Button(buttons,text="Refresh apps",command=self.refresh).pack(fill="x",pady=2)
        ttk.Button(buttons,text="Capture local preview",command=self.capture).pack(fill="x",pady=2)
        middle=ttk.Frame(shell)
        middle.pack(fill="both",expand=True,pady=6)
        preview=ttk.LabelFrame(middle,text="Local preview only")
        preview.pack(side="left",fill="both",expand=True)
        self.preview=ttk.Label(preview,text="No selected image",anchor="center")
        self.preview.pack(fill="both",expand=True)
        self.full_button=ttk.Button(preview,text="Inspect full local preview",command=self.full_preview,state="disabled")
        self.full_button.pack(pady=3)
        meta=ttk.LabelFrame(middle,text="Visible semantic controls")
        meta.pack(side="right",fill="both",expand=True,padx=(6,0))
        self.controls=tk.Text(meta,width=34,height=10,wrap="word",state="disabled")
        scroll=ttk.Scrollbar(meta,command=self.controls.yview)
        self.controls.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.controls.pack(fill="both",expand=True)
        ask=ttk.Frame(shell)
        ask.pack(fill="x",pady=3)
        self.question=tk.StringVar(master=self.window,value="Explain what I am looking at and suggest the next step.")
        ttk.Entry(ask,textvariable=self.question).pack(side="left",fill="x",expand=True)
        self.ask_button=ttk.Button(ask,text="Explain with Gemini",command=self.ask,state="disabled")
        self.ask_button.pack(side="right",padx=3)
        guidance=ttk.LabelFrame(shell,text="Verified operation evidence and final review" if getattr(self,"agent_mode",False) else "Read-only explanation (never an action)")
        guidance.pack(fill="x",pady=3)
        self.answer=tk.Text(guidance,height=5,wrap="word",state="disabled")
        self.answer.pack(fill="x",expand=True)
        row=ttk.Frame(shell)
        row.pack(fill="x")
        self.marker_button=ttk.Button(row,text="Show approved marker",command=self.show_marker,state="disabled")
        self.marker_button.pack(side="left")
        ttk.Button(row,text="Stop",command=self.stop).pack(side="right")
        ttk.Label(shell,textvariable=self.status,wraplength=730).pack(anchor="w",pady=3)
        self.refresh()
        self.window.after(60,self.poll)

    def _text(self,widget,value):
        widget.configure(state="normal")
        widget.delete("1.0","end")
        widget.insert("1.0",str(value))
        widget.configure(state="disabled")

    def _clear_preview(self):
        for dialog in self.preview_dialogs:
            try:
                dialog.destroy()
            except tk.TclError:
                pass
        self.preview_dialogs.clear()
        if self.target is not None:
            self.target.close()
        self.target=self.frame=self.explanation=None
        self.image=None
        self.preview.configure(image="",text="No selected image")
        self._text(self.controls,"")
        self._text(self.answer,"")
        self.ask_button.configure(state="disabled")
        self.marker_button.configure(state="disabled")
        self.full_button.configure(state="disabled")

    def full_preview(self):
        if self.closed or self.frame is None:
            return
        dialog=tk.Toplevel(self.window)
        self.preview_dialogs.append(dialog)
        dialog.title("Exact local app preview — no upload")
        dialog.geometry("820x600")
        surface=tk.Canvas(dialog,background="#202020")
        xbar=ttk.Scrollbar(dialog,orient="horizontal",command=surface.xview)
        ybar=ttk.Scrollbar(dialog,orient="vertical",command=surface.yview)
        surface.configure(xscrollcommand=xbar.set,yscrollcommand=ybar.set)
        xbar.pack(side="bottom",fill="x")
        ybar.pack(side="right",fill="y")
        surface.pack(side="left",fill="both",expand=True)
        with Image.open(io.BytesIO(self.frame.png),formats=["PNG"]) as im:
            image=ImageTk.PhotoImage(im.copy(),master=dialog)
        surface.image=image
        surface.create_image(0,0,image=image,anchor="nw")
        surface.configure(scrollregion=(0,0,image.width(),image.height()))

    def _publish(self,generation,kind,value):
        with self.event_lock:
            if self.closed or generation!=self.controller.generation or self.controller.cancel.is_set():
                return False
            self.events.put((generation,kind,value))
            return True

    def refresh(self):
        if self.closed:
            return
        if self.controller._busy():
            self.status.set("SEMANTIC-BUSY: Wait for active task or native cleanup.")
            return
        from .semantic_window import list_semantic_windows
        try:
            self.options=list_semantic_windows()
            self.choices.delete(0,"end")
            for descriptor in self.options:
                self.choices.insert("end",descriptor.label)
            self.status.set("Choose one non-sensitive ordinary installed app; local capture consent is next."
                            if self.options else
                            "SEMANTIC-TARGET: No verified compatible ordinary app is available.")
        except Exception:
            self.status.set("SEMANTIC-TARGET: Could not enumerate compatible ordinary apps.")

    def _valid_generation(self,cancel,generation):
        return (not self.closed and not cancel.is_set()
                and generation==self.controller.generation)

    def capture(self):
        review_generation=self.controller._review_generation()
        if self.closed or self.controller._busy():
            self.status.set("SEMANTIC-BUSY: Wait for the active operation.")
            return False
        selected=self.choices.curselection()
        if not selected or selected[0]>=len(self.options):
            self.status.set("SEMANTIC-TARGET: Select the exact app first.")
            return False
        descriptor=self.options[selected[0]]
        if not messagebox.askyesno("Capture selected app locally?",
            "Exact selected app: "+descriptor.label+
            "\n\nCapture only this ordinary foreground app's client image and bounded visible control labels. "
            "No provider transfer, native input, background capture or document value/text-pattern reading. "
            "Close sensitive material first; unknown installed apps may still display private information. Continue?",
            parent=self.window):
            return False
        if self.closed or not self.controller._review_valid(review_generation):
            return False
        self._clear_preview()
        self.status.set("SEMANTIC-CAPTURE: Acquiring selected app; focus its title bar if requested.")
        def run(cancel,generation):
            from .semantic_window import SemanticWindowTarget
            target=None
            try:
                target=SemanticWindowTarget(descriptor)
                self.controller._foreground(target,cancel)
                if not self._valid_generation(cancel,generation):
                    return
                frame=target.capture()
                if not self._valid_generation(cancel,generation):
                    return
                if not self._publish(generation,"frame",(target,frame)):
                    return
                target=None  # exact local target ownership moves to panel queue
                self.controller._emit(generation,"idle","Actual read-only app preview ready. No provider request.",None)
            except Rejected as exc:
                self._publish(generation,"error","SEMANTIC-CAPTURE: "+str(exc))
                raise
            except Exception:
                self._publish(generation,"error","SEMANTIC-CAPTURE: Unexpected local failure; no image sent.")
                raise Rejected("Semantic preview failed safely.") from None
            finally:
                if target is not None:
                    target.close()
        return self.controller._start("semantic-capture",run,"capturing",
                                      "Read-only selected app local capture.","Local preview • no upload",review_generation=review_generation)

    def ask(self):
        review_generation=self.controller._review_generation()
        if self.closed or self.controller._busy() or self.target is None or self.frame is None:
            self.status.set("SEMANTIC-REVIEW: Capture and review the current selected app first.")
            return False
        objective=self.question.get().strip()
        if not objective or len(objective)>1000:
            self.status.set("SEMANTIC-QUESTION: Enter a bounded explanation/teaching question.")
            return False
        target,frame=self.target,self.frame
        if not 0<=time.monotonic()-frame.captured_at<=30:
            self.status.set("SEMANTIC-REVIEW: Local preview expired. Capture and review a new preview.")
            return False
        if not messagebox.askyesno("Share this reviewed preview with Gemini?",
            "Exact app: "+frame.identity.label+
            "\n\nSend ONLY the image currently shown, its bounded visible control metadata, "
            "and your question to Google Gemini for a read-only explanation and optional control highlight. "
            "No native action, file path, other windows or automatic fallback. "
            "Provider quota and data-use terms apply. Inspect full local preview if the thumbnail is too small; review for sensitive content. Continue?",
            parent=self.window):
            return False
        if self.closed or not self.controller._review_valid(review_generation):
            return False
        self.explanation=None
        self.marker_button.configure(state="disabled")
        self._text(self.answer,"Waiting for actual Gemini explanation…")
        def run(cancel,generation):
            from .semantic_guidance import explain_semantic
            from . import win32 as native
            def current():
                return (self._valid_generation(cancel,generation) and self.target is target and self.frame is frame
                        and native.GetForegroundWindow()==frame.identity.hwnd
                        and target._window()==frame.identity.hwnd
                        and native.GetForegroundWindow()==frame.identity.hwnd)
            try:
                self.controller._foreground(target,cancel)
                if not current():
                    raise Rejected("Selected app or review changed before transfer.")
                target.verify_frame(frame)
                explanation=explain_semantic(frame,objective,remote_consent=True,guard_ok=current)
                # No late explanation delivered when the exact semantic
                # selection has changed; metadata is checked again, not pixels.
                target.verify_frame(frame)
                if not current():
                    return
                if not self._publish(generation,"explanation",explanation):
                    return
                self.controller._emit(generation,"idle","Read-only Gemini explanation received. No desktop input.",None)
            except Rejected as exc:
                self._publish(generation,"error","SEMANTIC-EXPLAIN: "+str(exc))
                raise
            except Exception:
                self._publish(generation,"error","SEMANTIC-EXPLAIN: Provider or local validation failed. No action.")
                raise Rejected("Read-only explanation failed safely.") from None
        self.status.set("SEMANTIC-EXPLAIN: Revalidating exact reviewed selected app.")
        return self.controller._start("semantic-explain",run,"thinking",
                                      "Read-only selected app explanation.","Consented app preview → Gemini",review_generation=review_generation)

    def show_marker(self):
        review_generation=self.controller._review_generation()
        if self.closed or self.controller._busy() or self.target is None or self.frame is None or self.explanation is None:
            return False
        target,frame,explanation=self.target,self.frame,self.explanation
        match=next((item for item in frame.controls if item.id==explanation.control_id),None)
        if match is None:
            self.status.set("SEMANTIC-GUIDE: No verified suggested control.")
            return False
        label=explanation.text if len(explanation.text)<=60 and explanation.text.isprintable() else ""
        if not messagebox.askyesno("Show verified read-only teaching marker?",
            "Highlight the reviewed selected control: "+match.control_type+" "+match.name+
            ("\nExact optional label: "+label if label else "\nRing only.")+
            "\n\nFor at most 4.5 seconds, no click or input. Focus/state change or Stop hides it.",
            parent=self.window):
            return False
        if self.closed or not self.controller._review_valid(review_generation):
            return False
        hwnd=self.window.winfo_id()
        def run(cancel,generation):
            from .semantic_guide import SemanticGuide
            guide=None
            try:
                self.controller._foreground(target,cancel)
                if not self._valid_generation(cancel,generation):
                    return
                target.verify_frame(frame)
                guide=SemanticGuide(hwnd,target,frame,explanation,cancel=cancel,label=label)
                guide.show()
                if not guide.visible:
                    raise Rejected("Actual teaching marker could not be safely shown.")
                self._publish(generation,"status","Actual read-only marker visible; no input sent.")
                while guide.visible and not cancel.wait(.05):
                    pass
            except Rejected as exc:
                self._publish(generation,"error","SEMANTIC-GUIDE: "+str(exc))
                raise
            finally:
                if guide:
                    guide.close()
                    while guide.pending:
                        time.sleep(.05)
        return self.controller._start("semantic-guide",run,"acting","Read-only native teaching marker.","Local guide • no upload",review_generation=review_generation)

    def poll(self):
        while True:
            try:
                generation,kind,value=self.events.get_nowait()
            except queue.Empty:
                break
            if self.closed or generation!=self.controller.generation or self.controller.cancel.is_set():
                if kind=="frame":
                    value[0].close()
                continue
            if kind=="frame":
                target,frame=value
                self.target,self.frame=target,frame
                with Image.open(io.BytesIO(frame.png),formats=["PNG"]) as im:
                    im.thumbnail((420,275))
                    self.image=ImageTk.PhotoImage(im.copy(),master=self.window)
                self.preview.configure(image=self.image,text="")
                self._text(self.controls,"\n".join(f"{c.id}: {c.control_type} {c.name}" for c in frame.controls)
                           or "No bounded visible action controls.")
                self.ask_button.configure(state="normal")
                self.full_button.configure(state="normal")
                self.status.set("Local exact preview ready. Review before any separate provider consent.")
            elif kind=="explanation":
                self.explanation=value
                self._text(self.answer,value.text)
                self.marker_button.configure(state="normal" if value.control_id else "disabled")
                self.status.set("Read-only explanation received. No desktop action.")
            elif kind=="error":
                self._text(self.answer,value)
                self.status.set(value)
            elif kind=="status":
                self.status.set(value)
        if not self.closed:
            self.window.after(60,self.poll)

    def stop(self):
        if getattr(self.controller,"kind",None) in {"semantic-capture","semantic-explain","semantic-guide"}:
            self.controller._manual_takeover()
        self.invalidate_scope()

    def invalidate_scope(self):
        if not self.closed:
            self._clear_preview()
            self.status.set("Read-only scope ended. No new capture, transmission or marker authorized.")

    def close(self,parent_closing=False):
        with self.event_lock:
            if self.closed:
                return
            self.closed=True
        if not parent_closing and getattr(self.controller,"kind",None) in {"semantic-capture","semantic-explain","semantic-guide"}:
            self.controller._manual_takeover()
        if self.target:
            self.target.close()
        # Close any exact target whose capture completed before UI delivery.
        while True:
            try:
                _,kind,value=self.events.get_nowait()
            except queue.Empty:
                break
            if kind=="frame":
                value[0].close()
        self.target=self.frame=self.explanation=self.image=None
        try:
            self.window.destroy()
        except tk.TclError:
            pass
