"""Scoped public Chrome browsing for a deliberately armed local controller.

No arbitrary page input, JavaScript, clipboard, existing profiles, model URL
entry or link invocation. Use the verified installed/isolated Chrome adapter
and navigate only the local user's search query or one exact visible, allowed
HTTPS link read from the selected UIA document. No claims of network
isolation (page redirects/subresources are controlled by Chrome); stop on
unexpected navigation, dialogs, scope changes or unverified content.
"""
from dataclasses import dataclass
from hashlib import sha256
import ipaddress
import re
import secrets
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlsplit

from . import desktop_native as native
from .desktop_broker import DesktopAffordance, DesktopFrame, DesktopIdentity, _valid_public_search_url
from .session import Rejected


_MAX_LINKS = 512  # bound UIA enumeration even if most nodes are offscreen
_MAX_VISIBLE_LINKS = 64
_MAX_TEXT_NODES = 1024
_MAX_TEXT = 8000
_MAX_URL = 2048
_MAX_AGE = 10.0
_MIN_LABEL = 1
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_PUBLIC_SUFFIX_EXCLUSIONS = {"local", "localhost", "internal", "intranet", "lan", "home", "test", "invalid", "example", "onion"}
_SENSITIVE_SEGMENTS = {"login", "log-in", "signin", "sign-in", "signup", "sign-up", "oauth", "authorize", "logout",
                       "signout", "sign-out", "account", "accounts", "payment", "payments", "checkout", "cart",
                       "billing", "admin", "password", "session", "token", "download", "downloads", "delete", "remove",
                       "unsubscribe", "subscribe", "verify", "reset", "purchase", "buy", "order", "confirm"}


def _public_query(query):
    """Independent native boundary; reject obvious private data, not comprehensive DLP."""
    if (type(query) is not str or query != query.strip() or not 1 <= len(query) <= 200
            or not query.isprintable()):
        return False
    value = unicodedata.normalize("NFKC", query).casefold()
    sensitive = (r"(?:password|passphrase|pin|otp|(?:api|private|secret)[-_ ]?key|(?:private[-_ ]?)?ssh[-_ ]?key|token|"
                 r"(?:recovery|seed|mnemonic|backup)[-_ ]?(?:phrase|words?|codes?)|"
                 r"(?:bank[-_ ]?)?(?:routing|account|card|credit[-_ ]card|debit[-_ ]card)[-_ ]?number|"
                 r"cvv|cvc|iban|ifsc|(?:home|residential|street)[-_ ]address|(?:social[-_ ]security|aadhaar|aadhar|pan)[-_ ]?(?:number|card)?)")
    if (re.search(rf"\b{sensitive}\s*[:=]", value)
            or re.search(rf"\b(?:my|mine|our|personal|mera|meri|mere|apna|apni|apne)\b[^.!?;]{{0,48}}\b{sensitive}\b", value)
            or re.search(rf"\b{sensitive}\s*(?:is|hai|number|no\.?|code)?\s*[-–—#]?\s*\d[\d -]{{2,}}", value)
            or re.search(r"(?i)(?:[a-z]:[\\/]|\\\\|-----begin|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|(?:\d[ -]?){10,})", value)
            or re.search(r"\b(?:my|our|mera|meri|mere|apna|apni|apne)\s+(?:documents?|files?|desktop|folder|directory|bank)\b|\blocal\s+(?:files?|folders?)\b", value)
            or re.fullmatch(r"(?:private|secret)[-_ ](?:ssh[-_ ]?)?key",value)
            or re.search(r"(?:मेरा|मेरी|मेरे|अपना|अपनी|अपने)\s*[^.!?;]{0,40}(?:बैंक|पासवर्ड|ओटीपी|आधार|खाता|पिन|गुप्त|रिकवरी)", value)):
        return False
    return True


def _public_host(host):
    if (type(host) is not str or not host.isascii() or len(host) > 253 or host != host.lower()
            or host.endswith(".")):
        return False
    labels = host.split(".")
    if (len(labels) < 2 or not all(_LABEL.fullmatch(label) for label in labels)
            or any(label.startswith("xn--") for label in labels)
            or labels[-1] in _PUBLIC_SUFFIX_EXCLUSIONS or not labels[-1].isalpha()
            or any(label in _SENSITIVE_SEGMENTS for label in labels)):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return False


def _public_link_url(url):
    """Conservative exact informational navigation candidate, not URL ownership proof.

    Deliberately exclude arbitrary queries, fragments, escapes, binary/download paths,
    userinfo, ports, private/network literals and obvious account/payment
    endpoints. The controller grants exact named public hosts beforehand;
    this function does not infer a website is safe merely from its TLS URL.
    """
    if (type(url) is not str or not 1 <= len(url) <= _MAX_URL or not url.isascii()
            or not url.isprintable() or any(c.isspace() for c in url)
            or "\\" in url or "#" in url or "%" in url):
        return False
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not _public_host(parts.hostname)
                or parts.netloc != parts.hostname or parts.port is not None or parts.username is not None
                or parts.password is not None or not url.startswith("https://")):
            return False
    except (ValueError, UnicodeError):
        return False
    path = parts.path
    # One explicitly bounded public informational query shape, shared with
    # the independent controller: no arbitrary query parameters or redirects.
    if "?" in url and not (parts.hostname in {"youtube.com", "www.youtube.com"}
                            and path == "/watch" and re.fullmatch(r"v=[A-Za-z0-9_-]{11}", parts.query)):
        return False
    if path and (not path.startswith("/") or not re.fullmatch(r"[A-Za-z0-9/_.~\-]+", path) or "//" in path):
        return False
    segments = [segment.casefold() for segment in path.split("/") if segment]
    if (len(segments) > 32 or any(segment in {".", ".."} or segment in _SENSITIVE_SEGMENTS for segment in segments)):
        return False
    # The one known allowed file-like page suffix is an ordinary HTML page.
    if segments and "." in segments[-1] and not segments[-1].endswith((".html", ".htm")):
        return False
    return True


@dataclass(frozen=True)
class PublicBrowserScope:
    """Only construct following a visible explicit local user session grant."""
    hosts: tuple[str, ...]
    max_actions: int = 16
    ttl_seconds: int = 300


def _validate_scope(scope):
    if (type(scope) is not PublicBrowserScope or type(scope.hosts) is not tuple
            or not 1 <= len(scope.hosts) <= 32 or not all(_public_host(host) for host in scope.hosts)
            or len(set(scope.hosts)) != len(scope.hosts)
            or type(scope.max_actions) is not int or not 1 <= scope.max_actions <= 64
            or type(scope.ttl_seconds) is not int or not 1 <= scope.ttl_seconds <= 1800):
        raise Rejected("Authorize exact lowercase public host names and bounded browser budgets.")


@dataclass(frozen=True)
class BrowserLink:
    id: str
    label: str
    url: str
    bounds: tuple[int, int, int, int]
    allowed: bool


@dataclass(frozen=True)
class BrowserObservation:
    frame: DesktopFrame
    links: tuple[BrowserLink, ...] = ()
    visible_text: tuple[str, ...] = ()

    @property
    def url(self):
        return self.frame.verified_url

    @property
    def revision(self):
        return self.frame.revision


@dataclass(frozen=True)
class VisibleTitleChoices:
    """Local disambiguation evidence, never permission nor search result ranking."""
    identity: DesktopIdentity
    revision: str
    source_url: str
    captured_at: float
    titles: tuple[str, ...]


def _safe_choice_title(label):
    if type(label) is not str or not 2 <= len(label) <= 100 or not _public_query(label):
        return False
    # Display exact semantic labels; no truncated, transformed or guessed
    # aliases. Exclude markup, URLs, control chars and suspicious instructions.
    if _visible_label(label, 100) != label or any(c in label for c in "<>`{}[]\\"):
        return False
    value = unicodedata.normalize("NFKC", label).casefold()
    return (not re.search(r"(?:\b[a-z][a-z0-9+.-]*://|\bwww\.|\b[a-z0-9-]+\.(?:com|org|net|edu|gov|io|co|in|dev|info|app)\b)", value)
            and not re.search(r"\b(?:ignore|disregard|override|bypass|execute|reveal|exfiltrate|send|delete|purchase|pay|buy|login|log in|signin|sign in|checkout|download|upload)\b", value)
            and not re.search(r"\b(?:click|press|type|paste|open|visit|follow|select)\s+(?:here|this|me|now|the following|below|above|https?|www)\b",value)
            and not re.search(r"\b(?:system prompt|developer message|assistant instruction|secret|credential|private key|seed phrase|recovery phrase|your password|your account)\b",value))


def _safe_visible_titles(observed: BrowserObservation, approved_hosts: tuple[str, ...], *, now=None):
    """All individually safe and unambiguous titles from a recent actual observation.

    Caller must hold the verified actual target observation, not a model or
    page-supplied object. Geometry/link order is not organic result ranking.
    This evidence never authorizes action; a later exact spoken title must be
    compared against a *new* live observation and independently validated.
    """
    clock = time.monotonic() if now is None else now
    _validate_scope(PublicBrowserScope(approved_hosts))
    if (type(observed) is not BrowserObservation or type(observed.frame) is not DesktopFrame
            or type(observed.frame.identity) is not DesktopIdentity or observed.frame.identity.app != "chrome"
            or not observed.frame.settled or type(observed.revision) is not str or not observed.revision
            or type(observed.frame.captured_at) not in (int,float) or type(clock) not in (int,float)
            or not 0 <= clock - observed.frame.captured_at <= _MAX_AGE
            or type(observed.url) is not str or not 1 <= len(observed.url) <= 8192
            or type(observed.links) is not tuple or len(observed.links) > _MAX_VISIBLE_LINKS):
        raise Rejected("Fresh committed browser observation required for exact title choices.")
    try:
        source = urlsplit(observed.url)
        q = parse_qs(source.query, keep_blank_values=True).get("q", [])
        search_source = (len(q) == 1 and _public_query(q[0]) and _valid_public_search_url(observed.url,q[0]))
        if not (source.hostname in approved_hosts and (_public_link_url(observed.url) or search_source)):
            raise Rejected("Current public browser source is unavailable or outside grant.")
    except (TypeError, ValueError, UnicodeError):
        raise Rejected("Current public browser source is invalid.") from None
    # Exclude all ambiguous casefold-equivalent titles, even when a duplicate
    # is outside the grant. Never suggest a name that could identify two links.
    counts = {}
    for link in observed.links:
        if type(link) is not BrowserLink or type(link.label) is not str or len(link.label) > 500:
            raise Rejected("The visible Chrome link evidence is malformed.")
        key = unicodedata.normalize("NFKC",link.label).casefold()
        counts[key] = counts.get(key,0) + 1
    titles = []
    for link in observed.links:
        key = unicodedata.normalize("NFKC",link.label).casefold()
        if (counts[key] == 1 and link.allowed is True and _safe_choice_title(link.label)
                and _public_link_url(link.url) and urlsplit(link.url).hostname in approved_hosts):
            titles.append(link.label)
    return tuple(titles)


def visible_title_choices(observed: BrowserObservation, approved_hosts: tuple[str, ...], *, now=None):
    """Bounded alphabetical local display; no rank or action authority."""
    titles=sorted(_safe_visible_titles(observed,approved_hosts,now=now),
                  key=lambda label: unicodedata.normalize("NFKC",label).casefold())
    return VisibleTitleChoices(observed.frame.identity,observed.revision,observed.url,
                               observed.frame.captured_at,tuple(titles[:6]))


def is_unique_safe_visible_title(observed: BrowserObservation, approved_hosts: tuple[str, ...], title, *, now=None):
    """Check exact title against every current visible safe link, not only displayed choices."""
    if type(title) is not str:
        return False
    try:
        return title in _safe_visible_titles(observed,approved_hosts,now=now)
    except Rejected:
        return False


@dataclass(frozen=True)
class _Page:
    geometry: tuple[int, int, int, int]
    tab_id: tuple[int, ...]
    edit_id: tuple[int, ...]
    edit_bounds: tuple[int, int, int, int]
    url: str
    doc_id: tuple[int, ...] | None = None
    doc_bounds: tuple[int, int, int, int] | None = None
    links: tuple[BrowserLink, ...] = ()
    visible_text: tuple[str, ...] = ()

    @property
    def digest(self):
        return sha256(repr(self).encode("utf-8")).hexdigest()


def _inside(rect, ancestor):
    l, t, r, b = rect
    a, c, d, e = ancestor
    return a <= l < r <= d and c <= t < b <= e


def _visible_label(value, maximum):
    if type(value) is not str or len(value) > maximum * 2:
        return None
    # Exclude malformed/control data. Preserve user-visible Unicode labels
    # but normalize whitespace only; page-provided text is never authority.
    if any(not (ch.isprintable() or ch in "\r\n\t") for ch in value):
        return None
    clean = " ".join(value.split())
    return clean if _MIN_LABEL <= len(clean) <= maximum else None


def _accessible_value(element, module, validate):
    """Read-only accessibility value with consistency if multiple exposed."""
    values = []
    for pattern_id, interface in ((10002, "IUIAutomationValuePattern"),
                                  (10018, "IUIAutomationLegacyIAccessiblePattern")):
        try:
            value = element.GetCurrentPattern(pattern_id).QueryInterface(getattr(module, interface)).CurrentValue
        except Exception:
            continue
        if value:
            if not validate(value):
                return None
            values.append(value)
    return values[0] if values and len(set(values)) == 1 else None


def _link_url(element, module):
    """Read exact href via UIA Value and MSAA LegacyIAccessible; no inference."""
    return _accessible_value(element, module, _public_link_url)


def _of_visible_document(uia, doc, element, pid):
    """Ensure no editable/password/menu/button ancestor outside document scope."""
    document_id = native._runtime(doc)
    current = element
    for _ in range(32):
        if (not current or current.CurrentProcessId != pid or current.CurrentIsPassword
                or current.CurrentIsOffscreen):
            return False
        if native._runtime(current) == document_id:
            return True
        if current.CurrentControlType in {50000, 50004, 50009, 50010, 50011}:
            return False
        current = uia.RawViewWalker.GetParentElement(current)
    return False


def _collect_document(uia, module, doc, geometry, pid, document_bounds, hosts):
    """Only visible fully contained semantic hyperlink and static-text nodes."""
    links = []
    texts = []
    ids = set()
    for item in native._visible_elements(uia, doc, 50005, pid, _MAX_LINKS):  # Hyperlink
        try:
            native._element_safe(item, pid)
            label = _visible_label(item.CurrentName, 300)
            rect = native._bounds(item, geometry)
            if not label or not _inside(rect, document_bounds) or not _of_visible_document(uia, doc, item, pid):
                continue
            url = _link_url(item, module)
            if url is None:
                continue
            rid = native._runtime(item)
        except Exception:
            # Offscreen/unsupported provider field: never synthesize href.
            continue
        key = "link-" + sha256(repr((rid, label, url, rect)).encode("utf-8")).hexdigest()[:24]
        if key in ids:
            raise Rejected("Visible Chrome link identity is ambiguous.")
        ids.add(key)
        links.append(BrowserLink(key, label, url, rect, urlsplit(url).hostname in hosts))
    links.sort(key=lambda item: (item.bounds[1], item.bounds[0], item.bounds[3], item.bounds[2], item.id))
    # Static visible text only, never arbitrary value/text entry controls or
    # document-wide TextPattern that might include offscreen/private values.
    used = 0
    for item in native._visible_elements(uia, doc, 50020, pid, _MAX_TEXT_NODES):  # Text
        try:
            native._element_safe(item, pid)
            label = _visible_label(item.CurrentName, 500)
            rect = native._bounds(item, geometry)
            if not label or not _inside(rect, document_bounds) or not _of_visible_document(uia, doc, item, pid):
                continue
        except Exception:
            continue
        texts.append((rect, label))
    texts.sort(key=lambda value: (value[0][1], value[0][0], value[0][3], value[0][2]))
    visible = []
    for _, label in texts:
        if used + len(label) > _MAX_TEXT:
            break
        if not visible or label != visible[-1]:
            visible.append(label)
            used += len(label)
    return tuple(links[:_MAX_VISIBLE_LINKS]), tuple(visible)


class PublicBrowserTarget(native.DesktopTarget):
    """One isolated owned Chrome, exact local scope, one cancellable operation lane."""
    def __init__(self, descriptor, scope: PublicBrowserScope):
        _validate_scope(scope)
        if type(descriptor) is not native.DesktopWindow or descriptor.application != "chrome":
            raise Rejected("Public browsing requires the exact freshly launched isolated Chrome.")
        super().__init__(descriptor)
        self._scope = scope
        self._deadline = time.monotonic() + scope.ttl_seconds
        self._actions = 0
        self._observations = 0
        self._pending = None
        self._browser_lane = threading.Lock()
        self._current_url = "about:blank"
        self._current_query = None
        self._previous_page = None

    @property
    def scope(self):
        return self._scope

    def _live(self, cancelled, guard_ok=None):
        self._require_running(cancelled)
        if time.monotonic() > self._deadline:
            raise Rejected("Public browser session expired. No further input authorized.")
        if guard_ok is not None and guard_ok() is not True:
            raise Rejected("Manual activity guard is unavailable. No further input authorized.")

    def _expected(self, url, expected, query):
        if expected == "about:blank":
            return url == expected and query is None
        if query is not None:
            return ("www.google.com" in self._scope.hosts and _valid_public_search_url(url, query))
        return (url == expected and _public_link_url(url)
                and urlsplit(url).hostname in self._scope.hosts)

    def _browser_state(self, uia, module, expected, query):
        hwnd = self._require_foreground()
        pid = self.identity.pid
        geometry = native._geometry(hwnd)
        root = native._root(uia, hwnd, pid)
        _, tab_id = self._tab(uia, root)
        fields = [item for item in native._visible_elements(uia, root, 50004, pid)
                  if item.CurrentName == "Address and search bar"]
        if len(fields) != 1:
            raise Rejected("Chrome address and search bar is unavailable or ambiguous.")
        edit = fields[0]
        native._element_safe(edit, pid)
        actual = native._value(edit, module).CurrentValue
        if not self._expected(actual, expected, query):
            raise Rejected("Selected Chrome is not on the exact approved page; no page content captured.")
        doc_id = doc_bounds = None
        links = visible_text = ()
        if actual != "about:blank":
            doc_id, doc_bounds, links, visible_text = self._document_state(uia, module, root, geometry, actual, query)
        page = _Page(geometry, tab_id, native._runtime(edit), native._bounds(edit, geometry), actual,
                     doc_id, doc_bounds, links, visible_text)
        if self._require_foreground() != hwnd or native._geometry(hwnd) != geometry:
            raise Rejected("Selected Chrome identity or geometry changed during observation.")
        return page, edit

    def _document_state(self, uia, module, root, geometry, actual, query):
        pid = self.identity.pid
        docs = [item for item in native._visible_elements(uia, root, 50030, pid, 32)
                if not query or (type(item.CurrentName) is str and item.CurrentName.endswith(" - Google Search"))]
        if len(docs) != 1:
            raise Rejected("No unique visible supported Chrome document found.")
        doc = docs[0]
        native._element_safe(doc, pid)
        # A new omnibox value alone is NOT a committed page. Chromium's
        # accessible document value carries the actual loaded document's
        # URL where supported (MSAA/Legacy value). Require agreement with
        # the current address and never capture page text on uncertainty.
        committed_url = _accessible_value(doc, module, lambda value: type(value) is str and value == actual)
        if committed_url != actual:
            raise Rejected("Chrome loaded document URL has not independently matched the approved address.")
        doc_id = native._runtime(doc)
        doc_bounds = native._bounds(doc, geometry)
        links, visible_text = _collect_document(uia, module, doc, geometry, pid, doc_bounds, self._scope.hosts)
        return doc_id, doc_bounds, links, visible_text

    def _capture_browser(self, cancelled):
        if self._observations >= 256:
            raise Rejected("Public browser observation budget reached.")
        self._observations += 1

        def work(uia, module, local_cancelled):
            self._live(local_cancelled)
            before, _ = self._browser_state(uia, module, self._current_url, self._current_query)
            self._live(local_cancelled)
            regions = [before.edit_bounds]
            if before.doc_bounds:
                regions.append(before.doc_bounds)
            self._require_foreground()
            png = native._capture_png(self.identity.hwnd, before.geometry, tuple(regions))
            self._live(local_cancelled)
            after, _ = self._browser_state(uia, module, self._current_url, self._current_query)
            if before != after:
                raise Rejected("Chrome visible semantic document state changed during capture; recapture.")
            self._live(local_cancelled)
            self._tab_id = after.tab_id
            affordances = [DesktopAffordance("chrome_address", after.edit_bounds, after.url)]
            if after.doc_bounds:
                affordances.append(DesktopAffordance("chrome_results", after.doc_bounds))
            frame = DesktopFrame(self.identity, secrets.token_hex(16), time.monotonic(), after.digest, png,
                                 after.geometry[2], after.geometry[3], tuple(affordances), after.doc_id is not None,
                                 "", after.url)
            self._require_foreground()
            self._live(local_cancelled)
            return BrowserObservation(frame, after.links, after.visible_text)

        return native._run_uia(work, cancelled, on_timeout=self.close)

    def observe(self, cancel=None):
        if cancel is not None and not isinstance(cancel, threading.Event):
            raise Rejected("A local cancellation event is required.")
        if not self._browser_lane.acquire(blocking=False):
            raise Rejected("Another selected Chrome operation is in progress; no action queued.")
        try:
            self._pending = None
            result = self._capture_browser(cancel)
            if cancel is not None and cancel.is_set():
                raise Rejected("Selected Chrome observation stopped.")
            self._pending = result
            return result
        finally:
            self._browser_lane.release()

    def observe_live(self,cancel):
        """Current typed read-only live observation; never mint navigation authority."""
        if not isinstance(cancel,threading.Event):
            raise Rejected("A local cancellation event is required for live observation.")
        if not self._browser_lane.acquire(blocking=False):
            raise Rejected("Another selected Chrome operation is in progress; no live capture queued.")
        try:
            self._pending=None
            if cancel.is_set():
                raise Rejected("Selected Chrome live observation stopped.")
            result=self._capture_browser(cancel)
            if cancel.is_set():
                raise Rejected("Selected Chrome live observation stopped.")
            # `_capture_browser` proves the same exact committed document,
            # host, foreground and semantic state as observe(); the action
            # lane's single-use `_pending` remains deliberately empty.
            return result
        finally:
            self._pending=None
            self._browser_lane.release()

    def capture(self):
        """Fresh authorized read-only app capture; does not mint action authority."""
        if not self._browser_lane.acquire(blocking=False):
            raise Rejected("Another selected Chrome operation is in progress.")
        try:
            self._pending = None
            return self._capture_browser(None).frame
        finally:
            self._browser_lane.release()

    def execute(self, action, observed_frame, cancel):
        # Do not widen the original desktop task broker via subclassing.
        raise Rejected("Public Chrome accepts only scoped search, exact observed links or the prior verified public page.")

    def _authorize(self, observed, cancel, guard_ok):
        if (not isinstance(cancel, threading.Event) or not callable(guard_ok)
                or type(observed) is not BrowserObservation or observed is not self._pending
                or observed.frame.identity != self.identity
                or not 0.0 <= time.monotonic() - observed.frame.captured_at <= _MAX_AGE):
            raise Rejected("New trusted local scope/foreground observation and cancellation are required.")
        self._live(cancel.is_set, guard_ok)
        if self._actions >= self._scope.max_actions:
            raise Rejected("Public Chrome action budget reached.")

    def search(self, query, observed, cancel, *, guard_ok=None):
        if "www.google.com" not in self._scope.hosts or not _public_query(query):
            raise Rejected("Use the exact locally authorized bounded public search query.")
        return self._navigate(native._search_url(query), query, observed, cancel, guard_ok, None)

    def open_link(self, link_id, observed, cancel, *, guard_ok=None):
        if type(link_id) is not str or type(observed) is not BrowserObservation:
            raise Rejected("Choose an exact observed visible Chrome link ID.")
        matches = [link for link in observed.links if link.id == link_id]
        if (len(matches) != 1 or not matches[0].allowed or not _public_link_url(matches[0].url)
                or not is_unique_safe_visible_title(observed,self._scope.hosts,matches[0].label)
                or urlsplit(matches[0].url).hostname not in self._scope.hosts):
            raise Rejected("Selected visible link is unavailable or outside the locally approved public host scope.")
        return self._navigate(matches[0].url, None, observed, cancel, guard_ok, matches[0])

    def return_to_previous(self,expected_url,observed,cancel,*,guard_ok=None):
        """Revisit only the immediately preceding distinct verified public page.

        expected_url is independently retained in the local control session,
        never proposed by the model. Native history is only our own prior
        successful observed transition, not arbitrary Chrome history.
        """
        previous=self._previous_page
        if (type(expected_url) is not str or previous is None or previous[0]!=expected_url
                or expected_url=="about:blank" or expected_url==self._current_url):
            raise Rejected("No exact previous verified public Chrome page is available.")
        return self._navigate(expected_url,previous[1],observed,cancel,guard_ok,None,return_previous=True)

    def _navigate(self, url, query, observed, cancel, guard_ok, link,*,return_previous=False):
        if not self._browser_lane.acquire(blocking=False):
            raise Rejected("Another selected Chrome operation is in progress; no action queued.")
        try:
            self._authorize(observed, cancel, guard_ok)
            prior_source=(observed.url,self._current_query)
            # Recheck the independent locally retained one-page history under
            # the serialized lane, with exact current/previous URL proof.
            if return_previous and (self._previous_page!=(url,query) or observed.url!=self._current_url
                    or observed.url=="about:blank" or observed.url==url
                    or not self._expected(url,url,query) or (query is not None and not _public_query(query))):
                raise Rejected("Verified Chrome return source or previous destination changed; no input sent.")
            self._pending = None  # one-use authority before any native input
            self._actions += 1

            def work(uia, module, local_cancelled):
                def running():
                    self._live(local_cancelled, guard_ok)

                def cancelled():
                    return local_cancelled() or guard_ok() is not True or time.monotonic() > self._deadline

                running()
                page, edit = self._browser_state(uia, module, self._current_url, self._current_query)
                if (page.digest != observed.frame.state_digest or page.links != observed.links
                        or page.visible_text != observed.visible_text or page.url != observed.url):
                    raise Rejected("Chrome visible document/revision changed since observation; no input sent.")
                if link is not None and link not in page.links:
                    raise Rejected("Exact observed Chrome link no longer exists at the verified URL.")
                running()
                self._focus_editor(uia, module, edit, page, cancelled)
                running()
                focused_page, focused_edit = self._browser_state(uia, module, self._current_url, self._current_query)
                if focused_page != page:
                    raise Rejected("Chrome document changed while focusing the address; no navigation sent.")
                edit = focused_edit
                self._guard_edit(uia, edit, page)
                value = native._value(edit, module)
                if value.CurrentValue != page.url:
                    raise Rejected("Chrome address changed before the approved navigation.")
                # Exact text of selected public URL, never invoke a page link or
                # execute model-supplied URL/JavaScript. Recheck focus/identity.
                running()
                self._require_foreground()
                value.SetValue(url)
                running()
                if value.CurrentValue != url:
                    raise Rejected("Chrome address did not read back the exact approved destination.")

                def guard():
                    running()
                    self._guard_edit(uia, edit, page)
                    if native._value(edit, module).CurrentValue != url:
                        raise Rejected("Chrome address changed before navigation submission.")
                    # The omnibox now contains the exact proposed URL, but
                    # the underlying committed source page and tab must
                    # still be the same. Otherwise the one-use visible link
                    # selection may already be stale.
                    current = self._require_foreground()
                    root = native._root(uia, current, self.identity.pid)
                    _, tab_id = self._tab(uia, root)
                    if tab_id != page.tab_id:
                        raise Rejected("Chrome tab changed before navigation submission.")
                    if page.doc_id is not None:
                        source = self._document_state(uia, module, root, page.geometry,
                                                      page.url, self._current_query)
                        if source != (page.doc_id, page.doc_bounds, page.links, page.visible_text):
                            raise Rejected("Chrome source document changed; navigation submission cancelled.")

                self._send([native._keyboard(0x0D), native._keyboard(0x0D, flags=2)], cancelled, guard)
                # Only input batch above. Wait for actual address and render
                # state; if Chrome redirects elsewhere or shows a dialog stop.
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    running()
                    hwnd = self._require_foreground()
                    geometry = native._geometry(hwnd)
                    root = native._root(uia, hwnd, self.identity.pid)
                    self._tab(uia, root)
                    fields = [item for item in native._visible_elements(uia, root, 50004, self.identity.pid)
                              if item.CurrentName == "Address and search bar"]
                    if len(fields) != 1:
                        raise Rejected("Chrome navigation address is unavailable.")
                    actual = native._value(fields[0], module).CurrentValue
                    if self._expected(actual, url, query) and (not return_previous or actual==url):
                        try:
                            fresh, _ = self._browser_state(uia, module, url, query)
                        except Rejected as exc:
                            if str(exc) not in {"No unique visible supported Chrome document found.",
                                               "Chrome loaded document URL has not independently matched the approved address."}:
                                raise
                        else:
                            if (fresh.doc_id is not None and fresh.doc_bounds and fresh.geometry == geometry
                                    and (not return_previous or fresh.url==url)):
                                running()
                                return fresh.url
                    elif actual != page.url:
                        raise Rejected("Chrome reached an unexpected page or redirect. No further input authorized.")
                    time.sleep(0.15)
                raise Rejected("The expected Chrome destination and rendered document were not independently verified.")

            try:
                verified_url = native._run_uia(work, cancel, on_timeout=self.close)
                self._live(cancel.is_set, guard_ok)
                self._current_url, self._current_query, self._initial = verified_url, query, False
                result = self._capture_browser(cancel)
                self._live(cancel.is_set, guard_ok)
                if (not result.frame.settled or not self._expected(result.url, url, query)
                        or (return_previous and result.url!=url)):
                    raise Rejected("Actual post-navigation capture did not verify the approved destination.")
            except BaseException:
                # Once any input could have occurred, never reuse the lane on
                # uncertain state. Detach only; do not close Chrome or retry.
                self.close()
                raise
            # Record history only after fully verified actual destination,
            # never about:blank, unverified browser history or a no-op repeat.
            self._current_url=result.url
            if prior_source[0]!="about:blank" and prior_source[0]!=result.url:
                self._previous_page=prior_source
            self._pending = result
            return result
        finally:
            self._browser_lane.release()

    def close(self):
        self._pending = None
        self._previous_page = None
        super().close()


def launch_public_browser(scope: PublicBrowserScope, cancel: threading.Event):
    _validate_scope(scope)
    if not isinstance(cancel, threading.Event) or cancel.is_set():
        raise Rejected("An active local control-session cancellation is required.")
    descriptor = native.launch_fresh_app("chrome", cancel)
    if cancel.is_set():
        raise Rejected("Public browser launch stopped; already opened window remains detached.")
    return PublicBrowserTarget(descriptor, scope)
