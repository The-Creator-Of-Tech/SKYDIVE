"""Local visible authorization UI for a bounded deliberate control session.

This UI only collects explicitly selected limits, applications, public hosts
and an exact absent local text path. It never activates a microphone, captures
a screen, sends data, starts a task, or grants native authority. The controller
must independently validate the chosen scope, cancellation generation,
provider-consent flags and native target/output identity before any action.
"""
from dataclasses import dataclass
import ntpath
import os
import re
import stat
import time
import tkinter as tk
from tkinter import filedialog, ttk

from .desktop_broker import _safe_save_path
from .public_browser import _public_host
from .session import Rejected


@dataclass(frozen=True)
class ControlSessionChoices:
    """Local user's exact selections; not an execution authorization."""
    output_path: str | None
    ttl_seconds: int
    max_commands: int
    max_actions: int
    allow_provider_frames: bool
    allow_provider_speech: bool
    applications: tuple[str, ...]
    domains: tuple[str, ...]
    selected_structural: bool = False
    allow_local_receipt_speech: bool = False
    allow_hands_free: bool = False
    hands_free_model_path: str | None = None
    allow_live_scoped_frames: bool = False
    allow_followup_reply: bool = False
    output_folder: str | None = None
    direct_file_save: bool = False
    selected_structural_pair: bool = False
    selected_structural_set: bool = False
    selected_structural_direct_save: bool = False
    unified_control: bool = False
    unified_selected_frames: bool = False
    unified_browser_frames: bool = False
    selected_structural_export_aliases: tuple[str,...] = ()
    unified_live_browser_frames: bool = False
    unified_live_selected_frames: bool = False
    allow_retained_comparison: bool = False
    allow_compound_research: bool = False
    allow_compound_comparison: bool = False
    allow_semantic_intent: bool = False
    allow_subject_comparison: bool = False
    browser_engine: str = "chrome"

    @property
    def max_tasks(self):
        return self.max_commands

    @property
    def output_directory(self):
        return self.output_folder if self.output_folder else (ntpath.dirname(self.output_path) if self.output_path else None)


def _domains(raw):
    """Syntax-only normalization; native broker still verifies public URL."""
    if not isinstance(raw, str) or len(raw) > 1024:
        raise Rejected("Enter exact public HTTPS host names, without URL paths.")
    names = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    if not names or len(names) > 12 or len(set(names)) != len(names):
        raise Rejected("Enter 1–12 distinct exact public host names.")
    if not all(_public_host(name) for name in names):
        raise Rejected("Use exact DNS host names, no wildcards, ports, IPs or local addresses.")
    return names


def _bounded_int(value, lo, hi):
    if (not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,5}", value.strip())
            or not lo <= int(value) <= hi):
        raise Rejected(f"Enter a whole-number limit between {lo} and {hi}.")
    return int(value)


def _model_dir(path):
    """UX eligibility only; native speech engine must validate/load independently."""
    if (type(path) is not str or not 4 <= len(path) <= 500
            or not all(c.isprintable() for c in path)
            or not re.match(r"^[A-Za-z]:[\\/]", path)
            or ":" in path[2:] or ".." in re.split(r"[\\/]",path)):
        return False
    try:
        model_am=os.path.join(path,"am")
        return (os.path.isdir(path) and os.path.isdir(model_am)
                and not os.path.islink(path) and not os.path.islink(model_am))
    except OSError:
        return False


def _ordinary_output_folder(value):
    """Local chooser eligibility only; execution must independently pin parents."""
    if (type(value) is not str or len(value)<4 or value.endswith(("\\","/"))
            or not _safe_save_path(ntpath.join(value,"_scope-check.txt"))):
        return False
    try:
        info=os.lstat(value)
        return (stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
                and bool(info.st_ino)
                and not getattr(info,"st_file_attributes",0)
                    & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400))
    except (OSError,ValueError):
        return False


def build_choices(*, output_path, ttl, commands, actions, voice, frames,
                  chrome, notepad, hosts, path_exists=os.path.lexists,
                  selected_structural=False, selected_structural_label=None,
                  allow_local_receipt_speech=False, allow_hands_free=False,
                  hands_free_model_path=None, model_check=_model_dir,
                  allow_live_scoped_frames=False, allow_followup_reply=False,
                  output_folder=None, folder_check=_ordinary_output_folder, direct_file_save=False,
                  selected_structural_pair=False, pinned_structural_label=None,
                  selected_structural_set=False, pinned_structural_labels=(),
                  selected_structural_direct_save=False, unified_control=False,
                  unified_selected_frames=False, unified_browser_frames=False,
                  selected_structural_export_aliases=(),
                  unified_live_browser_frames=False, unified_live_selected_frames=False,
                  allow_retained_comparison=False, allow_compound_research=False,
                  allow_compound_comparison=False, allow_semantic_intent=False, allow_subject_comparison=False,
                  browser_engine="chrome",extended_local_session=False):
    """Pure input validation, also used by the visible modal.

    Syntactic checks here are UX feedback, never proof of path authenticity,
    public network eligibility, provider authorization or native scope.
    """
    if any(type(flag) is not bool for flag in (voice, frames, chrome, notepad, selected_structural, allow_local_receipt_speech, allow_hands_free, allow_live_scoped_frames, allow_followup_reply, direct_file_save, selected_structural_pair, selected_structural_set, selected_structural_direct_save, unified_control,
                unified_selected_frames, unified_browser_frames, unified_live_browser_frames, unified_live_selected_frames, allow_retained_comparison, allow_compound_research, allow_compound_comparison, allow_semantic_intent, allow_subject_comparison)):
        raise Rejected("Invalid authorization choices.")
    if type(browser_engine) is not str or browser_engine not in ("chrome","edge"):
        raise Rejected("Choose exactly one supported installed browser engine.")
    if unified_control:
        if not (chrome and selected_structural and frames and unified_selected_frames and unified_browser_frames
                and _eligible_label(selected_structural_label)):
            raise Rejected("Unified session requires both exact reviewed selected lane and isolated browser lane, with separate frame consent for both.")
        if allow_live_scoped_frames or allow_followup_reply:
            raise Rejected("Unified session requires separate per-lane stream consent and does not permit wake-free replies.")
    elif unified_selected_frames or unified_browser_frames:
        raise Rejected("Separate unified frame consent requires explicit unified mode.")
    if unified_live_browser_frames or unified_live_selected_frames:
        if not (unified_control and allow_hands_free and frames
                and unified_selected_frames and unified_browser_frames):
            raise Rejected("Unified live frames require hands-free and separate browser/selected task-frame consent.")
        if _bounded_int(ttl,1,300)>120:
            raise Rejected("Unified live frames have a shared session maximum of 120 seconds.")
        if unified_live_selected_frames and (selected_structural_pair or selected_structural_set
                or selected_structural_direct_save):
            raise Rejected("Unified selected live frames require one reviewed ordinary nonexport window only.")
    if allow_subject_comparison and not allow_compound_comparison:
        raise Rejected("Subject criteria comparison requires separate raw visible text consent and the complete compound comparison grant.")
    if allow_compound_comparison and not allow_compound_research:
        raise Rejected("Compound research comparison requires a separate explicit compound research grant.")
    if allow_compound_research and (not direct_file_save or not chrome or not frames
            or notepad or selected_structural_direct_save or output_folder is None
            or output_path is not None):
        raise Rejected("Compound research requires explicit approved public browser direct-file output scope.")
    if selected_structural_direct_save:
        if (not selected_structural or not frames or (chrome and not unified_control) or notepad
                or direct_file_save or allow_live_scoped_frames or allow_followup_reply):
            raise Rejected("Selected-app direct summary requires explicitly reviewed ordinary app scope, approved frames, no other output lane or continuous/reply mode.")
        if output_path is not None or output_folder is None or not folder_check(output_folder):
            raise Rejected("Selected-app direct summary requires one exact existing dedicated output folder.")
    if type(selected_structural_export_aliases) is not tuple or any(type(alias) is not str for alias in selected_structural_export_aliases):
        raise Rejected("Selected-app export aliases must be exact local selections.")
    if selected_structural_direct_save and (selected_structural_pair or selected_structural_set):
        allowed_aliases=("current window","pinned window") if selected_structural_pair else (
            ("current window",)+tuple(f"pinned window {i}" for i in range(1,len(pinned_structural_labels)+1))
            if type(pinned_structural_labels) is tuple and 2<=len(pinned_structural_labels)<=3 else ())
        if (not selected_structural_export_aliases
                or len(set(selected_structural_export_aliases))!=len(selected_structural_export_aliases)
                or not set(selected_structural_export_aliases)<=set(allowed_aliases)):
            raise Rejected("Explicitly select at least one distinct reviewed window alias for export.")
    elif selected_structural_export_aliases:
        raise Rejected("Per-window export aliases are only for an explicitly approved multi-window export scope.")
    if allow_retained_comparison and (not selected_structural_direct_save
            or not (selected_structural_pair or selected_structural_set)
            or len(selected_structural_export_aliases)<2):
        raise Rejected("Retained summary comparison requires explicit export consent for at least two reviewed aliases.")
    if selected_structural_pair and selected_structural_set:
        raise Rejected("Choose one exact reviewed window set, not both pair and larger set.")
    if selected_structural_pair:
        if (not selected_structural or pinned_structural_labels != ()
                or not _eligible_pair_labels(selected_structural_label,pinned_structural_label)):
            raise Rejected("Two-window structural scope requires distinct locally reviewed current and pinned windows.")
    if selected_structural_set:
        if (not selected_structural or pinned_structural_label is not None
                or not _eligible_set_labels(selected_structural_label,pinned_structural_labels)):
            raise Rejected("Three- or four-window structural scope requires distinct ordered locally reviewed current and pinned windows.")
    if (selected_structural_pair or selected_structural_set) and allow_live_scoped_frames:
        raise Rejected("Multi-window structural scope permits only task-specific current-app frames, not continuous sharing.")
    if allow_followup_reply and not (allow_hands_free and frames and chrome):
        raise Rejected("A read-only follow-up reply requires hands-free and explicitly approved public browser frame sharing.")
    if allow_live_scoped_frames and not (allow_hands_free and frames and (chrome or selected_structural)):
        raise Rejected("Live scoped frames require hands-free and explicit approved selected-app frame sharing.")
    if allow_live_scoped_frames and _bounded_int(ttl, 1, 300) > 120:
        raise Rejected("Live scoped frame mode has a maximum session of 120 seconds.")
    if allow_hands_free:
        if not model_check(hands_free_model_path):
            raise Rejected("Choose an existing local extracted Vosk model folder with an am subfolder for hands-free.")
    else:
        hands_free_model_path = None
    if not voice:
        raise Rejected("Explicitly allow deliberate held-command speech before arming.")
    if selected_structural and not _eligible_label(selected_structural_label):
        raise Rejected("No eligible locally reviewed selected target is available.")
    if selected_structural and (chrome or notepad) and not unified_control:
        raise Rejected("Choose either the exact structural target or browser/Notepad, not both.")
    if not chrome and not notepad and not selected_structural:
        raise Rejected("Select at least one supported ordinary application.")
    if (chrome or selected_structural) and not frames:
        raise Rejected("Explicitly allow fresh approved selected-app frame/text sharing before arming visual control.")
    selected = tuple(app for app, flag in (("chrome", chrome), ("notepad", notepad)) if flag)
    domains = _domains(hosts) if chrome else ()
    if chrome and "www.google.com" not in domains:
        raise Rejected("Public browser search requires the exact www.google.com host in the scope.")
    if selected_structural_direct_save:
        pass  # The exclusive local folder scope was verified above.
    elif direct_file_save:
        if not (chrome and frames) or notepad or (selected_structural and not unified_control):
            raise Rejected("Direct file summary scope requires the approved public browser only, without Notepad.")
        if output_path is not None or output_folder is None or not folder_check(output_folder):
            raise Rejected("Direct file summary scope requires one exact existing dedicated output folder.")
    elif notepad:
        if output_folder is not None:
            if not (chrome and frames):
                raise Rejected("A dedicated output folder requires approved public browser and Notepad scope.")
            if output_path is not None:
                raise Rejected("Select either one exact new .txt path or one dedicated output folder, not both.")
            if not folder_check(output_folder):
                raise Rejected("Choose one existing ordinary local dedicated output folder.")
        else:
            if not _safe_save_path(output_path):
                raise Rejected("Choose one exact new local Windows .txt file for Notepad.")
            try:
                if path_exists(output_path):
                    raise Rejected("The selected output already exists. Choose a new .txt file.")
            except OSError:
                raise Rejected("Could not verify the selected output's absence.") from None
    else:
        output_path = None
        output_folder = None
    # Longer explicit consent is only for ordinary local-clip navigation
    # and public search. It never extends live screen/audio streaming, file
    # output, followup slots, or other newly inferred capabilities.
    if type(extended_local_session) is not bool or (extended_local_session and
            (allow_live_scoped_frames or unified_live_browser_frames or unified_live_selected_frames
             or notepad or output_path is not None or output_folder is not None or direct_file_save
             or selected_structural_direct_save or selected_structural_pair or selected_structural_set
             or allow_followup_reply or allow_compound_research or allow_retained_comparison)):
        raise Rejected("Extended local session is limited to ordinary selected-window navigation and isolated public browsing.")
    return ControlSessionChoices(output_path, _bounded_int(ttl, 1, 1800 if extended_local_session else 300),
                                 _bounded_int(commands, 1, 20),
                                 _bounded_int(actions, 1, 64),
                                 frames and (chrome or selected_structural), voice, selected, domains,
                                 selected_structural, allow_local_receipt_speech, allow_hands_free,
                                 hands_free_model_path, allow_live_scoped_frames, allow_followup_reply,
                                 output_folder, direct_file_save, selected_structural_pair,
                                 selected_structural_set, selected_structural_direct_save, unified_control,
                                 unified_selected_frames, unified_browser_frames, selected_structural_export_aliases,
                                 unified_live_browser_frames, unified_live_selected_frames, allow_retained_comparison,
                                 allow_compound_research, allow_compound_comparison, allow_semantic_intent, allow_subject_comparison,
                                 browser_engine if chrome else "chrome")


def _eligible_label(label):
    # The label is local display text, not identity evidence or permission.
    return (type(label) is str and 1 <= len(label) <= 180 and bool(label.strip())
            and all(ch.isprintable() for ch in label))


def _eligible_pair_labels(current, pinned):
    return (_eligible_label(current) and _eligible_label(pinned)
            and current.strip().casefold()!=pinned.strip().casefold())


def _eligible_set_labels(current,pinned):
    if type(pinned) is not tuple or not 2<=len(pinned)<=3 or not _eligible_label(current):
        return False
    values=(current,)+pinned
    return (all(_eligible_label(label) for label in values)
            and len({label.strip().casefold() for label in values})==len(values))


def _default_wake_model_candidate(resolver=None, check=_model_dir):
    """Return only the bundled fixed-path candidate; never search or download.

    Actual resource integrity and model loading are checked by the local wake
    engine before microphone activation. UI selection is not authorization.
    """
    try:
        if resolver is None:
            from .installed_wake_model import bundled_model_dir
            resolver = bundled_model_dir
        candidate = resolver()
        return candidate if type(candidate) is str and check(candidate) else None
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def standard_control_choices(model_path=None, *, model_check=_model_dir, selected_label=None, extended_local=False):
    """Exact small scope explicitly described in the standard Start dialog.

    This is choices data only: no local authority, capture, voice, or native
    activity occurs until the existing controller validates a local Start.
    """
    selected=selected_label is not None
    if selected and not _eligible_label(selected_label):
        raise Rejected("Selected window needs a fresh exact local review.")
    return build_choices(output_path=None, ttl="1800" if extended_local is True else "300",
                         commands="20" if extended_local is True else "8",
                         actions="64" if extended_local is True else "24",
                         voice=True, frames=True, chrome=True, notepad=False,
                         hosts="www.google.com", browser_engine="edge",
                         allow_hands_free=model_path is not None,
                         hands_free_model_path=model_path, model_check=model_check,
                         allow_semantic_intent=True,selected_structural=selected,
                         selected_structural_label=selected_label,unified_control=selected,
                         unified_selected_frames=selected,unified_browser_frames=selected,
                         extended_local_session=extended_local)


def review_standard_control_session(parent, **advanced_scope):
    """One visible local consent to the narrow, explicit Talk & Act scope."""
    model_path = _default_wake_model_candidate()
    selected_label=advanced_scope.get("selected_structural_label")
    if not _eligible_label(selected_label): selected_label=None
    dialog=tk.Toplevel(parent)
    dialog.withdraw()
    dialog.title("Start Talk & Act")
    dialog.transient(parent)
    body=ttk.Frame(dialog,padding=18)
    body.pack(fill="both",expand=True)
    width=max(240,min(450,parent.winfo_screenwidth()-80))
    ttk.Label(body,text="Start Talk & Act",font=("Segoe UI",15,"bold")).pack(anchor="w")
    wake=("Say Aero or Cloudy before each request. Nearby voices can match; this is not speaker authentication. The local wake detector sends matched speech clips to Gemini for individual recognition requests. No idle Live socket is needed."
          if model_path is not None else
          "Hold the talk button to speak. No bundled wake model is available. Only held microphone audio is sent to Gemini.")
    for text in (
        "One session: isolated Microsoft Edge for Google search (www.google.com only). "+(
            "Also the exact previously reviewed window "+selected_label+". Direct ordinary local scroll and named tab commands can use voice or text. Say the exact approved app/window to switch." if selected_label else
            "Select and review an ordinary app first for direct selected-window commands. Other sites, files and Notepad require separate scope."),
        wake,
        "Allow task-specific images and visible text from the expressly approved app/browser to go to Gemini. No whole-desktop or continuous screen sharing. Exact local routine commands resolve on-device. Natural-language proposals may send the current request and up to six previous deliberate requests; inferred or sensitive tasks retain review.",
        "No sign-in, passwords, purchases, sending, downloads, deletion or overwrite. Up to 30 minutes, 20 requests and 64 operations, or Stop earlier. Only addressed clips are uploaded; no idle Live socket. Google quota/data terms apply."):
        ttk.Label(body,text=text,wraplength=width,justify="left").pack(anchor="w",fill="x",pady=(7,0))
    status=tk.StringVar(master=dialog,value="No microphone, screen sharing or control has started.")
    ttk.Label(body,textvariable=status,wraplength=width,justify="left").pack(anchor="w",fill="x",pady=(8,0))
    row=ttk.Frame(body)
    row.pack(fill="x",pady=(12,0))
    picked=[]
    def finish(value):
        picked.append(value)
        dialog.destroy()
    def ready():
        try:
            if not dialog.winfo_viewable():
                return False
            x,y=dialog.winfo_rootx(),dialog.winfo_rooty()
            right,bottom=x+dialog.winfo_width(),y+dialog.winfo_height()
            return all(w.winfo_viewable() and w.winfo_width()>1 and w.winfo_height()>1
                and x<=w.winfo_rootx() and w.winfo_rootx()+w.winfo_width()<=right
                and y<=w.winfo_rooty() and w.winfo_rooty()+w.winfo_height()<=bottom
                for w in (start_button,advanced_button,cancel_button))
        except tk.TclError:
            return False
    def arm():
        if not ready():
            status.set("Start and Cancel must both be visible. Nothing started.")
            return
        try:
            result=standard_control_choices(model_path,selected_label=selected_label,extended_local=True)
        except Rejected as exc:
            status.set(str(exc))
            return
        finish(result)
    start_button=ttk.Button(row,text="Start (consent)",command=arm,state="disabled")
    start_button.pack(side="left")
    advanced_button=ttk.Button(row,text="Advanced",command=lambda:finish("advanced"),state="disabled")
    advanced_button.pack(side="left",padx=8)
    cancel_button=ttk.Button(row,text="Cancel",command=lambda:finish(None))
    cancel_button.pack(side="right")
    dialog.protocol("WM_DELETE_WINDOW",lambda:finish(None))
    dialog.bind("<Escape>",lambda _event:finish(None))
    ready_deadline=time.monotonic()+5.
    def wait_ready():
        if not dialog.winfo_exists():
            return
        if ready():
            start_button.state(["!disabled"])
            advanced_button.state(["!disabled"])
        elif time.monotonic()<ready_deadline:
            dialog.after(25,wait_ready)
        else:
            finish(None)
    try:
        dialog.update_idletasks()
        dialog.deiconify()
        dialog.update_idletasks()
        dialog.grab_set()
        wait_ready()
        if dialog.winfo_exists():
            parent.wait_window(dialog)
    except tk.TclError:
        try:
            if dialog.winfo_exists():dialog.destroy()
        except tk.TclError:
            pass
        return None
    value=picked[0] if picked else None
    if value=="advanced":
        # Advanced is not an authorization; the existing local review must
        # collect all of its permissions and output scope independently.
        return review_control_session(parent,**advanced_scope)
    return value


def review_control_session(parent, *, initial_directory=None,
                           selected_structural_label=None, pinned_structural_label=None,
                           pinned_structural_labels=()):
    """Return exact choices ONLY on a deliberate local Arm click, else None.

    Separate checkboxes state the speech and selected-window provider sharing
    choices. The explicit consent dialog is local; no capture or upload occurs
    before this function returns.
    """
    dialog = tk.Toplevel(parent)
    dialog.withdraw()  # Construct every consent control before showing.
    dialog.title("Authorize one bounded computer-control session")
    # Fit small hosted and real displays; reserve chrome/taskbar space.
    width = max(320,min(730,parent.winfo_screenwidth()-64))
    height = max(280,min(700,parent.winfo_screenheight()-96))
    dialog.geometry(f"{width}x{height}")
    dialog.minsize(min(600,width),min(460,height))
    dialog.transient(parent)
    shell = ttk.Frame(dialog, padding=10)
    shell.pack(fill="both", expand=True)
    shell.columnconfigure(0,weight=1)
    shell.rowconfigure(0,weight=1)
    # Fixed footer rows cannot be displaced by a tall scrollable body.
    buttons = ttk.Frame(shell)
    buttons.grid(row=2,column=0,sticky="ew",pady=(5,0))
    status = tk.StringVar(master=dialog, value="No control session, microphone or screen sharing has started.")
    ttk.Label(shell, textvariable=status, wraplength=max(240,width-68), foreground="#854000").grid(row=1,column=0,sticky="ew",pady=4)
    viewport = ttk.Frame(shell)
    viewport.grid(row=0,column=0,sticky="nsew")
    viewport.columnconfigure(0,weight=1)
    viewport.rowconfigure(0,weight=1)
    canvas = tk.Canvas(viewport, highlightthickness=0, width=1, height=1)
    scroll = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    scroll.grid(row=0,column=1,sticky="ns")
    canvas.grid(row=0,column=0,sticky="nsew")
    body = ttk.Frame(canvas, padding=8)
    window_id = canvas.create_window((0, 0), window=body, anchor="nw")
    body.bind("<Configure>", lambda _ev: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda ev: canvas.itemconfigure(window_id, width=ev.width))

    def wheel(event):
        if event.delta:
            canvas.yview_scroll(-1 if event.delta > 0 else 1,"units")
        return "break"

    def reveal_focus(event):
        # Tab traversal should not focus a control hidden below the viewport.
        widget = event.widget
        try:
            top=widget.winfo_rooty()-body.winfo_rooty()
            visible_top=canvas.canvasy(0)
            visible_bottom=visible_top+canvas.winfo_height()
            extent=max(1,body.winfo_height())
            if top < visible_top:
                canvas.yview_moveto(max(0,top-4)/extent)
            elif top+widget.winfo_height() > visible_bottom:
                canvas.yview_moveto(max(0,top+widget.winfo_height()-canvas.winfo_height()+4)/extent)
        except tk.TclError:
            pass

    def bind_body_tree(widget):
        widget.bind("<MouseWheel>",wheel,add="+")
        widget.bind("<FocusIn>",reveal_focus,add="+")
        for child in widget.winfo_children():
            bind_body_tree(child)

    canvas.bind("<MouseWheel>",wheel,add="+")

    def label(message, *, headline=False):
        value = ttk.Label(body, text=message, wraplength=max(220,width-86), justify="left",
                          font=("Segoe UI", 14, "bold") if headline else ("Segoe UI", 10))
        value.pack(anchor="w", fill="x", pady=(7 if headline else 2, 5))
        return value

    label("Control only the scope you approve", headline=True)
    label("During this bounded session, deliberate spoken requests may run ordinary permitted actions without another transcript review. Hold-to-talk remains the default. Uncertain actions and anything beyond this scope stop or require fresh local approval. Stop, emergency shortcut or human input can revoke work. This is not unrestricted desktop control.")
    unified = tk.BooleanVar(master=dialog,value=False)
    unified_selected = tk.BooleanVar(master=dialog,value=False)
    unified_browser = tk.BooleanVar(master=dialog,value=False)
    unified_choice=None
    if _eligible_label(selected_structural_label):
        unified_choice=ttk.Checkbutton(body,variable=unified,
            text="Optional unified session with both reviewed selected-app and isolated browser lanes")
        unified_choice.pack(anchor="w")
        label("Off by default. Entering or leaving unified mode clears previous application and output choices. Explicitly authorize both lanes below and each lane's separate frame-sharing consent. Say Open browser, the exact selected engine's name or Search for a topic to use the approved browser lane, or Switch to browser lane / Switch to selected lane. A uniquely matching reviewed Paint, Calculator or Notepad window may be selected by its name. No model-chosen target, duplicate or ambiguous names, unreviewed app launch, wake-free reply or private content transfer. One active lane and shared budget, one output grant; continuous frames require separate consent.")
    chrome = tk.BooleanVar(master=dialog, value=True)
    notepad = tk.BooleanVar(master=dialog, value=True)
    frames = tk.BooleanVar(master=dialog, value=False)
    chrome_choice = ttk.Checkbutton(body,
        text="Isolated ordinary browser — public search and approved HTTPS result navigation",
        variable=chrome)
    chrome_choice.pack(anchor="w")
    browser_engine=tk.StringVar(master=dialog,value="edge")
    ttk.Radiobutton(body,variable=browser_engine,value="edge",text="Microsoft Edge (installed, new isolated profile)").pack(anchor="w")
    ttk.Radiobutton(body,variable=browser_engine,value="chrome",text="Google Chrome (installed, new isolated profile)").pack(anchor="w")
    label("Choose one browser only. This does not install a browser, open your personal profile or silently fall back to another engine. Incompatible or managed Edge launches stop before page capture.")
    notepad_choice = ttk.Checkbutton(body,
        text="Fresh blank Notepad — draft and save only one new .txt in my approved output scope",
        variable=notepad)
    notepad_choice.pack(anchor="w")
    structural = tk.BooleanVar(master=dialog, value=False)
    structural_pair = tk.BooleanVar(master=dialog,value=False)
    structural_set = tk.BooleanVar(master=dialog,value=False)
    if _eligible_label(selected_structural_label):
        def structural_changed():
            if structural.get() and not unified.get():
                chrome.set(False)
                notepad.set(False)
                chrome_choice.state(["disabled"])
                notepad_choice.state(["disabled"])
            else:
                chrome_choice.state(["!disabled"])
                notepad_choice.state(["!disabled"])
        ttk.Checkbutton(body, text="Allow structural control of the exact locally reviewed target below",
                        variable=structural, command=structural_changed).pack(anchor="w")
        label("Reviewed target: " + selected_structural_label)
        label("Only safe structural operations (scroll, expand, collapse, focus, wait) on this exact current reviewed app are included. No typing, editing, other mutation, app switch, or unknown target is authorized here. The current target must still pass local structural safety checks. By default this scope is separate from the browser/Notepad. Only explicit unified mode permits switching between separately approved lanes.")
    if pinned_structural_labels == () and _eligible_pair_labels(selected_structural_label,pinned_structural_label):
        pair_choice=ttk.Checkbutton(body,variable=structural_pair,
            text="Also authorize the exact previously pinned reviewed window")
        pair_choice.pack(anchor="w")
        label("Current window: "+selected_structural_label)
        label("Pinned window: "+pinned_structural_label)
        label("Off by default. Authorize these two distinct previously reviewed windows only. Address the assistant and say Switch to pinned window or Switch to current window. No app launching, unnamed window selection or other app approval. Both windows share the same session limits; only fresh approved foreground app frames for the current task, never continuous sharing. Pinned previews expire after 45 seconds and current preview after 30; changed/expired previews require fresh local review.")
        def pair_eligible(*_):
            pair_choice.state(["!disabled"] if structural.get() else ["disabled"])
            if not structural.get():
                structural_pair.set(False)
        structural.trace_add("write",pair_eligible)
        pair_eligible()
    elif pinned_structural_label is None and _eligible_set_labels(selected_structural_label,pinned_structural_labels):
        set_choice=ttk.Checkbutton(body,variable=structural_set,
            text="Also authorize this exact ordered set of previously pinned reviewed windows")
        set_choice.pack(anchor="w")
        label("Current window: "+selected_structural_label)
        for index,pinned_label in enumerate(pinned_structural_labels,1):
            label(f"Pinned window {index}: "+pinned_label)
        label("Off by default. Authorize all of the displayed distinct previously reviewed windows only, or leave this off for Current window alone. Address the assistant and say Switch to pinned window 1 (or 2/3 as listed) or Switch to current window. No app launching, unnamed window selection, automatic subset or other app approval. Same shared limits, only fresh task-specific approved foreground app frames, never continuous sharing. Pinned previews expire after 45 seconds and current preview after 30; changed/expired previews require fresh local review.")
        def set_eligible(*_):
            set_choice.state(["!disabled"] if structural.get() else ["disabled"])
            if not structural.get():
                structural_set.set(False)
        structural.trace_add("write",set_eligible)
        set_eligible()
    label("No login/account interaction, passwords, payments, sending, publishing, downloads, form submission, deletion or overwrite authorized here.")
    label("Exact public hosts allowed for the selected browser (comma separated; no wildcard)")
    hosts = tk.StringVar(master=dialog, value="www.google.com")
    host_field = ttk.Entry(body, textvariable=hosts)
    host_field.pack(fill="x", pady=(0, 4))
    label("Opening a result on an unlisted host requires fresh local review.")
    label("One new local .txt output", headline=True)
    direct_file=tk.BooleanVar(master=dialog,value=False)
    structural_direct=tk.BooleanVar(master=dialog,value=False)
    output_mode=tk.StringVar(master=dialog,value="exact")
    direct_choice=ttk.Checkbutton(body,variable=direct_file,
        text="Optional direct summary file (without opening Notepad)")
    direct_choice.pack(anchor="w")
    compound_research=tk.BooleanVar(master=dialog,value=False)
    compound_comparison=tk.BooleanVar(master=dialog,value=False)
    label("Off by default. Direct mode requires approved public browser frame consent and an explicitly chosen dedicated local folder, with Notepad excluded. Say Save summary directly as learning notes.txt. Creates one new named text file directly from the verified retained summary; no editor fallback, model-chosen filename, overwrite or other file access.")
    compound_choice=ttk.Checkbutton(body,variable=compound_research,
        text="Allow bounded compound public research and one direct summary file")
    compound_choice.pack(anchor="w")
    compound_choice.state(["disabled"])
    label("Off by default; requires approved isolated public browser frames, direct output and an exact local dedicated folder. Say Research networking basics using three sources and save summary directly as learning notes.txt; short form uses two sources, or explicitly request two or three distinct eligible approved public organic results. Only your exact topic and safe new .txt filename are accepted. Native result grouping and approved hosts are checked independently; no ads, unrelated navigation, arbitrary URL/action, model-chosen filename, login, form, external send, overwrite or other file. Model-generated source summaries are not independent factual verification; the output combines them locally in deterministic order, one file only. No automatic selected-app content transfer or additional provider disclosure beyond the approved current public frames and goal.")
    compound_comparison_choice=ttk.Checkbutton(body,variable=compound_comparison,
        text="Allow explicit compound research comparison and one-source recommendation")
    compound_comparison_choice.pack(anchor="w")
    compound_comparison_choice.state(["disabled"])
    label("Off by default; requires the separate complete compound research grant. Say Research networking basics using three sources and compare them and recommend one source and save summary directly as learning notes.txt. One additional action-budget unit sends only the exact retained public model-generated source texts and literal topic together to Gemini; no raw/inactive pixels, native IDs or source URL metadata. The recommendation must stay among the verified source IDs or state uncertainty. This is not independent fact verification. Included in the same exact user-named new local report; no additional file or external action.")
    def update_compound_comparison(*_):
        enabled=compound_research.get()
        compound_comparison_choice.state(["!disabled"] if enabled else ["disabled"])
        if not enabled:
            compound_comparison.set(False)
    compound_research.trace_add("write",update_compound_comparison)
    update_compound_comparison()
    subject_comparison=tk.BooleanVar(master=dialog,value=False)
    subject_choice=ttk.Checkbutton(body,variable=subject_comparison,
        text="Allow criteria-based candidate comparison using retained raw public visible text")
    subject_choice.pack(anchor="w")
    label("Off by default; in addition to the source-comparison grant. A reviewed subject report may send retained exact public visible text from two or three independently verified approved sources to Gemini in one bounded request. Text may contain sensitive material; only choose this for non-sensitive public research. Model quotes must match retained text, but source accuracy and inference are not independently verified. Missing and conflicting criteria stay explicit. No extra action, purchase, external send or file.")
    def update_subject_comparison(*_):
        enabled=compound_comparison.get()
        subject_choice.state(["!disabled"] if enabled else ["disabled"])
        if not enabled:subject_comparison.set(False)
    compound_comparison.trace_add("write",update_subject_comparison)
    update_subject_comparison()
    structural_direct_choice=None
    export_alias_controls={}
    retained_comparison=tk.BooleanVar(master=dialog,value=False)
    comparison_choice=None
    if _eligible_label(selected_structural_label):
        structural_direct_choice=ttk.Checkbutton(body,variable=structural_direct,
            text="Optional direct visible-content summary from this exact reviewed app")
        structural_direct_choice.pack(anchor="w")
        label("Off by default. Requires approved reviewed ordinary app scope, separate approved current-app frame/text sharing, and one existing dedicated folder. Replaces normal structural input authority with read-only explanation, exact reviewed alias switching in a set, explicit active-window visible-content summary and one direct save only. No scroll, focus, other native app input or live-frame sharing. Say Summarize this visible content, then Save summary directly as learning notes.txt. Generic explanations and unseen inactive content are never retained for export. Visible content may be sensitive; do not share private content. One new .txt only, no editor, fallback, overwrite or model-selected filename.")
        alias_labels={}
        if pinned_structural_labels==() and _eligible_pair_labels(selected_structural_label,pinned_structural_label):
            alias_labels={"current window":selected_structural_label,"pinned window":pinned_structural_label}
        elif pinned_structural_label is None and _eligible_set_labels(selected_structural_label,pinned_structural_labels):
            alias_labels={"current window":selected_structural_label}
            alias_labels.update({f"pinned window {i}":text for i,text in enumerate(pinned_structural_labels,1)})
        if alias_labels:
            label("For multi-window export, separately opt in to each exact reviewed source below. Only the active checked source can create an export summary. After explicitly summarizing at least two approved windows, including the current one, say Save combined retained summaries directly as learning notes.txt to save their previously verified source-bound snapshots in one new file. Inactive snapshots may differ from the current screen; no new inactive capture, provider call, automatic export or second file.")
            for alias,text in alias_labels.items():
                approved=tk.BooleanVar(master=dialog,value=False)
                check=ttk.Checkbutton(body,variable=approved,text="Allow summary export from "+alias+": "+text)
                check.pack(anchor="w")
                check.state(["disabled"])
                export_alias_controls[alias]=(approved,check)
        if export_alias_controls:
            comparison_choice=ttk.Checkbutton(body,variable=retained_comparison,
                text="Allow explicit comparison of retained summaries from approved sources")
            comparison_choice.pack(anchor="w")
            comparison_choice.state(["disabled"])
            label("Off by default; requires at least two independently selected export sources. Say Compare retained summaries to send the exact previously retained AI-generated text snapshots from approved sources together to Gemini. No new inactive pixels, raw windows, native IDs, native action or file output. This is a comparison of retained text, not live fact verification. No automatic comparison; combined local file export is separate and sends no additional provider request.")
    exact_mode_choice=ttk.Radiobutton(body,text="Choose the exact new filename now (default)",
                    variable=output_mode,value="exact")
    exact_mode_choice.pack(anchor="w")
    folder_mode_choice=ttk.Radiobutton(body,text="Choose a dedicated existing output folder; I will say the filename explicitly",
                    variable=output_mode,value="folder")
    folder_mode_choice.pack(anchor="w")
    label("Folder mode requires approved public browser frame consent and Notepad and permits one new ordinary .txt only. Explicitly name a simple new file in a deliberate command, e.g. Save summary as learning notes.txt. No path separators, model-chosen filename, overwrite or other file access. The folder identity, name, absence and saved bytes must be checked independently.")
    result_path = tk.StringVar(master=dialog, value="")
    result_folder = tk.StringVar(master=dialog,value="")
    path_label = ttk.Label(body, textvariable=result_path, wraplength=560)
    path_label.pack(anchor="w", fill="x")

    def choose_path():
        try:
            value = filedialog.asksaveasfilename(
                parent=dialog, title="Choose an absent new local .txt output",
                initialdir=initial_directory or None, defaultextension=".txt",
                filetypes=[("Text document", "*.txt")], confirmoverwrite=False)
            if value:
                value = value.replace("/", "\\") if os.name == "nt" else value
                if not _safe_save_path(value) or os.path.lexists(value):
                    result_path.set("")
                    status.set("Choose a new local .txt path. No existing path is authorized.")
                else:
                    result_path.set(value)
                    status.set("New output path selected locally; still not authorized.")
        except (OSError, tk.TclError):
            status.set("The output chooser could not validate a new local path.")

    file_choice=ttk.Button(body,text="Choose exact new .txt…",command=choose_path)
    file_choice.pack(anchor="w",pady=(2,4))
    ttk.Label(body,textvariable=result_folder,wraplength=max(220,width-86)).pack(anchor="w",fill="x")
    def choose_folder():
        try:
            value=filedialog.askdirectory(parent=dialog,title="Choose existing dedicated output folder for one new .txt",
                                          initialdir=initial_directory or None,mustexist=True)
            if value:
                value=value.replace("/","\\") if os.name=="nt" else value
                if _ordinary_output_folder(value):
                    result_folder.set(value)
                    status.set("Dedicated folder selected; no file or control authority started.")
                else:
                    result_folder.set("")
                    status.set("Choose an ordinary local existing non-root folder, not a link or network path.")
        except (OSError,tk.TclError):
            status.set("Could not inspect the selected output folder.")
    folder_choice=ttk.Button(body,text="Choose existing dedicated folder…",command=choose_folder)
    folder_choice.pack(anchor="w",pady=(2,4))
    def update_compound_choice(*_,reset=False):
        eligible=(direct_file.get() and chrome.get() and frames.get()
                  and not notepad.get() and not structural_direct.get()
                  and bool(result_folder.get()))
        compound_choice.state(["!disabled"] if eligible else ["disabled"])
        if reset or not eligible:
            compound_research.set(False)

    changing_output=[False]
    export_shape=[(False,False)]
    def clear_export_aliases():
        retained_comparison.set(False)
        for approved,_widget in export_alias_controls.values():
            approved.set(False)

    def output_mode_changed(*_):
        if changing_output[0]:
            return
        changing_output[0]=True
        try:
            direct_eligible=chrome.get() and frames.get() and (not structural.get() or unified.get()) and not structural_direct.get()
            direct_choice.state(["!disabled"] if direct_eligible else ["disabled"])
            if not direct_eligible and direct_file.get():
                direct_file.set(False)
                result_folder.set("")
            shape=(structural_pair.get(),structural_set.get())
            if shape!=export_shape[0]:
                export_shape[0]=shape
                structural_direct.set(False)
                clear_export_aliases()
                result_folder.set("")
            is_multi=any(shape)
            structural_direct_eligible=(structural.get() and frames.get()
                and (not chrome.get() or unified.get()) and not notepad.get() and not direct_file.get()
                and _eligible_label(selected_structural_label))
            if structural_direct_choice is not None:
                structural_direct_choice.state(["!disabled"] if structural_direct_eligible else ["disabled"])
            if not structural_direct_eligible and structural_direct.get():
                structural_direct.set(False)
                clear_export_aliases()
                result_folder.set("")
            for approved,widget in export_alias_controls.values():
                eligible=structural_direct_eligible and structural_direct.get() and is_multi
                widget.state(["!disabled"] if eligible else ["disabled"])
                if not eligible:
                    approved.set(False)
            selected_export_ready=(structural_direct_eligible and structural_direct.get()
                and (not is_multi or any(approved.get() for approved,_ in export_alias_controls.values())))
            comparison_eligible=(selected_export_ready and is_multi
                and sum(bool(approved.get()) for approved,_ in export_alias_controls.values())>=2)
            if comparison_choice is not None:
                comparison_choice.state(["!disabled"] if comparison_eligible else ["disabled"])
            if not comparison_eligible:
                retained_comparison.set(False)
            is_direct=direct_file.get() or structural_direct.get()
            if is_direct:
                notepad.set(False)
                notepad_choice.state(["disabled"])
                output_mode.set("folder")
            elif not structural.get() or unified.get():
                notepad_choice.state(["!disabled"])
            enabled=notepad.get() and not is_direct
            folder_eligible=(direct_eligible and (enabled or direct_file.get())) or selected_export_ready
            if not folder_eligible and output_mode.get()=="folder":
                output_mode.set("exact")
            folder_mode=output_mode.get()=="folder"
            exact_mode_choice.state(["!disabled"] if enabled else ["disabled"])
            folder_mode_choice.state(["!disabled"] if folder_eligible and not is_direct else ["disabled"])
            file_choice.state(["!disabled"] if enabled and not folder_mode else ["disabled"])
            folder_choice.state(["!disabled"] if folder_eligible and folder_mode else ["disabled"])
            if folder_mode or not enabled:
                result_path.set("")
            if not folder_mode or not folder_eligible:
                result_folder.set("")
        finally:
            changing_output[0]=False
            update_compound_choice()
    def direct_changed():
        # No authority carries from an editor-mode folder choice into direct mode.
        result_folder.set("")
        result_path.set("")
        output_mode_changed()
    direct_choice.configure(command=direct_changed)
    if structural_direct_choice is not None:
        def select_structural_direct():
            clear_export_aliases()
            direct_changed()
        structural_direct_choice.configure(command=select_structural_direct)
    def alias_changed():
        retained_comparison.set(False)
        direct_changed()
    for approved,widget in export_alias_controls.values():
        widget.configure(command=alias_changed)
    for variable in (output_mode,notepad,chrome,frames,structural,structural_pair,structural_set,unified):
        variable.trace_add("write",output_mode_changed)
    output_mode_changed()
    result_folder.trace_add("write",lambda *_:update_compound_choice(reset=True))
    hosts.trace_add("write",lambda *_:update_compound_choice(reset=True))
    label("Limits", headline=True)
    label("The current provider session can last at most 300 seconds. Expiry ends this grant; fresh local consent is required.")
    values = []
    row = ttk.Frame(body)
    row.pack(fill="x")
    for heading, initial, maximum in (("Seconds", "300", 300),
                                      ("Commands", "8", 20), ("Actions", "24", 64)):
        field = ttk.Frame(row)
        field.pack(side="left", padx=(0, 12))
        ttk.Label(field, text=f"{heading} (1–{maximum})").pack(anchor="w")
        var = tk.StringVar(master=dialog, value=initial)
        ttk.Entry(field, textvariable=var, width=8).pack(anchor="w")
        values.append(var)

    label("Separate provider sharing choices", headline=True)
    voice = tk.BooleanVar(master=dialog, value=False)
    ttk.Checkbutton(body, variable=voice,
        text="Allow my deliberate held-command microphone audio to Gemini").pack(anchor="w")
    label("Each deliberate held audio turn is sent as one exact sealed clip to a Gemini speech-to-text request. If you separately opt into live app frames, the Live conversation also receives the addressed clip. Idle/ambient audio is not sent in held-command mode. Actual execution status is shown locally; voice replies are not proof of completed work.")
    frames_choice=ttk.Checkbutton(body, variable=frames,
        text="Allow fresh frames and visible text from the approved selected targets to Gemini")
    frames_choice.pack(anchor="w")
    unified_selected_choice=ttk.Checkbutton(body,variable=unified_selected,
        text="Unified: allow fresh reviewed selected-app frame/text sharing to Gemini")
    unified_selected_choice.pack(anchor="w")
    unified_browser_choice=ttk.Checkbutton(body,variable=unified_browser,
        text="Unified: allow fresh isolated public browser frame/text sharing to Gemini")
    unified_browser_choice.pack(anchor="w")
    def update_unified_frames(*_):
        if unified.get():
            frames_choice.state(["disabled"])
            unified_selected_choice.state(["!disabled"] if structural.get() else ["disabled"])
            unified_browser_choice.state(["!disabled"] if chrome.get() else ["disabled"])
            if not structural.get() and unified_selected.get():
                unified_selected.set(False)
            if not chrome.get() and unified_browser.get():
                unified_browser.set(False)
            frames.set(bool(unified_selected.get() and unified_browser.get()))
        else:
            frames_choice.state(["!disabled"])
            unified_selected_choice.state(["disabled"])
            unified_browser_choice.state(["disabled"])
    for variable in (unified,unified_selected,unified_browser,structural,chrome):
        variable.trace_add("write",update_unified_frames)
    update_unified_frames()
    label("Only the current approved public browser or exact reviewed structural target can be observed and shared; this may expose its visible content. No whole desktop, saved files, unrelated windows or private login screens are authorized.")

    label("Optional hands-free command mode", headline=True)
    hands_free = tk.BooleanVar(master=dialog, value=False)
    ttk.Checkbutton(body, variable=hands_free,
        text="Allow hands-free microphone commands during this exact session").pack(anchor="w")
    label("Off by default. After explicit start, this bounded mode locally processes microphone audio using voice activity detection and an installed extracted Vosk model. Begin every deliberate command with Aero or Cloudy. Only locally wake-matched candidate clips go to a Gemini speech-to-text request (and Gemini Live if separately authorized live frames are enabled); the provider transcript must also match the wake prefix before command processing. Unaddressed candidates are not uploaded. False activation is possible, nearby voices may be captured, and the prefix is not speaker authentication. Use in a private setting. The offline model is selected locally; no automatic download or model path upload. Playback and a quiet period block wake capture; this is not a guarantee of echo cancellation. Pause mic or Stop at any time; no background permission beyond this session.")
    bundled_candidate = _default_wake_model_candidate()
    model_path = tk.StringVar(master=dialog, value=bundled_candidate or "")
    model_caption = tk.StringVar(master=dialog, value=(
        "Bundled offline English model preselected after package validation. Integrity is checked again before activation. Hands-free remains off."
        if bundled_candidate else
        "No bundled model candidate available. Choose an extracted local Vosk model to use hands-free; Hold-to-talk stays available."))
    ttk.Label(body, textvariable=model_caption, wraplength=560, justify="left").pack(anchor="w",fill="x")
    ttk.Label(body, textvariable=model_path, wraplength=560).pack(anchor="w", fill="x")
    label("The bundled wake model is English-only. It recognizes the address prefix; accuracy for Hindi/Hinglish speech and mixed-language commands is not guaranteed. No automatic model download.")

    def choose_model():
        try:
            value = filedialog.askdirectory(parent=dialog,
                title="Choose existing extracted offline Vosk speech model", mustexist=True)
            if value:
                value = value.replace("/", "\\") if os.name == "nt" else value
                if not _model_dir(value):
                    model_path.set("")
                    model_caption.set("No eligible local model selected.")
                    status.set("Choose a local existing extracted Vosk model directory containing am.")
                else:
                    model_path.set(value)
                    model_caption.set("Locally chosen model override; loading and eligibility verified before activation.")
                    status.set("Local model folder selected; hands-free remains off until explicitly armed and started.")
        except (OSError, tk.TclError):
            status.set("Could not inspect the local model folder.")

    ttk.Button(body, text="Choose offline Vosk model…", command=choose_model).pack(anchor="w",pady=(2,4))

    label("Optional one-turn read-only reply", headline=True)
    followup_reply = tk.BooleanVar(master=dialog,value=False)
    def change_followup(*_):
        eligible=hands_free.get() and frames.get() and chrome.get() and not unified.get()
        followup_choice.state(["!disabled"] if eligible else ["disabled"])
        if not eligible:
            followup_reply.set(False)
    followup_choice=ttk.Checkbutton(body,variable=followup_reply,
        text="Allow one brief read-only follow-up after a verified addressed browser task")
    followup_choice.pack(anchor="w")
    for var in (hands_free,frames,chrome,structural,unified):
        var.trace_add("write",change_followup)
    change_followup()
    label("Off by default. After a verified public browser task addressed to Aero or Cloudy and a quiet period, a visibly indicated reply slot lasts at most 10 seconds. Wait for at least half a second of silence after the countdown appears, then speak; continuing speech from before the visible slot cannot count. The first possible fresh speech candidate consumes the slot. Only a high-confidence exact supported English question can be sent for independent Gemini transcription confirmation: what do you see, what is visible, explain this screen/page, or describe this screen/page. This slot permits only a read-only explanation of the current approved browser page; never search, click, type, save or other mutation. Ordinary actions still require the wake prefix. Nearby speakers may trigger a false match; this is not speaker authentication. Use in private. Pause mic or Stop revokes the slot.")

    label("Optional live scoped frame sharing", headline=True)
    live_frames = tk.BooleanVar(master=dialog, value=False)
    unified_live_browser = tk.BooleanVar(master=dialog,value=False)
    unified_live_selected = tk.BooleanVar(master=dialog,value=False)
    def change_live_frames(*_):
        eligible = hands_free.get() and frames.get() and (chrome.get() or structural.get()) and not structural_pair.get() and not structural_set.get() and not structural_direct.get() and not unified.get()
        live_choice.state(["!disabled"] if eligible else ["disabled"])
        if not eligible:
            live_frames.set(False)
    def adjust_live_limit():
        if live_frames.get() or unified_live_browser.get() or unified_live_selected.get():
            try:
                if _bounded_int(values[0].get(),1,300) > 120:
                    values[0].set("120")
            except Rejected:
                pass
            status.set("Live scoped frames: this session has a maximum of 120 seconds; Pause mic or Stop ends frame sharing.")
    live_choice = ttk.Checkbutton(body, variable=live_frames,
        text="Share fresh live scoped frames during this hands-free session",
        command=adjust_live_limit)
    live_choice.pack(anchor="w")
    for var in (hands_free, frames, chrome, structural, structural_pair, structural_set, structural_direct,unified):
        var.trace_add("write",change_live_frames)
    change_live_frames()
    label("Off by default; requires hands-free and separate approved app-frame consent, at most 120 seconds. Fresh pixels from the exact current foreground approved isolated public browser or reviewed known app may be delivered to Gemini Live. Visible pixels may include sensitive information; do not expose private content. No whole desktop, unrelated windows, background captures or new action authority. Pause mic, Stop, lost scope or expiry ends sharing.")

    label("Optional unified active-lane live frames", headline=True)
    unified_live_browser_choice=ttk.Checkbutton(body,variable=unified_live_browser,
        text="Unified: stream fresh isolated public browser frames while browser lane is active",
        command=adjust_live_limit)
    unified_live_browser_choice.pack(anchor="w")
    unified_live_selected_choice=ttk.Checkbutton(body,variable=unified_live_selected,
        text="Unified: stream fresh exact single reviewed ordinary app frames while selected lane is active",
        command=adjust_live_limit)
    unified_live_selected_choice.pack(anchor="w")
    def update_unified_live(*_):
        eligible=(unified.get() and hands_free.get() and frames.get()
                  and unified_selected.get() and unified_browser.get()
                  and chrome.get() and structural.get())
        selected_eligible=(eligible and not structural_pair.get() and not structural_set.get()
                           and not structural_direct.get())
        unified_live_browser_choice.state(["!disabled"] if eligible else ["disabled"])
        unified_live_selected_choice.state(["!disabled"] if selected_eligible else ["disabled"])
        if not eligible:
            unified_live_browser.set(False)
        if not selected_eligible:
            unified_live_selected.set(False)
    for var in (unified,hands_free,frames,unified_selected,unified_browser,chrome,structural,
                structural_pair,structural_set,structural_direct):
        var.trace_add("write",update_unified_live)
    update_unified_live()
    label("Both off by default and separate from each lane's task-frame permission. Combined mode lasts at most 120 seconds total. Only fresh approved foreground pixels from the active eligible opted-in lane may go to Gemini Live. Visible pixels may contain sensitive information. Never stream Notepad/editor, selected window sets, selected export mode, inactive lane, unrelated windows or whole desktop. No automatic stream fallback. Pause mic, Stop, lost scope or expiry ends sharing.")

    label("Optional semantic intent interpretation", headline=True)
    semantic_intent=tk.BooleanVar(master=dialog,value=False)
    ttk.Checkbutton(body,variable=semantic_intent,
        text="Allow natural-language semantic proposals (one local review per proposed task)").pack(anchor="w")
    label("Off by default. For non-exact deliberately spoken tasks, send only the current transcript, at most six previous deliberate user utterances in this session, and generic offered capability names to Gemini. A validated but unapproved public pending objective (topic, constraints, criteria and missing fields) may stay in memory for clarifying follow-ups in this same session. No screens, filenames from the local filesystem, native IDs, credentials or content are added. The model proposes; review the exact resulting operation once before any native action. A supported browser sequence (2–5 exact steps) in either a dedicated browser scope or separately approved unified browser lane may search, open a verified organic result, summarize, return, and save one verified new file using already selected direct or Notepad output. All steps appear in one review, with independent verification. In unified mode, an approved browser sequence can switch from the current reviewed app to its approved isolated browser and, if separately granted, a new Notepad; no separate lane command is needed. Other unsupported multi-application or structural sequences cannot execute. For a deliberately requested save with no filename, if direct output or Notepad output is already authorized, we may propose the exact existing file grant or one locally chosen unused .txt leaf in the approved folder for your exact review; no provider-chosen local filename or additional grant. Existing exact routine commands still use the existing guarded path. Stop or a new voice turn invalidates a pending proposal.")

    label("Optional local spoken status", headline=True)
    local_speech = tk.BooleanVar(master=dialog, value=False)
    ttk.Checkbutton(body, variable=local_speech,
        text="Speak locally verified status on this device").pack(anchor="w")
    label("Uses fixed English status phrases and an installed Windows voice, if available. No page or model text, and no extra provider disclosure. A new Hold-to-talk, Mute or Stop cancels local playback. Off by default.")

    def toggle_unified():
        # Neither a standalone consent nor a previous output scope is reused.
        for flag in (chrome,notepad,structural,structural_pair,structural_set,
                     frames,unified_selected,unified_browser,direct_file,structural_direct,
                     live_frames,unified_live_browser,unified_live_selected,followup_reply,voice,hands_free,local_speech,compound_research,compound_comparison,semantic_intent,subject_comparison):
            flag.set(False)
        result_path.set("")
        result_folder.set("")
        clear_export_aliases()
        output_mode.set("exact")
        hosts.set("www.google.com")
        chrome_choice.state(["!disabled"])
        notepad_choice.state(["!disabled"])
        update_unified_frames()
        output_mode_changed()
        status.set("All prior scope choices cleared. Explicitly choose the desired local grants and separate provider consent.")
    if unified_choice is not None:
        unified_choice.configure(command=toggle_unified)

    def engine_changed(*_):
        # A previous provider-frame grant cannot silently transfer to a
        # different browser engine. Other controls also trace these flags.
        frames.set(False);unified_browser.set(False);unified_live_browser.set(False)
        followup_reply.set(False);live_frames.set(False)
        status.set("Browser engine changed. Review the selected browser and renew its frame consent.")
    browser_engine.trace_add("write",engine_changed)
    selected = [None]

    def finish(value):
        selected[0] = value
        dialog.destroy()

    def footer_ready():
        try:
            if not dialog.winfo_viewable():
                return False
            x,y=dialog.winfo_rootx(),dialog.winfo_rooty()
            right,bottom=x+dialog.winfo_width(),y+dialog.winfo_height()
            return all(button.winfo_ismapped() and button.winfo_viewable()
                and button.winfo_width()>1 and button.winfo_height()>1
                and x<=button.winfo_rootx()
                and button.winfo_rootx()+button.winfo_width()<=right
                and y<=button.winfo_rooty()
                and button.winfo_rooty()+button.winfo_height()<=bottom
                for button in (arm_button,cancel_button))
        except tk.TclError:
            return False

    def arm():
        if not footer_ready():
            status.set("Consent controls are not fully visible. No control grant started.")
            return
        try:
            value = build_choices(output_path=result_path.get() or None,
                                  output_folder=result_folder.get() or None,
                                  direct_file_save=direct_file.get(),
                                  allow_compound_research=compound_research.get(),
                                  allow_compound_comparison=compound_comparison.get(),
                                  allow_semantic_intent=semantic_intent.get(),
                                  allow_subject_comparison=subject_comparison.get(),
                                  selected_structural_direct_save=structural_direct.get(),
                                  selected_structural_export_aliases=tuple(alias for alias,(approved,_widget) in export_alias_controls.items() if approved.get()),
                                  allow_retained_comparison=retained_comparison.get(),
                                  unified_control=unified.get(),
                                  unified_selected_frames=unified_selected.get(),
                                  unified_browser_frames=unified_browser.get(),
                                  unified_live_browser_frames=unified_live_browser.get(),
                                  unified_live_selected_frames=unified_live_selected.get(),
                                  ttl=values[0].get(), commands=values[1].get(),
                                  actions=values[2].get(), voice=voice.get(),
                                  frames=frames.get(), chrome=chrome.get(),
                                  browser_engine=browser_engine.get(),
                                  notepad=notepad.get(), hosts=hosts.get(),
                                  selected_structural=structural.get(),
                                  selected_structural_label=selected_structural_label,
                                  selected_structural_pair=structural_pair.get(),
                                  pinned_structural_label=pinned_structural_label,
                                  selected_structural_set=structural_set.get(),
                                  pinned_structural_labels=pinned_structural_labels,
                                  allow_local_receipt_speech=local_speech.get(),
                                  allow_hands_free=hands_free.get(),
                                  hands_free_model_path=model_path.get() or None,
                                  allow_live_scoped_frames=live_frames.get(),
                                  allow_followup_reply=followup_reply.get())
        except Rejected as exc:
            status.set(str(exc))
            return
        finish(value)

    arm_button=ttk.Button(buttons,text="Arm this exact session",command=arm,state="disabled")
    arm_button.pack(side="left")
    cancel_button=ttk.Button(buttons,text="Cancel",command=lambda:finish(None))
    cancel_button.pack(side="right")
    ready_deadline=time.monotonic()+5.0
    def wait_footer():
        if not dialog.winfo_exists():
            return
        if footer_ready():
            arm_button.state(["!disabled"])
        elif time.monotonic()<ready_deadline:
            dialog.after(25,wait_footer)
        else:
            # A consent prompt that cannot show both choices is not usable.
            finish(None)
    bind_body_tree(body)
    dialog.protocol("WM_DELETE_WINDOW", lambda: finish(None))
    dialog.bind("<Escape>", lambda _ev: finish(None))
    try:
        # Explicitly map the fully built dialog and flush geometry before
        # taking the grab. No user interaction with a partially built form.
        dialog.update_idletasks()
        dialog.deiconify()
        dialog.update_idletasks()
        dialog.grab_set()
        wait_footer()
        if dialog.winfo_exists():
            parent.wait_window(dialog)
    except tk.TclError:
        try:
            if dialog.winfo_exists():
                dialog.destroy()
        except tk.TclError:
            pass
        return None
    return selected[0]
