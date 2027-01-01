"""Explicit model metadata check, not a Gemini Live or microphone test.

Google official Models API: https://aistudio.google.com/api-reference/models
Auth and host: https://aistudio.google.com/api-reference#authentication
Only the user-triggered settings action may call this function. No prompts,
capture, audio, retries, redirects, proxy or provider response logs.
"""
from .provider_credentials import get_session_key
import http.client
import json
import os
import queue
import ssl
import threading
import time

_HOST = "generativelanguage.googleapis.com"
_PATH = "/v1beta/models/gemini-live-1"
_MODEL = "models/gemini-live-1"
_TIMEOUT = 8.0
_MAX_METADATA = 65536
_SLOT = threading.Lock()

_NO_KEY = "ACCESS-KEY: No Gemini API key is configured. Enter your own key in Settings."
_INVALID_KEY = "ACCESS-KEY: The configured key has an invalid local format. Check Settings."
_TIMEOUT_MESSAGE = "ACCESS-TIMEOUT: Model metadata check timed out. This is not a Live-session result."
_BUSY = "ACCESS-BUSY: An earlier metadata check is still completing. No new request sent."
_CANCELLED = "ACCESS-CANCELLED: Earlier metadata check discarded. An already-sent request cannot be recalled."
_VISIBLE = "ACCESS-200: Gemini Live 1 model metadata is visible. This does not prove Live voice-session access."
_UNEXPECTED = "ACCESS-RESPONSE: Model metadata response was unexpected. Live access is not verified."


def _status_message(status):
    if status == 400:
        return "ACCESS-400: Google rejected the metadata request. Check the configured key and project."
    if status == 401:
        return "ACCESS-401: Google did not authenticate the key. Check its validity and project in AI Studio."
    if status == 403:
        return "ACCESS-403: Google denied metadata access. Check project verification, restrictions and permissions."
    if status == 404:
        return "ACCESS-404: Gemini Live 1 metadata was unavailable for this request. Check model/project availability."
    if status == 429:
        return "ACCESS-429: Google reported a request or quota limit. Check your project rate limits; no retry attempted."
    if 500 <= status <= 599:
        return "ACCESS-SERVICE: Google returned a server error. Try later; no retry attempted."
    if 300 <= status <= 399:
        return "ACCESS-REDIRECT: An unexpected redirect was refused. No credential was forwarded."
    return _UNEXPECTED


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _request(key, deadline, cancel=None):
    connection = None
    try:
        # Explicitly construct TLS client context rather than honoring
        # SSLKEYLOGFILE or any application proxy/alternate API endpoint.
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_default_certs()
        if cancel is not None and cancel.is_set():
            return _CANCELLED
        connection = http.client.HTTPSConnection(
            _HOST, port=443, timeout=_remaining(deadline), context=tls)
        connection.set_debuglevel(0)
        connection.connect()
        # A DNS or TLS call may have returned after the caller timed out.
        # Do not send a credential if the overall deadline has elapsed.
        connection.sock.settimeout(_remaining(deadline))
        if cancel is not None and cancel.is_set():
            return _CANCELLED
        connection.request("GET", _PATH, headers={
            "x-goog-api-key": key, "Accept": "application/json",
            "Connection": "close",
        })
        connection.sock.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            if cancel is not None and cancel.is_set():
                return _CANCELLED
            if response.status != 200:
                return _status_message(response.status)
            # Never return or log a raw response body. A valid model identity
            # is stronger evidence than status alone, but is not Live proof.
            _remaining(deadline)
            raw = response.read(_MAX_METADATA + 1)
            _remaining(deadline)
            if not 0 < len(raw) <= _MAX_METADATA:
                return _UNEXPECTED
            payload = json.loads(raw)
            if type(payload) is not dict or payload.get("name") != _MODEL:
                return _UNEXPECTED
            return _VISIBLE
    except TimeoutError:
        return _TIMEOUT_MESSAGE
    except ssl.SSLError:
        return "ACCESS-TLS: Secure Google connection failed. Check system time and trusted certificates."
    except (OSError, http.client.HTTPException):
        return "ACCESS-NETWORK: Could not complete Google's metadata request. Check connectivity."
    except Exception:
        return _UNEXPECTED
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def check_live_access(*,key=None,cancel=None):
    """Return one sanitized message, within 8s; never opens mic or Live WS.

    Socket timeout does not bound a DNS resolver or every streaming read, so
    the caller also has a deadline. The single worker slot stays held until
    actual network cleanup completes, including after return on timeout.
    The setup wizard passes the exact key snapshot and its revocation event.
    Cancellation suppresses stale results and stops before a not-yet-dispatched
    credential request where possible; it cannot recall already-sent bytes.
    """
    if cancel is not None and cancel.is_set():
        return _CANCELLED
    key = get_session_key() if key is None else key
    if type(key) is not str:
        return _INVALID_KEY
    key = key.strip()
    if not key:
        return _NO_KEY
    if len(key) > 4096 or not key.isascii() or any(not 33 <= ord(c) <= 126 for c in key):
        return _INVALID_KEY
    if not _SLOT.acquire(blocking=False):
        return _BUSY
    outcome = queue.Queue(maxsize=1)
    deadline = time.monotonic() + _TIMEOUT

    def worker():
        try:
            outcome.put_nowait(_request(key, deadline, cancel))
        finally:
            _SLOT.release()

    try:
        threading.Thread(target=worker, name="aero-model-access", daemon=True).start()
    except Exception:
        _SLOT.release()
        return _UNEXPECTED
    try:
        result=outcome.get(timeout=_remaining(deadline))
        return _CANCELLED if cancel is not None and cancel.is_set() else result
    except (queue.Empty, TimeoutError):
        return _CANCELLED if cancel is not None and cancel.is_set() else _TIMEOUT_MESSAGE
