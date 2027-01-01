"""Original Aero desktop command bar: controls over explicit local task sessions.

All work is delegated to explicit callbacks supplied by the console. This UI
never starts a microphone, captures a screen, calls a model or executes input.
No transcript, image, meter or progress values are fabricated or persisted.
"""
from collections import deque
from io import BytesIO
import math
import re
import sys
import time
import tkinter as tk

SHELL = "#181818"
FIELD = "#282828"
EDGE = "#484848"
TEXT = "#F5F5F5"
MUTED = "#BDBDBD"
TEAL = "#EAEAEA"
AMBER = "#F6CB84"
RED = "#FF9A9E"
BLUE = "#D6D6D6"
KEY = "#ff00ff"
COMPACT_HEIGHT = 154
EXPANDED_HEIGHT = 424
MAX_HISTORY = 16
MAX_HISTORY_LINE = 400
MAX_PROPOSAL = 20_000
MAX_PREVIEW_BYTES = 4_000_000
MAX_CONTROL_RESULT = 12000
MAX_CONTROL_CHOICES = 12
MAX_FOLLOWUP_REPLY_SECONDS = 10.0
METER_FRESH_SECONDS = 0.6
METER_WIDTH = 58
METER_HEIGHT = 23
METER_BARS = 9
DETAILS_TRANSITION_STEPS = 6
DETAILS_TRANSITION_INTERVAL_MS = 18
PHASES = {
    "idle": ("Ready", TEAL),
    "capturing": ("Capturing", BLUE),
    "connecting": ("Connecting", AMBER),
    "listening": ("Listening", AMBER),
    "thinking": ("Requesting", TEAL),
    "acting": ("Applying", TEAL),
    "speaking": ("Voice reply", BLUE),
    "awaiting_approval": ("Review needed", AMBER),
    "stopping": ("Stopping", AMBER),
    "paused": ("Paused", MUTED),
    "stopped": ("Stopped", MUTED),
    "error": ("Error", RED),
}
BUSY_PHASES = frozenset({"capturing", "connecting", "listening", "thinking",
                         "speaking", "acting", "stopping"})
VOICE_PHASES = frozenset({"listening", "speaking"})


def _single_line(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(c if c.isprintable() else " " for c in value[:limit*2]).strip()[:limit]


def _history_lines(entries):
    if not isinstance(entries, (list, tuple, deque)):
        return ()
    lines = deque(maxlen=MAX_HISTORY)
    for item in entries:
        if isinstance(item, str):
            text = item
        elif (isinstance(item, (tuple, list)) and len(item) == 2
              and all(isinstance(v, str) for v in item)):
            text = item[0] + ": " + item[1]
        else:
            continue
        text = _single_line(text, MAX_HISTORY_LINE)
        if text:
            lines.append(text)
    return tuple(lines)


def _proposal_text(text):
    """Preserve exact review text; never authorize from a truncated preview."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_PROPOSAL:
        return None
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        return None
    return text


def _control_display_text(value, limit, *, multiline=False):
    """Bound untrusted plain text for local rendering, never task authority.

    This is defense-in-depth for a local display, not a DLP guarantee:
    producers still must exclude sensitive content before passing it here.
    """
    if type(value) is not str or len(value) > limit:
        return None
    if any(not c.isprintable() and c not in ("\n", "\t") for c in value):
        return None
    if not multiline:
        value = " ".join(value.split())
    value = re.sub(r"(?i)(?:https?://|file://|www\.)[^\s<>]+", "[address omitted]", value)
    value = re.sub(r"(?i)(?:[A-Z]:\\|\\\\)[^\n\t<>]+", "[local path omitted]", value)
    value = re.sub(r"(?i)(?:api[ _-]?key|password|secret|access[ _-]?token)\s*[:=]\s*\S+",
                   "[sensitive value omitted]", value)
    value = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
                   "[address omitted]", value)
    value = re.sub(r"(?i)\b(?:AIza[A-Za-z0-9_-]{20,}|(?:sk-|gh[pousr]_)[A-Za-z0-9_-]{16,})\b",
                   "[sensitive value omitted]", value)
    return value.strip() or None


def _control_result_text(explanation=None, source=None, choices=()):
    """Return local-only display text; reject malformed or oversized inputs."""
    if source in ("Selected app", "Retained snapshots"):
        label = source
    else:
        from .public_browser import _public_host
        label = source if type(source) is str and _public_host(source) else None
    if (label is None or type(choices) is not tuple or len(choices) > MAX_CONTROL_CHOICES
            or (source == "Retained snapshots" and choices)):
        return None
    if explanation is not None:
        explanation = _control_display_text(explanation, MAX_CONTROL_RESULT, multiline=True)
        if explanation is None:
            return None
    titles = tuple(_control_display_text(title, 512) for title in choices)
    if any(title is None for title in titles) or not (explanation or titles):
        return None
    sections = ["Source: " + label,
                ("Earlier model-generated text snapshots only. Inactive content may have changed; this is not factual or live-screen verification."
                 if source == "Retained snapshots" else
                 "Observed-screen context only. AI interpretation may be incomplete. Not proof of an action or a spoken reply.")]
    if explanation:
        sections.append(explanation)
    if titles:
        sections.append("Visible approved titles at the last observation (may now have changed). Unranked list; these are text only, not buttons, and no result has been chosen here. Give a new deliberate instruction to choose one by its title.")
        sections.append("\n".join(f"• {title}" for title in titles))
    return "\n\n".join(sections)


def _position(x, y, width, height, screen_width, screen_height):
    """Keep the user-dragged bar in the available primary screen rectangle."""
    return (max(0, min(int(x), max(0, screen_width - width))),
            max(0, min(int(y), max(0, screen_height - height))))

def _meter_half_height(level):
    """Perceptual display scaling of one measured RMS sample, not new audio."""
    return 0.5 + 8.5 * math.sqrt(level)


def _wave_columns(levels, concurrent=False):
    """Center the actually sampled RMS envelope, leaving task glyph space.

    No interpolation, clocks, random values or padded sample history.
    """
    visible = tuple(levels[-METER_BARS:])
    center = 20.0 if concurrent else METER_WIDTH / 2
    start = center - 2 * (len(visible) - 1)
    return tuple((start + 4 * i, _meter_half_height(level))
                 for i, level in enumerate(visible))


def _transition_heights(start, target):
    """Short ease-out resize sequence, including the exact requested height."""
    if start == target:
        return (target,)
    return tuple(round(start + (target - start) * (1 - (1 - i / DETAILS_TRANSITION_STEPS) ** 3))
                 for i in range(1, DETAILS_TRANSITION_STEPS + 1))


class _BarState:
    """Testable UI state; microphone meter samples must come from caller."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.phase = "idle"
        self.started = clock()
        self.status = "Select a target to start."
        self.privacy = "App-only · consent required"
        self._levels = deque(maxlen=14)
        self._last_sample = None
        self.media_phase = None
        self.control_active = False
        self.live_scoped_frames = False
        self.followup_reply_deadline = None

    def media_caption(self):
        """Separate observed audio lane from the concurrent desktop-task phase."""
        if self.media_phase in VOICE_PHASES and self.media_phase != self.phase:
            return "Mic" if self.media_phase == "listening" else "Voice"
        return ""

    def reply_seconds(self):
        deadline=self.followup_reply_deadline
        if deadline is None:
            return 0
        remain=deadline-self.clock()
        if remain<=0:
            self.followup_reply_deadline=None
            return 0
        return math.ceil(remain)

    def active(self):
        """Conservative visibility latch: don't hide a live audio lane."""
        return self.phase in BUSY_PHASES or self.media_phase in VOICE_PHASES or self.control_active or self.live_scoped_frames

    def status_update(self, text, phase):
        if phase not in PHASES:
            raise ValueError("Unknown floating bar phase.")
        if phase != self.phase:
            self.started = self.clock()
            if self.media_phase is None:
                self._clear_levels()
        self.phase = phase
        self.status = _single_line(text, 240)

    def set_media_phase(self, phase):
        if phase is not None and phase not in VOICE_PHASES:
            raise ValueError("Unknown voice activity phase.")
        if phase == self.media_phase:
            return False
        self._clear_levels()
        self.media_phase = phase
        return True

    def _clear_levels(self):
        changed=bool(self._levels)
        self._levels.clear()
        self._last_sample=None
        return changed

    def add_level(self, level, sample=None):
        if level is None:
            return self._clear_levels()
        if ((self.media_phase or self.phase) not in VOICE_PHASES or type(level) not in (int, float)
                or not math.isfinite(level) or not 0.0 <= level <= 1.0):
            return False
        now = self.clock()
        if sample is not None:
            from .audio_meter import MeterStamp
            if (type(sample) is not MeterStamp or type(sample.sequence) is not int
                    or sample.sequence < 1 or type(sample.sampled_at) not in (float,int)
                    or not math.isfinite(sample.sampled_at)
                    or not 0 <= now - sample.sampled_at <= METER_FRESH_SECONDS
                    or sample == self._last_sample):
                return False
            self._last_sample = sample
            now = sample.sampled_at
        self._levels.append((now, float(level)))
        return True

    def levels(self):
        if (self.media_phase or self.phase) not in VOICE_PHASES:
            return ()
        cutoff = self.clock() - METER_FRESH_SECONDS
        return tuple(level for timestamp, level in self._levels if timestamp >= cutoff)

    def elapsed(self):
        if self.phase not in BUSY_PHASES:
            return ""
        seconds = max(0, int(self.clock() - self.started))
        return f"{seconds // 60}:{seconds % 60:02}"


class FloatingBar:
    """An original interactive, draggable Tk desktop top-level command bar."""

    def __init__(self, root, on_submit, on_mic, on_stop, on_settings, on_restore,
                 on_capture, on_live, *, on_approve=None, on_reject=None,
                 on_select=None, on_guide=None, on_use_heard=None, on_control=None,
                 on_control_press=None, on_control_release=None, on_control_abort=None,
                 on_local_mute=None, on_hands_free_pause=None, on_result_guide=None):
        self.root = root
        self._callbacks = {
            "submit": on_submit, "mic": on_mic, "stop": on_stop,
            "settings": on_settings, "restore": on_restore, "capture": on_capture,
            "live": on_live, "approve": on_approve, "reject": on_reject,
            "select": on_select, "guide": on_guide, "heard": on_use_heard,
            "control": on_control, "local_mute": on_local_mute, "hands_free_pause": on_hands_free_pause, "result_guide": on_result_guide,
        }
        hold_callbacks = (on_control_press, on_control_release, on_control_abort)
        self._hold_callbacks = hold_callbacks if all(callable(fn) for fn in hold_callbacks) else None
        self._held_input = None
        self._hold_available = False
        self._receipt_voice_authorized = False
        self._receipt_voice_muted = True
        self._hands_free_active = False
        self._hands_free_paused = True
        self._state = _BarState()
        self._history = ()
        self._control_result = None
        self._result_guide_available = False
        self._exact_proposal = None
        self._proposal_present = False
        self._guide_available = False
        self._interaction_override=None
        self._heard_available=False
        self._preview = None
        self._closed = False
        self._hide_pending = False
        self._close_pending = False
        self._restoring = False
        self._expanded = False
        self._tab = "history"
        self._drag = None
        self._timer = None
        self._resize_timer = None
        self._buttons = {}
        self.width = max(460, min(680, root.winfo_screenwidth() - 24))
        self.height = COMPACT_HEIGHT
        self._xy = _position((root.winfo_screenwidth() - self.width) // 2,
                             14, self.width, self.height,
                             root.winfo_screenwidth(), root.winfo_screenheight())

        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("Aero Workbench • Floating command bar")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.resizable(False, False)
        try:
            if sys.platform == "win32":
                self.window.configure(bg=KEY)
                self.window.attributes("-transparentcolor", KEY)
                canvas_bg = KEY
            else:
                canvas_bg = SHELL
        except tk.TclError:
            canvas_bg = SHELL
        self.window.configure(bg=canvas_bg)
        self.window.protocol("WM_DELETE_WINDOW", self.hide)
        self.window.bind("<Escape>", lambda _: self._invoke("stop"))
        self.canvas = tk.Canvas(self.window, bg=canvas_bg,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.content = tk.Frame(self.canvas, bg=SHELL)
        self.canvas.create_window(12, 10, anchor="nw", window=self.content,
                                  tags=("content",), width=self.width-24,
                                  height=self.height-20)
        self._build_compact()
        self._build_expansion()
        self._resize(COMPACT_HEIGHT)
        self._render_state()
        self._tick()

    def _button(self, parent, caption, key=None, command=None, accent=False, **kw):
        normal = "#454545" if accent else FIELD
        fg = TEXT
        btn = tk.Button(parent, text=caption, command=command or
                        (lambda: self._invoke(key)), bg=normal, fg=fg,
                        activebackground="#505050", activeforeground=TEXT,
                        disabledforeground="#909090", relief="flat", bd=0,
                        font=("Segoe UI", 9, "bold"), padx=9, pady=4,
                        cursor="hand2", highlightthickness=1, highlightbackground=normal, highlightcolor=BLUE, **kw)
        btn.bind("<Enter>", lambda _: btn.configure(bg="#505050")
                 if str(btn.cget("state")) != "disabled" else None)
        btn.bind("<Leave>", lambda _: btn.configure(bg=normal))
        if key is not None:
            self._buttons[key] = btn
            if self._callbacks.get(key) is None:
                btn.configure(state="disabled")
        return btn

    def _build_compact(self):
        header = tk.Frame(self.content, bg=SHELL, height=31)
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = tk.Label(header, text="Aero", bg=SHELL, fg=TEXT,
                         font=("Segoe UI", 13, "bold"), cursor="fleur")
        brand.pack(side="left", padx=(2, 7))
        self.indicator = tk.Canvas(header, bg=SHELL, width=METER_WIDTH, height=METER_HEIGHT,
                                   bd=0, highlightthickness=0)
        self.indicator.pack(side="left")
        self.phase_label = tk.Label(header, text="", bg=SHELL, fg=TEXT,
                                    font=("Segoe UI", 10, "bold"), cursor="fleur")
        self.phase_label.pack(side="left", padx=(1, 4))
        self.elapsed_label = tk.Label(header, text="", bg=SHELL, fg=MUTED,
                                      font=("Segoe UI", 9), cursor="fleur")
        self.elapsed_label.pack(side="left")
        self.media_label = tk.Label(header, text="", bg=SHELL, fg=BLUE,
                                    font=("Segoe UI", 8, "bold"), cursor="fleur")

        self._button(header, "−", command=self.hide).pack(side="right", padx=(3,0))
        self._button(header, "Open", key="restore", command=self.hide).pack(side="right", padx=(3,0))
        self._button(header, "Settings", key="settings").pack(side="right", padx=(3,0))
        self.expand_button = self._button(header, "Details ▾", command=self.toggle_details)
        self.expand_button.pack(side="right", padx=(3,0))
        # Optional media feedback must not displace compact control buttons.
        self.media_label.pack(side="left", padx=(5, 0))
        for widget in (header, brand, self.indicator, self.phase_label,
                       self.elapsed_label, self.media_label):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
            widget.bind("<ButtonRelease-1>", self._drag_end)

        row = tk.Frame(self.content, bg=SHELL, height=39)
        row.pack(fill="x", pady=(5,4))
        row.pack_propagate(False)
        self.input_var = tk.StringVar(master=self.window)
        input_holder = tk.Frame(row, bg=FIELD)
        input_holder.pack(side="left", fill="both", expand=True, padx=(0,5))
        tk.Label(input_holder, text="Ask", bg=FIELD, fg=MUTED,
                 font=("Segoe UI",9,"bold")).pack(side="left", padx=7)
        self.entry = tk.Entry(input_holder, textvariable=self.input_var, bg=FIELD,
                              fg=TEXT, insertbackground=TEXT, bd=0,
                              font=("Segoe UI",11), relief="flat",
                              highlightthickness=0)
        self.entry.pack(side="left", fill="both", expand=True, padx=(0,5), pady=3)
        self.entry.bind("<Return>", self._submit_event)
        # This occurs only as a result of the user's click on the entry; show()
        # itself never forces keyboard focus away from a working application.
        self.entry.bind("<Button-1>", lambda _: self.entry.focus_force())

        stop_button = self._button(row, "Stop", key="stop")
        stop_button.configure(bg="#733841", activebackground="#954852", fg="#FFE5E6")
        stop_button.bind("<Leave>", lambda _: stop_button.configure(bg="#733841"))
        stop_button.bind("<Enter>", lambda _: stop_button.configure(bg="#954852"))
        stop_button.pack(side="right", fill="y", padx=(3,0))
        self._button(row, "Start", key="live").pack(side="right", fill="y", padx=(3,0))
        if self._callbacks["hands_free_pause"] is not None:
            self.hands_free_button = self._button(row, "Pause mic", command=self._toggle_hands_free_pause)
            self.hands_free_button.configure(state="disabled")
        self._mic_button = self._button(row, "Dictate", key="mic")
        self._mic_button.pack(side="right", fill="y", padx=(3,0))
        if self._hold_callbacks is not None:
            # The button has no command callback: only an actual local press
            # followed by its corresponding release can delimit a voice turn.
            self._hold_button = self._button(row, "Hold talk", command=lambda:None)
            self._hold_button.configure(state="disabled")
            self._hold_button.bind("<ButtonPress-1>",lambda _ev:self._hold_press("mouse"))
            self._hold_button.bind("<ButtonRelease-1>",lambda _ev:self._hold_release("mouse"))
            self._hold_button.bind("<KeyPress-space>",lambda _ev:self._hold_press("space"))
            self._hold_button.bind("<KeyRelease-space>",lambda _ev:self._hold_release("space"))
            self._hold_button.bind("<FocusOut>",lambda _ev:self._abort_hold())
            self._hold_button.bind("<Unmap>",lambda _ev:self._abort_hold())

        self.submit_button = self._button(row, "Send", key="submit",
                                          command=self._submit, accent=True)
        self.submit_button.pack(side="right", fill="y", padx=(3,0))

        footer = tk.Frame(self.content, bg=SHELL, height=27)
        footer.pack(fill="x")
        footer.pack_propagate(False)
        self._button(footer, "Target", key="select").pack(side="left", padx=(0,4))
        self._button(footer, "View", key="capture", command=self._capture).pack(side="left")
        # Explicit control grant is visible even between automatic tasks.
        if self._callbacks["control"] is not None:
            self.control_button = self._button(footer, "Control off", key="control")
            self.control_button.pack(side="left", padx=(4,0))
        # Privacy has its own fixed row. Activity and optional controls cannot
        # crowd out the actual frame/reply indicator at compact widths.
        privacy_row = tk.Frame(self.content, bg=SHELL, height=23)
        privacy_row.pack(fill="x", pady=(2, 0))
        privacy_row.pack_propagate(False)
        self.privacy_label = tk.Label(privacy_row, bg=FIELD, fg=AMBER,
                                      anchor="w", font=("Segoe UI",9,"bold"), padx=8)
        self.privacy_label.pack(side="left", fill="both", expand=True)
        self.status_label = tk.Label(footer, bg=SHELL, fg=MUTED,
                                     width=1, anchor="w", font=("Segoe UI",9))
        if self._callbacks["local_mute"] is not None:
            self.local_mute_button = self._button(footer, "Local status off",
                command=self._toggle_local_mute)
            self.local_mute_button.configure(state="disabled")
        self.status_label.pack(side="left", fill="x", expand=True, padx=(7,2))

    def _build_expansion(self):
        self.panel = tk.Frame(self.content, bg=SHELL)
        nav = tk.Frame(self.panel, bg=SHELL)
        nav.pack(fill="x", pady=(2,5))
        self.history_tab = self._button(nav, "Activity",
                                        command=lambda: self._set_tab("history"))
        self.history_tab.pack(side="left", padx=(0,4))
        self.review_tab = self._button(nav, "Preview & review",
                                       command=lambda: self._set_tab("review"))
        self.review_tab.pack(side="left")
        self.result_tab=self._button(nav, "Result", command=lambda:self._set_tab("result"))
        self.result_tab.pack(side="left", padx=(4,0))
        self.result_tab.configure(state="disabled")
        self.heard_button=self._button(nav,"Review heard task",key="heard")
        self.heard_button.pack(side="right")
        self.heard_button.configure(state="disabled")
        self.current_live_label=tk.Label(self.panel,text="Current Live: stopped",bg=FIELD,fg=AMBER,anchor="w",justify="left",wraplength=max(260, self.width - 54),font=("Segoe UI",9,"bold"))
        self.current_live_label.pack(fill="x",pady=(0,2),ipadx=5,ipady=2)
        self.current_task_label=tk.Label(self.panel,text="Current task: none",bg=FIELD,fg=TEXT,anchor="w",justify="left",wraplength=max(260, self.width - 54),font=("Segoe UI",9))
        self.current_task_label.pack(fill="x",pady=(0,4),ipadx=5,ipady=2)
        self.control_status_label=tk.Label(self.panel,text="",bg=FIELD,fg=AMBER,anchor="w",
                                            justify="left",wraplength=max(260, self.width - 54),font=("Segoe UI",9,"bold"))
        if self._callbacks["control"] is not None:
            self.control_status_label.pack(fill="x",pady=(0,4),ipadx=5,ipady=2)
        self.heard_label=tk.Label(self.panel,text="",bg=SHELL,fg=AMBER,anchor="w",wraplength=max(260, self.width - 54),font=("Segoe UI",9))
        self.heard_label.pack(fill="x",pady=(0,4))
        self.history_pane = tk.Frame(self.panel, bg=FIELD)
        self.review_pane = tk.Frame(self.panel, bg=SHELL)
        self.result_pane = tk.Frame(self.panel, bg=FIELD)
        if self._callbacks["result_guide"] is not None:
            self.result_guide_button = self._button(self.result_pane,
                "Show selected control highlight", command=self._show_result_guide)
            self.result_guide_button.pack(side="bottom", anchor="w", padx=4, pady=3)
            self.result_guide_button.configure(state="disabled")
        result_scroll = tk.Scrollbar(self.result_pane)
        result_scroll.pack(side="right", fill="y")
        self.result_text = tk.Text(self.result_pane, bg=FIELD, fg=TEXT, wrap="word",
            bd=0, relief="flat", padx=10, pady=8, height=6, font=("Segoe UI", 10),
            yscrollcommand=result_scroll.set, takefocus=True)
        self.result_text.pack(fill="both", expand=True)
        result_scroll.configure(command=self.result_text.yview)
        self._replace_text(self.result_text, "No current control result.")
        history_scroll = tk.Scrollbar(self.history_pane)
        history_scroll.pack(side="right", fill="y")
        self.history_text = tk.Text(self.history_pane, bg=FIELD, fg=TEXT, wrap="word",
                                     bd=0, relief="flat", padx=10, pady=8,
                                     height=6, font=("Segoe UI",10),
                                     yscrollcommand=history_scroll.set)
        self.history_text.pack(fill="both", expand=True)
        history_scroll.config(command=self.history_text.yview)

        review_body = tk.Frame(self.review_pane, bg=SHELL)
        review_body.pack(fill="both", expand=True)
        preview_pane = tk.Frame(review_body, bg=FIELD, width=220)
        preview_pane.pack(side="left", fill="y", padx=(0,7))
        preview_pane.pack_propagate(False)
        tk.Label(preview_pane, text="APP PREVIEW", bg=FIELD, fg=MUTED,
                 font=("Segoe UI",8,"bold")).pack(anchor="w", padx=7, pady=(5,0))
        self.preview_label = tk.Label(preview_pane, bg=FIELD, fg=MUTED,
                                       text="No approved image", font=("Segoe UI",9))
        self.preview_label.pack(fill="both", expand=True, padx=4, pady=4)
        exact = tk.Frame(review_body, bg=FIELD)
        exact.pack(side="left", fill="both", expand=True)
        tk.Label(exact, text="EXACT ACTION REVIEW", bg=FIELD, fg=MUTED,
                 font=("Segoe UI",8,"bold")).pack(anchor="w", padx=7, pady=(5,0))
        exact_inner = tk.Frame(exact, bg=FIELD)
        exact_inner.pack(fill="both", expand=True)
        exact_scroll = tk.Scrollbar(exact_inner)
        exact_scroll.pack(side="right", fill="y")
        self.proposal_text = tk.Text(exact_inner, bg=FIELD, fg=TEXT, wrap="word",
                                      bd=0, relief="flat", padx=7, pady=4,
                                      font=("Segoe UI",9), height=4,
                                      yscrollcommand=exact_scroll.set)
        self.proposal_text.pack(side="left", fill="both", expand=True)
        exact_scroll.config(command=self.proposal_text.yview)
        actions = tk.Frame(self.review_pane, bg=SHELL)
        actions.pack(fill="x", pady=(5,0))
        self.approve_button = self._button(actions, "Approve exact action",
                                           key="approve", accent=True)
        self.approve_button.pack(side="right")
        self.reject_button = self._button(actions, "Reject", key="reject")
        self.reject_button.pack(side="right", padx=(0,5))
        self.guide_button = self._button(actions, "Desktop guide", key="guide")
        self.guide_button.pack(side="left")
        self.guide_button.configure(state="disabled")
        self._replace_text(self.history_text, "No completed activity yet.")
        self._replace_text(self.proposal_text, "No pending action. Nothing executes without approval.")
        self.approve_button.configure(state="disabled")
        self.reject_button.configure(state="disabled")

    @staticmethod
    def _replace_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _invoke(self, action, *args):
        if self._closed:
            return False
        callback = self._callbacks.get(action)
        if callback is None:
            return False
        if action in {"stop", "control"}:
            # Stop/revoke cannot leave a local push-to-talk gesture pending.
            self._abort_hold()
            self.set_result_guide_available(False)
            self.set_followup_reply_open(False)
        if action == "control" and not self._control_allowed("control"):
            return False
        if action == "approve":
            if self._exact_proposal is None or self._state.phase in BUSY_PHASES:
                return False
            # One local click per exact review, even if controller work is
            # asynchronous. Only a fresh set_proposal can arm the button again.
            self._exact_proposal = None
            self.approve_button.configure(state="disabled")
        if action == "reject" and not self._proposal_present:
            return False
        if action == "guide":
            if not self._guide_available or not self._control_allowed("guide"):
                return False
            self.set_guide_available(False)
        try:
            return callback(*args)
        except Exception:
            # An exception does not establish that live media stopped.
            phase = self._state.phase if self._state.phase in BUSY_PHASES else "error"
            self.set_status("Operation failed. Review the main console for details.", phase)
            return False

    def _submit_event(self, _):
        self._submit()
        return "break"

    def _submit(self):
        value = self.input_var.get().strip()
        if not value:
            return
        if len(value) > 1000:
            self.set_status("Request must be 1–1000 characters.", "error")
            return
        if not self._control_allowed("submit"):
            self._render_state()
            return
        if self._invoke("submit", value) is not False:
            self.input_var.set("")

    def _capture(self):
        self._set_tab("review")
        self.expand()
        self._invoke("capture")

    def _drag_start(self, event):
        self._drag = (event.x_root, event.y_root, *self._xy)

    def _drag_move(self, event):
        if self._drag is None:
            return
        x, y, ox, oy = self._drag
        self._xy = _position(ox + event.x_root-x, oy + event.y_root-y,
                             self.width, self.height, self.root.winfo_screenwidth(),
                             self.root.winfo_screenheight())
        self._geometry()

    def _drag_end(self, _):
        self._drag = None

    def _geometry(self):
        self.window.geometry(f"{self.width}x{self.height}+{self._xy[0]}+{self._xy[1]}")

    def _resize(self, height):
        self.height = height
        self._xy = _position(*self._xy, self.width, self.height,
                             self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        self._geometry()
        self.canvas.configure(width=self.width, height=self.height)
        self.canvas.delete("shell")
        w, h, r = self.width-2, self.height-2, 24
        self.canvas.create_polygon(
            1+r, 1, w-r, 1, w, 1, w, 1+r, w, h-r, w, h,
            w-r, h, 1+r, h, 1, h, 1, h-r, 1, 1+r, 1, 1,
            1+r, 1, smooth=True, splinesteps=16, fill=SHELL, outline=EDGE,
            width=1, tags=("shell",))
        self.canvas.tag_lower("shell")
        self.canvas.itemconfigure("content", width=self.width-24, height=self.height-20)

    def _set_tab(self, tab):
        self._tab = tab
        self.history_pane.pack_forget()
        self.review_pane.pack_forget()
        self.result_pane.pack_forget()
        if tab == "result" and self._control_result is None:
            tab = "history"
            self._tab = tab
        pane = {"history":self.history_pane, "review":self.review_pane,
                "result":self.result_pane}[tab]
        pane.pack(fill="both", expand=True)
        self.history_tab.configure(fg=TEAL if tab == "history" else TEXT)
        self.review_tab.configure(fg=TEAL if tab == "review" else TEXT)
        self.result_tab.configure(fg=TEAL if tab == "result" else TEXT)

    def _cancel_resize(self):
        if self._resize_timer is not None:
            try:
                self.window.after_cancel(self._resize_timer)
            except tk.TclError:
                pass
        self._resize_timer = None

    def _resize_details(self, height, animate=False):
        self._cancel_resize()
        # Only user-initiated idle toggles animate. Fresh consent/preview,
        # activity, and emergency controls must never wait on a transition.
        if not animate or self._state.active() or self._proposal_present or self._heard_available:
            self._resize(height)
            return
        heights = iter(_transition_heights(self.height, height))

        def step():
            self._resize_timer = None
            if self._closed:
                return
            if self._state.active() or self._proposal_present or self._heard_available:
                self._resize(height)
                return
            try:
                next_height = next(heights)
            except StopIteration:
                return
            self._resize(next_height)
            if next_height != height:
                self._resize_timer = self.window.after(DETAILS_TRANSITION_INTERVAL_MS, step)

        step()

    def expand(self, *, animate=False):
        if self._closed:
            return
        self._expanded = True
        self.panel.pack(fill="both", expand=True, pady=(7,0))
        self._set_tab(self._tab)
        self.expand_button.configure(text="Details ▴" + (" •" if self._control_result else ""))
        self._resize_details(EXPANDED_HEIGHT, animate)

    def collapse(self, *, animate=False):
        if self._closed:
            return
        self._expanded = False
        self.panel.pack_forget()
        self.expand_button.configure(text="Details ▾" + (" •" if self._control_result else ""))
        self._resize_details(COMPACT_HEIGHT, animate)

    def toggle_details(self):
        if self._expanded:
            self.collapse(animate=True)
        else:
            self.expand(animate=True)

    def _hold_press(self, source):
        if (not self._closed and self._state.control_active and self._hold_available
                and self._hold_callbacks is not None and self._held_input is None):
            self._held_input = source
            if hasattr(self,"_result_guide_available"):
                self.set_result_guide_available(False)
            self._hold_button.configure(text="Release")
            try:
                self._hold_callbacks[0]()
            except Exception:
                self._abort_hold()
        return "break"

    def _hold_release(self, source):
        if self._held_input == source:
            self._held_input = None
            self._hold_button.configure(text="Hold talk")
            try:
                self._hold_callbacks[1]()
            except Exception:
                # If matching release failed, revoke the exact local turn.
                try:
                    self._hold_callbacks[2]()
                except Exception:
                    self._invoke("stop")
        return "break"

    def _abort_hold(self):
        if self._held_input is not None:
            self._held_input = None
            if hasattr(self, "_hold_button") and not self._closed:
                try:
                    self._hold_button.configure(text="Hold talk")
                except tk.TclError:
                    pass
            try:
                self._hold_callbacks[2]()
            except Exception:
                self._invoke("stop")
        return "break"

    def _sync_hold_control(self):
        if self._hold_callbacks is None:
            return
        active = self._state.control_active
        if active:
            if self._mic_button.winfo_manager():
                self._mic_button.pack_forget()
                self._hold_button.pack(side="right",fill="y",padx=(3,0),
                                       before=self.submit_button)
            self._hold_button.configure(state="normal" if self._hold_available else "disabled")
        else:
            self._abort_hold()
            if self._hold_button.winfo_manager():
                self._hold_button.pack_forget()
                self._mic_button.pack(side="right",fill="y",padx=(3,0),
                                      before=self.submit_button)

    def set_control_hold_available(self, available):
        """Controller's observed command-capture readiness, not authorization."""
        if self._closed:
            return
        if type(available) is not bool:
            raise ValueError("Hold-to-command readiness must be an exact boolean.")
        if not available:
            self._abort_hold()
        self._hold_available = available and self._state.control_active
        self._sync_hold_control()

    def set_control_session(self, active, status=""):
        """Controller-provided actual session state; never grants authority."""
        if self._closed:
            return
        if type(active) is not bool:
            raise ValueError("Control session state must be an exact boolean.")
        self._state.control_active = active
        if not active:
            self._hold_available = False
            self.clear_control_result()
            self._receipt_voice_authorized = False
            self._receipt_voice_muted = True
            self._hands_free_active = False
            self._hands_free_paused = True
            self._state.followup_reply_deadline = None
        self._sync_hands_free_control()
        self._sync_hold_control()
        self._sync_local_voice_control()
        caption = _single_line(status, 180)
        self.control_status_label.configure(
            text=("Control authorized: " if active else "Control off: ") +
                 (caption or ("bounded session" if active else "No automatic command authority")),
            fg=AMBER if active else MUTED)
        if hasattr(self, "control_button"):
            # Caption does not depend on phase; even an active task can be revoked.
            self.control_button.configure(
                text="End control" if active else "Control off",
                fg=AMBER if active else TEXT)
        if not self._proposal_present:
            self._replace_text(self.proposal_text,
                "No pending consequential review. Only currently approved session actions may run."
                if active else "No pending action. Nothing executes without approval.")
        self._render_state()
        self._finish_pending_if_inactive()

    def _toggle_hands_free_pause(self):
        if (self._closed or not self._state.control_active
                or not self._hands_free_active):
            return False
        self._abort_hold()
        self.set_followup_reply_open(False)
        try:
            return self._callbacks["hands_free_pause"](not self._hands_free_paused)
        except Exception:
            self._invoke("stop")
            return False

    def _sync_hands_free_control(self):
        if not hasattr(self, "hands_free_button"):
            return
        button = self.hands_free_button
        live = self._buttons["live"]
        if self._state.control_active and self._hands_free_active:
            if live.winfo_manager():
                live.pack_forget()
            if not button.winfo_manager():
                button.pack(side="right", fill="y", padx=(3,0),
                            after=self._buttons["stop"])
            button.configure(text="Resume mic" if self._hands_free_paused else "Pause mic",
                             state="normal")
        else:
            if button.winfo_manager():
                button.pack_forget()
                live.pack(side="right", fill="y", padx=(3,0),
                          after=self._buttons["stop"])

    def set_hands_free(self, active, paused):
        """Actual controller-reported session/mic permission, not audio activity."""
        if self._closed:
            return
        if type(active) is not bool or type(paused) is not bool:
            raise ValueError("Hands-free mode requires exact boolean states.")
        self._hands_free_active = active and self._state.control_active
        self._hands_free_paused = paused or not self._hands_free_active
        if self._hands_free_paused:
            self._state.followup_reply_deadline=None
        self._sync_hands_free_control()
        if hasattr(self,"privacy_label"):
            self._render_privacy()

    def set_followup_reply_open(self, active, expires_at=None):
        """Acknowledge only actual visible Tk state, not capture or authority."""
        if self._closed:
            return False
        if type(active) is not bool:
            raise ValueError("Follow-up reply state requires an exact boolean.")
        self._state.followup_reply_deadline=None
        now=self._state.clock()
        if (active and self._state.control_active and self._hands_free_active
                and not self._hands_free_paused and type(expires_at) in (float,int)
                and math.isfinite(expires_at) and now<expires_at<=now+MAX_FOLLOWUP_REPLY_SECONDS):
            self._state.followup_reply_deadline=expires_at
        if not hasattr(self,"privacy_label"):
            self._state.followup_reply_deadline=None
            return False
        self._render_privacy()
        if not active:
            return False
        # A provider gate may require literal acknowledgement. Require real
        # mapped surface and text inside its visible compact client bounds.
        try:
            self.window.update_idletasks()
            seconds=self._state.reply_seconds()
            label=self.privacy_label
            x,y=self.window.winfo_rootx(),self.window.winfo_rooty()
            if (seconds and self.visible and self.window.winfo_ismapped()
                    and label.winfo_ismapped() and label.winfo_viewable()
                    and label.winfo_width()>1 and label.winfo_height()>1
                    and x<=label.winfo_rootx()
                    and label.winfo_rootx()+label.winfo_width()<=x+self.window.winfo_width()
                    and y<=label.winfo_rooty()
                    and label.winfo_rooty()+label.winfo_height()<=y+self.window.winfo_height()
                    and f"Reply {seconds}s" in label.cget("text")):
                return True
        except tk.TclError:
            pass
        self._state.followup_reply_deadline=None
        self._render_privacy()
        return False

    def _toggle_local_mute(self):
        if (self._closed or not self._state.control_active
                or not self._receipt_voice_authorized):
            return False
        try:
            return self._callbacks["local_mute"](not self._receipt_voice_muted)
        except Exception:
            # Failure is not proof of muting; ask the controller to stop.
            self._invoke("stop")
            return False

    def _sync_local_voice_control(self):
        if not hasattr(self,"local_mute_button"):
            return
        button = self.local_mute_button
        if not self._state.control_active:
            button.pack_forget()
            return
        if not button.winfo_manager():
            button.pack(side="right", padx=(4,0), before=self.status_label)
        if not self._receipt_voice_authorized:
            button.configure(text="Local status off", state="disabled")
        else:
            button.configure(text="Unmute status" if self._receipt_voice_muted else "Mute status",
                             state="normal")

    def set_local_receipt_voice(self, authorized, muted):
        """Controller's receipt-speech consent/mute state, not playback state."""
        if self._closed:
            return
        if type(authorized) is not bool or type(muted) is not bool:
            raise ValueError("Local receipt-speech state must use exact booleans.")
        self._receipt_voice_authorized = authorized and self._state.control_active
        self._receipt_voice_muted = muted or not self._receipt_voice_authorized
        self._sync_local_voice_control()

    def set_current_status(self,live,task):
        """Current state is separate from timestamped historical activity."""
        if self._closed:
            return
        self.current_live_label.configure(text="Current Live: "+_single_line(live,180))
        self.current_task_label.configure(text="Current task: "+_single_line(task,180))

    def set_heard_review(self,text,proposal=None):
        """Observed input and a separate unexecuted model proposal."""
        self._heard_available=isinstance(text,str) and bool(text.strip())
        label=("Heard (review, not sent): "+_single_line(text,220)) if self._heard_available else ""
        if self._heard_available and proposal:
            label+="\nProposed by AI (not executed): "+_single_line(proposal,155)
        self.heard_label.configure(text=label)
        self.heard_button.configure(text="Review proposed task" if self._heard_available and proposal else "Review heard task",
                                    state="normal" if self._heard_available and self._callbacks.get("heard") else "disabled")
        if self._heard_available and not self._expanded:
            self.show_activity()

    def set_interaction_allowed(self,allowed=None):
        if self._closed:
            return
        self._interaction_override=None if allowed is None else dict(allowed)
        self._render_state()

    def _control_allowed(self,key):
        if self._callbacks.get(key) is None:
            return False
        if key == "control" and self._state.control_active:
            return True  # Revoking a control grant is always available.
        if self._interaction_override is not None and key in self._interaction_override:
            return bool(self._interaction_override[key])
        return self._state.phase not in BUSY_PHASES

    def set_media_activity(self, phase, level, *, sample=None):
        if self._closed:
            return
        changed = self._state.set_media_phase(phase)
        self.set_audio_level(level if phase in VOICE_PHASES else None, sample=sample)
        if changed:
            self._render_state()
            self._finish_pending_if_inactive()

    def show_activity(self):
        """Reveal full sanitized activity/diagnostics without changing consent."""
        if not self._closed:
            self._set_tab("history")
            self.expand()

    def set_input(self, text):
        if not self._closed:
            self.input_var.set(text if isinstance(text,str) else "")

    def set_history(self, entries):
        if self._closed:
            return
        self._history = _history_lines(entries)
        value = "Activity history (earlier events; not current status)\n\n" + ("\n\n".join(self._history) or "No completed activity yet.")
        self._replace_text(self.history_text, value)
        self.history_text.see("end")

    def set_control_result(self, *, explanation=None, source=None, choices=()):
        """Display one current controller-verified local read-only response.

        Must be called on the UI thread after independent epoch/target checks.
        No task, provider call or focus change originates from this method.
        """
        if self._closed:
            return False
        self.clear_control_result()
        if not self._state.control_active:
            return False
        value = _control_result_text(explanation, source, choices)
        if value is None:
            return False
        self._control_result = value
        self._replace_text(self.result_text, value)
        self.result_text.see("1.0")
        self.result_tab.configure(text="Result •", state="normal")
        self.expand_button.configure(text=("Details ▴" if self._expanded else "Details ▾") + " •")
        return True

    def clear_control_result(self):
        if self._closed:
            return
        self._control_result = None
        self.set_result_guide_available(False)
        self._replace_text(self.result_text, "No current control result.")
        self.result_tab.configure(text="Result", state="disabled")
        self.expand_button.configure(text="Details ▴" if self._expanded else "Details ▾")
        if self._tab == "result":
            self._set_tab("history")

    def _show_result_guide(self):
        if (self._closed or not self._state.control_active or not self._result_guide_available
                or self._control_result is None):
            return False
        # Consume one explicit local gesture; controller must revalidate marker.
        self.set_result_guide_available(False)
        try:
            return self._callbacks["result_guide"]()
        except Exception:
            return False

    def set_result_guide_available(self, value):
        """Controller's fresh, locally verified ring-only target availability."""
        if self._closed:
            return
        if type(value) is not bool:
            raise ValueError("Result guide availability must be an exact boolean.")
        self._result_guide_available = bool(value and self._state.control_active
            and self._control_result is not None and self._callbacks.get("result_guide") is not None)
        if hasattr(self, "result_guide_button"):
            self.result_guide_button.configure(state="normal" if self._result_guide_available else "disabled")

    def set_live_scoped_frames(self, active):
        """Actual provider frame-stream state, never checkbox-derived permission."""
        if self._closed:
            return
        if type(active) is not bool:
            raise ValueError("Actual frame stream status must be an exact boolean.")
        self._state.live_scoped_frames = active
        self._render_state()
        self._finish_pending_if_inactive()

    def set_preview(self, png):
        if self._closed:
            return
        had_preview = self._preview is not None
        self._preview = None
        self.preview_label.configure(image="", text="No approved image")
        if png is None:
            return
        if not isinstance(png, bytes) or len(png) > MAX_PREVIEW_BYTES:
            self.preview_label.configure(text="Preview unavailable")
            return
        try:
            from PIL import Image, ImageTk
            with Image.open(BytesIO(png), formats=["PNG"]) as img:
                if img.format != "PNG" or img.width * img.height > 16_000_000:
                    raise ValueError("Invalid preview")
                image = img.copy()
            image.thumbnail((212, 128), Image.Resampling.LANCZOS)
            self._preview = ImageTk.PhotoImage(image, master=self.window)
            self.preview_label.configure(image=self._preview, text="")
        except Exception:
            self.preview_label.configure(text="Preview unavailable")
            return
        # Initial preview reveals evidence; subsequent live samples never
        # override the user's choice to collapse or switch to Activity.
        if not had_preview:
            self._set_tab("review")
            self.expand()

    def set_proposal(self, text):
        if self._closed:
            return
        self._exact_proposal = _proposal_text(text)
        self._proposal_present = text is not None
        if text is None:
            value = ("No pending consequential review. Only currently approved session actions may run."
                     if self._state.control_active else
                     "No pending action. Nothing executes without approval.")
        elif self._exact_proposal is None:
            value = "Exact action is not safely displayable here. Open the main console to review."
        else:
            value = self._exact_proposal
        self._replace_text(self.proposal_text, value)
        self.approve_button.configure(state="normal" if self._exact_proposal is not None
                                      and self._callbacks["approve"]
                                      and self._state.phase not in BUSY_PHASES else "disabled")
        self.reject_button.configure(state="normal" if text is not None
                                     and self._callbacks["reject"] else "disabled")
        if text is not None:
            self._set_tab("review")
            self.expand()

    def set_guide_available(self, value):
        if self._closed:
            return
        self._guide_available = value is True
        self.guide_button.configure(state="normal" if self._guide_available
                                    and self._callbacks["guide"]
                                    and self._state.phase not in BUSY_PHASES else "disabled")

    def set_privacy(self, text):
        if not self._closed:
            self._state.privacy = _single_line(text, 120) or "App-only · consent required"
            self._render_state()

    def set_status(self, text, phase="idle"):
        if self._closed:
            return
        self._state.status_update(text, phase)
        self._render_state()
        self._finish_pending_if_inactive()

    def _finish_pending_if_inactive(self):
        if not self._state.active():
            if self._close_pending:
                self._destroy()
            elif self._hide_pending:
                self._hide_now()

    def set_audio_level(self, level, *, sample=None):
        if not self._closed and self._state.add_level(level, sample):
            self._render_meter()

    def _render_state(self):
        title, color = PHASES[self._state.phase]
        self.phase_label.configure(text=title, fg=color)
        self.elapsed_label.configure(text=self._state.elapsed())
        caption = self._state.media_caption()
        self.media_label.configure(text=("• " + caption) if caption else "",
                                   fg=PHASES[self._state.media_phase][1] if caption else MUTED)
        if self._resize_timer is not None and (self._state.active() or self._proposal_present or self._heard_available):
            self._resize_details(EXPANDED_HEIGHT if self._expanded else COMPACT_HEIGHT)
        # Labels remain visible regardless of whether Details is collapsed.
        self.status_label.configure(text=self._state.status)
        self._render_privacy()
        busy = self._state.phase in BUSY_PHASES
        for key in ("submit", "capture", "mic", "live", "select"):
            self._buttons[key].configure(state="normal" if self._control_allowed(key) else "disabled")
        if "control" in self._buttons:
            self._buttons["control"].configure(
                state="normal" if self._control_allowed("control") else "disabled")
        # Review buttons preserve exact-proposal validity and are never
        # enabled merely because an animation or model returned.
        self.approve_button.configure(state="normal" if not busy and
                                      self._exact_proposal is not None and
                                      self._callbacks["approve"] else "disabled")
        self.guide_button.configure(state="normal" if self._control_allowed("guide") and
                                    self._guide_available
                                    else "disabled")
        self._render_meter()

    def _render_privacy(self):
        seconds=self._state.reply_seconds()
        prefix=("Frames • " if self._state.live_scoped_frames else "") + (
            f"Reply {seconds}s • " if seconds else "")
        self.privacy_label.configure(text=prefix+self._state.privacy,
            fg=AMBER if seconds or self._state.live_scoped_frames
                or self._state.media_phase in VOICE_PHASES or self._state.phase in VOICE_PHASES
                or self._state.phase in {"connecting","capturing","stopping"} else MUTED)

    def _render_meter(self):
        self.indicator.delete("all")
        phase = self._state.phase
        voice_phase=self._state.media_phase or phase
        color = PHASES[voice_phase][1]
        levels = self._state.levels()
        concurrent = (self._state.media_phase in VOICE_PHASES
                      and phase in BUSY_PHASES - VOICE_PHASES)
        center = 20 if concurrent else METER_WIDTH / 2
        if levels:
            # Every bar corresponds to one measured callback, not a GUI
            # poll. Symmetric rounded envelope; no invented audio motion.
            for x, half in _wave_columns(levels,concurrent):
                self.indicator.create_line(x, 11.5-half, x, 11.5+half,
                    fill=color, width=2, capstyle="round", tags=("audio",))
        elif voice_phase in VOICE_PHASES:
            # The lane can be listening with no fresh audible audio.
            self.indicator.create_oval(center-3.5,8,center+3.5,15,
                fill=color, outline="", tags=("voice-state",))
        elif phase not in BUSY_PHASES:
            self.indicator.create_oval(center-3.5,8,center+3.5,15,
                fill=color, outline="", tags=("idle-state",))
        if concurrent or (phase in BUSY_PHASES and voice_phase not in VOICE_PHASES):
            # Independent task animation (not an audio waveform). Keep it
            # visible alongside real measured audio when both lanes work.
            cx = 49 if concurrent else center
            half = 6.5 if concurrent else 8.5
            angle = (self._state.clock() - self._state.started) * 240 % 360
            box=(cx-half,11.5-half,cx+half,11.5+half)
            self.indicator.create_oval(*box, outline=EDGE, width=1.5,tags=("task-state",))
            self.indicator.create_arc(*box, start=angle, extent=106,
                style="arc", outline=PHASES[phase][1], width=2,tags=("task-state",))

    def _tick(self):
        if self._closed:
            return
        try:
            if self.visible:
                self.elapsed_label.configure(text=self._state.elapsed())
                self._render_privacy()
                self._render_meter()
            self._timer = self.window.after(65, self._tick)
        except tk.TclError:
            self._timer = None

    @property
    def visible(self):
        if self._closed:
            return False
        try:
            return bool(self.window.winfo_exists() and self.window.state() != "withdrawn"
                        and self.window.winfo_viewable())
        except tk.TclError:
            return False

    def show(self):
        if not self._closed:
            self._hide_pending = False
            self._geometry()
            self.window.deiconify()
            self.window.attributes("-topmost", True)

    def hide(self):
        if self._closed:
            return
        self._abort_hold()
        # Never turn off the visible privacy indicator while work/media is
        # still active. Stop is delegated to the controller; only a subsequent
        # real terminal state causes the requested hide.
        if self._state.active():
            if not self._hide_pending:
                self._hide_pending = True
                if self._state.phase != "stopping":
                    self._invoke("stop")
            return
        self._hide_now()

    def _hide_now(self):
        self._hide_pending = False
        self._resize_details(EXPANDED_HEIGHT if self._expanded else COMPACT_HEIGHT)
        if self._restoring or self.window.state() == "withdrawn":
            return
        # The floating surface may be the only visible controller. Restore
        # the advanced console on a user hide/open so it never disappears.
        self._restoring = True
        try:
            if self._invoke("restore") is not False:
                self.window.withdraw()
        finally:
            self._restoring = False

    def close(self):
        if self._closed:
            return
        self._abort_hold()
        if self._state.active():
            if not self._close_pending:
                self._close_pending = True
                if not self._hide_pending and self._state.phase != "stopping":
                    self._invoke("stop")
            return
        self._destroy()

    def _destroy(self):
        self._closed = True
        self._cancel_resize()
        if self._timer is not None:
            try:
                self.window.after_cancel(self._timer)
            except tk.TclError:
                pass
        self._timer = None
        self._preview = None
        self._history = ()
        self._control_result = None
        self._exact_proposal = None
        try:
            self.window.destroy()
        except tk.TclError:
            pass
