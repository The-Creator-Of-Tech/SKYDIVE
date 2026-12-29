"""Actual read-only guidance provider protocol with test-only PNG/HTTP boundary."""
from dataclasses import replace
from io import BytesIO
import base64
import json
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from skydive_assist import semantic_guidance as guide
from skydive_assist.semantic_window import SemanticControl, SemanticFrame, SemanticWindow
from skydive_assist.session import Rejected


KEY = "synthetic-unit-key"
CID = "ui-" + "a"*24


def frame():
    b = BytesIO()
    Image.new("RGB",(200,100),"white").save(b,format="PNG")
    identity = SemanticWindow(999123,888234,123456,r"C:\Program Files\PrivateFolder\Reader.exe","PrivateClass")
    return SemanticFrame(identity,"b"*32,time.monotonic(),"c"*64,b.getvalue(),200,100,
                         (SemanticControl(CID,"button","Next",(10,10,50,30)),))


def answer(text="Select Next.", control_id=CID):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[
        {"text":json.dumps({"text":text,"control_id":control_id})}]}}]}


class SemanticGuidanceTests(unittest.TestCase):
    def call(self,f,transport,**kwargs):
        with patch.dict("os.environ",{"GEMINI_API_KEY":KEY},clear=True):
            return guide.explain_semantic(f,"Show me next page",remote_consent=True,
                                          transport=transport,**kwargs)

    def test_exact_wire_only_approved_png_basename_and_sparse_controls(self):
        f=frame()
        transport=Mock(return_value=answer())
        result=self.call(f,transport)
        self.assertEqual(result,guide.SemanticExplanation("Select Next.",CID))
        url,payload,key=transport.call_args.args
        self.assertEqual(key,KEY)
        self.assertEqual(url,guide.GEMINI_URL+guide.MODEL+":generateContent")
        parts=payload["contents"][0]["parts"]
        self.assertEqual(base64.b64decode(parts[1]["inlineData"]["data"]),f.png)
        meta=json.loads(parts[0]["text"])
        self.assertEqual(meta,{"application":"Reader.exe","user_request":"Show me next page",
                         "visible_controls":[{"id":CID,"type":"button","name":"Next","bounds":[10,10,50,30]}]})
        wire=json.dumps(payload)
        for secret in (str(f.identity.hwnd),str(f.identity.pid),"PrivateFolder","PrivateClass",f.revision,f.state_digest,KEY):
            self.assertNotIn(secret,wire)
        self.assertNotIn("tools",payload)
        self.assertNotIn("functionDeclarations",wire)

    def test_consent_and_key_preflight_never_network(self):
        transport=Mock()
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaises(Rejected):
                guide.explain_semantic(frame(),"hello",transport=transport)
            with self.assertRaises(Rejected):
                guide.explain_semantic(frame(),"hello",remote_consent=True,transport=transport)
        transport.assert_not_called()

    def test_invalid_frame_and_labels_never_transmitted(self):
        f=frame()
        for bad in (replace(f,captured_at=f.captured_at-31),replace(f,png=b"fake"),
                    replace(f,width=201),replace(f,revision="other"),
                    replace(f,controls=(f.controls[0],f.controls[0])),
                    replace(f,controls=(SemanticControl(CID,"editor","private document",(0,0,10,10)),)),
                    replace(f,controls=(SemanticControl(CID,"button","Next",(-1,0,10,10)),))):
            transport=Mock()
            with self.subTest(bad=bad),self.assertRaises(Rejected):
                self.call(bad,transport)
            transport.assert_not_called()

    def test_stale_or_cancelled_before_and_after_request(self):
        f=frame()
        for checks,expected in (([False],0),([True,False],0),([True,True,False],1)):
            transport=Mock(return_value=answer())
            with self.subTest(checks=checks),self.assertRaises(Rejected):
                self.call(f,transport,guard_ok=Mock(side_effect=checks))
            self.assertEqual(transport.call_count,expected)

    def test_strict_schema_unknown_id_extra_keys_rejected(self):
        for response in (answer(control_id="ui-"+"d"*24),
                         {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"text":"ok","control_id":null,"point":[0,0]}'}]}}]},
                         {"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{"name":"click"}}]}}]},
                         {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"text":"x","text":"y","control_id":null}'}]}}]},
                         {"candidates":[{"finishReason":"SAFETY","content":{"parts":[{"text":"blocked"}]}}]},
                         answer(text="x"*601)):
            with self.subTest(response=response),self.assertRaises(Rejected):
                self.call(frame(),Mock(return_value=response))
        self.assertEqual(self.call(frame(),Mock(return_value=answer(control_id=None))).control_id,None)

    def test_transport_exception_sanitized_no_retry(self):
        transport=Mock(side_effect=Rejected(KEY))
        with self.assertRaises(Rejected) as e:
            self.call(frame(),transport)
        self.assertNotIn(KEY,str(e.exception))
        transport.assert_called_once()


if __name__=="__main__":
    unittest.main()
