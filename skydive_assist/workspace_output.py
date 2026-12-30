"""One local, explicitly reviewed new workspace output. No general file access.

The local application opens and pins a user-picked existing directory, shows
an exact relative destination and complete UTF-8 content, and mints one
review-specific approval only after the human confirms. A planner has no
filesystem handle, overwrite/delete/move operation or path authority.

Linux supports only direct-child exclusive text creation and independently
reopens and reads the created file. Linux directory creation is unavailable:
mkdirat does not return the new directory handle, so readback could attest a
concurrently substituted directory. Windows uses its separate native handle
backend, which returns the actual created directory handle. Failure after creation is always uncertain; never automatically delete
or retry a possibly created output.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
import re
import secrets
import stat
import sys
import threading
import time
import unicodedata

from .session import Rejected

MAX_PATH_PARTS = 8
MAX_PART_LENGTH = 128
MAX_TEXT_BYTES = 65_536
MAX_REVIEW_AGE = 120.0
_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} |
    {stem+digit for stem in ("COM", "LPT") for digit in "123456789¹²³"})
_FORBIDDEN = frozenset('/\\:<>|?*"~')
_UNCERTAIN = ("Output may have been created but exact verification failed or was cancelled. "
              "Inspect the selected workspace; no automatic deletion or retry.")


def validate_parts(parts, kind=None):
    """Strict portable relative components; no devices, ADS or path aliases."""
    if (type(parts) is not tuple or not 1 <= len(parts) <= MAX_PATH_PARTS
            or kind not in (None, "directory", "text")):
        raise Rejected("Choose a valid new relative workspace destination.")
    for part in parts:
        if (type(part) is not str or not 1 <= len(part) <= MAX_PART_LENGTH
                or unicodedata.normalize("NFC", part) != part
                or not part.isprintable() or part[0] in " ." or part[-1] in " ."
                or any(c in _FORBIDDEN for c in part)
                or part.split(".",1)[0].rstrip(" .").upper() in _RESERVED):
            raise Rejected("Unsafe workspace path component. Use ordinary names without aliases or traversal.")
    if kind == "text" and not parts[-1].casefold().endswith(".txt"):
        raise Rejected("Only a new plain .txt output is supported.")
    return parts


def parse_relative(relative, kind):
    if type(relative) is not str or not 1 <= len(relative) <= MAX_PATH_PARTS*(MAX_PART_LENGTH+1):
        raise Rejected("Choose a valid bounded relative workspace destination.")
    # Both familiar separators accepted; absolute paths and empty components
    # fail validate_parts, so no silent normalization of user intent.
    return validate_parts(tuple(re.split(r"[\\/]",relative)),kind)


def validate_text(text):
    if (type(text) is not str or len(text) > MAX_TEXT_BYTES
            or any(not c.isprintable() and c not in "\n\r\t" for c in text)):
        raise Rejected("Plain UTF-8 text contains unsupported control characters or is too large.")
    try:
        data=text.encode("utf-8",errors="strict")
    except UnicodeError:
        raise Rejected("Text is not valid UTF-8.") from None
    if len(data)>MAX_TEXT_BYTES:
        raise Rejected("Plain UTF-8 text exceeds the bounded byte limit.")
    return data


def _cancel_check(cancelled):
    try:
        if cancelled() is not False:
            raise Rejected("Workspace output cancelled; no further operation authorized.")
    except Rejected:
        raise
    except Exception:
        raise Rejected("Workspace cancellation guard unavailable.") from None


@dataclass(frozen=True)
class WorkspaceEvidence:
    parts: tuple[str,...]
    kind: str
    size: int
    sha256: str | None


@dataclass(frozen=True)
class WorkspaceReview:
    root: str
    kind: str
    parts: tuple[str,...]
    text: str
    size: int
    sha256: str | None
    revision: str
    prepared_at: float


@dataclass(frozen=True)
class WorkspaceApproval:
    revision: str
    approved_at: float


class _LinuxWorkspaceRoot:
    """Exact user-owned directory object pinned by no-follow dir_fd handles."""
    def __init__(self, path):
        if (sys.platform != "linux" or not hasattr(os,"O_NOFOLLOW") or os.geteuid()==0
                or type(path) is not str or not os.path.isabs(path) or "\x00" in path):
            raise Rejected("Choose an existing local workspace directory.")
        normalized=os.path.normpath(path)
        if normalized==os.path.sep or os.path.realpath(normalized)!=normalized:
            raise Rejected("Workspace must be a specific canonical directory, not root or a symlink.")
        self.root_path=normalized
        self._fd=None
        try:
            self._fd=self._open_absolute()
            root=os.fstat(self._fd)
            self._safe_dir(root)
            self._root_identity=self._identity(root)
            self.check()
        except (OSError,Rejected):
            self.close()
            raise Rejected("Selected workspace identity or local ownership could not be verified.") from None

    @staticmethod
    def _identity(st):
        return st.st_dev,st.st_ino

    @staticmethod
    def _safe_dir(st):
        if (not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o022):
            raise Rejected("Workspace directories must be locally owned and not writable by other users.")

    @staticmethod
    def _dir_flags():
        return os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC

    def _open_absolute(self):
        # Open each ancestor from the filesystem root with O_NOFOLLOW; no
        # string-based path write and no following links even under races.
        fd=os.open(os.path.sep,self._dir_flags())
        try:
            for part in self.root_path.split(os.path.sep)[1:]:
                child=os.open(part,self._dir_flags(),dir_fd=fd)
                os.close(fd)
                fd=child
            return fd
        except BaseException:
            os.close(fd)
            raise

    def check(self):
        if self._fd is None:
            raise Rejected("Selected workspace is closed.")
        other=None
        try:
            pinned=os.fstat(self._fd)
            self._safe_dir(pinned)
            other=self._open_absolute()
            current=os.fstat(other)
            self._safe_dir(current)
            if self._identity(pinned)!=self._root_identity or self._identity(current)!=self._root_identity:
                raise Rejected("Workspace location changed after selection.")
        except OSError:
            raise Rejected("Workspace location cannot be reverified.") from None
        finally:
            if other is not None:os.close(other)

    def _parent(self, parts):
        # Linux dir_fd pins the authorized directory OBJECT. A nested parent
        # could be renamed out of it by another same-UID process between a
        # path check and mkdir/openat. This backend therefore writes only a
        # direct child of the selected object. To write into a subfolder,
        # explicitly select/review that existing folder as a new root. A root
        # relocation is still detected before/after, with uncertain failure
        # if it races creation; Linux does not promise protection against all
        # concurrent same-UID rename attacks on the displayed path.
        if len(parts)!=1:
            raise Rejected("Linux workspace writes require a direct child. Select the existing subfolder as the new workspace root.")
        self.check()
        return os.dup(self._fd)

    def _check_parent(self, parts, parent):
        fresh=self._parent(parts)
        try:
            if self._identity(os.fstat(parent))!=self._identity(os.fstat(fresh)):
                raise Rejected("Workspace destination parent changed after verification.")
        finally:
            os.close(fresh)

    @staticmethod
    def _same_entry(parent,name,opened):
        a=os.fstat(opened)
        b=os.stat(name,dir_fd=parent,follow_symlinks=False)
        if ((a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino) or a.st_nlink!=b.st_nlink
                or a.st_size!=b.st_size or not stat.S_ISREG(b.st_mode)):
            raise Rejected("Created output no longer matches its exact destination.")
        return a

    def create_directory(self,parts,*,cancelled=lambda:False):
        # mkdirat cannot exclusively create AND return a pinned handle to
        # the exact new directory. Opening it afterward may attest a different
        # preexisting object substituted by a same-UID concurrent rename.
        # No mutation or callback runs through this unsupported backend path.
        raise Rejected("Linux directory creation is unavailable because exact new-directory identity cannot be verified without a race.")

    def create_text(self,parts,text,*,cancelled=lambda:False):
        validate_parts(parts,"text")
        data=validate_text(text)
        _cancel_check(cancelled)
        parent=self._parent(parts)
        writer=reader=None
        created=False
        try:
            self._check_parent(parts,parent)
            _cancel_check(cancelled)
            writer=os.open(parts[-1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                           0o600,dir_fd=parent)
            created=True
            original=os.fstat(writer)
            expected=self._identity(original)
            if not stat.S_ISREG(original.st_mode) or original.st_nlink!=1:
                raise Rejected("New text descriptor did not match an exclusive regular file.")
            offset=0
            while offset<len(data):
                _cancel_check(cancelled)
                written=os.write(writer,data[offset:offset+4096])
                if written<=0:raise Rejected("Short text output write.")
                offset+=written
            _cancel_check(cancelled)
            os.fsync(writer)
            # Keep the exclusive-create handle pinned throughout separate
            # readback. A concurrent same-UID unlink/rename cannot release
            # its inode for reuse while we compare that exact identity with
            # the newly opened read-only descriptor and the directory entry.
            pinned=os.fstat(writer)
            if (self._identity(pinned)!=expected or pinned.st_nlink!=1
                    or not stat.S_ISREG(pinned.st_mode) or pinned.st_size!=len(data)):
                raise Rejected("Created text handle identity or link count changed before readback.")
            # Independent no-follow reopening and actual byte readback,
            # using the same exact pinned destination and object identity.
            _cancel_check(cancelled)
            reader=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=parent)
            actual=self._same_entry(parent,parts[-1],reader)
            if (not stat.S_ISREG(actual.st_mode) or actual.st_nlink!=1 or
                    self._identity(actual)!=expected or actual.st_size!=len(data)):
                raise Rejected("Created text identity or byte count did not verify.")
            result=bytearray()
            while len(result)<=len(data):
                _cancel_check(cancelled)
                chunk=os.read(reader,min(4096,len(data)+1-len(result)))
                if not chunk:break
                result.extend(chunk)
            if bytes(result)!=data:raise Rejected("Created text bytes did not verify.")
            self._check_parent(parts,parent)
            pinned=os.fstat(writer)
            actual=self._same_entry(parent,parts[-1],reader)
            if (not stat.S_ISREG(pinned.st_mode) or not stat.S_ISREG(actual.st_mode)
                    or self._identity(pinned)!=expected or self._identity(actual)!=expected
                    or pinned.st_nlink!=1 or actual.st_nlink!=1
                    or pinned.st_size!=len(data) or actual.st_size!=len(data)):
                raise Rejected("Created text handle or destination changed after readback.")
            _cancel_check(cancelled)
            return WorkspaceEvidence(parts,"text",len(result),sha256(result).hexdigest())
        except (OSError,Rejected):
            if created:raise Rejected(_UNCERTAIN) from None
            raise Rejected("Could not create a new text file. Existing destinations are never overwritten.") from None
        finally:
            if writer is not None:os.close(writer)
            if reader is not None:os.close(reader)
            os.close(parent)

    def close(self):
        fd=self._fd
        self._fd=None
        if fd is not None:os.close(fd)

    def __enter__(self):return self
    def __exit__(self,*_args):self.close()


class WorkspaceOutput:
    """Local review/approval controller. A selected root authorizes one output."""
    def __init__(self, root_path, *, clock=time.monotonic):
        if not callable(clock):raise Rejected("Workspace review clock unavailable.")
        if sys.platform=="win32":
            from .workspace_native import WorkspaceRoot
            backend=WorkspaceRoot(root_path)
        elif sys.platform=="linux":
            backend=_LinuxWorkspaceRoot(root_path)
        else:
            raise Rejected("Local workspace output backend is unavailable on this platform.")
        self._backend=backend
        self._root=backend.root_path
        self._clock=clock
        self._lock=threading.Lock()
        self._closed=threading.Event()
        self._spent=False
        self._review=None
        self._approval=None

    @property
    def root(self):return self._root

    def _active(self):
        if self._closed.is_set() or self._spent:
            raise Rejected("Workspace output scope has ended. Select and review a new destination.")

    def _fresh(self,review):
        if (type(review) is not WorkspaceReview or review is not self._review
                or not 0<=self._clock()-review.prepared_at<=MAX_REVIEW_AGE):
            raise Rejected("Exact workspace review expired or changed. Prepare again.")
        self._backend.check()

    def prepare(self,kind,relative,text=""):
        with self._lock:
            self._active()
            self._review=self._approval=None
            if type(kind) is not str or kind not in ("directory","text"):
                raise Rejected("Only a new directory or plain text file is supported.")
            if kind=="directory" and sys.platform=="linux":
                raise Rejected("Linux directory creation is unavailable because exact new-directory identity cannot be verified without a race.")
            parts=parse_relative(relative,kind)
            if sys.platform=="linux" and len(parts)!=1:
                raise Rejected("Linux workspace writes require a direct child. Select the existing subfolder as the new workspace root.")
            if kind=="directory":
                if text!="" or type(text) is not str:raise Rejected("A directory has no text content.")
                size,digest=0,None
            else:
                raw=validate_text(text)
                size,digest=len(raw),sha256(raw).hexdigest()
            self._backend.check()
            self._active()
            self._review=WorkspaceReview(self.root,kind,parts,text,size,digest,secrets.token_hex(16),self._clock())
            return self._review

    def approve(self,review,*,confirmed=False):
        """Called by local UI only, after showing exact path and full content."""
        with self._lock:
            self._active()
            self._approval=None
            if confirmed is not True:raise Rejected("Explicit local workspace confirmation is required.")
            self._fresh(review)
            self._active()
            self._approval=WorkspaceApproval(review.revision,self._clock())
            return self._approval

    def execute(self,review,approval,*,cancelled=lambda:False):
        """Consumes the exact approval once; no fallback or repeat after failure."""
        if not callable(cancelled):raise Rejected("Workspace cancellation guard required.")
        if not self._lock.acquire(blocking=False):raise Rejected("Another workspace output is active; nothing queued.")
        begun=False
        def stopped():
            if self._closed.is_set():return True
            try:return cancelled() is not False
            except Exception:return True
        try:
            self._active()
            self._fresh(review)
            if (type(approval) is not WorkspaceApproval or approval is not self._approval
                    or approval.revision!=review.revision
                    or not 0<=self._clock()-approval.approved_at<=MAX_REVIEW_AGE):
                raise Rejected("Exact local workspace approval is missing or stale.")
            # Consume before any operation; even an interrupted or refused
            # write requires new local review. A stale object never revives.
            self._spent=True
            self._approval=self._review=None
            _cancel_check(stopped)
            self._backend.check()
            _cancel_check(stopped)
            begun=True
            if review.kind=="directory":
                result=self._backend.create_directory(review.parts,cancelled=stopped)
            else:
                result=self._backend.create_text(review.parts,review.text,cancelled=stopped)
            expected=WorkspaceEvidence(review.parts,review.kind,review.size,review.sha256)
            if (type(result) is not WorkspaceEvidence or type(result.kind) is not str
                    or type(result.parts) is not tuple or type(result.size) is not int
                    or (result.sha256 is not None and type(result.sha256) is not str)
                    or result!=expected):
                raise Rejected(_UNCERTAIN)
            try:
                self._backend.check()
                _cancel_check(stopped)
            except Rejected:
                raise Rejected(_UNCERTAIN) from None
            return result
        except Rejected:
            raise
        except Exception:
            if begun:raise Rejected(_UNCERTAIN) from None
            raise Rejected("Local workspace operation failed before creating output.") from None
        finally:
            # Always retire this single-operation scope, even malformed or
            # declined execution. No destructive cleanup of created outputs.
            self._spent=True
            self._approval=self._review=None
            self._closed.set()
            try:self._backend.close()
            finally:self._lock.release()

    def close(self):
        self._closed.set()
        # Don't wait on a blocked filesystem call or close active file handles
        # under a writer; execute's finally retires backend after cleanup.
        if self._lock.acquire(blocking=False):
            try:self._backend.close()
            finally:self._lock.release()

    def __enter__(self):return self
    def __exit__(self,*_args):self.close()
