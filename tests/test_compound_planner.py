import json
import unittest
from unittest.mock import Mock,patch
from skydive_assist.control_planner import ControlProposal,plan_control_step,parse_control_proposal
from skydive_assist.session import Rejected


def reply(kind,argument):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[
        {"text":json.dumps({"kind":kind,"argument":argument})}]}}]}


class CompoundPlannerProposalTests(unittest.TestCase):
    def test_actual_structured_transport_offers_only_typed_current_actions(self):
        context={"compound_research":True,"research_topic":"rainwater collection",
                 "required_sources":3,"retained_sources":1,
                 "eligible_results":[{"id":"different-live-result","title":"Public reservoir basics","host":"example.org"}]}
        transport=Mock(return_value=reply("open_link","different-live-result"))
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            result=plan_control_step("Research rainwater collection using three sources and save summary directly as rain notes.txt",
                context,allowed_kinds=("open_link","stop"),guard_ok=lambda:True,remote_consent=True,transport=transport)
        self.assertEqual(result,ControlProposal("open_link","different-live-result"))
        url,payload,key=transport.call_args.args
        self.assertIn("generativelanguage.googleapis.com",url)
        self.assertEqual(payload["generationConfig"]["responseSchema"]["properties"]["kind"]["enum"],["open_link","stop"])
        self.assertNotIn("tools",payload)
        info=json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(info["local_context"],context)
        self.assertIn("Never",payload["systemInstruction"]["parts"][0]["text"].replace("never","Never"))

    def test_compound_only_operations_cannot_leak_into_generic_offering(self):
        transport=Mock()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            for kind in ("back","direct_save","compare"):
                with self.assertRaises(Rejected):
                    plan_control_step("Open Chrome",{},allowed_kinds=(kind,),guard_ok=lambda:True,
                        remote_consent=True,transport=transport)
        transport.assert_not_called()
        for kind,value in (("back","https://private.example"),("direct_save","C:\\Users\\Owner\\file.txt"),("compare","invented source")):
            with self.assertRaises(Rejected):parse_control_proposal(json.dumps({"kind":kind,"argument":value}),(kind,))
        self.assertEqual(parse_control_proposal('{"kind":"direct_save","argument":""}',("direct_save",)),ControlProposal("direct_save",""))

    def test_no_tool_result_or_stale_guard_may_pass(self):
        context={"compound_research":True,"research_topic":"public astronomy"}
        bad=reply("direct_save","");bad["candidates"][0]["content"]["parts"][0]["functionCall"]={"name":"write"}
        with patch.dict("os.environ",{"GEMINI_API_KEY":"synthetic-not-real"}):
            with self.assertRaises(Rejected):plan_control_step("Research public astronomy",context,allowed_kinds=("direct_save",),
                guard_ok=lambda:True,remote_consent=True,transport=Mock(return_value=bad))
            transport=Mock()
            with self.assertRaises(Rejected):plan_control_step("Research public astronomy",context,allowed_kinds=("search",),
                guard_ok=lambda:True,pre_send=lambda:False,remote_consent=True,transport=transport)
        transport.assert_not_called()
