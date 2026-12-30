"""One explicitly armed native Windows summary-output root, one new text leaf.

The controller supplies a current independently claimed exact output permit;
this adapter does not create that authority and never accepts model paths.
Actual creation/readback is the existing WorkspaceRoot handle-relative,
exclusive native backend. No simulated filesystem, overwrite or cleanup.
"""
from hashlib import sha256
import ntpath
import secrets
import threading

from .session import Rejected
from .workspace_native import WorkspaceRoot
from .workspace_output import WorkspaceEvidence,validate_parts,validate_text,_UNCERTAIN


class DirectSummaryOutput:
    def __init__(self,root_path,*,confirmed=False):
        """Called at the explicit local arm event, not when a model asks to save."""
        if confirmed is not True or type(root_path) is not str:
            raise Rejected("Select and explicitly authorize one exact existing local output folder.")
        self._lock=threading.Lock()
        self._closed=threading.Event()
        self._spent=False
        self._retired=False
        self._root=root_path
        # The backend itself rejects non-Windows, noncanonical/reparse paths,
        # and pins real native ancestor directory identities/handles now.
        self._backend=WorkspaceRoot(root_path)
        try:
            self._identity=self._pinned_identity()
            self._identity_key="workspace-"+sha256(repr((self._identity,secrets.token_hex(16))).encode("ascii")).hexdigest()[:32]
            self._backend_check()
        except BaseException:
            self.close()
            raise

    @property
    def root(self):
        return self._root

    @property
    def identity_key(self):
        """Opaque local one-arm handle identity; never a provider field."""
        return self._identity_key

    def _pinned_identity(self):
        try:
            identity=self._backend._chain[-1][1]
            if (type(identity) is not tuple or len(identity)!=2 or not all(type(x) is int for x in identity)
                    or identity[0]<0 or identity[1]<=0):
                raise ValueError
            return identity
        except Exception:
            raise Rejected("Pinned native output directory identity unavailable.") from None

    def _backend_check(self):
        # Only case and path-separator spelling differ in the existing
        # WorkspaceRoot canonical representation. No collapsing aliases.
        if (type(self._backend.root_path) is not str or
                ntpath.normcase(self._backend.root_path)!=ntpath.normcase(self._root.replace("/","\\"))
                or self._backend.check() is not True or self._pinned_identity()!=self._identity):
            raise Rejected("The pinned local output root changed or failed verification.")

    def _active(self):
        if self._closed.is_set() or self._spent:
            raise Rejected("The armed output root is closed or already used. Re-arm explicitly.")

    def check(self):
        """Bounded lifetime/identity gate; no output or separate local approval."""
        if not self._lock.acquire(blocking=False):
            raise Rejected("A direct summary output is active; nothing queued.")
        try:
            self._active();self._backend_check();self._active()
            return True
        finally:
            try:
                if self._closed.is_set():self._retire()
            finally:self._lock.release()

    def _retire(self):
        if not self._retired:
            self._retired=True
            self._backend.close()

    def create(self,leaf,text,cancel,*,guard_ok=None):
        """Consume a one-use scope for the exact user-authorized leaf and summary.

        The caller's independent permit must authorize `leaf` and exact text;
        guard_ok is a current local action/cancellation predicate. Once native
        creation may have dispatched, failed verification is uncertainty, not
        permission to retry or delete the possibly created file.
        """
        if not isinstance(cancel,threading.Event) or not callable(guard_ok):
            raise Rejected("Direct summary output requires a current local permit and cancellation guard.")
        if not self._lock.acquire(blocking=False):
            raise Rejected("A direct summary output is active; nothing queued.")
        begun=False
        def stopped():
            try:return self._closed.is_set() or cancel.is_set() or guard_ok() is not True
            except Exception:return True
        def guard():
            if stopped():
                raise Rejected(_UNCERTAIN if begun else "Direct summary output stopped before native creation.")
        try:
            self._active()
            self._spent=True
            parts=validate_parts((leaf,),"text")
            data=validate_text(text)
            if not data or not text.strip():
                raise Rejected("A nonempty previously authorized plain-text summary is required.")
            expected=WorkspaceEvidence(parts,"text",len(data),sha256(data).hexdigest())
            guard();self._backend_check();guard()
            begun=True
            # Native backend checks the same cancellation predicate directly
            # before exclusive create/write/flush/read and verifies bytes on
            # the exact created native handle. No path reopen after release.
            receipt=self._backend.create_text(parts,text,cancelled=stopped)
            if (type(receipt) is not WorkspaceEvidence or type(receipt.parts) is not tuple
                    or type(receipt.kind) is not str or type(receipt.size) is not int
                    or type(receipt.sha256) is not str or receipt!=expected):
                raise Rejected(_UNCERTAIN)
            try:self._backend_check()
            except Rejected:raise Rejected(_UNCERTAIN) from None
            guard()
            return receipt
        except Rejected:
            # The native backend independently knows whether exclusive
            # creation was attempted and preserves its own uncertainty text.
            raise
        except Exception:
            raise Rejected(_UNCERTAIN if begun else "Direct summary output failed before native creation.") from None
        finally:
            self._spent=True;self._closed.set()
            try:self._retire()
            finally:self._lock.release()

    def close(self):
        self._closed.set()
        # Never close native file/directory handles under an active writer or
        # block a UI/Stop path on a stalled native call; create's finally
        # retires that backend after it returns.
        if self._lock.acquire(blocking=False):
            try:self._retire()
            finally:self._lock.release()

    def __enter__(self):return self
    def __exit__(self,*_args):self.close()
