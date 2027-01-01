"""Bounded, local projection of a current authorized public Chrome observation.

No capture, HTTP or input occurs here. The controller serializes the actual
native browser observation under its action lease, then supplies a local guard
that checks exact target/foreground, command epoch, Stop and provider consent
before and immediately before provider use. A prepared payload is not an action
grant; it exposes untrusted current visible context, not trusted instructions.
"""
import base64
from dataclasses import dataclass
import math
import re
import time
from urllib.parse import parse_qs, urlsplit

from .desktop_broker import (DesktopFrame, DesktopIdentity, MAX_FRAME_AGE,
                             _identity_valid, _validate_frame, _valid_public_search_url)
from .public_browser import BrowserLink, BrowserObservation, _public_host, _public_link_url
from .session import Rejected

_MAX_VISIBLE_TEXT = 8000
_MAX_TEXT_ITEMS = 1024
_MAX_LINK_ITEMS = 64
_LINK_ID = re.compile(r"link-[0-9a-f]{24}\Z")
_URL_TEXT = re.compile(r"\b(?:https?://|www\.)[^\s<>]+", flags=re.IGNORECASE)


def _guard(guard_ok):
    if not callable(guard_ok):
        raise Rejected("A current local session/target guard is required for Chrome context.")
    try:
        active = guard_ok()
    except Exception:
        raise Rejected("Current Chrome context could not be authorized.") from None
    if active is not True:
        raise Rejected("Chrome context sharing stopped, expired or changed.")


def _host_scope(hosts):
    if (type(hosts) is not tuple or not 1 <= len(hosts) <= 32
            or not all(_public_host(host) for host in hosts)
            or len(set(hosts)) != len(hosts)):
        raise Rejected("Exact approved public Chrome hosts are required.")
    return hosts


def _current_host(observation, hosts):
    url = observation.url
    if url == "about:blank":
        frame = observation.frame
        if (frame.settled or observation.links or observation.visible_text
                or any(a.id == "chrome_results" for a in frame.affordances)):
            raise Rejected("Unexpected visible content in the isolated blank Chrome observation.")
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if host not in hosts:
            raise Rejected("Current Chrome page is outside the exact approved public hosts.")
        query = parse_qs(parts.query, keep_blank_values=True).get("q")
        is_search = (type(query) is list and len(query) == 1
                     and _valid_public_search_url(url, query[0]))
        if not (_public_link_url(url) or is_search):
            raise Rejected("Current Chrome page is not an approved informational navigation context.")
        frame = observation.frame
        if not frame.settled or not any(a.id == "chrome_results" for a in frame.affordances):
            raise Rejected("The current public Chrome document has not been independently observed.")
        return host
    except (ValueError, UnicodeError):
        raise Rejected("Malformed current Chrome URL; no provider context prepared.") from None


def _clean_text(value, maximum):
    if (type(value) is not str or not 1 <= len(value) <= maximum
            or not value.strip() or any(not (ch.isprintable() or ch in "\n\r\t") for ch in value)):
        raise Rejected("Malformed visible Chrome text.")
    # Do not expose raw URLs from projected UIA labels/text. The screenshot
    # may visibly contain what the user has explicitly authorized to share.
    return _URL_TEXT.sub("[visible URL omitted]", " ".join(value.split()))[:maximum]


def _project_links(observation, hosts):
    frame = observation.frame
    doc = next((a.bounds for a in frame.affordances if a.id == "chrome_results"), None)
    if type(observation.links) is not tuple or len(observation.links) > _MAX_LINK_ITEMS:
        raise Rejected("Too many or malformed visible Chrome links.")
    seen = set()
    eligible = []
    outside = 0
    for link in observation.links:
        if (type(link) is not BrowserLink or type(link.id) is not str
                or not _LINK_ID.fullmatch(link.id) or link.id in seen
                or type(link.allowed) is not bool or not _public_link_url(link.url)
                or type(link.bounds) is not tuple or len(link.bounds) != 4
                or not all(type(value) is int for value in link.bounds) or doc is None):
            raise Rejected("Malformed or ambiguous visible Chrome link observation.")
        seen.add(link.id)
        l,t,r,b = link.bounds
        dl,dt,dr,db = doc
        if not (0 <= dl <= l < r <= dr <= frame.width and 0 <= dt <= t < b <= db <= frame.height):
            raise Rejected("Observed public link is not within the selected visible document.")
        host = urlsplit(link.url).hostname
        if link.allowed is not (host in hosts):
            raise Rejected("Visible Chrome link scope differs from the explicit current grant.")
        label = _clean_text(link.label, 300)
        if link.allowed:
            eligible.append((link.id, label, host))
        else:
            outside += 1
    return tuple(eligible), outside


def _project_text(observation):
    if type(observation.visible_text) is not tuple or len(observation.visible_text) > _MAX_TEXT_ITEMS:
        raise Rejected("Malformed or oversized visible Chrome document text.")
    total = 0
    result = []
    for value in observation.visible_text:
        text = _clean_text(value, 500)
        total += len(value)
        if total > _MAX_VISIBLE_TEXT:
            raise Rejected("Visible Chrome document text exceeds the allowed context size.")
        result.append(text)
    return tuple(result)


@dataclass(frozen=True)
class ControlScreenPayload:
    """One already-validated fresh frame, kept local until guarded provider use."""
    _source: BrowserObservation
    _identity: DesktopIdentity
    _hosts: tuple[str, ...]
    _host: str | None
    _visible_text: tuple[str, ...]
    _links: tuple[tuple[str, str, str], ...]
    _outside_links: int
    image_b64: str

    @property
    def context(self):
        # Construct new bounded data on each call. No previous observation,
        # URLs, saved paths, hidden UIA values, raw IDs or app process details.
        frame = self._source.frame
        return dict(source=("current_public_edge_visible_only_untrusted" if self._identity.browser_engine=="edge" else "current_public_chrome_visible_only_untrusted"),
                    browser_engine=self._identity.browser_engine,
                    host=self._host, dimensions=[frame.width, frame.height],
                    visible_text=list(self._visible_text),
                    links=[{"id": ident, "label": label, "host": host}
                           for ident,label,host in self._links],
                    outside_approved_link_count=self._outside_links)

    def check_delivery(self, guard_ok, *, clock=time.monotonic):
        """Recheck immediately before handing context/image to a provider.

        The controller's guard must require the same approved current target
        and exact session epoch/observation; this is not an atomic guarantee
        that bytes already handed to a transport can be recalled.
        """
        _guard(guard_ok)
        frame = self._source.frame
        now = clock()
        if (type(now) not in (int, float) or not math.isfinite(now)
                or frame.identity != self._identity
                or not 0 <= now-frame.captured_at <= MAX_FRAME_AGE
                or frame.saved_path or frame.saved_sha256 or frame.verified_text
                or _current_host(self._source, self._hosts) != self._host):
            raise Rejected("Current Chrome context is stale or outside the approved scope.")
        _guard(guard_ok)
        return True


def prepare_control_screen(observation, *, identity, approved_hosts, allow_provider_frames,
                           guard_ok, clock=time.monotonic):
    """Validate and project exactly one fresh independently observed browser frame.

    `identity` and `approved_hosts` come from the current trusted local scope,
    not model output. The caller must use only native BrowserObservation objects
    produced under the same serialized action lease; fabricated model objects
    must never be passed to this helper.
    """
    if allow_provider_frames is not True:
        raise Rejected("Fresh selected public Chrome provider sharing was not explicitly approved.")
    _guard(guard_ok)
    if (type(observation) is not BrowserObservation or type(observation.frame) is not DesktopFrame
            or not _identity_valid(identity) or identity.app != "chrome"):
        raise Rejected("Exact current isolated Chrome observation required.")
    scope = _host_scope(approved_hosts)
    frame = observation.frame
    now = clock()
    if type(now) not in (int, float) or not math.isfinite(now):
        raise Rejected("Malformed local observation clock.")
    _validate_frame(frame, identity, now)
    if frame.saved_path or frame.saved_sha256 or frame.verified_text:
        raise Rejected("Private text or saved output is not approved Chrome context.")
    host = _current_host(observation, scope)
    links, outside_count = _project_links(observation, scope)
    visible = _project_text(observation)
    _guard(guard_ok)
    payload = ControlScreenPayload(observation, identity, scope, host, visible,
                                   links, outside_count,
                                   base64.b64encode(frame.png).decode("ascii"))
    payload.check_delivery(guard_ok, clock=clock)
    return payload
