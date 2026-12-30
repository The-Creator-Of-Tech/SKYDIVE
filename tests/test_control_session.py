import hashlib
from dataclasses import replace
import unittest
from skydive_assist.control_session import (ControlSession, ActionEvidence, VisibleLink, BackEvidence,
                                            OrganicResult,OrganicRankEvidence,DirectSaveEvidence,SelectedTargetGrant,SelectedSummarySaveEvidence,
                                            UnifiedSessionAuthority,UnifiedSwitchPermit,UnifiedRoutedCommand,RetainedComparisonResult,ResearchComparisonResult)
from skydive_assist.workspace_output import WorkspaceEvidence
from skydive_assist.session import Rejected


class Clock:
    def __init__(self):self.now=10.0
    def __call__(self):return self.now


def digest(text):return hashlib.sha256(text.encode()).hexdigest()


class ControlSessionTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock()
        self.session=ControlSession(authorized=True,approved_hosts=("www.google.com","www.youtube.com"),
            output_path=r"C:\Users\Owner\Desktop\notes.txt",allow_provider_frames=True,clock=self.clock)
        self.rev=0
        self.live=True

    def command(self,text):
        self.rev+=1
        return self.session.begin_command(text,self.rev,self.rev,voice_current=lambda:self.live)

    def _unified(self,max_commands=8,max_actions=8):
        authority=UnifiedSessionAuthority(authorized=True,max_commands=max_commands,max_actions=max_actions,clock=self.clock)
        browser=ControlSession(authorized=True,approved_apps=("chrome","notepad"),approved_hosts=("www.google.com",),
                               allow_provider_frames=True,output_path=r"C:\Users\Owner\Desktop\notes.txt",authority=authority,lane="browser")
        selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
                                selected_structural=True,authority=authority,lane="selected")
        authority.arm(initial_lane="selected")
        self.session=authority;self.rev=0
        return authority,browser,selected

    def test_unified_global_budget_revision_exact_active_lane(self):
        authority,browser,selected=self._unified(max_commands=4,max_actions=3)
        self.assertIs(authority.active_scope,selected)
        c=self.command("Explain this screen")
        selected.reserve_read_only(c)
        with self.assertRaises(Rejected):browser.begin_command("Open Chrome",2,2,voice_current=lambda:True)
        self.assertTrue(selected.current(c))
        selected.end_addressed_turn(c)
        p=self.command("Switch to browser lane")
        self.assertIsInstance(p,UnifiedSwitchPermit)
        self.assertIsNone(authority.active_scope)
        self.assertTrue(authority.switch_current(p))
        self.assertFalse(selected.current(c))
        self.assertEqual(authority.finish_switch(p,source_verified=True,target_verified=True).kind,"switch_lane")
        self.assertIs(authority.active_scope,browser)
        with self.assertRaises(Rejected):browser.begin_command("Open Chrome",2,2,voice_current=lambda:True)
        c=self.command("Open Chrome")
        selected.revoke_command()  # stale inactive worker must not revoke new lane
        self.assertTrue(browser.current(c))
        permit=browser.authorize(c,"launch","chrome")
        browser.claim(permit)
        browser.finish(permit,ActionEvidence("launch","chrome","actual-owned",True,url="about:blank",blank=True))
        self.assertEqual((browser.remaining_actions,selected.remaining_actions,authority.remaining_actions),(0,0,0))
        self.assertEqual((browser.remaining_commands,selected.remaining_commands,authority.remaining_commands),(1,1,1))
        with self.assertRaises(Rejected):self.command("Switch to selected lane")

    def test_unified_bad_switch_stale_completion_and_stop_fail_closed(self):
        authority,browser,selected=self._unified()
        with self.assertRaises(Rejected):self.command("Switch to browser lane and search for courses")
        self.assertEqual(authority.remaining_commands,7)
        self.assertEqual(authority.remaining_actions,8)
        p=self.command("Switch to browser lane")
        with self.assertRaises(Rejected):authority.finish_switch(p,source_verified=True,target_verified=False)
        self.assertIsNone(authority.active_scope)

    def test_unified_natural_search_route_single_sealed_command_and_action_budget(self):
        authority,browser,selected=self._unified(max_commands=1,max_actions=3)
        route=self.command("Search networking tutorials")
        self.assertIsInstance(route,UnifiedRoutedCommand)
        self.assertIsNone(authority.active_scope)
        self.assertTrue(authority.routed_switch_current(route))
        self.assertEqual((authority.remaining_commands,authority.remaining_actions),(0,2))
        c=authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        self.assertEqual((c.transcript,c.voice_revision,c.command_revision,c.search_query),(route.transcript,1,1,"networking tutorials"))
        self.assertTrue(browser.current(c))
        self.assertFalse(authority.routed_switch_current(route))
        with self.assertRaises(Rejected):authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        self.assertTrue(browser.current(c))
        p=browser.authorize(c,"launch","chrome");browser.claim(p)
        browser.finish(p,ActionEvidence("launch","chrome","exact-browser",True,url="about:blank",blank=True))
        p=browser.authorize(c,"search","chrome",value="networking tutorials",target_verified=True);browser.claim(p)
        browser.finish(p,ActionEvidence("search","chrome","exact-browser",True,url="https://www.google.com/search?q=networking+tutorials",query="networking tutorials"))
        self.assertEqual((authority.remaining_commands,authority.remaining_actions),(0,0))

    def test_unified_natural_route_rejects_underbudget_private_mixed_and_stale(self):
        authority,browser,selected=self._unified(max_actions=2)
        with self.assertRaises(Rejected):self.command("Search tutorials")
        self.assertEqual(authority.active_lane,"selected")
        self.assertEqual(authority.remaining_actions,2)
        authority,browser,selected=self._unified()
        for text in ("Search for my UPI PIN 1234","Search tutorials and switch to selected lane","How do I open Chrome?","Do not open Chrome"):
            with self.subTest(text=text),self.assertRaises(Rejected):self.command(text)
        self.assertEqual(authority.active_lane,"selected")
        route=self.command("Chrome kholo")
        self.assertIsInstance(route,UnifiedRoutedCommand)
        self.live=False
        with self.assertRaises(Rejected):authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        self.assertIsNone(authority.active_scope)

    def test_unified_unique_reviewed_named_route_exact_alias_and_no_duplicate_or_collision(self):
        targets,grants=self._numbered_set_ready(4)
        authority=UnifiedSessionAuthority(authorized=True,max_commands=12,max_actions=10,clock=self.clock)
        browser=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,authority=authority,lane="browser")
        selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
            selected_targets=grants,active_selected_alias="current window",authority=authority,lane="selected")
        authority.arm();self.session=authority;self.rev=0
        with self.assertRaises(Rejected):self.command("Switch to Calculator")  # two independently reviewed calculator windows
        c=self.command("Show Paint")
        self.assertEqual((c.transcript,c.selected_switch_alias),("Show Paint","pinned window 1"))
        source=targets["current window"];target=targets["pinned window 1"]
        p=selected.reserve_selected_switch(c,source.identity,target.identity,source_observation=source.observe(),source_verified=True,target_verified=True)
        selected.finish_selected_switch(p,target.observe());selected.end_addressed_turn(c)
        with self.assertRaises(Rejected):self.command("Show Paint")  # no fabricated same-window focus receipt
        p=self.command("Switch to browser lane");authority.finish_switch(p,source_verified=True,target_verified=True)
        route=self.command("Return to Notepad")
        self.assertIsInstance(route,UnifiedRoutedCommand)
        self.assertEqual((route.destination_lane,route.selected_alias),("selected","pinned window 3"))
        c=authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        self.assertEqual((c.transcript,c.selected_switch_alias,c.command_revision),(route.transcript,"pinned window 3",route.command_revision))
        named=targets["pinned window 3"]
        p=selected.reserve_selected_switch(c,target.identity,named.identity,source_observation=target.observe(),source_verified=True,target_verified=True)
        selected.finish_selected_switch(p,named.observe());selected.end_addressed_turn(c)
        self.assertEqual(selected.active_selected_alias,"pinned window 3")
        p=self.command("Switch to browser lane");authority.finish_switch(p,source_verified=True,target_verified=True)
        route=self.command("Show Notepad")
        self.assertIsNone(authority.finish_routed_switch(route,source_verified=True,target_verified=True))
        self.assertEqual(authority.active_lane,"selected")

    def test_unified_singleton_named_route_requires_exact_reviewed_identity_and_notepad_collision(self):
        from tests.test_agent_session import IDENTITY
        for exe,approved,name,expected in (("mspaint.exe",("chrome",),"Paint",True),
                                          ("notepad.exe",("chrome","notepad"),"Notepad",False)):
            with self.subTest(exe=exe):
                authority=UnifiedSessionAuthority(authorized=True,clock=self.clock)
                browser=ControlSession(authorized=True,approved_apps=approved,allow_provider_frames=True,authority=authority,lane="browser")
                selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
                    selected_route_identity=replace(IDENTITY,executable=r"C:\Windows\System32"+"\\"+exe),authority=authority,lane="selected")
                authority.arm();self.session=authority;self.rev=0
                p=self.command("Switch to browser lane");authority.finish_switch(p,source_verified=True,target_verified=True)
                if expected:
                    route=self.command("Switch to "+name)
                    self.assertEqual(route.selected_alias,"current window")
                    self.assertIsNone(authority.finish_routed_switch(route,source_verified=True,target_verified=True))
                else:
                    with self.assertRaises(Rejected):self.command("Switch to "+name)
                    self.assertEqual(authority.active_lane,"browser")

    def test_unified_retained_browser_editor_switch_preserved_when_selected_paint_unique(self):
        from tests.test_agent_session import IDENTITY
        authority=UnifiedSessionAuthority(authorized=True,clock=self.clock)
        browser=ControlSession(authorized=True,approved_apps=("chrome","notepad"),allow_provider_frames=True,authority=authority,lane="browser")
        selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
            selected_route_identity=replace(IDENTITY,executable=r"C:\Windows\System32\mspaint.exe"),authority=authority,lane="selected")
        authority.arm();self.session=authority
        p=self.command("Switch to browser lane");authority.finish_switch(p,source_verified=True,target_verified=True)
        c=self.command("Open Notepad")
        p=browser.authorize(c,"launch","notepad");browser.claim(p)
        browser.finish(p,ActionEvidence("launch","notepad","exact-editor",True,text="",blank=True))
        browser.end_addressed_turn(c)
        c=self.command("Switch to Notepad")
        self.assertEqual((c.direct_app,c.direct_app_mode),("notepad","switch"))
        p=browser.authorize(c,"switch","notepad",target_verified=True)
        self.assertEqual(p.expected_identity,"exact-editor")

    def test_unified_retained_chrome_switch_and_route_cancel_shared_with_child(self):
        authority,browser,selected=self._unified()
        with self.assertRaises(Rejected):self.command("Switch to Chrome")
        route=self.command("Open Chrome")
        c=authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        p=browser.authorize(c,"launch","chrome");browser.claim(p)
        browser.finish(p,ActionEvidence("launch","chrome","exact-browser",True,url="about:blank",blank=True))
        browser.end_addressed_turn(c)
        p=self.command("Switch to selected lane");authority.finish_switch(p,source_verified=True,target_verified=True)
        route=self.command("Return to Chrome")
        c=authority.finish_routed_switch(route,source_verified=True,target_verified=True)
        self.assertEqual((c.direct_app,c.direct_app_mode),("chrome","switch"))
        self.assertIs(c.cancel,route.cancel)
        route.cancel.set()
        with self.assertRaises(Rejected):browser.authorize(c,"switch","chrome",target_verified=True)
        self.live=True
        authority,browser,selected=self._unified()
        route=self.command("Open Chrome")
        with self.assertRaises(Rejected):authority.finish_switch(route.switch,source_verified=True,target_verified=True)
        self.assertIsNone(authority.active_scope)
        with self.assertRaises(Rejected):self.command("Explain this screen")
        authority,browser,selected=self._unified()
        p=self.command("Switch to browser lane")
        authority.revoke_command()
        self.assertTrue(p.cancel.is_set())
        self.assertFalse(authority.switch_current(p))
        with self.assertRaises(Rejected):authority.finish_switch(p,source_verified=True,target_verified=True)
        self.assertIsNone(authority.active_scope)

    def test_unified_no_second_arm_or_stream_or_output_union(self):
        authority,browser,selected=self._unified()
        with self.assertRaises(Rejected):authority.arm(initial_lane="browser")
        self.assertFalse(authority.allow_live_frames)
        self.assertFalse(authority.allow_reply_slot)
        with self.assertRaises(Rejected):authority.begin_followup(None,"what do you see",1,1,voice_current=lambda:True,local_intent="what do you see")
        authority.close()
        self.assertEqual(authority.remaining_seconds,0)
        with self.assertRaises(Rejected):browser.begin_command("Open Chrome",1,1,voice_current=lambda:True)

    def _compound_ready(self,consent=True,actions=12,comparison=False):
        self.session=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com","www.youtube.com"),
            allow_provider_frames=True,direct_file_save=True,output_folder=r"C:\Users\Owner\Desktop",workspace_identity="research-root",
            allow_compound_research=consent,allow_compound_comparison=comparison,max_actions=actions,clock=self.clock)
        self.rev=0

    def test_compound_scope_independent_positive_rank_stage_and_no_partial_or_prior_summary_file(self):
        self._compound_ready()
        c=self.command("Find public information about lunar geology using two sources and save a summary directly as research.txt")
        self.assertTrue(c.compound_research);self.assertEqual((c.compound_topic,c.compound_source_count),("lunar geology",2))
        self.assertIsNone(self.session.save_command_path(c));self.assertIsNone(self.session.compound_output_text(c))
        self.launch(c)
        search=self.search(c,"lunar geology")
        groups=(OrganicResult(1,"g1","l1","First safe title","https://example.com/page"),
                OrganicResult(2,"g2","l2","Second safe title","https://www.youtube.com/watch?v=ABCDEFGHIJK"),
                OrganicResult(3,"g3","l3","Third safe title","https://www.youtube.com/watch?v=LMNOPQRSTUV"))
        self.assertEqual(self.session.compound_observation_not_before(c),self.clock.now)
        same_tick=OrganicRankEvidence("native-chrome","equal-rev",search,self.clock.now,groups)
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[1].url,title=groups[1].title,ordinal=2,evidence=same_tick,target_verified=True)
        self.clock.now+=.01
        proof=OrganicRankEvidence("native-chrome","rev-1",search,self.clock.now,groups)
        # Positive native prefix counts unapproved first group, but cannot open it.
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[0].url,title=groups[0].title,ordinal=1,evidence=proof,target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[1].url,title=groups[1].title,ordinal=2,
            evidence=VisibleLink("native-chrome","rev-1",search,self.clock.now,groups[1].title,groups[1].url,2,True),target_verified=True)
        self.action(c,"open_link","chrome",ActionEvidence("open_link","chrome","native-chrome",True,url=groups[1].url,source_url=search),
            url=groups[1].url,title=groups[1].title,ordinal=2,evidence=proof,target_verified=True)
        text="First source summary"
        self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=text,sha256=digest(text),source_url=groups[1].url),target_verified=True)
        self.assertEqual(self.session.compound_context(c)["retained_sources"],1)
        self.assertIsNone(self.session.compound_output_text(c));self.assertIsNone(self.session.save_command_path(c))
        self.assertEqual(self.session.back_destination(c),search)
        self.clock.now+=.01
        self.action(c,"back","chrome",ActionEvidence("back","chrome","native-chrome",True,url=search,source_url=groups[1].url),
            url=search,evidence=BackEvidence("native-chrome","rev-2",groups[1].url,self.clock.now),target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[1].url,title=groups[1].title,ordinal=2,evidence=proof,target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[2].url,title=groups[2].title,ordinal=3,evidence=proof,target_verified=True)
        self.clock.now+=.01
        with self.assertRaises(Rejected):self.session.authorize(c,"open_link","chrome",url=groups[2].url,title=groups[2].title,ordinal=3,
            evidence=replace(proof,captured_at=self.clock.now),target_verified=True)
        proof=OrganicRankEvidence("native-chrome","rev-3",search,self.clock.now,groups)
        self.action(c,"open_link","chrome",ActionEvidence("open_link","chrome","native-chrome",True,url=groups[2].url,source_url=search),
            url=groups[2].url,title=groups[2].title,ordinal=3,evidence=proof,target_verified=True)
        text="Second source summary"
        self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=text,sha256=digest(text),source_url=groups[2].url),target_verified=True)
        body=self.session.compound_output_text(c);path=self.session.save_command_path(c)
        self.assertIn(groups[1].url,body);self.assertIn(groups[2].url,body)
        p=self.session.authorize(c,"direct_save","workspace",value=body,url=path,target_verified=True,workspace_identity="research-root")
        self.session._compound["records"].pop()
        with self.assertRaises(Rejected):self.session.claim(p)
        self.assertIsNone(self.session.compound_output_text(c))

    def test_compound_scope_exact_topic_privacy_count_and_full_budget(self):
        for phrase in ("Research local files and save summary directly as report.txt","Research my downloads and save summary directly as report.txt",
                       "Research my laptop and save summary directly as report.txt","Research on this device and save summary directly as report.txt",
                       "Find public information about files in Downloads and save summary directly as report.txt",
                       "Look up contents of local disk and save summary directly as report.txt",
                       "Research my private medical records and save summary directly as report.txt",
                       "Research my email inbox and save summary directly as report.txt",
                       "Research my browser history and save summary directly as report.txt",
                       "Research my saved passwords and save summary directly as report.txt",
                       "Research my company confidential files and save summary directly as report.txt",
                       "Research our health records and save summary directly as report.txt",
                       "Research my Google Drive and save summary directly as report.txt",
                       "Research my private records and save summary directly as report.txt",
                       "Research my messages and save summary directly as report.txt",
                       "Research network tutorials and execute command and save summary directly as report.txt",
                       "Research network tutorials and compare them and save summary directly as report.txt",
                       "Research networking then close Chrome and save summary directly as report.txt",
                       "Research networking then summarize private files and save summary directly as report.txt",
                       "Research networking then upload report and save summary directly as report.txt",
                       "Research networking and log in to Gmail and save summary directly as report.txt",
                       "Research networking and copy my clipboard and save summary directly as report.txt",
                       "Research my UPI PIN 1234 and save summary directly as report.txt","Research Python using four sources and save summary directly as report.txt",
                       "Research networking then open Chrome and save summary directly as report.txt","Research public gardening and save summary directly as ../report.txt"):
            with self.subTest(phrase=phrase):
                self._compound_ready()
                with self.assertRaises(Rejected):self.command(phrase)
        self._compound_ready(consent=False)
        with self.assertRaises(Rejected):self.command("Research lunar geology and save summary directly as report.txt")
        self._compound_ready(actions=7)
        with self.assertRaises(Rejected):self.command("Research lunar geology and save summary directly as report.txt")
        self._compound_ready(actions=11)
        c=self.command("Look up urban gardening using three sources and save summary directly as report.txt")
        self.assertEqual(c.compound_source_count,3)
        self._compound_ready()
        c=self.command("Research how to send email and save summary directly as report.txt")
        self.assertEqual(c.compound_topic,"how to send email")
        self._compound_ready()
        c=self.command("Research Python and open source networking libraries and save summary directly as report.txt")
        self.assertEqual(c.compound_topic,"Python and open source networking libraries")
        self._compound_ready()
        c=self.command("Research network protocols and security and save summary directly as report.txt")
        self.assertEqual(c.compound_topic,"network protocols and security")
        self._compound_ready()
        c=self.command("Research MySQL and open-source libraries and save summary directly as report.txt")
        self.assertEqual(c.compound_topic,"MySQL and open-source libraries")
        self._compound_ready()
        c=self.command("Find public information about how to save energy")
        self.assertEqual(c.search_query,"public information about how to save energy")

    def test_compound_unified_route_one_sealed_turn_with_complete_preflight(self):
        for actions,accepted in ((8,False),(9,True)):
            with self.subTest(actions=actions):
                authority=UnifiedSessionAuthority(authorized=True,max_commands=1,max_actions=actions,clock=self.clock)
                browser=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,direct_file_save=True,
                    output_folder=r"C:\Users\Owner\Desktop",workspace_identity="research-root",allow_compound_research=True,authority=authority,lane="browser")
                selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,authority=authority,lane="selected")
                authority.arm();self.session=authority;self.rev=0
                transcript="Find public information about lunar geology and save summary directly as notes.txt"
                if not accepted:
                    with self.assertRaises(Rejected):self.command(transcript)
                    self.assertEqual(authority.remaining_actions,actions);self.assertEqual(authority.active_lane,"selected")
                else:
                    route=self.command(transcript)
                    self.assertIsInstance(route,UnifiedRoutedCommand)
                    c=authority.finish_routed_switch(route,source_verified=True,target_verified=True)
                    self.assertTrue(c.compound_research)
                    self.assertEqual((c.transcript,c.voice_revision,c.command_revision),(transcript,1,1))
                    self.assertIs(c.cancel,route.cancel)
                    self.assertEqual((authority.remaining_actions,authority.remaining_commands),(8,0))

    def test_compound_comparison_explicit_grammar_consent_and_extra_budget(self):
        transcript="Research lunar geology using three sources and compare the sources and recommend the best source and save summary directly as report.txt"
        self._compound_ready(actions=12)
        with self.assertRaises(Rejected):self.command(transcript)
        self._compound_ready(actions=11,comparison=True)
        with self.assertRaises(Rejected):self.command(transcript)
        self._compound_ready(actions=12,comparison=True)
        c=self.command(transcript)
        self.assertTrue(c.compound_compare);self.assertEqual(c.compound_source_count,3)
        self.assertEqual(self.session.compound_allowed_kinds(c),("launch","reply","done","stop"))
        self.assertIsNone(self.session.compound_output_text(c))
        self._compound_ready(comparison=True)
        with self.assertRaises(Rejected):self.command("Research lunar geology and compare them and recommend one source and send email and save summary directly as report.txt")
        self._compound_ready(comparison=True)
        with self.assertRaises(Rejected):self.command("Research my private notes and compare them and recommend one source and save summary directly as report.txt")

    def test_compound_comparison_result_exact_ids_no_invented_links_or_source_refs(self):
        ids=("source 1","source 2")
        validate=ControlSession._research_result_valid
        good=ResearchComparisonResult(ids,"Source 1 gives context; source 2 has more detail.","Earlier unverified snapshots.","source 2","More detail for the topic.")
        self.assertTrue(validate(good,ids))
        self.assertTrue(validate(replace(good,recommended_source_id=None,reason="Neither is sufficient."),ids))
        for update in ({"source_ids":tuple(reversed(ids))},{"recommended_source_id":"source 3"},{"comparison":"Source 4 has facts"},
                       {"uncertainty":"Source four says otherwise"},{"reason":"See https://example.com"},
                       {"reason":"Read example.org"},{"comparison":"x"*1201},{"uncertainty":"x"*401},{"reason":"x"*501}):
            with self.subTest(update=update):self.assertFalse(validate(replace(good,**update),ids))

    def test_compound_research_freeform_source_reference_grammar_rejects_ambiguous_citations(self):
        from skydive_assist.control_session import _research_source_references_valid
        ids=("source 1","source 2")
        for text in ("Sources 1 and 9 agree.","Source eleven proves this.","Sources 1, 4 and 5 agree.","Source_9 proves this.",
                     "See [99].","See [#99].","Reference 99 confirms it.","citation #9", "Source-1 says so.","Source: 1 says so.",
                     "Source #1 supports it.","Source 1 and 9 agree.","Source 1, 2 agree.","Source 1 and two agree.",
                     "Source twenty reports it.","Source hundred reports it.","Source ninth reports it.","Source1 reports it.",
                     "Sources (1 and 99) agree.","Source.9 reports this.","Source—9 reports this.","Source–9 reports this.",
                     "Source ９ reports this.","Source Ⅸ reports this.","Source IX reports this.","Reference (99) confirms it.",
                     "The 9th source claims this.","The ninth source claims this.","Source 1 and the 9th source agree.",
                     "Source\u200b99 proves it.","Number 9 source proves it.","Source number 9 proves it.",
                     "Source material is limited.","Two sources report 100 cases.","References were incomplete.","Citation is uncertain."):
            with self.subTest(text=text):self.assertFalse(_research_source_references_valid(text,ids))
        for text in ("Source 1 and source 2 discuss 99 cases.","Source 1, source 2 offer different details.",
                     "Retained text is limited; 3 tests were reported in 2024.","Source 1 covers 20 examples while source 2 discusses 5.",
                     "Two documents report 100 cases.","Open development resources may be useful."):
            with self.subTest(text=text):self.assertTrue(_research_source_references_valid(text,ids))

    def test_compound_comparison_boundary_unsettled_capture_and_substituted_result_fail_closed(self):
        from io import BytesIO
        from PIL import Image
        from skydive_assist.desktop_broker import DesktopIdentity,DesktopFrame,DesktopAffordance
        from skydive_assist.public_browser import BrowserObservation
        for unsettled in (True,False):
            with self.subTest(unsettled=unsettled):
                self._compound_ready(comparison=True)
                c=self.command("Research lunar geology and compare them and recommend one source and save summary directly as report.txt")
                # Synthetic boundary state representing two verified receipts;
                # actual end-to-end collection is covered in runner fixtures.
                state=self.session._compound
                urls=("https://www.youtube.com/watch?v=ABCDEFGHIJK","https://www.youtube.com/watch?v=LMNOPQRSTUV")
                texts=("First retained text","Second retained text")
                state["records"]=[(url,f"Title {index}",text,digest(text)) for index,(url,text) in enumerate(zip(urls,texts),1)]
                state["visited_urls"]=list(urls);state["stage"]="compare"
                identity=DesktopIdentity("chrome",101,50,123,r"C:\Program Files\Chrome\chrome.exe","native-fixture")
                self.session._identities["chrome"]="chrome:101:50:123:native-fixture";self.session._browser_url=urls[-1]
                img=BytesIO();Image.new("RGB",(20,20)).save(img,format="PNG")
                self.clock.now+=.01
                before=BrowserObservation(DesktopFrame(identity,"before-compare",self.clock.now,"state",img.getvalue(),20,20,
                    (DesktopAffordance("chrome_address",(0,0,20,3),urls[-1]),DesktopAffordance("chrome_results",(0,3,20,20))),
                    not unsettled,"",urls[-1]),visible_text=("Visible result",))
                if unsettled:
                    with self.assertRaises(Rejected):self.session.reserve_compound_comparison(c,observation=before)
                    self.assertIsNone(self.session.compound_output_text(c));continue
                request=self.session.reserve_compound_comparison(c,observation=before)
                self.clock.now+=.01
                after=replace(before,frame=replace(before.frame,revision="after-compare",captured_at=self.clock.now))
                result=ResearchComparisonResult(("source 1","source 2"),"Source 2 provides more detail.","Unverified snapshots.","source 2","More detail.")
                self.assertTrue(self.session.finish_compound_comparison(c,request,before,after,result))
                self.assertIn("Source 2 provides more detail.",self.session.compound_output_text(c))
                state["comparison_result"]=replace(result,comparison="Substituted model analysis")
                self.assertIsNone(self.session.compound_output_text(c))

    def _unified_live(self,browser_live=True,selected_live=False):
        authority=UnifiedSessionAuthority(authorized=True,ttl_seconds=120,allow_live_frames=True,clock=self.clock)
        browser=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,
            allow_live_frames=browser_live,hands_free_consent=True,authority=authority,lane="browser")
        selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
            allow_live_frames=selected_live,hands_free_consent=True,authority=authority,lane="selected")
        authority.arm();self.session=authority;self.rev=0
        return authority,browser,selected

    def test_unified_live_active_child_epoch_eligibility_and_cancel(self):
        authority,browser,selected=self._unified_live()
        self.assertTrue(authority.allow_live_frames)
        self.assertEqual(authority.live_scopes,(("browser",browser),))
        self.assertIsNone(authority.active_live_scope)
        self.assertIsNone(authority.idle_frame_epoch())
        p=self.command("Switch to browser lane")
        self.assertIsNone(authority.idle_frame_epoch())
        authority.finish_switch(p,source_verified=True,target_verified=True)
        self.assertIs(authority.active_live_scope,browser)
        epoch=authority.idle_frame_epoch()
        self.assertIsNotNone(epoch)
        c=self.command("Open Chrome")
        self.assertIsNone(authority.idle_frame_epoch())
        browser.end_addressed_turn(c)
        self.assertNotEqual(authority.idle_frame_epoch(),epoch)
        p=self.command("Switch to selected lane")
        self.assertIsNone(authority.idle_frame_epoch())
        authority.finish_switch(p,source_verified=True,target_verified=True)
        self.assertIsNone(authority.active_live_scope)
        authority.close()
        self.assertIsNone(authority.idle_frame_epoch())

    def test_unified_live_two_independent_optins_share_epoch_and_decline_invalid(self):
        authority,browser,selected=self._unified_live(True,True)
        self.assertEqual(authority.live_scopes,(("browser",browser),("selected",selected)))
        self.assertIs(authority.active_live_scope,selected)
        epoch=authority.idle_frame_epoch()
        p=self.command("Switch to browser lane")
        authority.finish_switch(p,source_verified=True,target_verified=True)
        self.assertNotEqual(authority.idle_frame_epoch(),epoch)
        self.assertIsNone(selected.idle_frame_epoch())
        with self.assertRaises(Rejected):UnifiedSessionAuthority(authorized=True,allow_live_frames=True,ttl_seconds=121)
        authority=UnifiedSessionAuthority(authorized=True,allow_live_frames=True,ttl_seconds=120)
        with self.assertRaises(Rejected):ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,
            authority=authority,lane="browser",hands_free_consent=False)
        authority=UnifiedSessionAuthority(authorized=True,ttl_seconds=120)
        with self.assertRaises(Rejected):ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,
            authority=authority,lane="browser",hands_free_consent=True,allow_live_frames=True)
        with self.assertRaises(Rejected):self._unified_live(False,False)

    def test_unified_literal_search_lane_not_switch_and_unknown_directive_rejected(self):
        authority,browser,selected=self._unified()
        p=self.command("Switch to browser lane")
        authority.finish_switch(p,source_verified=True,target_verified=True)
        c=self.command("Search for bike lane design")
        self.assertEqual(c.search_query,"bike lane design")
        self.assertIs(authority.active_scope,browser)
        browser.end_addressed_turn(c)
        with self.assertRaises(Rejected):self.command("Switch to unknown lane")
        with self.assertRaises(Rejected):self.command("Switch to selected lane and open Chrome")
        self.assertIs(authority.active_scope,browser)
        self.assertEqual(authority.remaining_actions,7)

    def test_unified_direct_query_rejects_mixed_executable_clause_before_planning(self):
        authority,browser,selected=self._unified(max_commands=15)
        p=self.command("Switch to browser lane")
        authority.finish_switch(p,source_verified=True,target_verified=True)
        for transcript in ("Search for tutorials and switch to selected lane",
                           "Search for browser lane then open Chrome",
                           "Search for networking aur Chrome kholo",
                           "Search for weather; then save summary"):
            with self.subTest(transcript=transcript),self.assertRaises(Rejected):self.command(transcript)
        self.assertEqual(authority.remaining_actions,7)
        self.assertEqual(authority.remaining_commands,10)
        for query in ("browser lane architecture","bike lane design","how to send email",
                      "Python and open source networking libraries","Python and open-source networking libraries"):
            with self.subTest(query=query):
                c=self.command("Search for "+query)
                self.assertEqual(c.search_query,query)
                browser.end_addressed_turn(c)
        self.assertIs(authority.active_scope,browser)

    def action(self,command,kind,app,event,**kwargs):
        permit=self.session.authorize(command,kind,app,**kwargs)
        self.assertFalse(self.session.claim(permit).is_set())
        return self.session.finish(permit,event)

    def launch(self,cmd):
        self.action(cmd,"launch","chrome",ActionEvidence("launch","chrome","native-chrome",True,url="about:blank",blank=True))

    def search(self,cmd,query):
        url="https://www.google.com/search?q="+query.replace(" ","+")
        self.action(cmd,"search","chrome",ActionEvidence("search","chrome","native-chrome",True,url=url,query=query),value=query,target_verified=True)
        return url

    def test_deliberate_scoped_continuous_workflow_through_exact_local_evidence_contract(self):
        cmd=self.command("Chrome kholo")
        self.launch(cmd)
        cmd=self.command("Python tutorials search karo")
        source=self.search(cmd,"Python tutorials")
        cmd=self.command("Second result kholo")
        destination="https://www.youtube.com/watch?v=J9aZ3_0LxQ1"
        link=VisibleLink("native-chrome","rev-123",source,self.clock.now,2,"Python Tutorial",destination,result_rank_verified=True)
        self.assertTrue(cmd.ordinal_only)
        with self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",url=destination,title=link.title,ordinal=2,evidence=link,target_verified=True)
        self.session.reserve_disambiguation(cmd)
        cmd=self.command("Open Python Tutorial")
        self.action(cmd,"open_link","chrome",ActionEvidence("open_link","chrome","native-chrome",True,url=destination,source_url=source),url=destination,title=link.title,ordinal=2,evidence=link,target_verified=True)
        cmd=self.command("Ruko, mujhe Java ke tutorials chahiye")
        source=self.search(cmd,"Java ke tutorials")
        cmd=self.command("Is page ki important information summarize karo")
        content="Summary of visible Java course."
        self.action(cmd,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=content,sha256=digest(content),source_url=source),target_verified=True)
        cmd=self.command("Ab iska summary Notepad mein likh kar Desktop par save kar do")
        self.action(cmd,"launch","notepad",ActionEvidence("launch","notepad","native-notepad",True,blank=True))
        self.action(cmd,"draft","notepad",ActionEvidence("draft","notepad","native-notepad",True,text=content,sha256=digest(content)),value=content,target_verified=True)
        path=r"C:\Users\Owner\Desktop\notes.txt"
        self.action(cmd,"save","notepad",ActionEvidence("save","notepad","native-notepad",True,text=content,sha256=digest(content),path=path),value=content,url=path,target_verified=True)
        self.assertEqual(len(self.session.receipts),8)
        with self.assertRaises(Rejected):self.session.authorize(cmd,"save","notepad",value=content,url=path,target_verified=True)

    def test_questions_negation_and_noncommands_rejected(self):
        for t in ("How do I open Chrome", "Chrome mat kholo", "Don't open Chrome", "What happens if I open Chrome", 'Say "open Chrome"', "Pretend to open Chrome", "Hello", "send email and open Chrome", "Explain how to open Chrome", "Say 'open Chrome'", "Do you know how to open Chrome"):
            with self.subTest(t=t):
                with self.assertRaises(Rejected):self.command(t)

    def test_historical_indirect_and_private_search_rejected_before_planning(self):
        for t in ("I said open Chrome yesterday", "I wonder whether I should open Chrome",
                  "Do you search for Python tutorials", "Did you open Chrome", "Maine bola Chrome kholo",
                  "Please search for my recovery phrase: alpha beta", "Search for my bank routing number 123456789",
                  "Search my credit card number 4444", "Search my seed phrase river moon dawn",
                  "Search my home address: 15 Summer Road", "private SSH key search karo",
                  "Ruko, meri bank routing number chahiye", "I remember you can open Chrome",
                  "Suppose we open Chrome", "I would like to know if you open Chrome",
                  "Search for my UPI PIN 1234", "Search for PIN 1234", "Search for Python tutorials?"):
            with self.subTest(t=t):
                # A fresh grant prevents budget exhaustion hiding a policy bug.
                session=ControlSession(authorized=True,allow_provider_frames=True,clock=self.clock)
                with self.assertRaises(Rejected):session.begin_command(t,1,1,voice_current=lambda:True)
                self.assertEqual(session.remaining_actions,session.max_actions)

    def test_public_education_search_still_allowed(self):
        for t,query in (("Search how to send email","how to send email"),
                        ("Please search for lunar observation","lunar observation"),
                        ("Python tutorials search karo","Python tutorials"),
                        ("Search how does password reset work","how does password reset work")):
            with self.subTest(t=t):
                session=ControlSession(authorized=True,allow_provider_frames=True,clock=self.clock)
                c=session.begin_command(t,1,1,voice_current=lambda:True)
                self.assertEqual(c.search_query,query)

    def test_affirmative_addressed_launch_variants(self):
        for t in ("Please open Chrome", "I want you to open Chrome", "Can you please open Chrome", "Bro Chrome kholo"):
            with self.subTest(t=t):
                s=ControlSession(authorized=True,allow_provider_frames=True,clock=self.clock)
                c=s.begin_command(t,1,1,voice_current=lambda:True)
                self.assertEqual(s.authorize(c,"launch","chrome").app,"chrome")

    def test_revocation_between_authorization_claim_and_finish(self):
        cmd=self.command("Chrome kholo")
        permit=self.session.authorize(cmd,"launch","chrome")
        self.live=False
        with self.assertRaises(Rejected): self.session.claim(permit)
        self.assertFalse(self.session.current(cmd))
        self.assertTrue(cmd.cancel.is_set())
        self.live=True
        cmd=self.command("Chrome kholo")
        permit=self.session.authorize(cmd,"launch","chrome")
        event=self.session.claim(permit)
        other=self.command("Chrome kholo")
        self.assertTrue(event.is_set())
        with self.assertRaises(Rejected): self.session.finish(permit,ActionEvidence("launch","chrome","native-chrome",True,url="about:blank",blank=True))
        self.assertTrue(self.session.current(other));self.assertFalse(self.session.receipts)

    def test_exact_search_query_evidence_and_identity(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search Python tutorials")
        with self.assertRaises(Rejected):self.session.authorize(cmd,"search","chrome",value="Java",target_verified=True)
        permit=self.session.authorize(cmd,"search","chrome",value="Python tutorials",target_verified=True)
        self.session.claim(permit)
        with self.assertRaises(Rejected):self.session.finish(permit,ActionEvidence("search","chrome","wrong-target",True,url="https://www.google.com/search?q=Python+tutorials",query="Python tutorials"))
        self.assertTrue(cmd.cancel.is_set())

    def test_untrusted_result_revision_ordinal_host_and_link(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("search Python");source=self.search(cmd,"Python")
        cmd=self.command("Second result kholo")
        for url,ts,ordinal,identity in (("https://evil.com/x",10,2,"native-chrome"),("https://www.youtube.com/watch?v=J9aZ3_0LxQ1&token=x",10,2,"native-chrome"),("https://www.youtube.com/watch?v=J9aZ3_0LxQ1",-5,2,"native-chrome"),("https://www.youtube.com/watch?v=J9aZ3_0LxQ1",10,1,"native-chrome"),("https://www.youtube.com/watch?v=J9aZ3_0LxQ1",10,2,"fake")):
            link=VisibleLink(identity,"r",source,ts,ordinal,"Tutorial",url)
            with self.subTest(url=url,ts=ts,ordinal=ordinal,identity=identity):
                with self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",url=url,title="Tutorial",ordinal=ordinal,evidence=link,target_verified=True)

    def test_generic_link_order_not_search_result_rank(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("search Python");source=self.search(cmd,"Python")
        cmd=self.command("Second result kholo")
        url="https://www.youtube.com/watch?v=J9aZ3_0LxQ1"
        link=VisibleLink("native-chrome","r",source,self.clock.now,2,"Tutorial",url)
        with self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",url=url,title="Tutorial",ordinal=2,evidence=link,target_verified=True)
        self.assertFalse(self.session.reserve_disambiguation(cmd).is_set())
        with self.assertRaises(Rejected):self.session.reserve_disambiguation(cmd)
        cmd=self.command("Open Tutorial")
        p=self.session.authorize(cmd,"open_link","chrome",url=url,title="Tutorial",ordinal=2,evidence=link,target_verified=True)
        self.session.claim(p);self.assertTrue(self.session.permit_current(p))
        self.live=False
        self.assertFalse(self.session.permit_current(p));self.assertTrue(p.cancel.is_set())

    def test_exact_rank_requires_fresh_native_complete_organic_prefix_and_selected_host(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search Python");source=self.search(cmd,"Python")
        cmd=self.command("Second result kholo")
        self.assertTrue(cmd.ordinal_only);self.assertEqual(cmd.requested_rank,2)
        groups=(OrganicResult(1,"group-a","link-a","Unapproved first result","https://docs.python.org/3/tutorial/"),
                OrganicResult(2,"group-b","link-b","Approved second result","https://www.youtube.com/watch?v=J9aZ3_0LxQ1"))
        proof=OrganicRankEvidence("native-chrome","native-rev",source,self.clock.now,groups)
        duplicate=(OrganicResult(1,"group-a","link-a","ＡＰＰＲＯＶＥＤ SECOND RESULT",groups[0].url),groups[1])
        sponsored=(OrganicResult(1,"group-a","link-a","Sponsored: unrelated result",groups[0].url),groups[1])
        navigation=(OrganicResult(1,"group-a","link-a","People also ask",groups[0].url),groups[1])
        for bad,rank,title,url in ((OrganicRankEvidence("wrong","r",source,self.clock.now,groups),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r",source,self.clock.now-11,groups),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r","https://www.google.com/search?q=Other",self.clock.now,groups),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r",source,self.clock.now,(groups[1],)),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r",source,self.clock.now,duplicate),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r",source,self.clock.now,sponsored),2,groups[1].title,groups[1].url),
                                   (OrganicRankEvidence("native-chrome","r",source,self.clock.now,navigation),2,groups[1].title,groups[1].url),
                                   (proof,1,groups[0].title,groups[0].url),
                                   (proof,2,"Wrong title",groups[1].url)):
            with self.subTest(bad=bad),self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",title=title,url=url,ordinal=rank,evidence=bad,target_verified=True)
        self.action(cmd,"open_link","chrome",ActionEvidence("open_link","chrome","native-chrome",True,url=groups[1].url,source_url=source),title=groups[1].title,url=groups[1].url,ordinal=2,evidence=proof,target_verified=True)
        cmd=self.command("Second result kholo")
        self.assertIsNone(cmd.requested_rank)  # no rank authority on non-search page

    def test_unapproved_rank_is_not_relabelled_or_authorized(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search Python");source=self.search(cmd,"Python")
        cmd=self.command("First result kholo")
        groups=(OrganicResult(1,"group-a","link-a","Outside grant","https://docs.python.org/3/tutorial/"),
                OrganicResult(2,"group-b","link-b","Allowed","https://www.youtube.com/watch?v=J9aZ3_0LxQ1"))
        proof=OrganicRankEvidence("native-chrome","r",source,self.clock.now,groups)
        for rank,group in enumerate(groups,1):
            with self.subTest(rank=rank),self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",title=group.title,url=group.url,ordinal=rank,evidence=proof,target_verified=True)
        self.assertFalse(self.session.reserve_disambiguation(cmd).is_set())

    def test_read_only_explanation_has_no_native_or_persisted_draft_authority(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search lunar observation");source=self.search(cmd,"lunar observation")
        cmd=self.command("Bro, meri screen dekho")
        self.assertTrue(cmd.read_only)
        for kind,app in (("launch","notepad"),("search","chrome"),("open_link","chrome"),("save","notepad"),("draft","notepad"),("structural","chrome"),("switch","chrome")):
            with self.subTest(kind=kind),self.assertRaises(Rejected):self.session.authorize(cmd,kind,app,target_verified=True)
        self.action(cmd,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text="Observed search page",sha256=digest("Observed search page"),source_url=source),target_verified=True)
        self.assertIsNone(self.session.summary_text)
        with self.assertRaises(Rejected): self.session.authorize(cmd,"summarize","chrome",target_verified=True)
        cmd=self.command("What is visible?"); self.assertTrue(cmd.read_only)
        cmd=self.command("Summarize this page"); self.assertTrue(cmd.read_only)
        self.action(cmd,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text="Summary text",sha256=digest("Summary text"),source_url=source),target_verified=True)
        self.assertEqual(self.session.summary_text,"Summary text")

    def test_literal_correction_needs_prior_verified_search(self):
        with self.assertRaises(Rejected):self.command("Actually meteor shower observation guides chahiye")
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search lunar observation");self.search(cmd,"lunar observation")
        cmd=self.command("Actually meteor shower observation guides chahiye")
        self.assertEqual(cmd.search_query,"meteor shower observation guides")
        with self.assertRaises(Rejected):self.session.authorize(cmd,"search","chrome",value="made-up query",target_verified=True)
        cmd=self.command("Ruko, sirf Hindi wale courses dikhao")
        self.assertEqual(cmd.search_query,"Hindi wale courses")

    def test_selected_read_only_capability_is_one_budget_without_native_operation(self):
        s=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,clock=self.clock)
        c=s.begin_command("What is visible?",1,1,voice_current=lambda:True)
        self.assertTrue(c.read_only)
        with self.assertRaises(Rejected):s.reserve_structural(c,kind="scroll",role="document")
        with self.assertRaises(Rejected):s.reserve_disambiguation(c)
        self.assertFalse(s.reserve_read_only(c).is_set())
        with self.assertRaises(Rejected):s.reserve_read_only(c)
        self.assertEqual(s.remaining_actions,s.max_actions-1)

    def test_mixed_description_and_mutation_requires_separate_commands(self):
        for t in ("Explain this page and open Chrome","Summarize this page then save it", "Bro meri screen dekho aur Chrome kholo"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)

    def test_addressed_literal_query_preserves_original_transcript(self):
        spoken="Cloudy, search lunar observation guides"
        cmd=self.command(spoken)
        self.assertEqual(cmd.transcript,spoken)
        self.assertEqual(cmd.search_query,"lunar observation guides")
        with self.assertRaises(Rejected):self.session.authorize(cmd,"launch","notepad")

    def test_visual_reference_is_local_title_clarification_not_native_authority(self):
        cmd=self.command("Chrome kholo");self.launch(cmd)
        cmd=self.command("Search lunar observation");source=self.search(cmd,"lunar observation")
        for speech in ("Cloudy, open that result","Ye wala kholo","Isko kholo"):
            with self.subTest(speech=speech):
                cmd=self.command(speech)
                self.assertTrue(cmd.reference_only)
                link=VisibleLink("native-chrome","current",source,self.clock.now,1,"That result","https://www.youtube.com/watch?v=J9aZ3_0LxQ1")
                with self.assertRaises(Rejected):self.session.authorize(cmd,"open_link","chrome",title=link.title,url=link.url,ordinal=1,evidence=link,target_verified=True)
                with self.assertRaises(Rejected):self.session.authorize(cmd,"launch","notepad")
                self.session.reserve_disambiguation(cmd)
                with self.assertRaises(Rejected):self.session.reserve_disambiguation(cmd)
        cmd=self.command("Open lunar course")
        self.assertFalse(cmd.reference_only)
        with self.assertRaises(Rejected):self.command("Open that result and open Notepad")

    def test_selected_tab_operation_requires_literal_label_and_tab_role(self):
        s=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),selected_structural=True,allow_provider_frames=True,clock=self.clock)
        c=s.begin_command("Select the Home tab",1,1,voice_current=lambda:True)
        for role,label in (("checkbox","Home"),("list-item","Home"),("tab-item","Other"),("tab-item","")):
            with self.subTest(role=role,label=label),self.assertRaises(Rejected):s.reserve_structural(c,kind="select",role=role,label=label)
        self.assertFalse(s.reserve_structural(c,kind="select",role="tab-item",label="Home").is_set())
        with self.assertRaises(Rejected):s.reserve_structural(c,kind="click",role="tab-item",label="Home")
        c=s.begin_command("Click Home",2,2,voice_current=lambda:True)
        with self.assertRaises(Rejected):s.reserve_structural(c,kind="select",role="tab-item",label="Home")
        c=s.begin_command("Scroll down",3,3,voice_current=lambda:True)
        with self.assertRaises(Rejected):s.reserve_structural(c,kind="select",role="tab-item",label="Home")
        self.assertFalse(s.reserve_structural(c,kind="scroll",role="document").is_set())

    def test_teaching_is_read_only_with_no_native_or_saved_summary_authority(self):
        c=self.command("Chrome kholo");self.launch(c)
        c=self.command("Search lunar observation");source=self.search(c,"lunar observation")
        for t in ("Teach me how to use this app","Show me how to use this screen","Explain this control","Mujhe ye feature sikhao"):
            with self.subTest(t=t):
                c=self.command(t)
                self.assertTrue(c.teaching_only and c.read_only)
                with self.assertRaises(Rejected):self.session.authorize(c,"launch","notepad")
                with self.assertRaises(Rejected):self.session.authorize(c,"search","chrome",value="lunar observation",target_verified=True)
        text="Visible feature explanation"
        self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=text,sha256=digest(text),source_url=source),target_verified=True)
        self.assertIsNone(self.session.summary_text)
        with self.assertRaises(Rejected):self.command("Explain this control and open Notepad")

    def test_live_frame_scope_requires_separate_handsfree_and_no_active_command(self):
        with self.assertRaises(Rejected):ControlSession(authorized=True,allow_provider_frames=True,allow_live_frames=True)
        with self.assertRaises(Rejected):ControlSession(authorized=True,allow_live_frames=True,hands_free_consent=True)
        s=ControlSession(authorized=True,allow_provider_frames=True,allow_live_frames=True,hands_free_consent=True,clock=self.clock)
        self.assertEqual(s.idle_frame_epoch(),0)
        c=s.begin_command("Open Chrome",1,1,voice_current=lambda:True)
        self.assertIsNone(s.idle_frame_epoch())
        p=s.authorize(c,"launch","chrome");s.claim(p)
        s.finish(p,ActionEvidence("launch","chrome","native",True,url="about:blank",blank=True))
        self.assertEqual(s.current_target_identity("chrome"),"native")
        self.assertIsNone(s.idle_frame_epoch())
        s.revoke_command()
        self.assertIsInstance(s.idle_frame_epoch(),int)
        s.close()
        self.assertIsNone(s.idle_frame_epoch())
        self.assertIsNone(s.current_target_identity("chrome"))

    def test_addressed_return_only_exact_previous_verified_url_and_fresh_source(self):
        self.session=ControlSession(authorized=True,allow_provider_frames=True,max_commands=20,clock=self.clock)
        c=self.command("Chrome kholo");self.launch(c)
        with self.assertRaises(Rejected):self.command("Go back")
        c=self.command("Search lunar observation");old=self.search(c,"lunar observation")
        with self.assertRaises(Rejected):self.command("Go back")  # blank is never eligible
        c=self.command("Search meteor showers");current=self.search(c,"meteor showers")
        c=self.command("Go back")
        self.assertTrue(c.back_only)
        self.assertEqual(self.session.back_destination(c),old)
        for evidence,dest in ((BackEvidence("wrong","rev",current,self.clock.now),old),
                              (BackEvidence("native-chrome","rev",current,self.clock.now-11),old),
                              (BackEvidence("native-chrome","rev",old,self.clock.now),old),
                              (BackEvidence("native-chrome","rev",current,self.clock.now),"https://example.net")):
            with self.subTest(evidence=evidence,dest=dest),self.assertRaises(Rejected):self.session.authorize(c,"back","chrome",url=dest,evidence=evidence,target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"launch","notepad")
        evidence=BackEvidence("native-chrome","rev-fresh",current,self.clock.now)
        self.action(c,"back","chrome",ActionEvidence("back","chrome","native-chrome",True,url=old,source_url=current),url=old,evidence=evidence,target_verified=True)
        c=self.command("Wapas jao")
        self.assertEqual(self.session.back_destination(c),current)
        evidence=BackEvidence("native-chrome","new-rev",old,self.clock.now)
        p=self.session.authorize(c,"back","chrome",url=current,evidence=evidence,target_verified=True)
        self.session.claim(p)
        self.session.fail(p)
        self.assertEqual(self.session.current_browser_url,"")
        with self.assertRaises(Rejected):self.command("Go back")

    def _reply_ready(self):
        self.session=ControlSession(authorized=True,allow_provider_frames=True,hands_free_consent=True,
                                    allow_reply_slot=True,clock=self.clock)
        self.rev=0
        c=self.command("Chrome kholo");self.launch(c)
        self.assertIsNone(self.session.end_addressed_turn(c,offer_reply=True))  # blank isn't context
        c=self.command("Search lunar observation");source=self.search(c,"lunar observation")
        offer=self.session.end_addressed_turn(c,offer_reply=True)
        self.assertIsNotNone(offer);self.assertTrue(self.session.reply_offer_current(offer))
        return offer,source

    def _reply(self,offer,text,local):
        self.rev+=1
        return self.session.begin_command(text,self.rev,self.rev,voice_current=lambda:self.live,
                                          follow_up=True,followup_offer=offer,local_intent=local)

    def test_reply_slot_exact_readonly_phrase_one_use_no_recursive_or_native_action(self):
        offer,source=self._reply_ready()
        c=self._reply(offer,"What is visible?","what is visible")
        self.assertTrue(c.follow_up and c.read_only)
        self.assertFalse(self.session.reply_offer_current(offer))
        for kind,app in (("launch","notepad"),("search","chrome"),("open_link","chrome"),("back","chrome"),("draft","notepad"),("save","notepad"),("structural","chrome"),("switch","chrome")):
            with self.subTest(kind=kind),self.assertRaises(Rejected):self.session.authorize(c,kind,app,target_verified=True)
        text="Visible search page context"
        self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=text,sha256=digest(text),source_url=source),target_verified=True)
        self.assertIsNone(self.session.summary_text)
        self.assertIsNone(self.session.end_addressed_turn(c,offer_reply=True))
        with self.assertRaises(Rejected):self._reply(offer,"what is visible","what is visible")

    def test_reply_requires_exact_local_provider_agreement_no_background_mutation_or_late_reply(self):
        for text,local in (("Go back","go back"),("Open Chrome","open chrome"),
                           ("Explain this page and save it","explain this page"),
                           ("Describe this page","what is visible")):
            with self.subTest(text=text):
                offer,_=self._reply_ready()
                with self.assertRaises(Rejected):self._reply(offer,text,local)
                self.assertFalse(self.session.reply_offer_current(offer))
                with self.assertRaises(Rejected):self._reply(offer,"what is visible","what is visible")
        offer,_=self._reply_ready();self.clock.now+=10.01
        with self.assertRaises(Rejected):self._reply(offer,"What do you see?","what do you see")

    def test_reply_offer_requires_optin_actual_new_receipt_and_exact_current_offer(self):
        with self.assertRaises(Rejected):ControlSession(authorized=True,allow_reply_slot=True,allow_provider_frames=True)
        c=self.command("Chrome kholo");self.launch(c)
        c=self.command("Search python");self.search(c,"python")
        self.assertIsNone(self.session.end_addressed_turn(c,offer_reply=True))
        offer,_=self._reply_ready()
        self.session.cancel_reply_offer(object())
        self.assertTrue(self.session.reply_offer_current(offer))
        with self.assertRaises(Rejected):self._reply(object(),"what is visible","what is visible")
        self.assertTrue(self.session.reply_offer_current(offer))  # stale source cannot erase real current offer
        self.session.cancel_reply_offer(offer)
        self.assertFalse(self.session.reply_offer_current(offer))
        offer,_=self._reply_ready()
        c=self.command("Search java")
        self.assertFalse(self.session.reply_offer_current(offer))
        self.assertIsNone(self.session.end_addressed_turn(c,offer_reply=True))  # no newly verified receipt

    def test_explicit_search_only_query_not_action_authority(self):
        cmd=self.command("Search how to send email")
        self.launch(cmd)
        with self.assertRaises(Rejected):self.session.authorize(cmd,"launch","notepad")
        with self.assertRaises(Rejected):self.session.authorize(cmd,"search","chrome",value="email",target_verified=True)
        query="how to send email"
        self.action(cmd,"search","chrome",ActionEvidence("search","chrome","native-chrome",True,url="https://www.google.com/search?q=how+to+send+email",query=query),value=query,target_verified=True)
        self.assertEqual(self.session.receipts[-1].kind,"search")
        with self.assertRaises(Rejected):self.command("Don't search karo")

    def test_grant_properties_read_only(self):
        for field,value in (("approved_hosts",("evil.com",)),("output_path",r"C:\foo.txt"),("max_actions",9999),("allow_provider_frames",False)):
            with self.assertRaises(AttributeError):setattr(self.session,field,value)

    def test_exact_new_output_path_and_draft_not_model_authority(self):
        cmd=self.command("Open Notepad")
        self.action(cmd,"launch","notepad",ActionEvidence("launch","notepad","N",True,blank=True))
        cmd=self.command("Write hello world and save")
        with self.assertRaises(Rejected):self.session.authorize(cmd,"draft","notepad",value="arbitrary model secret",target_verified=True)
        text="hello world"
        self.action(cmd,"draft","notepad",ActionEvidence("draft","notepad","N",True,text=text,sha256=digest(text)),value=text,target_verified=True)
        for path in (r"C:\Users\Owner\Documents\other.txt",r"C:\Users\Owner\Desktop\foo.txt",r"C:\Users\Owner\Desktop\notes.txt:stream"):
            with self.assertRaises(Rejected):self.session.authorize(cmd,"save","notepad",value=text,url=path,target_verified=True)
        path=r"C:\Users\Owner\Desktop\notes.txt"
        permit=self.session.authorize(cmd,"save","notepad",value=text,url=path,target_verified=True)
        self.session.claim(permit)
        self.session.fail(permit)
        new=self.command("Save Notepad")
        with self.assertRaises(Rejected):self.session.authorize(new,"save","notepad",value=text,url=path,target_verified=True)

    def _summary_ready(self):
        self.rev=0
        c=self.command("Chrome kholo");self.launch(c)
        c=self.command("Search lunar observation");source=self.search(c,"lunar observation")
        c=self.command("Summarize this page")
        text="Source-bound current lunar observation summary."
        self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,text=text,sha256=digest(text),source_url=source),target_verified=True)
        return text

    def test_fixed_named_output_mismatch_refused_before_any_native_permit(self):
        self.session=ControlSession(authorized=True,allow_provider_frames=True,output_path=r"C:\Users\Owner\Desktop\notes.txt",max_commands=20,clock=self.clock)
        text=self._summary_ready()
        for t in ("Save as report.txt", "Save as report", "Save as 'notes.txt'", "Save as notes.txt and other.txt",
                  "Don't save as notes.txt", "Save as ..\\notes.txt", "Save as notes.txt then open Chrome",
                  "Save summary to report.docx", "Save summary into another folder", "Save summary to Downloads",
                  "Save summary in Documents", "Downloads par save kar do", "Save summary /tmp/report"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        c=self.command("Save as NOTES.TXT")
        self.assertEqual(c.output_name,"NOTES.txt")
        self.assertEqual(self.session.save_command_path(c),self.session.output_path)
        with self.assertRaises(Rejected):self.session.authorize(c,"search","chrome",value="lunar observation",target_verified=True)

    def test_fixed_summary_save_positive_whole_grammar_and_exact_known_location(self):
        self.session=ControlSession(authorized=True,allow_provider_frames=True,output_path=r"C:\Users\Owner\Desktop\notes.txt",max_commands=20,clock=self.clock)
        self._summary_ready()
        for t in ("Save summary on Downloads", "Save summary on Documents", "Save summary at Documents",
                  "Save summary under Downloads", "Save summary on a USB drive", "Save summary beside the old file",
                  "Save summary immediately and open Chrome", "Write hello world and save"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        for t in ("Save summary", "Save it", "Save summary in Notepad", "Save summary on Desktop",
                  "Save summary at Desktop", "Save summary under Desktop",
                  "Ab iska summary Notepad mein likh kar Desktop par save kar do"):
            with self.subTest(t=t):
                c=self.command(t)
                self.assertTrue(c.summary_save and c.save_only)
                self.assertEqual(self.session.save_command_path(c),self.session.output_path)
                with self.assertRaises(Rejected):self.session.authorize(c,"search","chrome",value="lunar observation",target_verified=True)

    def test_fixed_summary_location_never_inferred_from_unmatched_desktop_hint(self):
        self.session=ControlSession(authorized=True,allow_provider_frames=True,output_path=r"C:\Users\Owner\Downloads\notes.txt",max_commands=20,clock=self.clock)
        self._summary_ready()
        for t in ("Save summary on Desktop", "Save summary to Desktop",
                  "Ab iska summary Notepad mein likh kar Desktop par save kar do"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        c=self.command("Save summary on Downloads")
        self.assertTrue(c.summary_save and c.save_only)
        self.assertEqual(self.session.save_command_path(c),self.session.output_path)

    def test_folder_named_summary_only_one_exact_new_direct_child(self):
        folder=r"C:\Users\Owner\Desktop"
        self.session=ControlSession(authorized=True,allow_provider_frames=True,output_folder=folder,max_commands=20,clock=self.clock)
        text=self._summary_ready()
        for t in ("Save summary", "Open Notepad", "Save summary as ../report.txt", "Save summary as CON.txt",
                  "Save summary as a.txt and b.txt", "Save summary as report.txt then search lunar observation",
                  "Save summary as report and delete.txt", "Save summary as learning  notes.txt", "Save summary as learning\tnotes.txt"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        c=self.command("Save as learning notes dot txt")
        self.assertEqual(c.output_name,"learning notes.txt")
        path=folder+r"\learning notes.txt"
        self.assertEqual(self.session.save_command_path(c),path)
        with self.assertRaises(Rejected):self.session.authorize(c,"launch","chrome")
        self.action(c,"launch","notepad",ActionEvidence("launch","notepad","native-notepad",True,blank=True))
        with self.assertRaises(Rejected):self.session.authorize(c,"draft","notepad",value="report dot txt",target_verified=True)
        self.action(c,"draft","notepad",ActionEvidence("draft","notepad","native-notepad",True,text=text,sha256=digest(text)),value=text,target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"save","notepad",value=text,url=folder+r"\other.txt",target_verified=True)
        self.action(c,"save","notepad",ActionEvidence("save","notepad","native-notepad",True,text=text,sha256=digest(text),path=path),value=text,url=path,target_verified=True)
        c=self.command("Open Notepad")
        self.assertEqual((c.direct_app,c.direct_app_mode),("notepad","open"))
        with self.assertRaises(Rejected):self.session.authorize(c,"draft","notepad",value=text,target_verified=True)
        self.action(c,"switch","notepad",ActionEvidence("switch","notepad","native-notepad",True),target_verified=True)
        with self.assertRaises(Rejected):self.command("Save as second.txt")

    def test_output_folder_grant_mutually_exclusive_and_nonroot(self):
        for opts in ({"output_folder":"C:\\"},{"output_folder":r"C:\Users\Owner\Desktop","output_path":r"C:\Users\Owner\Desktop\one.txt"},
                     {"output_folder":r"C:\Users\Owner\Desktop","approved_apps":("chrome",)}):
            with self.subTest(opts=opts),self.assertRaises(Rejected):ControlSession(authorized=True,**opts)

    def _direct_file_ready(self,*,text=None):
        folder=r"C:\Users\Owner\Desktop"
        self.session=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,
                                    output_folder=folder,direct_file_save=True,workspace_identity="local-root-key",
                                    hands_free_consent=True,allow_reply_slot=True,max_commands=20,clock=self.clock)
        if text is None:text=self._summary_ready()
        else:
            self.rev=0
            c=self.command("Open Chrome");self.launch(c)
            c=self.command("Search lunar observation");source=self.search(c,"lunar observation")
            c=self.command("Summarize this page")
            self.action(c,"summarize","chrome",ActionEvidence("summarize","chrome","native-chrome",True,
                        text=text,sha256=digest(text.replace("\r\n","\n")),source_url=source),target_verified=True)
        return folder,text

    def test_direct_file_requires_separate_exact_chrome_only_folder_and_pinned_root(self):
        for updates in ({"workspace_identity":None},{"approved_apps":("chrome","notepad")},{"allow_provider_frames":False},
                        {"output_folder":None},{"output_path":r"C:\Users\Owner\Desktop\fixed.txt"}):
            options=dict(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,
                         output_folder=r"C:\Users\Owner\Desktop",direct_file_save=True,workspace_identity="root")
            options.update(updates)
            with self.subTest(updates=updates),self.assertRaises(Rejected):ControlSession(**options)
        with self.assertRaises(Rejected):ControlSession(authorized=True,workspace_identity="unexpected")
        self._summary_ready()
        with self.assertRaises(Rejected):self.command("Save summary directly as learning notes.txt")

    def test_direct_file_exact_literal_summary_path_native_receipt_and_no_fallback(self):
        folder,text=self._direct_file_ready(text="Line one\r\nLine two")
        for rejected in ("Save summary", "Save summary as report.txt", "Save directly as report.txt",
                         "Save summary directly as ../report.txt", "Save summary directly as report.docx",
                         "Save summary directly as report.txt then open Chrome"):
            with self.subTest(rejected=rejected),self.assertRaises(Rejected):self.command(rejected)
        c=self.command("Save summary directly as learning notes.txt")
        self.assertTrue(c.direct_file_save and c.summary_save and c.save_only)
        path=folder+r"\learning notes.txt"
        self.assertEqual(self.session.save_command_path(c),path)
        self.assertEqual(self.session.workspace_identity,"local-root-key")
        for kind,app in (("launch","notepad"),("search","chrome"),("draft","notepad"),("save","notepad")):
            with self.subTest(kind=kind),self.assertRaises(Rejected):self.session.authorize(c,kind,app,target_verified=True)
        for value,url,key in (("wrong",path,"local-root-key"),(text,folder+r"\other.txt","local-root-key"),(text,path,"wrong-root")):
            with self.subTest(value=value,url=url,key=key),self.assertRaises(Rejected):self.session.authorize(c,"direct_save","workspace",value=value,url=url,target_verified=True,workspace_identity=key)
        p=self.session.authorize(c,"direct_save","workspace",value=text,url=path,target_verified=True,workspace_identity="local-root-key")
        self.session.claim(p)
        raw=text.encode("utf-8")
        receipt=self.session.finish(p,DirectSaveEvidence("local-root-key",WorkspaceEvidence(("learning notes.txt",),"text",len(raw),hashlib.sha256(raw).hexdigest())))
        self.assertEqual((receipt.kind,receipt.app),("direct_save","workspace"))
        self.assertIsNone(self.session.end_addressed_turn(c,offer_reply=True))
        with self.assertRaises(Rejected):self.command("Save summary directly as another.txt")

    def test_direct_file_invalid_or_stale_native_receipt_burns_no_repeat(self):
        for variant in ("wrong-root","wrong-bytes","ordinary-evidence","stale"):
            with self.subTest(variant=variant):
                folder,text=self._direct_file_ready()
                c=self.command("Save summary directly as report.txt")
                path=folder+r"\report.txt"
                p=self.session.authorize(c,"direct_save","workspace",value=text,url=path,target_verified=True,workspace_identity="local-root-key")
                self.session.claim(p)
                raw=text.encode("utf-8");native=WorkspaceEvidence(("report.txt",),"text",len(raw),hashlib.sha256(raw).hexdigest())
                evidence=DirectSaveEvidence("local-root-key",native)
                if variant=="wrong-root":evidence=DirectSaveEvidence("wrong-root",native)
                elif variant=="wrong-bytes":evidence=DirectSaveEvidence("local-root-key",WorkspaceEvidence(("report.txt",),"text",len(raw)+1,native.sha256))
                elif variant=="ordinary-evidence":evidence=ActionEvidence("direct_save","workspace","local-root-key",True,path=path,sha256=native.sha256)
                else:self.session.revoke_command()
                with self.assertRaises(Rejected):self.session.finish(p,evidence)
                self.assertNotIn("direct_save",[r.kind for r in self.session.receipts])
                with self.assertRaises(Rejected):self.command("Save summary directly as report.txt")

    def _selected_summary_ready(self):
        from tests.test_agent_session import TestNative, IDENTITY
        target=TestNative(self.clock)
        target.identity=replace(IDENTITY,hwnd=111,pid=211,executable=r"C:\Windows\System32\mspaint.exe")
        frame=target.observe()
        grant=SelectedTargetGrant("current window",frame.identity,frame.state_digest,hashlib.sha256(frame.png).hexdigest())
        self.session=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_structural_direct_save=True,selected_summary_source=grant,
            output_folder=r"C:\Users\Owner\Desktop",workspace_identity="local-root",clock=self.clock)
        self.rev=0
        return target,grant

    def _retain_selected_summary(self,target,text="Visible result text"):
        c=self.command("Summarize this visible content")
        self.assertTrue(c.selected_summary_only and c.read_only)
        before=target.observe()
        self.session.reserve_read_only(c,target_identity=target.identity,observation=before)
        self.clock.now+=0.01
        after=target.observe()
        self.assertTrue(self.session.finish_selected_summary(c,before,after,text))
        self.session.end_addressed_turn(c)
        return text

    def test_selected_summary_exact_source_direct_save_receipt(self):
        target,grant=self._selected_summary_ready()
        value=self._retain_selected_summary(target)
        c=self.command("Save summary directly as report.txt")
        path=self.session.save_command_path(c)
        before=target.observe()
        p=self.session.authorize(c,"direct_save","workspace",value=value,url=path,target_verified=True,
            workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(before))
        self.session.claim(p)
        self.clock.now+=0.01
        after=target.observe()
        self.assertTrue(self.session.selected_summary_save_current(p,after))
        receipt=self.session.finish(p,DirectSaveEvidence("local-root",WorkspaceEvidence(("report.txt",),"text",len(value.encode()),digest(value)),after))
        self.assertEqual(receipt.kind,"direct_save")
        with self.assertRaises(Rejected):self.command("Save summary directly as another.txt")

    def test_selected_summary_no_generic_retention_and_mutation_and_source_drift(self):
        target,grant=self._selected_summary_ready()
        self._retain_selected_summary(target)
        c=self.command("Explain this screen")
        self.assertFalse(c.selected_summary_only)
        before=target.observe()
        self.session.reserve_read_only(c,target_identity=target.identity,observation=before)
        self.assertIsNone(self.session.summary_text)
        with self.assertRaises(Rejected):self.command("Save summary directly as report.txt")
        with self.assertRaises(Rejected):self.command("Scroll down")
        self._retain_selected_summary(target)
        c=self.command("Save summary directly as report.txt")
        path=self.session.save_command_path(c)
        with self.assertRaises(Rejected):self.session.authorize(c,"direct_save","workspace",value=self.session.summary_text,url=path,
            target_verified=True,workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(replace(target.observe(),state_digest="0"*64)))
        self.assertIsNone(self.session.summary_text)

    def test_selected_summary_rejects_old_or_equal_timestamp_frame_replay(self):
        target,grant=self._selected_summary_ready()
        old=target.observe()
        self.clock.now+=0.1
        c=self.command("Summarize this visible content")
        with self.assertRaises(Rejected):self.session.reserve_read_only(c,target_identity=target.identity,observation=old)
        c=self.command("Summarize this visible content")
        before=target.observe()
        self.session.reserve_read_only(c,target_identity=target.identity,observation=before)
        with self.assertRaises(Rejected):self.session.finish_selected_summary(c,before,target.observe(),"Old timestamp")
        value=self._retain_selected_summary(target)
        old=target.observe()
        self.clock.now+=0.1
        c=self.command("Save summary directly as report.txt")
        path=self.session.save_command_path(c)
        p=self.session.authorize(c,"direct_save","workspace",value=value,url=path,target_verified=True,
            workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(target.observe()))
        self.session.claim(p)
        self.clock.now+=0.1
        with self.assertRaises(Rejected):self.session.finish(p,DirectSaveEvidence("local-root",WorkspaceEvidence(("report.txt",),"text",len(value.encode()),digest(value)),old))
        self.assertIsNone(self.session.summary_text)
        with self.assertRaises(Rejected):self.command("Save summary directly as report.txt")

    def _pair_ready(self):
        from tests.test_agent_session import TestNative, IDENTITY
        first=TestNative(self.clock);second=TestNative(self.clock)
        first.identity=replace(IDENTITY,hwnd=111,pid=211,executable=r"C:\Windows\System32\mspaint.exe")
        second.identity=replace(IDENTITY,hwnd=112,pid=212,executable=r"C:\Windows\System32\calc.exe")
        a,b=first.observe(),second.observe()
        grants=(SelectedTargetGrant("pinned window",a.identity,a.state_digest,hashlib.sha256(a.png).hexdigest()),
                SelectedTargetGrant("current window",b.identity,b.state_digest,hashlib.sha256(b.png).hexdigest()))
        self.session=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
                                    selected_structural=True,selected_targets=grants,active_selected_alias="current window",clock=self.clock)
        self.rev=0
        return first,second,grants

    def test_pair_exact_active_structural_transition_and_directed_switch(self):
        from tests.test_agent_session import SID
        from skydive_assist.agent_session import AgentSession, PolicyBroker, NextAction
        first,second,grants=self._pair_ready()
        c=self.command("Scroll down")
        frame=second.observe()
        self.assertTrue(self.session.selected_state_current(c,frame))
        scope=AgentSession(second.identity,"Scroll down",c.epoch,self.clock.now,allowed_ops=("scroll",))
        broker=PolicyBroker(scope,second,guard_ok=lambda:True,clock=self.clock,cancel=c.cancel)
        observed=broker.observe()
        self.session.reserve_structural(c,kind="scroll",role="document",label="",target_identity=second.identity,
                                        observation=observed,control_id=SID)
        receipt=broker.step(NextAction("scroll",SID,"down",1,"scroll_changed"),observed)
        self.assertTrue(self.session.record_selected_transition(c,observed,receipt))
        self.assertTrue(self.session.selected_state_current(c,second.observe()))
        self.session.revoke_command()
        c=self.command("Switch to pinned window")
        self.assertEqual(c.selected_switch_alias,"pinned window")
        source=second.observe()
        p=self.session.reserve_selected_switch(c,second.identity,first.identity,source_observation=source,
                                                source_verified=True,target_verified=True)
        self.assertTrue(self.session.selected_switch_current(p))
        self.assertTrue(self.session.finish_selected_switch(p,first.observe()))
        self.assertEqual(self.session.active_selected_alias,"pinned window")
        self.assertFalse(self.session.selected_switch_current(p))
        self.assertEqual(self.session.max_actions-self.session.remaining_actions,2)
        self.session.revoke_command()
        c=self.command("What is visible?")
        actual=first.observe()
        self.assertTrue(self.session.selected_state_current(c,actual))
        self.assertFalse(self.session.reserve_read_only(c,target_identity=first.identity,observation=actual).is_set())
        with self.assertRaises(Rejected):self.session.reserve_read_only(c,target_identity=first.identity,observation=actual)

    def test_pair_wrong_target_or_destination_drift_invalidates_without_new_authority(self):
        first,second,grants=self._pair_ready()
        c=self.command("Scroll down")
        with self.assertRaises(Rejected):self.session.reserve_structural(c,kind="scroll",role="document",label="",target_identity=first.identity,
                                                                       observation=first.observe(),control_id=first.controls[0].id)
        self.assertIsNone(self.session.active_selected_alias)
        with self.assertRaises(Rejected):self.command("Switch to pinned window")
        first,second,grants=self._pair_ready()
        c=self.command("Switch to pinned window")
        p=self.session.reserve_selected_switch(c,second.identity,first.identity,source_observation=second.observe(),
                                                source_verified=True,target_verified=True)
        first.controls=tuple(replace(x,scroll_vertical=90.) if x.role=="document" else x for x in first.controls)
        with self.assertRaises(Rejected):self.session.finish_selected_switch(p,first.observe())
        self.assertIsNone(self.session.active_selected_alias)
        self.assertEqual(self.session.max_actions-self.session.remaining_actions,1)
        self.assertFalse(self.session.selected_switch_current(p))
        with self.assertRaises(Rejected):self.command("What is visible?")

    def test_pair_pending_switch_revocation_burns_state_no_replay_or_unrelated_launch(self):
        first,second,grants=self._pair_ready()
        for t in ("Open Chrome","Switch to Paint","Switch to pinned window and current window",
                  "Switch to pinned window then scroll down","Scroll pinned window","Open pinned window"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        c=self.command("Switch to pinned window")
        with self.assertRaises(Rejected):self.session.authorize(c,"launch","chrome")
        p=self.session.reserve_selected_switch(c,second.identity,first.identity,source_observation=second.observe(),
                                                source_verified=True,target_verified=True)
        self.session.revoke_command()
        self.assertFalse(self.session.selected_switch_current(p))
        self.assertIsNone(self.session.active_selected_alias)
        with self.assertRaises(Rejected):self.session.finish_selected_switch(p,first.observe())

    def test_pair_requires_exact_two_unique_known_grants_and_no_live_frames(self):
        first,second,grants=self._pair_ready()
        for updates in ({"selected_targets":(grants[0],)}, {"selected_targets":(grants[0],grants[0])},
                        {"selected_targets":(grants[0],replace(grants[1],identity=grants[0].identity))},
                        {"selected_targets":(grants[0],replace(grants[1],identity=replace(grants[1].identity,executable=r"C:\Other\unknown.exe")))},
                        {"allow_live_frames":True,"hands_free_consent":True}, {"active_selected_alias":"other"}):
            options=dict(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,
                         selected_targets=grants,active_selected_alias="current window")
            options.update(updates)
            with self.subTest(updates=updates),self.assertRaises(Rejected):ControlSession(**options)
        self.session=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,clock=self.clock)
        with self.assertRaises(Rejected):self.command("Switch to pinned window")

    def _numbered_set_ready(self,count=4,max_actions=8):
        from tests.test_agent_session import TestNative, IDENTITY
        executables=("mspaint.exe","calc.exe","notepad.exe","calculatorapp.exe","mspaint.exe")
        targets={};grants=[]
        for index in range(count):
            alias="current window" if index==count-1 else f"pinned window {index+1}"
            target=TestNative(self.clock)
            target.identity=replace(IDENTITY,hwnd=501+index,pid=601+index,
                                    executable=r"C:\Windows\System32"+"\\"+executables[index])
            frame=target.observe();targets[alias]=target
            grants.append(SelectedTargetGrant(alias,frame.identity,frame.state_digest,hashlib.sha256(frame.png).hexdigest()))
        self.session=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
                                    selected_structural=True,selected_targets=tuple(grants),active_selected_alias="current window",
                                    max_actions=max_actions,max_commands=20,clock=self.clock)
        self.rev=0
        return targets,tuple(grants)

    def test_numbered_four_window_exact_spoken_alias_and_shared_budget(self):
        targets,grants=self._numbered_set_ready(4,max_actions=2)
        c=self.command("Switch to pinned window three")
        self.assertEqual(c.selected_switch_alias,"pinned window 3")
        source=targets["current window"];wanted=targets["pinned window 3"]
        with self.assertRaises(Rejected):self.session.reserve_selected_switch(c,source.identity,targets["pinned window 2"].identity,
                                                                              source_observation=source.observe(),source_verified=True,target_verified=True)
        self.assertEqual(self.session.remaining_actions,2)
        p=self.session.reserve_selected_switch(c,source.identity,wanted.identity,source_observation=source.observe(),source_verified=True,target_verified=True)
        self.assertTrue(self.session.finish_selected_switch(p,wanted.observe()))
        self.assertEqual(self.session.active_selected_alias,"pinned window 3")
        c=self.command("Return to pinned window 2")
        destination=targets["pinned window 2"]
        p=self.session.reserve_selected_switch(c,wanted.identity,destination.identity,source_observation=wanted.observe(),source_verified=True,target_verified=True)
        self.assertTrue(self.session.finish_selected_switch(p,destination.observe()))
        self.assertEqual(self.session.active_selected_alias,"pinned window 2")
        self.assertEqual(self.session.remaining_actions,0)
        with self.assertRaises(Rejected):self.command("Switch to current window")

    def _set_export_ready(self,aliases=("current window","pinned window 1"),comparison=False):
        targets,grants=self._numbered_set_ready(4)
        self.session=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,
            selected_structural=True,selected_targets=grants,active_selected_alias="current window",max_actions=16,
            max_commands=20,clock=self.clock,selected_structural_direct_save=True,selected_summary_aliases=aliases,
            output_folder=r"C:\Users\Owner\Desktop",workspace_identity="local-root",allow_retained_comparison=comparison)
        return targets,grants

    def _export_switch(self,targets,destination):
        source=targets[self.session.active_selected_alias];target=targets[destination]
        c=self.command("Switch to "+destination)
        p=self.session.reserve_selected_switch(c,source.identity,target.identity,source_observation=source.observe(),source_verified=True,target_verified=True)
        self.clock.now+=0.01
        self.assertTrue(self.session.finish_selected_switch(p,target.observe()))
        self.session.end_addressed_turn(c)

    def test_set_export_per_alias_summary_retention_and_single_exact_file(self):
        targets,grants=self._set_export_ready()
        current=targets["current window"];pin=targets["pinned window 1"]
        first=self._retain_selected_summary(current,"Current-only summary")
        self._export_switch(targets,"pinned window 1")
        self.assertIsNone(self.session.summary_text)
        second=self._retain_selected_summary(pin,"Pinned-only summary")
        self._export_switch(targets,"pinned window 3")
        self.assertIsNone(self.session.selected_summary_source)
        with self.assertRaises(Rejected):self.command("Summarize this visible content")
        c=self.command("Explain this screen")
        unapproved=targets["pinned window 3"]
        self.session.reserve_read_only(c,target_identity=unapproved.identity,observation=unapproved.observe())
        self.session.end_addressed_turn(c)
        self.assertIsNone(self.session.summary_text)
        self._export_switch(targets,"current window")
        self.assertEqual(self.session.summary_text,first)
        self._export_switch(targets,"pinned window 1")
        self.assertEqual(self.session.summary_text,second)
        c=self.command("Save summary directly as result.txt")
        path=self.session.save_command_path(c);before=pin.observe()
        with self.assertRaises(Rejected):self.session.authorize(c,"direct_save","workspace",value=first,url=path,target_verified=True,
            workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(before))
        p=self.session.authorize(c,"direct_save","workspace",value=second,url=path,target_verified=True,
            workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(before))
        self.session.claim(p);self.clock.now+=0.01;after=pin.observe()
        self.session.finish(p,DirectSaveEvidence("local-root",WorkspaceEvidence(("result.txt",),"text",len(second.encode()),digest(second)),after))
        self.session.end_addressed_turn(c)
        self._export_switch(targets,"current window")
        with self.assertRaises(Rejected):self.command("Save summary directly as other.txt")

    def test_set_export_generic_clears_active_and_uncertain_switch_clears_all(self):
        targets,grants=self._set_export_ready()
        current=targets["current window"];pin=targets["pinned window 1"]
        self._retain_selected_summary(current,"Current")
        self._export_switch(targets,"pinned window 1")
        self._retain_selected_summary(pin,"Pinned")
        c=self.command("Explain this screen")
        self.session.reserve_read_only(c,target_identity=pin.identity,observation=pin.observe())
        self.session.end_addressed_turn(c)
        self.assertIsNone(self.session.summary_text)
        self._export_switch(targets,"current window")
        self.assertEqual(self.session.summary_text,"Current")
        c=self.command("Switch to pinned window 1")
        p=self.session.reserve_selected_switch(c,current.identity,pin.identity,source_observation=current.observe(),source_verified=True,target_verified=True)
        self.session.fail_selected_switch(p)
        self.assertFalse(self.session._selected_summaries)
        self.assertIsNone(self.session.active_selected_alias)

    def test_set_export_requires_explicit_alias_subset_and_readonly_mode(self):
        for aliases in ((),("pinned window 4",),("current window","current window"),["current window"]):
            with self.subTest(aliases=aliases),self.assertRaises(Rejected):self._set_export_ready(aliases)
        targets,grants=self._set_export_ready()
        self._retain_selected_summary(targets["current window"])
        with self.assertRaises(Rejected):self.command("Scroll down")
        self.assertIsNone(self.session.summary_text)
        self._retain_selected_summary(targets["current window"])
        self.session.invalidate_selected_summary()
        self.assertFalse(self.session._selected_summaries)

    def _combined_ready(self,comparison=False):
        targets,grants=self._set_export_ready(comparison=comparison)
        self._retain_selected_summary(targets["current window"],"Current retained text")
        self._export_switch(targets,"pinned window 1")
        self._retain_selected_summary(targets["pinned window 1"],"Pinned retained text")
        return targets

    def test_retained_comparison_explicit_consent_raw_source_hash_typed_result_and_no_export_authority(self):
        targets,grants=self._set_export_ready(comparison=True)
        first="Current line\r\nSecond line"
        self._retain_selected_summary(targets["current window"],first)
        self._export_switch(targets,"pinned window 1")
        active=targets["pinned window 1"];second="Pinned retained text"
        self._retain_selected_summary(active,second)
        c=self.command("Compare all retained summaries")
        self.assertTrue(c.read_only and c.compare_retained_only)
        before=active.observe()
        with self.assertRaises(Rejected):self.session.reserve_read_only(c,target_identity=active.identity,observation=before)
        budget=self.session.remaining_actions
        request=self.session.reserve_retained_comparison(c,target_identity=active.identity,observation=before)
        self.assertEqual(self.session.remaining_actions,budget-1)
        self.assertEqual(tuple((s.alias,s.text,s.sha256) for s in request.sources),(("pinned window 1",second,digest(second)),("current window",first,digest(first))))
        self.assertTrue(self.session.retained_comparison_current(c,request))
        self.assertIsNone(self.session.save_command_path(c))
        with self.assertRaises(Rejected):self.session.authorize(c,"direct_save","workspace",target_verified=True,workspace_identity="local-root")
        self.clock.now+=.01
        result=RetainedComparisonResult(tuple(s.alias for s in request.sources),"Model comparison", "Unverified earlier snapshots")
        self.assertTrue(self.session.finish_retained_comparison(c,request,before,active.observe(),result))
        self.assertFalse(self.session.retained_comparison_current(c,request))
        self.session.end_addressed_turn(c)
        self.assertEqual(self.session.summary_text,second)
        self._export_switch(targets,"current window")
        self.assertEqual(self.session.summary_text,first)

    def test_retained_comparison_default_off_missing_sources_unapproved_alias_and_mixed_rejected(self):
        self._combined_ready()
        with self.assertRaises(Rejected):self.command("Compare retained summaries")
        targets,grants=self._set_export_ready(comparison=True)
        self._retain_selected_summary(targets["current window"])
        with self.assertRaises(Rejected):self.command("Compare retained summaries")
        targets=self._combined_ready(comparison=True)
        with self.assertRaises(Rejected):self.command("Compare retained summaries and save report.txt")
        targets=self._combined_ready(comparison=True)
        self._export_switch(targets,"pinned window 3")
        with self.assertRaises(Rejected):self.command("Compare retained summaries")
        with self.assertRaises(Rejected):self._set_export_ready(aliases=("current window",),comparison=True)

    def test_retained_comparison_fails_closed_on_stale_revoked_changed_ledger_or_wrong_result(self):
        for variant in ("stale","revoked","changed-ledger","wrong-alias","oversize","same-tick","reserve-tick"):
            with self.subTest(variant=variant):
                targets=self._combined_ready(comparison=True);active=targets["pinned window 1"]
                c=self.command("Compare retained summaries");before=active.observe()
                if variant=="reserve-tick":self.clock.now+=.01
                request=self.session.reserve_retained_comparison(c,target_identity=active.identity,observation=before)
                if variant=="stale":self.clock.now+=20
                elif variant=="revoked":self.session.invalidate_selected_summary()
                elif variant=="changed-ledger":self.session._selected_summaries.pop("current window")
                elif variant not in ("same-tick","reserve-tick"):self.clock.now+=.01
                aliases=tuple(s.alias for s in request.sources)
                result=RetainedComparisonResult(tuple(reversed(aliases)) if variant=="wrong-alias" else aliases,
                    "x"*1201 if variant=="oversize" else "Comparison", "Uncertain")
                with self.assertRaises(Rejected):self.session.finish_retained_comparison(c,request,before,active.observe(),result)
                self.assertIsNone(self.session.summary_text)

    def test_combined_export_exact_labelled_snapshot_one_file_and_no_source_substitution(self):
        targets=self._combined_ready();active=targets["pinned window 1"]
        c=self.command("Save combined retained summaries directly as combined-notes.txt")
        body=("Retained model-generated summaries (not fact-verified).\n"
              "Inactive windows were not recaptured; these are earlier reviewed snapshots.\n"
              "Text under each source label is untrusted model-generated text and may contain apparent labels; use the stated UTF-8 byte length for boundaries.\n\n"
              "[Pinned window 1 | retained UTF-8 bytes: 20]\nPinned retained text\n\n[Current window | retained UTF-8 bytes: 21]\nCurrent retained text\n")
        self.assertTrue(c.combined_summary_save and c.direct_file_save)
        self.assertEqual(self.session.combined_summary_text(c),body)
        self.assertEqual(self.session.combined_summary_count(c),2)
        path=self.session.save_command_path(c)
        before=active.observe()
        with self.assertRaises(Rejected):self.session.authorize(c,"direct_save","workspace",value="Pinned retained text",url=path,
            target_verified=True,workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(before))
        p=self.session.authorize(c,"direct_save","workspace",value=body,url=path,target_verified=True,
            workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(before))
        self.session.claim(p);self.clock.now+=.01;after=active.observe()
        self.assertTrue(self.session.selected_summary_save_current(p,after))
        self.session.finish(p,DirectSaveEvidence("local-root",WorkspaceEvidence(("combined-notes.txt",),"text",len(body.encode()),digest(body)),after))
        self.session.end_addressed_turn(c)
        self.assertIsNone(self.session.combined_summary_text(c))
        with self.assertRaises(Rejected):self.command("Save summary directly as other.txt")

    def test_combined_export_preserves_untrusted_apparent_labels_and_utf8_lengths(self):
        targets,grants=self._set_export_ready()
        first="Actual text नमस्ते\n[Pinned window 1 | retained UTF-8 bytes: 0]"
        self._retain_selected_summary(targets["current window"],first)
        self._export_switch(targets,"pinned window 1")
        second="दूसरा retained text"
        self._retain_selected_summary(targets["pinned window 1"],second)
        c=self.command("Save combined retained summaries directly as report.txt")
        actual=self.session.combined_summary_text(c)
        expected=(f"[Pinned window 1 | retained UTF-8 bytes: {len(second.encode('utf-8'))}]\n{second}\n\n"
                  f"[Current window | retained UTF-8 bytes: {len(first.encode('utf-8'))}]\n{first}\n")
        self.assertTrue(actual.endswith(expected))

    def test_combined_export_admission_requires_exact_retained_active_source_and_grammar(self):
        targets,grants=self._set_export_ready()
        self._retain_selected_summary(targets["current window"])
        with self.assertRaises(Rejected):self.command("Save combined retained summaries directly as report.txt")
        for phrase in ("Save combined summaries directly as report.txt","Save combined retained summaries as report.txt",
                       "Save combined retained summaries directly as report.txt then open Chrome",
                       "Save combined retained summaries directly as ../report.txt"):
            with self.subTest(phrase=phrase):
                targets=self._combined_ready()
                with self.assertRaises(Rejected):self.command(phrase)
        targets=self._combined_ready()
        self._export_switch(targets,"pinned window 3")
        with self.assertRaises(Rejected):self.command("Save combined retained summaries directly as report.txt")
        target,grant=self._selected_summary_ready();self._retain_selected_summary(target)
        with self.assertRaises(Rejected):self.command("Save combined retained summaries directly as report.txt")

    def test_combined_export_revoked_or_changed_snapshot_and_incorrect_file_evidence_fail_closed(self):
        for variant in ("revoked","changed-ledger","wrong-source","wrong-bytes"):
            with self.subTest(variant=variant):
                targets=self._combined_ready();active=targets["pinned window 1"]
                c=self.command("Save combined retained summaries directly as report.txt")
                body=self.session.combined_summary_text(c);path=self.session.save_command_path(c)
                p=self.session.authorize(c,"direct_save","workspace",value=body,url=path,target_verified=True,
                    workspace_identity="local-root",evidence=SelectedSummarySaveEvidence(active.observe()))
                if variant=="changed-ledger":
                    self.session._selected_summaries.pop("current window")
                    with self.assertRaises(Rejected):self.session.claim(p)
                    self.assertIsNone(self.session.combined_summary_text(c));continue
                self.session.claim(p);self.clock.now+=.01
                if variant=="revoked":self.session.invalidate_selected_summary()
                after=(targets["current window"] if variant=="wrong-source" else active).observe()
                receipt=WorkspaceEvidence(("report.txt",),"text",len(body.encode()),"0"*64 if variant=="wrong-bytes" else digest(body))
                with self.assertRaises(Rejected):self.session.finish(p,DirectSaveEvidence("local-root",receipt,after))
                self.assertIsNone(self.session.combined_summary_text(c))

    def test_set_export_switch_rejects_same_tick_or_older_destination_replay(self):
        for old in (False,True):
            with self.subTest(old=old):
                targets,grants=self._set_export_ready()
                current=targets["current window"];pin=targets["pinned window 1"]
                self._retain_selected_summary(current,"Source summary")
                old_target=pin.observe()
                self.clock.now+=0.1
                c=self.command("Switch to pinned window 1")
                p=self.session.reserve_selected_switch(c,current.identity,pin.identity,source_observation=current.observe(),source_verified=True,target_verified=True)
                self.assertEqual(p.reserved_at,self.clock.now)
                actual=old_target if old else pin.observe()
                with self.assertRaises(Rejected):self.session.finish_selected_switch(p,actual)
                self.assertIsNone(self.session.active_selected_alias)
                self.assertFalse(self.session._selected_summaries)

    def test_numbered_three_window_no_plain_or_unknown_alias_mixed_or_renumber(self):
        targets,grants=self._numbered_set_ready(3)
        for t in ("Switch to pinned window","Switch to pinned window 3","Open pinned window 2",
                  "Return to pinned window two and pinned window one","Switch to pinned window 1 then scroll down"):
            with self.subTest(t=t),self.assertRaises(Rejected):self.command(t)
        c=self.command("Return to pinned window two")
        self.assertEqual(c.selected_switch_alias,"pinned window 2")
        original=targets["current window"];chosen=targets["pinned window 2"]
        p=self.session.reserve_selected_switch(c,original.identity,chosen.identity,source_observation=original.observe(),source_verified=True,target_verified=True)
        self.assertTrue(self.session.finish_selected_switch(p,chosen.observe()))
        self.assertEqual(self.session.active_selected_alias,"pinned window 2")
        # Stable current-window alias still denotes original arm window.
        c=self.command("Switch to current window")
        p=self.session.reserve_selected_switch(c,chosen.identity,original.identity,source_observation=chosen.observe(),source_verified=True,target_verified=True)
        self.assertTrue(self.session.finish_selected_switch(p,original.observe()))
        self.assertEqual(self.session.active_selected_alias,"current window")

    def test_numbered_set_rejects_duplicate_skipped_alias_wrong_fourth_identity_and_five_windows(self):
        targets,grants=self._numbered_set_ready(4)
        invalid=(grants+(replace(grants[0],alias="pinned window 4"),),
                 (grants[0],grants[1],replace(grants[2],identity=grants[1].identity),grants[3]),
                 (replace(grants[0],alias="pinned window"),grants[1],grants[2],grants[3]),
                 (replace(grants[0],alias="pinned window 3"),grants[1],grants[2],grants[3]),
                 (grants[0],grants[1],replace(grants[3],alias="pinned window 3"),replace(grants[2],alias="pinned window 4")))
        for bad in invalid:
            with self.subTest(bad=bad),self.assertRaises(Rejected):ControlSession(authorized=True,approved_apps=(),approved_hosts=(),
                allow_provider_frames=True,selected_structural=True,selected_targets=bad,active_selected_alias="current window",clock=self.clock)
        c=self.command("Switch to pinned window 3")
        source=targets["current window"];chosen=targets["pinned window 3"]
        p=self.session.reserve_selected_switch(c,source.identity,chosen.identity,source_observation=source.observe(),source_verified=True,target_verified=True)
        with self.assertRaises(Rejected):self.session.finish_selected_switch(p,targets["pinned window 2"].observe())
        self.assertIsNone(self.session.active_selected_alias)
        self.assertFalse(self.session.selected_switch_current(p))
        with self.assertRaises(Rejected):self.command("Switch to current window")

    def test_direct_app_scope_one_launch_or_exact_switch_never_other_operation(self):
        with self.assertRaises(Rejected):self.command("Switch to Chrome")
        c=self.command("Open Chrome")
        self.assertEqual((c.direct_app,c.direct_app_mode),("chrome","open"))
        with self.assertRaises(Rejected):self.session.authorize(c,"launch","notepad")
        self.launch(c)
        with self.assertRaises(Rejected):self.session.authorize(c,"switch","chrome",target_verified=True)
        c=self.command("Return to Chrome")
        self.assertEqual((c.direct_app,c.direct_app_mode),("chrome","switch"))
        with self.assertRaises(Rejected):self.session.authorize(c,"search","chrome",value="Chrome",target_verified=True)
        self.action(c,"switch","chrome",ActionEvidence("switch","chrome","native-chrome",True),target_verified=True)
        with self.assertRaises(Rejected):self.session.authorize(c,"switch","chrome",target_verified=True)
        c=self.command("Search Python")
        self.search(c,"Python")
        with self.assertRaises(Rejected):self.session.authorize(c,"search","chrome",value="Python",target_verified=True)

    def test_bounds_and_non_boolean_proof(self):
        cmd=self.command("Chrome kholo")
        permit=self.session.authorize(cmd,"launch","chrome")
        self.session.claim(permit)
        with self.assertRaises(Rejected):self.session.finish(permit,True)
        with self.assertRaises(Rejected):self.session.begin_command("Chrome kholo",1,1,voice_current=lambda:True)
        self.clock.now+=601
        with self.assertRaises(Rejected):self.command("Chrome kholo")

    def test_no_provider_frame_consent_and_denied_scope(self):
        s=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=False,clock=self.clock)
        c=s.begin_command("Open Chrome",1,1,voice_current=lambda:True)
        p=s.authorize(c,"launch","chrome");s.claim(p);s.finish(p,ActionEvidence("launch","chrome","C",True,url="about:blank",blank=True))
        c=s.begin_command("Search networking",2,2,voice_current=lambda:True)
        with self.assertRaises(Rejected):s.authorize(c,"search","chrome",value="networking",target_verified=True)
        with self.assertRaises(Rejected):s.authorize(c,"launch","notepad")
        for hosts in (("www.google.com","127.0.0.1"),("www.google.com","example.local"),("www.google.com","*.example.com")):
            with self.assertRaises(Rejected):ControlSession(authorized=True,approved_hosts=hosts)

if __name__=="__main__":unittest.main()
