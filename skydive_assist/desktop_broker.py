"""Task-scoped trust boundary for independently verified Windows adapters.

Only the controller constructs TaskAuthorization after explicit user consent.
Model proposals are untrusted and cannot choose scope, approved query, draft,
or output path. Native actions and observations are received from the selected
local adapter, never synthesized from a model completion.
"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import math
import ntpath
from pathlib import PureWindowsPath
import re
import secrets
import threading
import time
import weakref
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

from .session import Rejected

MAX_IMAGE_BYTES = 4_000_000
MAX_PIXELS = 16_000_000
MAX_FRAME_AGE = 10.0
MAX_STALE_RETRIES = 2
MAX_OBSERVATIONS = 128
PREVIEW_INTERVAL = 1.0
APPS = frozenset({"chrome", "notepad"})
APP_AFFORDANCES = {
    "chrome": frozenset({"chrome_address", "chrome_results"}),
    "notepad": frozenset({"notepad_edit", "notepad_save"}),
}
NATIVE_KINDS = {"search": "chrome_address",
                "replace_text": "notepad_edit",
                "save_as": "notepad_save"}


@dataclass(frozen=True)
class DesktopIdentity:
    app: str
    hwnd: int
    pid: int
    creation_time: int
    executable: str
    nonce: str
    # ``app='chrome'`` is the legacy internal public Chromium task lane,
    # not the actual browser product. Edge must never be silently relabelled.
    browser_engine: str = ""

    def __post_init__(self):
        if self.app == "chrome" and self.browser_engine == "":
            object.__setattr__(self, "browser_engine", "chrome")


@dataclass(frozen=True)
class DesktopAffordance:
    id: str
    bounds: tuple[int, int, int, int]
    value: str = ""


@dataclass(frozen=True)
class DesktopFrame:
    identity: DesktopIdentity
    revision: str
    captured_at: float
    state_digest: str
    png: bytes
    width: int
    height: int
    affordances: tuple[DesktopAffordance, ...] = ()
    settled: bool = False
    verified_text: str = ""
    verified_url: str = ""
    saved_path: str = ""
    saved_sha256: str = ""


@dataclass(frozen=True)
class DesktopAction:
    """One semantic operation. A point is optional, matched to a trusted UI region."""
    kind: str
    target: str
    text: str = ""
    point: tuple[float, float] | None = None


@dataclass(frozen=True)
class TaskAuthorization:
    """Immutable user-reviewed local task; do not construct from model output."""
    identity: DesktopIdentity
    intent: str
    query: str | None = None
    draft_text: str | None = None
    save_path: str | None = None
    max_actions: int = 12
    ttl_seconds: int = 120


@dataclass(frozen=True)
class DesktopReceipt:
    frame: DesktopFrame
    action: DesktopAction
    completed: bool
    action_count: int
    elapsed: float


# A follow-up document save requires an actual previous broker receipt,
# not merely a caller-created dataclass with plausible fields. Keep only weak
# references to the exact successful receipt and its original native adapter.
# No on-disk authority, document content storage or transferable token.
_DRAFT_RECEIPTS = {}
_DRAFT_RECEIPT_LOCK = threading.Lock()


def _remember_unsaved_draft(receipt, target):
    key = id(receipt)

    def forget(ref):
        with _DRAFT_RECEIPT_LOCK:
            pair = _DRAFT_RECEIPTS.get(key)
            if pair is not None and (pair[0] is ref or pair[1] is ref):
                _DRAFT_RECEIPTS.pop(key, None)

    try:
        pair = (weakref.ref(receipt, forget), weakref.ref(target, forget))
    except TypeError:
        # A non-weak-referenceable adapter remains a valid one-task target,
        # but cannot retain the exact adapter identity for a later task.
        return
    with _DRAFT_RECEIPT_LOCK:
        _DRAFT_RECEIPTS[key] = pair


def _consume_unsaved_draft(receipt, target, authorization):
    if (type(receipt) is not DesktopReceipt or receipt.completed is not True
            or type(receipt.action_count) is not int or receipt.action_count != 1
            or type(receipt.frame) is not DesktopFrame
            or receipt.frame.identity != authorization.identity
            or type(receipt.action) is not DesktopAction
            or receipt.action != DesktopAction("replace_text", "notepad_edit",
                                               authorization.draft_text)
            or receipt.frame.saved_path != "" or receipt.frame.saved_sha256 != ""
            or receipt.frame.settled or receipt.frame.verified_url
            or not _plain(receipt.frame.verified_text, 16000, multiline=True)
            or _normalize_newlines(receipt.frame.verified_text)
            != _normalize_newlines(authorization.draft_text)):
        raise Rejected("Follow-up Save As requires the exact completed unsaved Notepad draft receipt.")
    with _DRAFT_RECEIPT_LOCK:
        pair = _DRAFT_RECEIPTS.get(id(receipt))
        if pair is None or pair[0]() is not receipt or pair[1]() is not target:
            raise Rejected("Prior draft receipt is not an unused broker-issued receipt for this exact target.")
        # Consume when accepting the independent scope, not after dispatch:
        # even two concurrently constructed follow-up brokers cannot reuse it.
        _DRAFT_RECEIPTS.pop(id(receipt))


class Target(Protocol):
    identity: DesktopIdentity
    def capture(self) -> DesktopFrame: ...
    def execute(self, action: DesktopAction, frame: DesktopFrame,
                cancel: threading.Event) -> None: ...


class _Stale(Rejected):
    """A benign change invalidates this observation, before any action."""


def _plain(value, limit, multiline=False):
    return (isinstance(value, str) and 1 <= len(value) <= limit and bool(value.strip())
            and all(c.isprintable() or (multiline and c in "\n\r\t") for c in value))


def _identity_valid(identity):
    if type(identity) is not DesktopIdentity or identity.app not in APPS:
        return False
    if any(type(v) is not int or v <= 0 for v in
           (identity.hwnd, identity.pid, identity.creation_time)):
        return False
    if not isinstance(identity.executable, str) or not isinstance(identity.nonce, str):
        return False
    path = PureWindowsPath(identity.executable)
    if identity.app == "chrome":
        if identity.browser_engine not in ("chrome", "edge") or path.name.casefold() != (
                "msedge.exe" if identity.browser_engine == "edge" else "chrome.exe"):
            return False
    elif identity.browser_engine != "":
        return False
    return (path.is_absolute() and len(path.drive) == 2 and path.drive[1] == ":"
            and path.suffix.casefold() == ".exe" and ".." not in path.parts
            and bool(identity.nonce.strip()) and len(identity.nonce) <= 128)


def _safe_save_path(value):
    """Only an explicit local drive absolute new .txt pathname is permitted.

    Native adapter must additionally reject reparse points, existing files,
    redirected/network drives and overwrite dialogs before the real Save As.
    """
    if not _plain(value, 260):
        return False
    path = PureWindowsPath(value)
    if (not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive)
            or path.suffix.casefold() != ".txt" or ":" in value[2:]):
        return False
    components = value.replace("/", "\\").split("\\")[1:]
    if any(not c or c in {".", ".."} or c.endswith((".", " "))
           or re.search(r'[<>:"|?*]', c) or
           re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", c, re.I)
           for c in components):
        return False
    return len(components) >= 1


def _same_path(a, b):
    return (_safe_save_path(a) and _safe_save_path(b)
            and ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b)))


def _normalize_newlines(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _draft_hashes(text):
    """Expected UTF-8 file bytes, with LF/CRLF equivalent newline conventions."""
    canonical = _normalize_newlines(text)
    return frozenset(sha256(value.encode("utf-8")).hexdigest()
                     for value in (canonical, canonical.replace("\n", "\r\n")))


def _valid_public_search_url(url, query):
    if not isinstance(url, str) or not url.isprintable() or len(url) > 8192:
        return False
    try:
        parts = urlsplit(url)
        q = parse_qs(parts.query, keep_blank_values=True)
        return (parts.scheme == "https" and parts.hostname == "www.google.com"
                and parts.port in (443, None) and parts.username is None
                and parts.password is None and parts.path == "/search"
                and q.get("q") == [query])
    except (ValueError, UnicodeError):
        return False


def _validate_authorization(auth):
    if type(auth) is not TaskAuthorization or not _identity_valid(auth.identity):
        raise Rejected("Desktop authorization identity is invalid.")
    if (type(auth.max_actions) is not int or not 1 <= auth.max_actions <= 12
            or type(auth.ttl_seconds) is not int or not 1 <= auth.ttl_seconds <= 120):
        raise Rejected("Desktop authorization exceeds the action/time limits.")
    if auth.intent == "chrome_search":
        if (auth.identity.app != "chrome" or not _plain(auth.query, 200)
                or auth.query != auth.query.strip() or auth.draft_text is not None
                or auth.save_path is not None):
            raise Rejected("Authorize one exact public Chrome search query.")
    elif auth.intent == "notepad_draft":
        if (auth.identity.app != "notepad" or auth.query is not None
                or not _plain(auth.draft_text, 8000, multiline=True)
                or (auth.save_path is not None and not _safe_save_path(auth.save_path))):
            raise Rejected("Authorize one literal blank Notepad draft and optional new local .txt path.")
        if auth.save_path is not None and auth.max_actions < 2:
            raise Rejected("A draft and Save As require at least two authorized actions.")
    elif auth.intent == "notepad_save_draft":
        if (auth.identity.app != "notepad" or auth.query is not None
                or not _plain(auth.draft_text, 8000, multiline=True)
                or not _safe_save_path(auth.save_path) or auth.max_actions != 1):
            raise Rejected("Authorize one Save As of the verified unsaved draft to a new local .txt path.")
    else:
        raise Rejected("Unsupported desktop task authorization.")


def _point_valid(point):
    return (type(point) is tuple and len(point) == 2
            and all(type(value) in (int, float) and math.isfinite(value)
                    and 0 <= value <= 1 for value in point))


def _point_in_affordance(point, frame, affordance):
    if point is None:
        return True
    if not _point_valid(point):
        return False
    x = round(point[0] * (frame.width - 1))
    y = round(point[1] * (frame.height - 1))
    l, t, r, b = affordance.bounds
    return l <= x < r and t <= y < b


def _validate_frame(frame, identity, now):
    if type(frame) is not DesktopFrame or frame.identity != identity:
        raise Rejected("Desktop target observation identity changed.")
    if (not _plain(frame.revision, 128) or not _plain(frame.state_digest, 128)
            or type(frame.captured_at) not in (int, float)
            or not math.isfinite(frame.captured_at)
            or not 0 <= now - frame.captured_at <= MAX_FRAME_AGE):
        raise Rejected("Desktop target observation is stale or malformed.")
    if (type(frame.width) is not int or type(frame.height) is not int
            or not 1 <= frame.width <= 8192 or not 1 <= frame.height <= 8192
            or frame.width * frame.height > MAX_PIXELS
            or not isinstance(frame.png, bytes) or not 0 < len(frame.png) <= MAX_IMAGE_BYTES
            or not frame.png.startswith(b"\x89PNG\r\n\x1a\n")):
        raise Rejected("Invalid bounded desktop app image.")
    try:
        from PIL import Image
        with Image.open(BytesIO(frame.png), formats=["PNG"]) as image:
            if image.format != "PNG" or image.size != (frame.width, frame.height):
                raise ValueError("frame geometry mismatched")
            image.verify()
    except Exception:
        raise Rejected("Invalid verified desktop app image.") from None
    if (type(frame.affordances) is not tuple or len(frame.affordances) > 8
            or type(frame.settled) is not bool
            or any(not isinstance(value, str) or len(value) > 16000 for value in
                   (frame.verified_text, frame.verified_url, frame.saved_path, frame.saved_sha256))):
        raise Rejected("Unexpected desktop observation metadata.")
    seen = set()
    for affordance in frame.affordances:
        if (type(affordance) is not DesktopAffordance
                or affordance.id not in APP_AFFORDANCES[identity.app]
                or affordance.id in seen or not isinstance(affordance.value, str)
                or len(affordance.value) > 16000
                or type(affordance.bounds) is not tuple or len(affordance.bounds) != 4
                or any(type(v) is not int for v in affordance.bounds)):
            raise Rejected("Untrusted desktop affordance metadata.")
        l, t, r, b = affordance.bounds
        if not (0 <= l < r <= frame.width and 0 <= t < b <= frame.height):
            raise Rejected("Desktop affordance is outside the captured application.")
        seen.add(affordance.id)


def _same_state(a, b):
    # Native state digest is expected to bind client geometry/identity/control
    # state. A fresh PNG is required, but cursor/caret animation may differ.
    return (a.identity == b.identity and a.state_digest == b.state_digest
            and a.width == b.width and a.height == b.height
            and a.affordances == b.affordances and a.settled == b.settled
            and a.verified_text == b.verified_text and a.verified_url == b.verified_url
            and a.saved_path == b.saved_path and a.saved_sha256 == b.saved_sha256)


class _LinkedCancellation(threading.Event):
    """Native input batches see ordinary cancellation, outer turn revocation and expiry.

    No callbacks or other locks are acquired while broker state is locked.
    The enclosing controller still owns the exact independent permit checks.
    """
    def __init__(self, outer, deadline, clock):
        super().__init__()
        self._outer=outer
        self._deadline=deadline
        self._clock=clock

    def is_set(self):
        return (super().is_set() or self._outer.is_set()
                or self._clock()>=self._deadline)

    def wait(self, timeout=None):
        if self.is_set():
            return True
        # Poll the linked event without waiting past the outer grant deadline.
        end=None if timeout is None else self._clock()+max(0,timeout)
        while not self.is_set():
            seconds=.02 if end is None else min(.02,max(0,end-self._clock()))
            if seconds<=0:
                break
            if super().wait(seconds):
                return True
        return self.is_set()


class DesktopBroker:
    """One serialized, short-lived lane per explicitly selected app/task.

    Stop/takeover sets the cancellation event immediately and invalidates
    pending observations; there is no action queue. A native action that has
    already crossed the gate is in flight and cannot be recalled by Python.
    The native adapter must check cancel immediately before each OS input batch
    and release any pressed input. On uncertainty we stop and report incomplete.
    """

    def __init__(self, authorization: TaskAuthorization, target: Target,
                 clock=time.monotonic, *, prior_receipt=None, outer_cancel=None, outer_deadline=None):
        _validate_authorization(authorization)
        if target.identity != authorization.identity:
            raise Rejected("Selected DesktopTarget does not match authorization.")
        if authorization.intent == "notepad_save_draft":
            _consume_unsaved_draft(prior_receipt, target, authorization)
        elif prior_receipt is not None:
            raise Rejected("A prior draft receipt is only valid for a follow-up Save As authorization.")
        self.authorization = authorization
        self.target = target
        self._clock = clock
        self._started = clock()
        self._last_capture = self._started - PREVIEW_INTERVAL
        if outer_cancel is not None:
            if not isinstance(outer_cancel,threading.Event) or type(outer_deadline) not in (int,float) or not math.isfinite(outer_deadline):
                raise Rejected("Invalid outer control cancellation.")
            self._cancel = _LinkedCancellation(outer_cancel,outer_deadline,clock)
        else:
            self._cancel = threading.Event()
        self._lane = threading.Lock()
        self._state = threading.Lock()
        self._epoch = 0
        self._current = None
        # A prior verified receipt is evidence of the old task only. It
        # must not count as this new task's fresh observation.
        self._seen = {prior_receipt.frame.revision} if prior_receipt is not None else set()
        self._observations = self._attempts = self._action_count = self._stale = 0
        self._did_search = self._did_replace = self._did_save = False
        self._completed = False

    @property
    def cancel(self):
        return self._cancel

    @property
    def completed(self):
        return self._completed

    def stop(self):
        # Never wait on the worker or UI lane to invalidate an operation.
        self._cancel.set()
        with self._state:
            self._epoch += 1
            self._current = None

    def takeover(self):
        self.stop()

    def _check(self, epoch=None, *, allow_complete=False):
        if self._cancel.is_set() or (epoch is not None and self._epoch != epoch):
            raise Rejected("Desktop task stopped. No further actions are authorized.")
        if self._clock() - self._started > self.authorization.ttl_seconds:
            self.stop()
            raise Rejected("Desktop task time limit reached.")
        if self.target.identity != self.authorization.identity:
            self.stop()
            raise Rejected("Desktop target identity changed.")
        if self._completed and not allow_complete:
            raise Rejected("Desktop task is already completed; start a new authorized task.")

    def _capture(self, epoch, *, allow_complete=False):
        self._check(epoch, allow_complete=allow_complete)
        self._observations += 1
        if self._observations > MAX_OBSERVATIONS:
            self.stop()
            raise Rejected("Desktop task observation limit reached.")
        try:
            observed = self.target.capture()
            self._check(epoch, allow_complete=allow_complete)
            self._last_capture = self._clock()
            _validate_frame(observed, self.authorization.identity, self._last_capture)
            if self.authorization.intent == "notepad_save_draft" and self._action_count == 0:
                self._check_unsaved_draft(observed)
            if observed.revision in self._seen:
                raise Rejected("Native desktop observation revision was reused.")
            self._seen.add(observed.revision)
            return observed
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Desktop observation failed. No action performed.") from None

    def observe(self):
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another desktop operation is active. No operation was queued.")
        try:
            self._check()
            epoch = self._epoch
            # Old proposals are invalidated even if capture fails.
            with self._state:
                self._current = None
            observed = self._capture(epoch)
            with self._state:
                if self._cancel.is_set() or self._epoch != epoch:
                    raise Rejected("Desktop task stopped.")
                self._current = observed
            return observed
        finally:
            self._lane.release()

    def refresh_proposal(self, prior):
        """New authoritative frame only for an unchanged pending proposal.

        A local preview that already invalidated the earlier observation
        cannot be revived even if the app has returned to its former state.
        """
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another desktop operation is active. No operation was queued.")
        try:
            self._check()
            epoch=self._epoch
            with self._state:
                if type(prior) is not DesktopFrame or self._current is not prior:
                    raise Rejected("App changed during rejected proposal. Review a fresh task.")
                self._current=None
            fresh=self._capture(epoch)
            if not _same_state(prior,fresh):
                raise Rejected("App changed during rejected proposal. Review a fresh task.")
            with self._state:
                if self._cancel.is_set() or self._epoch!=epoch:
                    raise Rejected("Desktop task stopped.")
                self._current=fresh
            return fresh
        finally:
            self._lane.release()

    def preview(self):
        """Cadenced local view only, never an authorization revision.

        Preview uses the same nonblocking lane as native execution. A verified
        state change invalidates the older authoritative frame even if state
        happens to return to the same value before the planner responds.
        """
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another desktop operation is active. No operation was queued.")
        try:
            self._check()
            if self._clock() - self._last_capture < PREVIEW_INTERVAL:
                return None
            epoch = self._epoch
            frame = self._capture(epoch)
            with self._state:
                if self._cancel.is_set() or self._epoch != epoch:
                    raise Rejected("Desktop task stopped.")
                if self._current is not None and not _same_state(self._current, frame):
                    self._current = None
            return frame
        finally:
            self._lane.release()

    def _check_unsaved_draft(self, frame):
        if (frame.saved_path or frame.saved_sha256 or frame.settled or frame.verified_url
                or _normalize_newlines(frame.verified_text)
                != _normalize_newlines(self.authorization.draft_text)
                or not any(a.id == "notepad_save" for a in frame.affordances)):
            raise Rejected("Previously verified unsaved draft or Save As affordance changed; no input authorized.")

    def _authorize_action(self, action, frame):
        if (type(action) is not DesktopAction or not all(isinstance(v, str) for v in
                (action.kind, action.target, action.text))):
            raise Rejected("Malformed model desktop proposal.")
        auth = self.authorization
        if auth.intent == "notepad_save_draft":
            if (action != DesktopAction("save_as", "notepad_save")
                    or self._did_save or self._action_count != 0):
                raise Rejected("Only one exact authorized follow-up Save As is allowed.")
            self._check_unsaved_draft(frame)
            return
        if action.kind == "done":
            if action.target or action.point is not None or (action.text and
                                                            not _plain(action.text, 600)):
                raise Rejected("Invalid completion proposal.")
            if not self._completed:
                raise Rejected("Native task completion has not been verified.")
            return
        affordance = next((a for a in frame.affordances if a.id == action.target), None)
        if affordance is None or not _point_in_affordance(action.point, frame, affordance):
            raise Rejected("Action is outside a verified semantic affordance.")
        if action.kind == "guide":
            if not _plain(action.text, 600):
                raise Rejected("Guide requires bounded plain-text advice.")
            return
        if action.kind not in NATIVE_KINDS or NATIVE_KINDS[action.kind] != action.target:
            raise Rejected("Unsupported desktop action; no generic input or shell.")
        if auth.intent == "chrome_search":
            if (action.kind != "search" or action.text != auth.query
                    or self._did_search or frame.verified_url != "about:blank"):
                raise Rejected("Only the exact approved public search from a new blank Chrome tab is allowed.")
        else:
            if action.kind == "replace_text":
                if (self._did_replace or action.text != auth.draft_text
                        or frame.verified_text != "" or frame.saved_path):
                    raise Rejected("Only the approved literal text in a fresh blank Notepad draft is allowed.")
            elif action.kind == "save_as":
                if (not self._did_replace or self._did_save or auth.save_path is None
                        or action.text != "" or frame.saved_path
                        or _normalize_newlines(frame.verified_text)
                        != _normalize_newlines(auth.draft_text)):
                    raise Rejected("Only the exact approved new local .txt Save As is allowed.")
            else:
                raise Rejected("Action is outside the authorized Notepad task.")

    def _verify(self, action, result):
        auth = self.authorization
        if action.kind == "search":
            if not result.settled or not _valid_public_search_url(result.verified_url, auth.query):
                raise Rejected("Chrome result did not independently verify the approved public search.")
            self._did_search = True
            self._completed = True
        elif action.kind == "replace_text":
            if (_normalize_newlines(result.verified_text) != _normalize_newlines(auth.draft_text)
                    or result.saved_path):
                raise Rejected("Native Notepad draft readback did not match approved text.")
            self._did_replace = True
            self._completed = auth.save_path is None
        elif action.kind == "save_as":
            if (not result.settled or not _same_path(result.saved_path, auth.save_path)
                    or _normalize_newlines(result.verified_text) != _normalize_newlines(auth.draft_text)
                    or result.saved_sha256 not in _draft_hashes(auth.draft_text)):
                raise Rejected("Native Save As path and saved file bytes were not verified.")
            self._did_save = True
            self._completed = True

    def step(self, action: DesktopAction, observed_frame: DesktopFrame) -> DesktopReceipt:
        if not self._lane.acquire(blocking=False):
            raise Rejected("Another desktop operation is active. No operation was queued.")
        try:
            self._check(allow_complete=True)
            self._attempts += 1
            if self._attempts > self.authorization.max_actions + MAX_STALE_RETRIES:
                self.stop()
                raise Rejected("Desktop task proposal limit reached.")
            epoch = self._epoch
            with self._state:
                current = self._current
                self._current = None  # each observation authorizes at most one proposal
            if (current is None or current != observed_frame
                    or not 0 <= self._clock() - current.captured_at <= MAX_FRAME_AGE):
                raise _Stale("Desktop observation changed. Capture again before proposing.")
            self._authorize_action(action, current)
            if self._completed and action.kind == "done":
                return DesktopReceipt(current, action, True, self._action_count,
                                      self._clock() - self._started)
            if self._completed and action.kind != "guide":
                raise Rejected("Desktop task is already completed.")
            # Re-observe before dispatch; only a matching identity, current
            # scope, dimensions and verified control state can proceed.
            fresh = self._capture(epoch, allow_complete=self._completed and action.kind == "guide")
            if not _same_state(current, fresh):
                raise _Stale("Desktop state changed before dispatch. Capture again.")
            self._authorize_action(action, fresh)
            if action.kind == "guide":
                with self._state:
                    if self._cancel.is_set() or self._epoch != epoch:
                        raise Rejected("Desktop task stopped.")
                    self._current = fresh
                return DesktopReceipt(fresh, action, self._completed, self._action_count,
                                      self._clock() - self._started)

            if self._action_count >= self.authorization.max_actions:
                raise Rejected("Desktop task action limit reached.")
            # Last local gate. Native executor independently checks cancel,
            # fresh identity, geometry, foreground and selected role before
            # any physical input. An in-flight OS event cannot be recalled.
            self._check(epoch)
            # Local path is deliberately not model-visible or model-selected.
            # The broker seals the original explicit authorization into the
            # native-only operation immediately before dispatch.
            native_action = (DesktopAction("save_as", "notepad_save",
                                           self.authorization.save_path, action.point)
                             if action.kind == "save_as" else action)
            self._action_count += 1
            self.target.execute(native_action, fresh, self._cancel)
            self._check(epoch)
            result = self._capture(epoch)
            self._verify(action, result)
            with self._state:
                if self._cancel.is_set() or self._epoch != epoch:
                    # Stop raced with verification: do not report completion.
                    self._completed = False
                    raise Rejected("Desktop task stopped before result delivery.")
                self._current = result
                receipt = DesktopReceipt(result, action, self._completed, self._action_count,
                                         self._clock() - self._started)
                if (self.authorization.intent == "notepad_draft"
                        and self.authorization.save_path is None
                        and self._completed and self._action_count == 1
                        and action == DesktopAction("replace_text", "notepad_edit",
                                                    self.authorization.draft_text)
                        and not result.saved_path and not result.saved_sha256
                        and not result.settled and not result.verified_url):
                    _remember_unsaved_draft(receipt, self.target)
                return receipt
        except _Stale:
            self._stale += 1
            if self._stale > MAX_STALE_RETRIES:
                self.stop()
            raise
        except Rejected:
            self.stop()
            raise
        except Exception:
            self.stop()
            raise Rejected("Desktop action or verification failed. Task stopped.") from None
        finally:
            self._lane.release()
