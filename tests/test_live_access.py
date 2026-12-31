"""Synthetic transport boundary tests only; no provider requests."""
import json
import os
import ssl
import threading
import time
import unittest
from unittest.mock import Mock, patch

from skydive_assist import live_access as access


class LiveAccessTests(unittest.TestCase):
    def setUp(self):
        self.key = "dummy-test-key"
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": self.key})
        self.env.start()
        self.addCleanup(self.env.stop)

    def request(self, status=200, payload=None):
        connection, response = Mock(), Mock()
        connection.getresponse.return_value.__enter__ = Mock(return_value=response)
        connection.getresponse.return_value.__exit__ = Mock(return_value=None)
        response.status = status
        response.read.return_value = json.dumps(
            {"name": "models/gemini-live-1"} if payload is None else payload).encode()
        with patch.object(access.http.client, "HTTPSConnection", return_value=connection) as factory:
            message = access.check_live_access()
        factory.assert_called_once()
        self.assertEqual(factory.call_args.args, ("generativelanguage.googleapis.com",))
        self.assertEqual(factory.call_args.kwargs["port"], 443)
        self.assertLessEqual(factory.call_args.kwargs["timeout"], 8)
        tls = factory.call_args.kwargs["context"]
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
        connection.request.assert_called_once_with(
            "GET", "/v1beta/models/gemini-live-1",
            headers={"x-goog-api-key": self.key, "Accept": "application/json", "Connection": "close"})
        connection.close.assert_called_once()
        self.assertNotIn(self.key, message)
        if status != 200:
            response.read.assert_not_called()
        return message

    def test_exact_model_metadata_not_live_proof(self):
        self.assertIn("does not prove", self.request())
        self.assertIn("ACCESS-RESPONSE", self.request(payload={"name": "other-model"}))

    def test_http_statuses_no_body_no_redirect_or_retry(self):
        for code, category in [(301, "REDIRECT"), (400, "400"), (401, "401"),
                               (403, "403"), (404, "404"), (429, "429"),
                               (503, "SERVICE")]:
            with self.subTest(code=code):
                self.assertTrue(self.request(code).startswith("ACCESS-" + category))

    def test_missing_and_invalid_key_no_request(self):
        for key in ("", "bad\nheader", "bad key"):
            with patch.dict(os.environ, {"GEMINI_API_KEY": key}), patch.object(
                    access.http.client, "HTTPSConnection") as factory:
                self.assertTrue(access.check_live_access().startswith("ACCESS-KEY"))
                factory.assert_not_called()

    def test_sanitized_transport_error(self):
        for error, category in [(ssl.SSLError("raw private body"), "TLS"),
                                (OSError("raw private body"), "NETWORK"),
                                (TimeoutError("raw private body"), "TIMEOUT")]:
            with patch.object(access.http.client, "HTTPSConnection", side_effect=error):
                result = access.check_live_access()
            self.assertTrue(result.startswith("ACCESS-" + category))
            self.assertNotIn("private", result)

    def test_timeout_holds_slot_until_worker_really_exits(self):
        entered, finish = threading.Event(), threading.Event()
        def slow(*args):
            entered.set()
            finish.wait(2)
            return "late"
        with patch.object(access, "_TIMEOUT", .03), patch.object(access, "_request", side_effect=slow):
            start = time.monotonic()
            try:
                self.assertEqual(access.check_live_access(), access._TIMEOUT_MESSAGE)
                self.assertTrue(entered.is_set())
                self.assertLess(time.monotonic() - start, .5)
                self.assertEqual(access.check_live_access(), access._BUSY)
            finally:
                finish.set()
                deadline = time.monotonic() + 1
                while access._SLOT.locked() and time.monotonic() < deadline:
                    time.sleep(.005)
            self.assertFalse(access._SLOT.locked())


    def test_snapshotted_key_is_not_replaced_by_later_environment_key(self):
        with patch.object(access,"_request",return_value="sanitized") as request:
            cancel=threading.Event()
            self.assertEqual(access.check_live_access(key="earlier-fixture-key",cancel=cancel),"sanitized")
        self.assertEqual(request.call_args.args[0],"earlier-fixture-key")
        self.assertIs(request.call_args.args[2],cancel)

    def test_revoked_before_worker_no_network(self):
        cancel=threading.Event()
        cancel.set()
        with patch.object(access.http.client,"HTTPSConnection") as factory:
            self.assertEqual(access.check_live_access(key="earlier-fixture-key",cancel=cancel),access._CANCELLED)
        factory.assert_not_called()

    def test_revoked_while_connecting_sends_no_credential(self):
        cancel=threading.Event()
        connection=Mock()
        connection.connect.side_effect=cancel.set
        with patch.object(access.http.client,"HTTPSConnection",return_value=connection):
            self.assertEqual(access.check_live_access(key="earlier-fixture-key",cancel=cancel),access._CANCELLED)
        connection.request.assert_not_called()
        connection.close.assert_called_once()

    def test_revoked_while_waiting_for_response_discards_result(self):
        cancel=threading.Event()
        def request(*args):
            cancel.set()
            return access._VISIBLE
        with patch.object(access,"_request",side_effect=request):
            self.assertEqual(access.check_live_access(key="earlier-fixture-key",cancel=cancel),access._CANCELLED)
