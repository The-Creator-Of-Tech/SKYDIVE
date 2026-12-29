"""New blank English-language classic Notepad only; never attach user documents.

This optional target does not support modern packaged Notepad. All operations
are native messages to the exact direct Edit control of a newly launched
process. Closing the target only releases our selection; the user's draft
remains open. This does not provide general desktop control.
"""
from dataclasses import replace
from hashlib import sha256
import ctypes as C
from ctypes import wintypes as W
import os
import secrets
import subprocess
import sys
import time

from . import win32 as native
from .notes import validate_note
from .session import Action, Frame, Rejected

BLANK_TITLE = "Untitled - Notepad"
NOTEPAD_CLASS = "Notepad"
EDIT_CLASS = "Edit"


class ClassicNotepadUnavailable(Rejected):
    """The supported classic UI was not found. No action was performed."""


def _blank_title(title):
    # Exactly the original English blank-document title; a single leading
    # unsaved marker is the only accepted variation. No pathname or fuzzy match.
    return title in (BLANK_TITLE, "*" + BLANK_TITLE)


def _minimal_environment():
    """The system editor requires no model/provider credentials."""
    allowed = {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "USERPROFILE",
        "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "ALLUSERSPROFILE",
        "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


if sys.platform == "win32":
    _WNDENUMPROC = C.WINFUNCTYPE(W.BOOL, native.HWND, native.LPARAM)
    _EnumWindows = native.bind(native.u, "EnumWindows", W.BOOL, _WNDENUMPROC, native.LPARAM)
    _EnumChildWindows = native.bind(native.u, "EnumChildWindows", W.BOOL, native.HWND,
                                    _WNDENUMPROC, native.LPARAM)
    _IsWindowEnabled = native.bind(native.u, "IsWindowEnabled", W.BOOL, native.HWND)
    _GetWindowLong = native.bind(native.u, "GetWindowLongW", W.LONG, native.HWND, C.c_int)
    _GetWindowText = native.bind(native.u, "GetWindowTextW", C.c_int,
                                  native.HWND, W.LPWSTR, C.c_int)
    _GetSystemDirectory = native.bind(native.k, "GetSystemDirectoryW", W.UINT, W.LPWSTR, W.UINT)


def _system_notepad():
    # Use the Windows system directory itself rather than PATH, aliases, shell,
    # App Execution Aliases, caller-selected program, or environment variables.
    directory = C.create_unicode_buffer(32768)
    length = _GetSystemDirectory(directory, len(directory))
    if not length or length >= len(directory):
        raise Rejected("Windows system directory could not be established.")
    executable = os.path.join(directory.value, "notepad.exe")
    if not os.path.isabs(executable) or not os.path.isfile(executable):
        raise ClassicNotepadUnavailable("The system Notepad executable is unavailable.")
    return executable


def _class_name(hwnd):
    name = C.create_unicode_buffer(128)
    if not native.GetClassName(hwnd, name, len(name)):
        raise Rejected("Notepad window identity is no longer valid.")
    return name.value


def _title(hwnd):
    title = C.create_unicode_buffer(512)
    length = _GetWindowText(hwnd, title, len(title))
    if not length or length >= len(title) - 1:
        raise Rejected("Notepad document title could not be established.")
    return title.value


def _pid(hwnd):
    # Unlike GetWindowText/WM_GETTEXT, this only reads window ownership metadata.
    pid = W.DWORD()
    if not native.GetPid(hwnd, C.byref(pid)):
        return None
    return pid.value


def _visible_process_windows(pid):
    handles = []

    @_WNDENUMPROC
    def collect(hwnd, _):
        if _pid(hwnd) == pid and native.IsWindowVisible(hwnd):
            handles.append(hwnd)
        return True

    if not _EnumWindows(collect, 0):
        raise Rejected("Unable to establish Notepad window identity.")
    return handles


def _direct_edit_children(hwnd, pid):
    handles = []
    invalid = []

    @_WNDENUMPROC
    def collect(child, _):
        if native.GetParent(child) == hwnd:
            try:
                if _class_name(child) == EDIT_CLASS:
                    if _pid(child) != pid:
                        invalid.append(child)
                    else:
                        handles.append(child)
            except Rejected:
                invalid.append(child)
        return True

    # EnumChildWindows reports zero even for successful enumeration with no
    # children. The strict one-child condition below remains the safety gate.
    _EnumChildWindows(hwnd, collect, 0)
    if invalid:
        raise Rejected("Notepad child identity changed.")
    return handles


class ClassicNotepadTarget(native.WorkspaceTarget):
    """Bounded editing of one new classic Notepad draft; no save/open/menu actions."""

    control_names = ("note",)

    def __init__(self):
        native.ensure_windows()
        executable = _system_notepad()
        self.nonce = secrets.token_hex(16)
        self.title = BLANK_TITLE
        self.hwnd = None
        self._edit = None
        self._closed = False
        try:
            self.proc = subprocess.Popen(
                [executable], executable=executable, shell=False,
                cwd=os.path.dirname(executable), env=_minimal_environment(),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            raise Rejected("Unable to start the system Notepad.") from None

        # A modern packaged app may hand off to a different process. Never
        # follow that process, window or document, even if it looks identical.
        deadline = time.monotonic() + 4
        unsupported_surface_observed = False
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                break
            visible = _visible_process_windows(self.proc.pid)
            if len(visible) == 1:
                hwnd = visible[0]
                try:
                    title = _title(hwnd)
                    if (_class_name(hwnd) != NOTEPAD_CLASS or title != self.title):
                        unsupported_surface_observed = True
                        time.sleep(0.05)
                        continue
                    if native.IsIconic(hwnd) or not _IsWindowEnabled(hwnd):
                        time.sleep(0.05)
                        continue
                    edits = _direct_edit_children(hwnd, self.proc.pid)
                    if len(edits) != 1:
                        unsupported_surface_observed = True
                        time.sleep(0.05)
                        continue
                    edit = edits[0]
                    if not native.IsWindowVisible(edit) or not _IsWindowEnabled(edit):
                        time.sleep(0.05)
                        continue
                    style = _GetWindowLong(edit, -16)
                    if not style & 0x0004 or style & 0x0800:
                        unsupported_surface_observed = True
                        time.sleep(0.05)
                        continue
                except Rejected:
                    # Wait for transient initialization, but do not conceal
                    # failure of the actual validated Edit readback below.
                    time.sleep(0.05)
                    continue
                self.hwnd, self._edit = hwnd, edit
                try:
                    if self.state() != {"note": ""} or _title(hwnd) != self.title:
                        raise ClassicNotepadUnavailable(
                            "Notepad was not a new blank document. It remains open; no attachment.")
                    return
                except Rejected:
                    self.close()
                    raise
            time.sleep(0.05)
        handed_off = self.proc.poll() is not None
        self.close()
        if handed_off or unsupported_surface_observed:
            raise ClassicNotepadUnavailable(
                "English classic Notepad with a new blank Edit control was not found. "
                "Modern/packaged/localized Notepad is unsupported; any launched window remains open.")
        raise Rejected("New Notepad did not become available as an enabled visible draft within four seconds.")

    def _window(self):
        if self._closed or self.proc.poll() is not None or not self.hwnd or not native.IsWindow(self.hwnd):
            raise Rejected("Selected Notepad draft was closed or detached.")
        hwnd = self.hwnd
        if (_pid(hwnd) != self.proc.pid or _class_name(hwnd) != NOTEPAD_CLASS
                or not _blank_title(_title(hwnd))):
            raise Rejected("Notepad no longer matches the original blank draft. Open a new target.")
        if (not native.IsWindowVisible(hwnd) or native.IsIconic(hwnd)
                or not _IsWindowEnabled(hwnd) or _visible_process_windows(self.proc.pid) != [hwnd]):
            raise Rejected("Restore Notepad and dismiss any dialogs before continuing.")
        return hwnd

    def _control(self, name):
        if name != "note":
            raise Rejected("Only the selected Notepad Edit control is supported.")
        hwnd = self._window()
        edit = self._edit
        if (not edit or not native.IsWindow(edit) or native.GetParent(edit) != hwnd
                or _pid(edit) != self.proc.pid or _class_name(edit) != EDIT_CLASS
                or _direct_edit_children(hwnd, self.proc.pid) != [edit]
                or not native.IsWindowVisible(edit) or not _IsWindowEnabled(edit)):
            raise Rejected("Notepad Edit control identity changed.")
        style = _GetWindowLong(edit, -16)  # GWL_STYLE
        if not style & 0x0004 or style & 0x0800:  # ES_MULTILINE, ES_READONLY
            raise Rejected("Notepad Edit must be writable and multiline.")
        return edit

    def state(self):
        edit = self._control("note")
        note = validate_note(self._text(edit))
        if note and _title(self._window()) == BLANK_TITLE and not native.send(edit, 0x00B8):
            raise Rejected("Nonempty draft without an unsaved marker; detach from Notepad.")
        # The title and selected direct Edit must still be valid after readback.
        if self._control("note") != edit:
            raise Rejected("Notepad changed while reading the draft.")
        return {"note": note}

    def capture(self):
        # Reuse the bounded, native PrintWindow(CLIENTONLY) capture of this
        # exact HWND. Only the one selected control appears in the frame.
        title = _title(self._window())
        frame = super().capture()
        if (_title(self._window()) != title or frame.controls != self.control_names):
            raise Rejected("Notepad changed during capture.")
        # Include the unsaved marker even though the title bar is not captured.
        digest = sha256(repr((frame.state_digest, title)).encode("utf-8")).hexdigest()
        return replace(frame, state_digest=digest)

    def _replace_note(self, text):
        edit = self._control("note")
        buffer = C.create_unicode_buffer(text.replace("\n", "\r\n"))
        # Normal multiline Edit replacement: select all and replace with undo
        # enabled. WM_SETTEXT suppresses EN_CHANGE and can clear undo/dirty
        # state, so it is deliberately not used on external Notepad.
        native.send(edit, 0x00B1, 0, -1)  # EM_SETSEL on this exact Edit
        if self._control("note") != edit:
            raise Rejected("Notepad Edit changed during selection.")
        native.send(edit, 0x00C2, 1, C.cast(buffer, C.c_void_p).value)  # EM_REPLACESEL, undoable
        if self.state()["note"] != text:
            raise Rejected("Notepad replacement could not be verified; inspect your draft manually.")
        if not native.send(edit, 0x00B8):  # EM_GETMODIFY
            raise Rejected("Notepad draft changed but unsaved state was not verified. Save manually if needed.")

    def execute(self, action: Action, observed_frame: Frame):
        action.validate()
        if action.kind != "type" or action.control != "note":
            raise Rejected("Only replacing the selected blank Notepad note is supported.")
        fresh = self.capture()
        if (fresh.target != observed_frame.target or fresh.approval_digest != observed_frame.approval_digest
                or fresh.controls != self.control_names):
            raise Rejected("Notepad changed; review a fresh capture.")
        self._replace_note(action.text)

    def import_note_by_user(self, text):
        # Console calls this only after a separate manual file selection and
        # explicit confirmation. No paths or file operations cross this boundary.
        self._replace_note(validate_note(text))

    def close(self):
        # Never close or terminate a user's external editor, including on
        # unsupported modern/packaged startup. The draft remains user-owned.
        self._closed = True
        self.hwnd = self._edit = None
