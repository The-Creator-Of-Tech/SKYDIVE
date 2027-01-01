import unittest
from skydive_assist.desktop_planner import _proposal_json
from skydive_assist.session import Rejected

class DesktopPlannerTests(unittest.TestCase):
    def test_exact_one_step_shape(self):
        self.assertEqual(_proposal_json('{"kind":"search","target":"chrome_address","text":"Python tutorials"}'),
                         ("search","chrome_address","Python tutorials",None))
        self.assertEqual(_proposal_json('{"kind":"guide","target":"chrome_address","text":"Address field.","point":[0.2,0.3]}')[3],(.2,.3))
    def test_reject_unsupported_actions_shapes_and_coordinate_click(self):
        for text in (
            '{"kind":"shell","target":"terminal","text":"cmd"}',
            '{"kind":"search","target":"chrome_address","text":"q","point":[0.2,0.3]}',
            '{"kind":"guide","target":"chrome_address","text":"x","point":[true,0.3]}',
            '{"kind":"done","target":"","text":"x","text":"duplicate"}',
            '{"kind":"done","target":"","text":"x","extra":1}',
        ):
            with self.subTest(text=text),self.assertRaises(Rejected):
                _proposal_json(text)

    def test_actual_wire_shape_omits_local_path_and_requires_consent(self):
        import json,os
        from unittest.mock import Mock,patch
        from tests.test_desktop_broker import broker,PATH
        from skydive_assist.desktop_planner import plan
        b,t,_=broker("notepad")
        frame=b.observe()
        transport=Mock(return_value={"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"kind":"save_as","target":"notepad_save","text":""}'}]}}]})
        with patch.dict(os.environ,{"GEMINI_API_KEY":"fake-unit-key"},clear=True):
            with self.assertRaises(Rejected):
                plan(b.authorization,frame,"save "+PATH,transport=transport)
            transport.assert_not_called()
            action=plan(b.authorization,frame,"save "+PATH,transport=transport,remote_consent=True)
        self.assertEqual(action.text,"")
        url,payload,key=transport.call_args.args
        self.assertIn("generativelanguage.googleapis.com",url)
        self.assertNotIn(PATH,json.dumps(payload))
        self.assertNotIn(PATH,json.loads(payload["contents"][0]["parts"][0]["text"])["user_objective"])
        schema=payload["generationConfig"]["responseJsonSchema"]
        branches={item["properties"]["kind"]["enum"][0]:item for item in schema["anyOf"]}
        self.assertEqual(set(branches),{"replace_text","save_as","done","guide"})
        for kind,branch in branches.items():
            self.assertFalse(branch["additionalProperties"])
            self.assertEqual(branch["required"],["kind","target","text"])
            self.assertEqual("point" in branch["properties"],kind=="guide")
        self.assertEqual(branches["save_as"]["properties"]["text"]["enum"],[""])
        self.assertNotIn(PATH,json.dumps(schema))
