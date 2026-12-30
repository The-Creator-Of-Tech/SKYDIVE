import json
import threading
import unittest
from dataclasses import replace
from hashlib import sha256
from unittest.mock import Mock,patch

from skydive_assist.control_session import (ResearchComparisonRequest,ResearchComparisonSource,
                                           ResearchComparisonResult)
from skydive_assist.research_comparison import compare_research_sources
from skydive_assist.session import Rejected


def request(count=3):
    texts=("Public astronomy snapshot\r\nअभ्यास","Lunar formations", "A third earlier public snapshot")
    sources=tuple(ResearchComparisonSource(f"source {i}",text,sha256(text.encode("utf-8")).hexdigest())
                  for i,text in enumerate(texts[:count],1))
    return ResearchComparisonRequest(topic="lunar geology",sources=sources,token="private-token",
        current_url="https://example.org/private-native-current",reserved_at=10.,epoch=5,cancel=threading.Event())


def response(obj):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(obj)}]}}]}


class ResearchComparisonProviderTests(unittest.TestCase):
    def test_actual_structured_text_only_request_and_source_recommendation(self):
        req=request()
        expected={"source_ids":["source 1","source 2","source 3"],
                  "comparison":"Source 1 and source 2 cover earlier lunar evidence differently. The texts mention 3 observations and 12 samples.",
                  "uncertainty":"The snapshots are incomplete.",
                  "recommended_source_id":"source 2","reason":"Source 2 appears useful for the topic."}
        transport=Mock(return_value=response(expected))
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            result=compare_research_sources(req,remote_consent=True,transport=transport,guard_ok=lambda:True)
        self.assertEqual(result,ResearchComparisonResult(tuple(expected["source_ids"]),expected["comparison"],
            expected["uncertainty"],expected["recommended_source_id"],expected["reason"]))
        url,payload,key=transport.call_args.args
        self.assertTrue(url.startswith("https://generativelanguage.googleapis.com/v1beta/models/"))
        self.assertEqual(set(payload),{"systemInstruction","contents","generationConfig"})
        self.assertEqual(len(payload["contents"][0]["parts"]),1)
        actual=json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(actual,{"topic":req.topic,"sources":[{"id":s.source_id,"text":s.text} for s in req.sources]})
        for secret in (req.token,req.current_url,*[s.sha256 for s in req.sources]):
            self.assertNotIn(secret,json.dumps(payload))

    def test_consent_exact_hash_order_and_cancellation_before_egress(self):
        provider=Mock()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            with self.assertRaises(Rejected):compare_research_sources(request(),transport=provider,guard_ok=lambda:True)
            with self.assertRaises(Rejected):compare_research_sources(request(),remote_consent=True,transport=provider)
            req=request()
            for bad in (replace(req,sources=req.sources[:1]),
                        replace(req,sources=tuple(reversed(req.sources))),
                        replace(req,sources=(replace(req.sources[0],sha256="0"*64),*req.sources[1:]))):
                with self.assertRaises(Rejected):compare_research_sources(bad,remote_consent=True,transport=provider,guard_ok=lambda:True)
            req.cancel.set()
            with self.assertRaises(Rejected):compare_research_sources(req,remote_consent=True,transport=provider,guard_ok=lambda:True)
        provider.assert_not_called()

    def test_invalid_recommendation_ids_citations_tools_or_cancelled_result_refused(self):
        obj={"source_ids":["source 1","source 2"],"comparison":"Earlier evidence differs.",
             "uncertainty":"Incomplete.","recommended_source_id":"source 1","reason":"Source 1 appears useful."}
        invalid=[dict(obj,recommended_source_id="source 4"),dict(obj,source_ids=["source 2","source 1"]),
            dict(obj,comparison="Source 4 is better."),dict(obj,reason="See https://invented.example"),
            dict(obj,comparison="Sources 1 and 9 agree."),dict(obj,comparison="Source eleven proves this."),
            dict(obj,comparison="Sources 1, 4 and 5 agree."),dict(obj,comparison="Source_9 proves this."),
            dict(obj,comparison="See [99]."),dict(obj,comparison="Source 1, 4 and 5 agree."),
            dict(obj,comparison="Source #9 agrees."),dict(obj,comparison="Reference 99 agrees."),
            dict(obj,comparison="The 9th source says otherwise."),dict(obj,comparison="The ninth source says otherwise."),
            dict(obj,comparison="Source 1 and the 9th source says otherwise."),dict(obj,comparison="Source\u200b99 proves this."),
            dict(obj,uncertainty=""),dict(obj,action={"kind":"click"})]
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            for item in invalid:
                with self.assertRaises(Rejected):compare_research_sources(request(2),remote_consent=True,
                    transport=Mock(return_value=response(item)),guard_ok=lambda:True)
            req=request(2)
            def cancelled(*args):
                req.cancel.set();return response(obj)
            with self.assertRaises(Rejected):compare_research_sources(req,remote_consent=True,transport=cancelled,guard_ok=lambda:True)
            bad=response(obj);bad["candidates"][0]["content"]["parts"][0]["functionCall"]={"name":"write"}
            with self.assertRaises(Rejected):compare_research_sources(request(2),remote_consent=True,
                transport=Mock(return_value=bad),guard_ok=lambda:True)

    def test_no_reliable_recommendation_is_explicit_null_not_invented_source(self):
        obj={"source_ids":["source 1","source 2"],"comparison":"Both snapshots are incomplete.",
             "uncertainty":"No independent factual verification.","recommended_source_id":None,
             "reason":"The retained texts do not support choosing one item."}
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            result=compare_research_sources(request(2),remote_consent=True,
                transport=Mock(return_value=response(obj)),guard_ok=lambda:True)
        self.assertIsNone(result.recommended_source_id)
