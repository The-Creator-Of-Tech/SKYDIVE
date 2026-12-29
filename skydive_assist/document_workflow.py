"""User-confirmed, bounded document workflow on the owned native workspace.

The UI creates/selects a new blank WorkspaceTarget and explicitly confirms
that a document task should begin. Every model-proposed edit continues to
require Session approval. Only the UI's manually selected, new local .txt
path may reach save_verified(); this is not a callable model tool. No
workflow crosses target identity or writes any working files automatically.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import stat
import sys

from .notes import MAX_NOTE_BYTES, save_note, validate_note
from .session import Action, Proposal, Rejected, Session
from .win32 import WorkspaceTarget


@dataclass(frozen=True, slots=True)
class DocumentContext:
    task_id: str
    target_id: str
    target_pid: int
    target_hwnd: int
    purpose: str


@dataclass(frozen=True, slots=True)
class DocumentProgress:
    context: DocumentContext
    stage: str
    revision: int
    note_chars: int
    note_sha256: str


@dataclass(frozen=True, slots=True)
class DocumentSaveResult:
    path: str
    sha256: str
    bytes_written: int
    progress: DocumentProgress


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _get_windows_drive_type(root):
    # Query the OS drive root, not just its lexical drive letter. Mapped
    # network drives have ordinary-looking letters but return DRIVE_REMOTE.
    import ctypes
    from ctypes import wintypes
    query = ctypes.WinDLL("kernel32", use_last_error=True).GetDriveTypeW
    query.argtypes = [wintypes.LPCWSTR]
    query.restype = wintypes.UINT
    return query(root)


def _require_local_windows_drive(drive):
    if not isinstance(drive, str) or not re.fullmatch(r"[A-Za-z]:", drive):
        raise Rejected("Choose an ordinary local fixed or removable drive.")
    try:
        kind = _get_windows_drive_type(drive + "\\")
    except (AttributeError, OSError):
        raise Rejected("The selected Windows drive type could not be verified.") from None
    if kind not in (2, 3):  # DRIVE_REMOVABLE or DRIVE_FIXED only
        raise Rejected("Only verified local fixed or removable drives are supported.")


def _parent_snapshot(path):
    """Check every existing ancestor without following links or junctions.

    Repeat this immediately before creation/readback and compare directory
    identities. This is a conservative local-path check, not an atomic
    filesystem sandbox against concurrent same-user directory replacement.
    """
    path = Path(path)
    if not path.is_absolute():
        raise Rejected("Choose an absolute local document path.")
    if sys.platform == "win32":
        _require_local_windows_drive(path.drive)
    identities = []
    try:
        for parent in reversed(path.parents):
            info = parent.lstat()
            if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
                raise Rejected("The selected output directory includes a link, junction or non-directory.")
            identities.append((str(parent), info.st_dev, info.st_ino))
        # Reject names that Windows resolves through an alias or paths whose
        # containing directory/leaf resolves somewhere else. Missing output
        # leaves are permitted, but all parent directories must already exist.
        resolved_parent = path.parent.resolve(strict=True)
        resolved_output = path.resolve(strict=False)
        if (os.path.normcase(str(resolved_parent)) != os.path.normcase(str(path.parent))
                or os.path.normcase(str(resolved_output)) != os.path.normcase(str(path))):
            raise Rejected("The resolved document path does not match the selected local path.")
    except (OSError, RuntimeError) as exc:
        if isinstance(exc, Rejected):
            raise
        raise Rejected("The selected local parent directories could not be verified.") from None
    return tuple(identities)


def _selected_path(path):
    """Check a UI-selected absolute local .txt path, not a model-produced path."""
    try:
        raw = os.fspath(path)
    except TypeError:
        raise Rejected("Select a new text file using the file dialog.") from None
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise Rejected("Select a new text file using the file dialog.")
    selected = Path(raw)
    if (not selected.is_absolute() or selected.suffix.lower() != ".txt"
            or ".." in selected.parts or selected.name.endswith((" ", "."))):
        raise Rejected("Choose an absolute path to a new local .txt file.")
    if sys.platform == "win32":
        drive, tail = ntpath.splitdrive(raw)
        # Reject UNC, device namespaces, drive-relative paths and NTFS ADS.
        if (not re.fullmatch(r"[A-Za-z]:", drive) or ":" in tail
                or PureWindowsPath(raw).is_reserved()
                or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                       for part in selected.parts[1:])):
            raise Rejected("Choose an ordinary local .txt file, not a device, stream or network path.")
    _parent_snapshot(selected)
    return selected


def _regular_identity(path):
    """Identify the just-created file without following a replacement link."""
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        raise Rejected("The selected output is not a verified ordinary file.")
    return info


def _verify_saved_bytes(path, expected, expected_parents=None):
    """Bounded exact independent readback of the user-selected output."""
    if not isinstance(expected, bytes) or len(expected) > MAX_NOTE_BYTES:
        raise Rejected("Document byte length exceeds the verification limit.")
    path = _selected_path(path)
    parents = _parent_snapshot(path)
    if expected_parents is not None and parents != expected_parents:
        raise Rejected("The selected output directory changed before readback.")
    try:
        before = _regular_identity(path)
        if _parent_snapshot(path) != parents:
            raise Rejected("The selected output directory changed before readback.")
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            # A link or external replacement between lstat/open must not cause
            # a read of some other file. Read only the opened verified identity.
            if (not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened)
                    or opened.st_size != len(expected) or _parent_snapshot(path) != parents):
                raise Rejected("The selected output changed before readback.")
            actual = stream.read(len(expected) + 1)
            after_open = os.fstat(stream.fileno())
            if not os.path.samestat(opened, after_open) or after_open.st_size != len(expected):
                raise Rejected("The selected output changed during readback.")
        final = _regular_identity(path)
        if (not os.path.samestat(before, final) or final.st_size != len(expected)
                or _parent_snapshot(path) != parents):
            raise Rejected("The selected output changed during readback.")
    except OSError:
        raise Rejected("Unable to independently read the newly created output.") from None
    expected_hash = sha256(expected).hexdigest()
    actual_hash = sha256(actual).hexdigest()
    if actual != expected or actual_hash != expected_hash:
        raise Rejected("Saved file bytes did not match the verified draft.")
    return actual_hash, len(actual)


class DocumentWorkflow:
    """One document task and one exact owned native application instance."""

    @classmethod
    def begin(cls, target, *, confirmed=False, purpose="New text document"):
        return cls(target, confirmed=confirmed, purpose=purpose)

    def __init__(self, target, *, confirmed=False, purpose="New text document"):
        if confirmed is not True:
            raise Rejected("Confirm starting a new blank document first.")
        if type(target) is not WorkspaceTarget:
            raise Rejected("Document tasks require a newly created owned native workspace.")
        if (not isinstance(purpose, str) or not 1 <= len(purpose.strip()) <= 160
                or not purpose.isprintable()):
            raise Rejected("Use a short plain-text description of this document task.")
        hwnd = target._window()  # native ownership, title, visibility and process checks
        if (not isinstance(target.nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", target.nonce)
                or type(target.proc.pid) is not int or target.proc.pid <= 0
                or type(hwnd) is not int or hwnd <= 0):
            raise Rejected("The native document target identity could not be established.")
        self._target = target
        self._context = DocumentContext(secrets.token_hex(16), target.nonce, target.proc.pid,
                                        hwnd, purpose.strip())
        # Do not blank/overwrite an existing document to start a workflow.
        if self._read_note(target) != "":
            raise Rejected("The selected workspace is not blank; start a separate new document.")
        self._progress = DocumentProgress(self._context, "blank", 0, 0, _digest(""))

    @property
    def context(self):
        return self._context

    @property
    def progress(self):
        return self._progress

    def _bound(self, target):
        if (target is not self._target or type(target) is not WorkspaceTarget
                or target.nonce != self._context.target_id
                or target.proc.pid != self._context.target_pid
                or target._window() != self._context.target_hwnd):
            raise Rejected("This document task is tied to its original native workspace.")

    def _read_note(self, target):
        self._bound(target)
        state = target.state()  # real native WM_GETTEXT readback of the selected note
        if not isinstance(state, dict) or "note" not in state:
            raise Rejected("Native document content could not be verified.")
        text = validate_note(state["note"])
        if state["note"] != text:
            raise Rejected("Native document is not an exact supported plain-text value.")
        self._bound(target)
        return text

    def _active(self):
        if self._progress.stage in {"saved", "cancelled"}:
            raise Rejected("This document task has ended; start a new confirmed workflow.")

    def apply_approved_edit(self, target, session, proposal):
        """Called by the UI approve button instead of a raw Session.approve.

        The actual one-time session approval happens here, before any stage can
        advance. Fresh native readback must exactly equal the approved edit.
        """
        self._active()
        self._bound(target)
        if (type(session) is not Session or type(proposal) is not Proposal
                or proposal.target != self._context.target_id
                or proposal.generation != session.generation
                or not isinstance(proposal.token, str) or type(proposal.action) is not Action):
            raise Rejected("A live one-time approval for this document is required.")
        proposal.action.validate()
        if proposal.action.kind != "type" or proposal.action.control != "note":
            raise Rejected("Document workflows support approved note edits only.")
        # Session owns the current proposal, fresh frame check and action gate.
        # Under its re-entrant lock, require the exact proposal object returned
        # by Session.propose() and the exact bound target before invoking the
        # existing one-time gate. A constructed lookalike cannot trigger a
        # different pending action; UI and session changes cannot race this
        # identity check. Only Session itself consumes an approval token.
        with session._lock:
            if session._target is not target or session._proposal is not proposal:
                raise Rejected("The current session approval is not this document edit.")
            session.approve(proposal.token)
        text = self._read_note(target)
        if text != proposal.action.text:
            raise Rejected("The native document did not match the approved edit; task stage did not advance.")
        digest = _digest(text)
        if digest != self._progress.note_sha256:
            version = self._progress.revision + 1
            self._progress = DocumentProgress(self._context, "drafted" if version == 1 else "revised",
                                              version, len(text), digest)
        return self._progress

    def save_verified(self, path, target):
        """Save only from the UI's explicit local file-save dialog selection.

        The chosen existing directory/path is never generated by a provider.
        Exclusive creation protects existing files. A successful save is not
        declared until the actual bytes are independently read and hashed.
        """
        self._active()
        self._bound(target)
        if self._progress.stage not in {"drafted", "revised"}:
            raise Rejected("Approve and verify a document draft before saving.")
        selected = _selected_path(path)
        parents = _parent_snapshot(selected)
        text = self._read_note(target)
        expected = text.encode("utf-8")
        digest = sha256(expected).hexdigest()
        if (not text or self._progress.note_chars != len(text)
                or self._progress.note_sha256 != digest):
            raise Rejected("The current native draft changed; approve an updated edit before saving.")
        # Existing files, including existing symlinks, are not overwritten.
        # If exclusive creation itself fails, notes.save_note reports the
        # failure and no workflow completion is recorded.
        if _parent_snapshot(selected) != parents:
            raise Rejected("The selected output directory changed before creation.")
        save_note(selected, text)
        try:
            actual_hash, byte_count = _verify_saved_bytes(selected, expected, parents)
            if self._read_note(target) != text:
                raise Rejected("The native draft changed during save.")
        except Rejected as exc:
            # A file may already have been created. Never delete, overwrite or
            # silently claim success after verification fails.
            raise Rejected("Output may exist, but this workflow is not verified complete: " + str(exc)) from None
        self._progress = replace(self._progress, stage="saved")
        return DocumentSaveResult(str(selected), actual_hash, byte_count, self._progress)

    def cancel(self):
        """End an unsaved task without modifying/closing its native document."""
        if self._progress.stage != "saved":
            self._progress = replace(self._progress, stage="cancelled")
        return self._progress
