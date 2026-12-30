import json
import threading
import unittest
from dataclasses import replace
from hashlib import sha256
from unittest.mock import Mock,patch

from skydive_assist.control_session import RetainedComparisonSource,RetainedComparisonRequest,RetainedComparisonResult
from skydive_assist.retained_comparison import compare_retained
from skydive_assist.session import Rejected
from skydive_assist.floating_bar import _control_result_text


def request():
    values=(("pinned window 1","First retained\r\nअभ्यास"),
            ("current window","Second has apparent [Pinned window 1] marker"))
    sources=tuple(RetainedComparisonSource(a,t,sha256(t.encode("utf-8")).hexdigest()) for a,t in values)
    return RetainedComparisonRequest(sources,"private ledger token","current window",10.,threading.Event())


def response(obj):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj)}]}}]}


class RetainedComparisonProviderTests(unittest.TestCase):
    def test_exact_text_only_request_no_native_metadata_tools_or_hash_egress(self):
        req=request()
        obj={"aliases":[s.alias for s in req.sources],"comparison":"Both mention earlier content.",
             "uncertainty":"The model summaries may be incomplete."}
        provider=Mock(return_value=response(obj))
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            actual=compare_retained(req,remote_consent=True,transport=provider,guard_ok=lambda:True)
        self.assertEqual(actual,RetainedComparisonResult(tuple(obj["aliases"]),obj["comparison"],obj["uncertainty"]))
        url,payload,key=provider.call_args.args
        self.assertTrue(url.startswith("https://generativelanguage.googleapis.com/v1beta/models/"))
        self.assertEqual(set(payload),{"systemInstruction","contents","generationConfig"})
        self.assertEqual(payload["contents"][0]["role"],"user")
        self.assertEqual(len(payload["contents"][0]["parts"]),1)
        decoded=json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(decoded,{"sources":[{"id":s.alias,"text":s.text} for s in req.sources],"request":"Compare the retained summaries."})
        for private in (req.token,*[s.sha256 for s in req.sources]):
            self.assertNotIn(private,json.dumps(payload))

    def test_consent_guard_bad_source_or_active_no_provider(self):
        provider=Mock()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            with self.assertRaises(Rejected):compare_retained(request(),transport=provider,guard_ok=lambda:True)
            with self.assertRaises(Rejected):compare_retained(request(),remote_consent=True,transport=provider)
            for req in (replace(request(),sources=request().sources[:1]),
                        replace(request(),active_alias="pinned window 2"),
                        replace(request(),sources=(replace(request().sources[0],sha256="0"*64),request().sources[1])),
                        replace(request(),sources=(request().sources[0],request().sources[0]))):
                with self.assertRaises(Rejected):compare_retained(req,remote_consent=True,transport=provider,guard_ok=lambda:True)
            req=request();req.cancel.set()
            with self.assertRaises(Rejected):compare_retained(req,remote_consent=True,transport=provider,guard_ok=lambda:True)
        provider.assert_not_called()

    def test_wrong_alias_extra_action_malformed_or_revoked_response_never_accepted(self):
        expected={"aliases":["pinned window 1","current window"],"comparison":"Earlier text.","uncertainty":"Unverified."}
        bad=[dict(expected,aliases=["current window","pinned window 1"]),
             dict(expected,aliases=["unreviewed","current window"]),
             dict(expected,action={"kind":"click"}),
             dict(expected,uncertainty=""),
             dict(expected,comparison="x"*1201)]
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-test-key"}):
            for item in bad:
                with self.assertRaises(Rejected):compare_retained(request(),remote_consent=True,transport=Mock(return_value=response(item)),guard_ok=lambda:True)
            req=request()
            def cancelled(*args):
                req.cancel.set()
                return response(expected)
            with self.assertRaises(Rejected):compare_retained(req,remote_consent=True,transport=cancelled,guard_ok=lambda:True)
            raw={"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{"name":"click"}}]}}]}
            with self.assertRaises(Rejected):compare_retained(request(),remote_consent=True,transport=Mock(return_value=raw),guard_ok=lambda:True)

    def test_result_panel_has_retained_snapshot_provenance_and_no_choices(self):
        value=_control_result_text("Model comparison","Retained snapshots")
        self.assertIn("Earlier model-generated text snapshots only",value)
        self.assertIn("not factual or live-screen verification",value)
        self.assertIsNone(_control_result_text("Comparison","Retained snapshots",("unverified choice",)))
