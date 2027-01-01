"""Edge-specific independent identity/selection gates and connected runner.

Portable tests use synthetic native boundaries. The opt-in Windows test
requires an ordinary interactive user and an already installed Edge; it
never downloads a browser or opens an existing personal profile.
"""
from dataclasses import replace
import os
import sys
import threading
import unittest
from unittest.mock import Mock, patch

from skydive_assist import desktop_native as native
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_session import ActionEvidence, ControlSession
from skydive_assist.control_session_ui import build_choices
from skydive_assist.desktop_broker import DesktopIdentity, _identity_valid
from skydive_assist.public_browser import PublicBrowserScope, PublicBrowserTarget, launch_public_browser
from skydive_assist.semantic_intent import capabilities_for
from skydive_assist.session import Rejected
from tests.test_control_runner import FakeBrowser


class EdgeBoundaryTests(unittest.TestCase):
    def test_edge_install_paths_only_stable_vendor_executable(self):
        with patch.dict(os.environ,{"ProgramFiles":r"C:\Program Files","ProgramFiles(x86)":r"C:\Program Files (x86)",
                "ProgramW6432":r"C:\Program Files","LOCALAPPDATA":r"C:\Users\Fixture\AppData\Local"},clear=True):
            paths=native._edge_paths()
        self.assertEqual(paths,{r"c:\program files\microsoft\edge\application\msedge.exe",
            r"c:\program files (x86)\microsoft\edge\application\msedge.exe",
            r"c:\users\fixture\appdata\local\microsoft\edge\application\msedge.exe"})
        self.assertTrue(all("webview" not in p and "chrome.exe" not in p for p in paths))

    def test_engine_identity_and_no_label_masquerade(self):
        path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        descriptor=native.DesktopWindow("chrome",1,2,3,path,"Chrome_WidgetWin_1",browser_engine="edge")
        self.assertIn("Microsoft Edge",descriptor.label);self.assertNotIn("Chrome",descriptor.label)
        identity=DesktopIdentity("chrome",1,2,3,path,"nonce","edge")
        self.assertTrue(_identity_valid(identity));self.assertFalse(_identity_valid(replace(identity,browser_engine="chrome")))
        self.assertFalse(_identity_valid(replace(identity,executable=r"C:\Chrome.exe")))
        self.assertTrue(native._edge_blank_title("about:blank - Profile 1 - Microsoft\u200b Edge"))
        self.assertFalse(native._edge_blank_title("My private inbox - Microsoft Edge"))

    def test_known_or_unknown_managed_edge_policy_refuses(self):
        registry=Mock();registry.HKEY_CURRENT_USER=1;registry.HKEY_LOCAL_MACHINE=2
        registry.KEY_WOW64_32KEY=0x200;registry.KEY_WOW64_64KEY=0x100;registry.KEY_READ=8
        registry.OpenKey.side_effect=FileNotFoundError
        with patch.dict(sys.modules,{"winreg":registry}):native._check_edge_policy()
        self.assertEqual(registry.OpenKey.call_count,4)
        registry.OpenKey.side_effect=PermissionError
        with patch.dict(sys.modules,{"winreg":registry}),self.assertRaisesRegex(Rejected,"EDGE-PROFILE-POLICY"):
            native._check_edge_policy()
        # Presence of any managed policy fails closed, without reading values.
        from unittest.mock import MagicMock
        registry.OpenKey.side_effect=None;registry.OpenKey.return_value=MagicMock()
        registry.QueryInfoKey.return_value=(0,1,0)
        with patch.dict(sys.modules,{"winreg":registry}),self.assertRaisesRegex(Rejected,"Managed Edge policy"):
            native._check_edge_policy()
        registry.QueryValueEx.assert_not_called()

    def test_unowned_edge_rejected_before_title_or_path(self):
        with patch.object(native,"_window_ordinary"),patch.object(native.checks,"_class",return_value="Chrome_WidgetWin_1"),\
             patch.object(native.checks,"_owner_pid",return_value=999),patch.dict(native._ISOLATED_CHROME,{},clear=True),\
             patch.dict(native._ISOLATED_EDGE,{},clear=True),patch.object(native,"_process_path") as process_path,patch.object(native,"_title") as title:
            with self.assertRaises(Rejected):native._describe(1)
        process_path.assert_not_called();title.assert_not_called()

    def test_renderer_masks_every_unapproved_browser_chrome_pixel(self):
        import io
        from PIL import Image
        image=Image.new("RGB",(20,10),(255,0,0))
        image.paste((0,255,0),(2,1,12,3));image.paste((0,0,255),(1,4,19,10))
        source=io.BytesIO();image.save(source,"PNG")
        masked=native._mask_edge_browser_regions(source.getvalue(),(0,0,20,10),((2,1,12,3),(1,4,19,10)))
        with Image.open(io.BytesIO(masked)) as output:
            self.assertEqual(output.size,(20,10))
            self.assertEqual(output.getpixel((0,0)),(0,0,0))
            self.assertEqual(output.getpixel((18,2)),(0,0,0))
            self.assertEqual(output.getpixel((3,2)),(0,255,0))
            self.assertEqual(output.getpixel((3,5)),(0,0,255))
        with self.assertRaises(Rejected):native._mask_edge_browser_regions(source.getvalue(),(0,0,20,10),((0,0,21,10),))

    def test_target_picker_does_not_reuse_other_engine(self):
        from skydive_assist.desktop_app import DesktopController
        c=object.__new__(DesktopController)
        chrome=native.DesktopWindow("chrome",1,2,3,r"C:\Chrome.exe","Chrome_WidgetWin_1")
        edge=native.DesktopWindow("chrome",4,5,6,r"C:\msedge.exe","Chrome_WidgetWin_1",browser_engine="edge")
        c.target=Mock(descriptor=chrome)
        with patch.object(native,"list_desktop_windows",return_value=[chrome,edge]):
            self.assertEqual(c._choose_local_task_target("edge"),edge)
            self.assertEqual(c._choose_local_task_target("chrome"),chrome)
        with patch.object(native,"list_desktop_windows",return_value=[chrome]):
            self.assertEqual(c._choose_local_task_target("edge"),"launch")

    def test_scope_does_not_substitute_browser(self):
        for engine,command,wrong in (("edge","Open Microsoft Edge","Open Chrome"),("chrome","Open Chrome","Open Edge")):
            scope=ControlSession(authorized=True,approved_apps=("chrome",),allow_provider_frames=True,browser_engine=engine)
            with self.assertRaises(Rejected):scope.begin_command(wrong,1,1,voice_current=lambda:True)
            direct=scope.begin_command(command,2,2,voice_current=lambda:True)
            self.assertEqual(direct.direct_app,"chrome")
            permit=scope.authorize(direct,"launch","chrome");scope.claim(permit)
            with self.assertRaises(Rejected):
                scope.finish(permit,ActionEvidence("launch","chrome","identity",True,url="about:blank",blank=True,browser_engine="chrome" if engine=="edge" else "edge"))
            self.assertIn(engine,capabilities_for(scope).apps)
            self.assertNotIn("chrome" if engine=="edge" else "edge",capabilities_for(scope).apps)

    def test_wrong_engine_compound_and_routing_qualifier_not_silently_substituted(self):
        from skydive_assist.control_session import UnifiedSessionAuthority
        wrong=("Open Chrome and search Python","Search Python on Chrome","Chrome mein Python search karo",
            "Open Brave and search Python","Research Python on Brave and save summary directly as report.txt",
            "Chrome में Python सर्च करो","Use Chrome or Edge to search Python","Search Python on Chrome and Edge",
            "Could you open Chrome and search Python","I want you to open Chrome and search Python",
            "Can you use Chrome to search Python","In Google Chrome look for Python","Chrome pe Python ka tutorial khojo",
            "Open Firefox and search Python","Use Safari to search Python","Search Python using Opera",
            "Vivaldi mein Python search karo","Open Tor Browser and search Python","Chrome search Python","Open my Firefox browser and search Python")
        for utterance in wrong:
            with self.subTest(utterance=utterance):
                scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,browser_engine="edge")
                with self.assertRaises(Rejected):scope.begin_command(utterance,1,1,voice_current=lambda:True)
                self.assertEqual(scope.receipts,());self.assertEqual(scope.remaining_actions,scope.max_actions)
                scope.close()
                # Unified route must refuse BEFORE reserving lane activation.
                authority=UnifiedSessionAuthority(authorized=True)
                browser=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,browser_engine="edge",authority=authority,lane="browser")
                selected=ControlSession(authorized=True,approved_apps=(),approved_hosts=(),allow_provider_frames=True,selected_structural=True,authority=authority,lane="selected")
                authority.arm(initial_lane="selected");budget=authority.remaining_actions
                with self.assertRaises(Rejected):authority.begin_command(utterance,1,1,voice_current=lambda:True)
                self.assertEqual(authority.active_lane,"selected");self.assertEqual(authority.remaining_actions,budget)
                authority.close()
        for utterance in ("Search for Chrome extensions","Search how to open Chrome","Search for differences between Edge and Chrome","Search for Firefox extensions","Search for Opera browser alternatives"):
            scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,browser_engine="edge")
            command=scope.begin_command(utterance,1,1,voice_current=lambda:True)
            self.assertIsNotNone(scope.authorize(command,"launch","chrome"));scope.close()

    def test_sequence_mismatch_refused_before_any_step_and_topic_preserved(self):
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com",),allow_provider_frames=True,browser_engine="edge")
        with self.assertRaises(Rejected):scope.begin_reviewed_sequence(("Search for Python on Chrome","Summarize this screen"),1,1,voice_current=lambda:True)
        self.assertEqual(scope.receipts,())
        scope.begin_reviewed_sequence(("Search for Chrome extensions","Summarize this screen"),2,2,voice_current=lambda:True)
        scope.close()

    def test_semantic_search_cannot_drop_explicit_wrong_engine(self):
        from skydive_assist.semantic_intent import SemanticCapabilities,propose_semantic_intent,canonical_command
        from tests.test_semantic_intent import response,ready,step
        caps=SemanticCapabilities(("search","open_app"),("edge",))
        for utterance in ("Open Chrome and search Python","Search Python on Chrome","Chrome mein Python search karo","Open Brave and search Python","Use Chrome or Edge to search Python","Could you open Chrome and search Python",
                          "Can you use Firefox to search Python","Chrome pe Python ka tutorial khojo","In Google Chrome look for Python"):
            transport=Mock(return_value=response(ready(step("search","Python"))))
            with self.subTest(utterance=utterance),patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}),self.assertRaises(Rejected):
                propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,transport=transport)
            transport.assert_not_called()
        for utterance,query in (("Search for Chrome extensions","Chrome extensions"),("Search Python on Edge","Python")):
            transport=Mock(return_value=response(ready(step("search",query))))
            with patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-only"}):
                plan=propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,transport=transport)
            self.assertEqual(canonical_command(plan,caps),"Search for "+query)

    def test_edge_selected_choices_explicit(self):
        opts=dict(output_path=None,ttl="120",commands="8",actions="24",voice=True,frames=True,
            chrome=True,notepad=False,hosts="www.google.com")
        choices=build_choices(**opts,browser_engine="edge")
        self.assertEqual(choices.browser_engine,"edge");self.assertEqual(choices.applications,("chrome",))
        with self.assertRaises(Rejected):build_choices(**opts,browser_engine="brave")

    def test_public_launcher_uses_exact_engine_and_rejects_mismatch(self):
        scope=PublicBrowserScope(("www.google.com",),browser_engine="edge");cancel=threading.Event()
        chrome=native.DesktopWindow("chrome",1,2,3,r"C:\Chrome.exe","Chrome_WidgetWin_1")
        with patch.object(native,"launch_fresh_app",return_value=chrome) as launch:
            with self.assertRaisesRegex(Rejected,"selected browser engine"):launch_public_browser(scope,cancel)
        launch.assert_called_once_with("edge",cancel)

    def test_connected_edge_open_search_and_wrong_engine_refused(self):
        scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=("www.google.com","docs.python.org"),allow_provider_frames=True,browser_engine="edge")
        target=FakeBrowser();target.identity=replace(target.identity,executable=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",browser_engine="edge")
        runner=ControlRunner(scope,planner=lambda *_a,**_kw:self.fail("Exact direct task must not use planner"));self.addCleanup(runner.close)
        cancel=threading.Event()
        def turn(text,rev):
            cmd=scope.begin_command(text,rev,rev,voice_current=lambda:True)
            return runner.run(cmd,cancel,foreground=lambda *_:None,guard_ok=lambda:True,
                bind_broker=lambda _:True,emit=lambda *_:None)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=target) as launch:
            result=turn("Edge kholo",1)
            self.assertEqual(result.verified_actions,("launch",));self.assertIn("Microsoft Edge",result.message)
            self.assertEqual(launch.call_args.args[0].browser_engine,"edge")
            self.assertEqual(turn("Search networking tutorials",2).verified_actions,("search",))
            self.assertEqual(target.calls,[("search","networking tutorials")])
            with self.assertRaises(Rejected):turn("Open Chrome",3)
            self.assertEqual(launch.call_count,1)


@unittest.skipUnless(sys.platform=="win32" and os.environ.get("AERO_TEST_REAL_EDGE")=="1",
                     "Opt-in actual ordinary-user isolated installed Edge; no Chrome installation.")
class ActualEdgeNativeTests(unittest.TestCase):
    def test_real_isolated_edge_public_search_and_organic_result(self):
        from skydive_assist.manual_activity import ManualActivityGuard
        cancel=threading.Event();guard=ManualActivityGuard(cancel.set)
        # If the runner token is elevated or profiles/policy cannot be
        # independently verified, this test deliberately fails, not passes.
        target=launch_public_browser(PublicBrowserScope(("www.google.com","docs.python.org"),max_actions=2,ttl_seconds=90,browser_engine="edge"),cancel)
        proc,_,_,_ = native._ISOLATED_EDGE[target.identity.pid]
        try:
            self.assertEqual(target.identity.browser_engine,"edge")
            self.assertTrue(guard.start());self.assertEqual(native._Foreground(),target.identity.hwnd)
            blank=target.observe(cancel);self.assertEqual(blank.url,"about:blank")
            searched=target.search("site:docs.python.org python tutorial",blank,cancel,guard_ok=lambda:guard.available and not cancel.is_set())
            self.assertIn("www.google.com/search",searched.url)
            cards=target.observe(cancel);member=target.rank_evidence(cards,2)
            self.assertIsNotNone(member,"No independent native second organic result proof")
            self.assertTrue(any(link.id==member.link_id and link.allowed for link in cards.links))
            opened=target.open_ranked_link(2,member.group_id,member.link_id,cards,cancel,guard_ok=lambda:guard.available and not cancel.is_set())
            self.assertEqual(opened.url,member.url)
        finally:
            guard.close();target.close()
            # Only the exact process created by this opt-in test, never other
            # windows/profiles. Leave its isolated temporary data untouched.
            if proc.poll() is None:proc.terminate()
            native._ISOLATED_EDGE.pop(proc.pid,None)
