import json
import unittest
from unittest.mock import patch
from skydive_assist.providers import decode_action, plan, compose_request, VisualGuidance
from skydive_assist.session import Action, Frame, Rejected

class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.frame=Frame("fixture",b"png",20,20,("note","count","reset"))
    def test_local_payload(self):
        def transport(url,payload):
            self.assertEqual(url,"http://127.0.0.1:11434/api/chat")
            self.assertFalse(payload["stream"])
            self.assertEqual(payload["messages"][1]["images"],["cG5n"])
            return {"message":{"content":'{"kind":"click","control":"count","text":""}'}}
        self.assertEqual(plan("ollama","vision","increment",self.frame,transport=transport),Action("click","count"))
    def test_remote_no_consent(self):
        with self.assertRaises(Rejected):
            plan("openai","vision","increment",self.frame,transport=lambda *a: self.fail("unexpected transfer"))
    def test_remote_no_key(self):
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaises(Rejected):
                plan("openai","vision","increment",self.frame,remote_consent=True,transport=lambda *a: self.fail("unexpected transfer"))
    def test_remote_payload(self):
        def transport(url,payload,key):
            self.assertEqual(url,"https://api.openai.com/v1/chat/completions")
            self.assertEqual(key,"unit-test-only")
            self.assertEqual(payload["messages"][1]["content"][1]["image_url"]["url"],"data:image/png;base64,cG5n")
            return {"choices":[{"message":{"content":'{"kind":"type","control":"note","text":"Hello"}'}}]}
        with patch.dict("os.environ",{"OPENAI_API_KEY":"unit-test-only"}):
            self.assertEqual(plan("openai","vision","write Hello",self.frame,remote_consent=True,transport=transport),Action("type","note","Hello"))
    def test_guidance(self):
        self.assertEqual(decode_action('{"kind":"guide","message":"Use the Count button."}'),"Use the Count button.")
    def test_untrusted_actions(self):
        for data in ('{"kind":"click","kind":"type","control":"note","text":"x"}', "not json",'[]','{"kind":"shell","control":"count","text":""}',
                     '{"kind":"click","control":"count","text":"","url":"https://example.org"}',
                     '{"kind":"type","control":"note","text":"shortcut\\u001b"}',
                     '{"kind":"click","control":"outside","text":""}',
                     '{"kind":"click","control":"count","text":null}',
                     '{"kind":"guide","message":{}}'):
            with self.subTest(data=data),self.assertRaises(Rejected):
                decode_action(data)
    def test_provider_failure_closed(self):
        with self.assertRaises(Rejected):
            plan("ollama","vision","increment",self.frame,transport=lambda *a:{})
    def test_invalid_provider(self):
        with self.assertRaises(Rejected):
            plan("https://example.org","model","increment",self.frame,transport=lambda *a:self.fail("network"))
    def test_large_inputs(self):
        with self.assertRaises(Rejected):
            plan("ollama","vision","x"*1001,self.frame,transport=lambda *a:self.fail("network"))


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.frame=Frame("fixture",b"png",20,20,("note","count","reset"))
    def test_official_gemini_payload(self):
        def transport(url,payload,key):
            self.assertEqual(url,"https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent")
            self.assertEqual(key,"unit-test-only")
            self.assertEqual(payload["contents"][0]["parts"][1]["inlineData"],
                             {"mimeType":"image/png","data":"cG5n"})
            self.assertEqual(payload["generationConfig"]["responseMimeType"],"application/json")
            self.assertEqual(payload["generationConfig"]["candidateCount"],1)
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[
                {"thought":True,"text":"not output"},
                {"text":'{"kind":"click","control":"count","text":""}'}]}}]}
        with patch.dict("os.environ",{"GEMINI_API_KEY":"unit-test-only"}):
            self.assertEqual(plan("gemini","gemini-test","increment",self.frame,
                                  remote_consent=True,transport=transport),Action("click","count"))
    def test_gemini_remote_requires_consent_and_key(self):
        with patch.dict("os.environ",{},clear=True):
            for consent in (False,True):
                with self.subTest(consent=consent),self.assertRaises(Rejected):
                    plan("gemini","gemini-test","increment",self.frame,remote_consent=consent,
                         transport=lambda *args:self.fail("unexpected transfer"))
    def test_model_id_not_url(self):
        with patch.dict("os.environ",{"GEMINI_API_KEY":"unit-test-only"}):
            with self.assertRaises(Rejected):
                plan("gemini","../../evil","increment",self.frame,remote_consent=True,
                     transport=lambda *args:self.fail("unexpected transfer"))
    def test_blocked_or_incomplete_gemini(self):
        for body in ({},{"candidates":[]},{"candidates":[{"finishReason":"SAFETY"}]},
                     {"candidates":[{"finishReason":"MAX_TOKENS"}]}):
            with self.subTest(body=body),patch.dict("os.environ",{"GEMINI_API_KEY":"unit-test-only"}),self.assertRaises(Rejected):
                plan("gemini","gemini-test","count",self.frame,remote_consent=True,
                     transport=lambda *args:body)

class ReadOnlyProviderTests(unittest.TestCase):
    def test_read_only_result_never_becomes_action(self):
        frame=Frame("read-only",b"png",20,20,())
        def response(action):
            return lambda *args:{"message":{"content":action}}
        result=plan("ollama","vision","explain calculator",frame,
                    transport=response('{"kind":"guide","message":"Use plus to add."}'))
        self.assertEqual(result,"Use plus to add.")
        with self.assertRaises(Rejected):
            plan("ollama","vision","click",frame,
                 transport=response('{"kind":"click","control":"count","text":""}'))


class VisualGuidanceTests(unittest.TestCase):
    def test_point_is_guidance_and_never_action(self):
        result=decode_action('{"kind":"guide","message":"Look here.","point":[0.2,0.7]}')
        self.assertEqual(result,VisualGuidance("Look here.",(0.2,0.7)))
        self.assertNotIsInstance(result,Action)
    def test_bad_points_fail_closed(self):
        for point in ("[-1,0.5]","[0.1,2]","[NaN,0.2]","[true,0.5]","[0.5]","[0.2,0.5,0.1]"):
            with self.subTest(point=point),self.assertRaises(Rejected):
                decode_action('{"kind":"guide","message":"Look here.","point":'+point+'}')
    def test_explicit_user_preferences_bound(self):
        self.assertEqual(compose_request("hello"),"hello")
        self.assertIn("explain simply",compose_request("hello","explain simply"))
        with self.assertRaises(Rejected):
            compose_request("hello","x"*301)

class TransportBoundaryTests(unittest.TestCase):
    def test_gemini_api_key_header_never_in_url_or_bearer(self):
        from unittest.mock import MagicMock
        from skydive_assist.providers import request_json, GEMINI_URL
        opener=MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value=b'{"ok":true}'
        with patch("skydive_assist.providers.build_opener",return_value=opener):
            result=request_json(GEMINI_URL+"gemini-test:generateContent",{"x":1},"unit-test-only")
        self.assertEqual(result,{"ok":True})
        request=opener.open.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"),"unit-test-only")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertNotIn("unit-test-only",request.full_url)
    def test_malformed_outer_json_has_fixed_safe_category(self):
        from unittest.mock import MagicMock
        from skydive_assist.providers import request_json, GEMINI_URL, ProviderResponseJSONRejected
        opener=MagicMock();opener.open.return_value.__enter__.return_value.read.return_value=b'NOT-JSON PRIVATE-CONTENT'
        with patch("skydive_assist.providers.build_opener",return_value=opener), self.assertRaises(ProviderResponseJSONRejected) as err:
            request_json(GEMINI_URL+"gemini-test:generateContent",{},"synthetic-key")
        self.assertNotIn("PRIVATE-CONTENT",str(err.exception))
        opener.open.assert_called_once()

    def test_invalid_destination_rejects_key_before_network(self):
        from skydive_assist.providers import request_json
        with patch("skydive_assist.providers.build_opener") as opener:
            with self.assertRaises(Rejected):
                request_json("https://example.org",{},"unit-test-only")
            opener.assert_not_called()
