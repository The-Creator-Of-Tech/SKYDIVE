"""Separate candidate cardinality and visited-source budget at proposal/review."""
import os
from functools import partial
import unittest
from unittest.mock import Mock,patch
from skydive_assist import semantic_intent as s
from skydive_assist.subject_count_intent import resolve_target
from skydive_assist.control_session import _compound_request,_subject_target_count,ControlSession
from skydive_assist.session import Rejected
from tests.test_semantic_intent import ready,step,response,CAPS
from tests.test_semantic_pending import draft,data
from tests import test_semantic_controller,test_semantic_eligibility_integration,test_compound_research


class SubjectCountIntentTests(unittest.TestCase):
    topic="free beginner networking courses"
    utterance="Find three free beginner networking courses, review only two websites, compare price and language, and save courses.txt"

    def propose(self,text,steps,*,pending=None,draft_value=None,status="ready"):
        obj=ready(*steps) if draft_value is None and status=="ready" else data(status,draft_value,steps)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
            return s.propose_semantic_intent(text,CAPS,pending=pending,remote_consent=True,guard_ok=lambda:True,transport=Mock(return_value=response(obj)))

    def test_explicit_count_separate_from_website_budget(self):
        candidate=step("subject_report",self.topic+"\ncourses.txt",2,False,("price","language"))
        p=self.propose(self.utterance,(candidate,))
        self.assertEqual(p.steps[0].target_subject_count,3)
        canonical=s.canonical_command(p,CAPS)
        self.assertEqual(_compound_request(canonical),(self.topic,2,"courses.txt",True))
        self.assertEqual(_subject_target_count(canonical),3)
        with self.assertRaises(Rejected):
            self.propose(self.utterance,({**candidate,"count":3},))
        with self.assertRaises(Rejected):
            self.propose(self.utterance,({**candidate,"target_subject_count":2},))
        with self.assertRaises(Rejected):
            self.propose(self.utterance,(step("research_report",self.topic+"\ncourses.txt",2,True),))
        with self.assertRaises(Rejected):
            self.propose(self.utterance,(step("search",self.topic),))

    def test_target_count_followup_and_no_silent_loss(self):
        initial=draft(topic=self.topic,constraints=("free","beginner"),criteria=("price","language"),output=False,missing=("clarification",))
        p=self.propose("Find three free beginner networking courses",(),draft_value=initial,status="clarify")
        previous=s.next_pending(p,None,"Find three free beginner networking courses")
        self.assertEqual(previous.draft.target_subject_count,3)
        narrowed=draft(topic=self.topic,constraints=("free","beginner","Hindi"),criteria=("price","language"),output=False,missing=("clarification",),base=1,mode="refine")
        p=self.propose("Only Hindi please",(),pending=previous,draft_value=narrowed,status="clarify")
        previous=s.next_pending(p,previous,"Only Hindi please")
        self.assertEqual(previous.draft.target_subject_count,3)
        self.assertEqual(previous.draft.constraints,("free","beginner","Hindi"))
        revised={**narrowed,"base_revision":2,"target_subject_count":4}
        p=self.propose("Actually make it four",(),pending=previous,draft_value=revised,status="clarify")
        self.assertEqual(p.draft.target_subject_count,4)
        self.assertEqual(p.draft.constraints,previous.draft.constraints)
        with self.assertRaises(Rejected):
            self.propose("Only Hindi please",(),pending=previous,draft_value={**revised,"target_subject_count":0},status="clarify")

    def test_count_not_invented_and_units_not_candidates(self):
        self.assertEqual(resolve_target("Find a laptop under 30000 INR"),0)
        self.assertEqual(resolve_target("Search Python 3 tutorials"),0)
        self.assertEqual(resolve_target("Find courses under three hours"),0)
        self.assertEqual(resolve_target("Find three free apps under two GB"),3)
        self.assertEqual(resolve_target("तीन मुफ्त शुरुआती कोर्स खोजो।"),3)
        self.assertEqual(resolve_target("Teen free Hindi courses dhundo"),3)
        self.assertEqual(resolve_target("Sirf teen Hindi courses",followup=True),3)
        self.assertIsNone(resolve_target("Find five different candidates"))
        candidate=step("subject_report","public free apps\napps.txt",2,False,("price",))
        with self.assertRaises(Rejected):
            self.propose("Find free apps and save apps.txt",({**candidate,"target_subject_count":3},))
        with self.assertRaises(Rejected):
            self.propose("Find five free apps and save apps.txt",(candidate,))
        with self.assertRaises(Rejected):
            self.propose("Find three free apps using four URLs and save apps.txt",(candidate,))
        with self.assertRaises(Rejected):
            self.propose("Don't find three free apps; save apps.txt",(candidate,))
        with self.assertRaises(Rejected):
            self.propose("Find three free apps, do not save apps.txt",(candidate,))

    def test_exact_review_shows_distinct_target_and_existing_source_budget(self):
        c,_,dto=test_semantic_controller.SemanticControllerTests().setup_current(self.utterance)
        helper=test_semantic_eligibility_integration.TypedReportIntegrationTests()
        output,backend=helper.synthetic_output();self.addCleanup(helper.doCleanups)
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=test_compound_research.HOSTS,
            allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
            allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=24)
        c.control_session=scope;c.control_runner=Mock()
        proposed=step("subject_report",self.topic+"\ncourses.txt",2,False,("price","language"))
        transport=Mock(return_value=response(ready(proposed)));guard=Mock(available=True);guard.start.return_value=True
        c._start=Mock(side_effect=lambda kind,fn,*a,**kw:(fn(c.cancel,c.generation),True)[1])
        with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}), \
             patch("skydive_assist.manual_activity.ManualActivityGuard",return_value=guard), \
             patch("skydive_assist.semantic_intent.propose_semantic_intent",partial(s.propose_semantic_intent,transport=transport)):
            before=scope.remaining_commands;c._dispatch_control_final()
            _,kind,value=c.media_events.get_nowait();self.assertEqual(kind,"semantic_plan")
            self.assertEqual(scope.remaining_commands,before);backend.create_text.assert_not_called()
            c.semantic_pending=value;c._start=Mock(return_value=True)
            with patch("skydive_assist.concurrent_controller.messagebox.askyesno",return_value=True) as review:c._dispatch_semantic_review()
        shown=review.call_args.args[1]
        self.assertIn("Target independently evidence-qualified subjects: 3",shown)
        self.assertIn("approved source visit budget: 2",shown)
        self.assertEqual(scope._command.subject_target_count,3)
        self.assertEqual(scope._command.compound_source_count,2)
        backend.create_text.assert_not_called()

if __name__=="__main__":unittest.main()
