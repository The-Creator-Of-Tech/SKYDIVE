"""Connected controller/runner boundaries. Synthetic native/provider I/O only."""
import io
import json
import os
import sys
import threading
import tempfile
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import time
import unittest
from unittest.mock import patch, Mock
from PIL import Image
from skydive_assist.control_planner import ControlProposal, parse_control_proposal, plan_control_step
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_session import ControlSession
from skydive_assist.desktop_broker import DesktopIdentity, DesktopFrame, DesktopAffordance, DesktopReceipt, _LinkedCancellation
from skydive_assist.public_browser import BrowserObservation, BrowserLink, BrowserRankedResult
from skydive_assist.session import Rejected

class FakeBrowser:
    def __init__(self):
        self.identity=DesktopIdentity('chrome',101,5,123,r'C:\Program Files\Chrome\chrome.exe','test-scope')
        self.url='about:blank'
        self.rev=0
        self.calls=[]
        self.ranked_results=()
        self.rank_links=()
        self.link=BrowserLink('link-'+'a'*24,'Learn Python', 'https://docs.python.org/tutorial', (20,60,330,84),True)
        img=io.BytesIO();Image.new('RGB',(400,240),'navy').save(img,format='PNG');self.png=img.getvalue()
    def _window(self):return self.identity.hwnd
    def _require_foreground(self):return self._window()
    def observe(self,cancel=None):
        self.rev+=1
        ready=self.url!='about:blank'
        attrs=(DesktopAffordance('chrome_address',(0,0,400,32),self.url),)
        if ready: attrs+=(DesktopAffordance('chrome_results',(0,33,400,240)),)
        frame=DesktopFrame(self.identity,str(self.rev),time.monotonic(),self.url,self.png,400,240,attrs,ready,'',self.url)
        links=(self.rank_links or (self.link,)) if ready else ()
        return BrowserObservation(frame,links,('Visible course introduction',) if ready else (),self.ranked_results if ready else ())
    def search(self,query,observed,cancel,*,guard_ok):
        assert guard_ok() and not cancel.is_set()
        self.calls.append(('search',query));self.url='https://www.google.com/search?q='+query.replace(' ','+')
        return self.observe(cancel)
    def open_link(self,ident,observed,cancel,*,guard_ok):
        assert guard_ok() and ident==self.link.id and not cancel.is_set()
        self.calls.append(('open',ident));self.url=self.link.url
        return self.observe(cancel)
    def rank_evidence(self,observed,rank):
        return observed.ranked_results[rank-1] if 1<=rank<=len(observed.ranked_results) else None
    def open_ranked_link(self,rank,group_id,link_id,observed,cancel,*,guard_ok):
        assert guard_ok() and not cancel.is_set()
        group=observed.ranked_results[rank-1]
        assert group_id==group.group_id and link_id==group.link_id
        self.calls.append(('rank',rank,group.url))
        self.url=group.url;self.ranked_results=();self.rank_links=()
        return self.observe(cancel)
    def return_to_previous(self,url,observed,cancel,*,guard_ok):
        assert guard_ok() and not cancel.is_set()
        self.calls.append(('back',url));self.url=url
        return self.observe(cancel)
    def close(self):pass

class ControlRunnerTests(unittest.TestCase):
    def setUp(self):
        self.scope=ControlSession(authorized=True,approved_apps=('chrome',),approved_hosts=('www.google.com','docs.python.org'),allow_provider_frames=True)
        self.browser=FakeBrowser();self.rev=0;self.proposals=[];self.contexts=[]
        def planner(transcript,context,*,allowed_kinds,pre_send,**kwargs):
            self.assertTrue(pre_send());self.contexts.append(context)
            return self.proposals.pop(0)
        self.runner=ControlRunner(self.scope,planner=planner)
        self.cancel=threading.Event()
    def turn(self,text,*proposals):
        self.rev+=1;self.proposals=list(proposals)
        cmd=self.scope.begin_command(text,self.rev,self.rev,voice_current=lambda:True)
        with patch('skydive_assist.public_browser.launch_public_browser',return_value=self.browser):
            return self.runner.run(cmd,self.cancel,foreground=lambda *a:None,guard_ok=lambda:True,bind_broker=lambda _:True,emit=lambda *a:None)
    def test_connected_state_and_scope(self):
        result=self.turn('Chrome kholo',ControlProposal('launch','chrome'),ControlProposal('done'))
        self.assertEqual(result.verified_actions,('launch',))
        result=self.turn('Search Python tutorials',ControlProposal('search','Python tutorials'),ControlProposal('done'))
        self.assertEqual(result.verified_actions,('search',));self.assertEqual(self.browser.calls,[('search','Python tutorials')])
        result=self.turn('Open Learn Python',ControlProposal('open_link',self.browser.link.id),ControlProposal('done'))
        self.assertEqual(result.verified_actions,('open_link',))
        result=self.turn('Summarize this page',ControlProposal('summarize','Visible course introduction.'))
        self.assertEqual(result.summary,'Visible course introduction.')
        self.assertEqual([r.kind for r in self.scope.receipts],['launch','search','open_link','summarize'])
    def test_unverified_ordinal_does_not_dispatch(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        count=len(self.contexts)
        result=self.turn('Second result kholo')
        self.assertEqual(result.choices,('Learn Python',));self.assertEqual(result.verified_actions,())
        self.assertIn('rank is unverified',result.message);self.assertEqual(len(self.contexts),count)
        self.assertEqual(self.browser.calls,[('search','Python')])
        result=self.turn('Open Learn Python',ControlProposal('open_link',self.browser.link.id),ControlProposal('done'))
        self.assertEqual(result.verified_actions,('open_link',))
    def test_exact_direct_search_needs_no_model_planning(self):
        result=self.turn('Search networking tutorials')
        self.assertEqual(result.verified_actions,('launch','search'))
        self.assertEqual(self.browser.calls,[('search','networking tutorials')])
        self.assertEqual(self.contexts,[])
    def test_direct_open_and_return_to_exact_existing_app_no_duplicate_launch(self):
        result=self.turn("Chrome kholo")
        self.assertEqual(result.verified_actions,("launch",))
        self.turn("Search Python")
        result=self.turn("Switch to Chrome")
        self.assertEqual(result.verified_actions,("switch",))
        self.assertEqual(self.browser.calls,[("search","Python")])
        self.assertEqual(self.contexts,[])
        result=self.turn("Open Chrome")
        self.assertEqual(result.verified_actions,("switch",))
        with self.assertRaises(Rejected):self.turn("Switch to Notepad")
    def test_native_ranked_prefix_counts_first_outside_host_and_opens_exact_second(self):
        self.turn('Search Python')
        first=BrowserLink('link-'+'b'*24,'First official course','https://example.org/course',(10,40,200,60),False)
        second=BrowserLink('link-'+'c'*24,'Second course guide','https://docs.python.org/tutorial',(10,100,200,120),True)
        self.browser.rank_links=(first,second)
        self.browser.ranked_results=(
            BrowserRankedResult(1,'group-'+'d'*24,first.id,first.label,first.url),
            BrowserRankedResult(2,'group-'+'e'*24,second.id,second.label,second.url))
        result=self.turn('Second result kholo')
        self.assertEqual(result.verified_actions,('open_link',))
        self.assertEqual(self.browser.calls[-1],('rank',2,second.url))
        self.assertEqual(self.scope.current_browser_url,second.url)
        self.assertEqual(self.contexts,[])
    def test_native_verified_rank_outside_grant_does_not_navigate(self):
        self.turn('Search Python')
        first=BrowserLink('link-'+'b'*24,'First course','https://docs.python.org/tutorial',(10,40,200,60),True)
        second=BrowserLink('link-'+'c'*24,'Second course guide','https://example.org/course',(10,100,200,120),False)
        self.browser.rank_links=(first,second)
        self.browser.ranked_results=(
            BrowserRankedResult(1,'group-'+'d'*24,first.id,first.label,first.url),
            BrowserRankedResult(2,'group-'+'e'*24,second.id,second.label,second.url))
        result=self.turn('Second result kholo')
        self.assertEqual(result.verified_actions,());self.assertIn('outside this grant',result.message)
        self.assertEqual(self.browser.calls,[('search','Python')]);self.assertEqual(self.contexts,[])
    def test_deictic_reference_never_guesses_or_calls_provider(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        count=len(self.contexts)
        result=self.turn('Open that result')
        self.assertEqual(result.choices,('Learn Python',));self.assertEqual(result.verified_actions,())
        self.assertIn('Visual reference is not independently grounded',result.message)
        self.assertEqual(len(self.contexts),count);self.assertEqual(self.browser.calls,[('search','Python')])

    def test_read_only_question_rejects_mutation_and_does_not_retain_general_answer(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        with self.assertRaises(Rejected):self.turn('Bro, meri screen dekho',ControlProposal('search','Java'))
        self.assertEqual(self.browser.calls,[('search','Python')]);self.assertIsNone(self.scope.summary_text)
        result=self.turn('What is visible?',ControlProposal('summarize','Visible introduction.'))
        self.assertEqual(result.summary,'Visible introduction.');self.assertEqual(result.source,'www.google.com')
        self.assertIsNone(self.scope.summary_text);self.assertEqual(self.browser.calls,[('search','Python')])
    def test_read_only_stale_pixels_rejected_before_display(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        def changing(*args,**kwargs):
            image=io.BytesIO();Image.new('RGB',(400,240),'red').save(image,format='PNG');self.browser.png=image.getvalue()
            return ControlProposal('summarize','Old view')
        self.runner.planner=changing
        with self.assertRaises(Rejected):self.turn('What is visible?')
        self.assertIsNone(self.scope.summary_text)
    def test_changed_page_after_disambiguation_never_uses_cached_selection(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        result=self.turn('Second result kholo');self.assertEqual(result.choices,('Learn Python',))
        self.browser.url='https://www.google.com/search?q=Other'
        with self.assertRaises(Rejected):self.turn('Open Learn Python',ControlProposal('open_link',self.browser.link.id))
        self.assertEqual(self.browser.calls,[('search','Python')])
    def test_addressed_back_uses_previous_exact_verified_public_url_without_planner(self):
        self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        previous=self.browser.url
        self.turn('Open Learn Python',ControlProposal('open_link',self.browser.link.id),ControlProposal('done'))
        count=len(self.contexts)
        result=self.turn('Go back')
        self.assertEqual(result.verified_actions,('back',))
        self.assertEqual(self.browser.calls[-1],('back',previous))
        self.assertEqual(self.scope.current_browser_url,previous)
        self.assertEqual(len(self.contexts),count)
        self.browser.url='https://www.google.com/search?q=Changed'
        with self.assertRaises(Rejected):self.turn('Go back')
        self.assertEqual(self.browser.calls[-1],('back',previous))

    def test_connected_read_only_reply_offer_is_consumed_and_not_chained(self):
        self.scope=ControlSession(authorized=True,approved_apps=('chrome',),
            approved_hosts=('www.google.com','docs.python.org'),allow_provider_frames=True,
            hands_free_consent=True,allow_reply_slot=True)
        self.runner.scope=self.scope
        result=self.turn('Search Python',ControlProposal('launch','chrome'),ControlProposal('search','Python'),ControlProposal('done'))
        offer=result.reply_offer
        self.assertIsNotNone(offer)
        self.assertTrue(self.scope.reply_offer_current(offer))
        self.rev+=1
        cmd=self.scope.begin_followup(offer,'What is visible?',self.rev,self.rev,
            voice_current=lambda:True,local_intent='what is visible')
        self.proposals=[ControlProposal('summarize','Visible introduction.')]
        result=self.runner.run(cmd,self.cancel,foreground=lambda *a:None,guard_ok=lambda:True,
            bind_broker=lambda _:True,emit=lambda *a:None)
        self.assertEqual(result.summary,'Visible introduction.')
        self.assertIsNone(result.reply_offer)
        self.assertFalse(self.scope.reply_offer_current(offer))
        self.assertEqual(self.browser.calls,[('search','Python')])
        self.assertIsNone(self.scope.summary_text)
    def test_cancelled_command_never_launches(self):
        self.cancel.set()
        with self.assertRaises(Rejected):self.turn('Chrome kholo',ControlProposal('launch','chrome'))
        self.assertIsNone(self.runner.browser)

class NamedOutputFixtureTests(unittest.TestCase):
    """Synthetic editor/native receipt boundary; actual local independent file readback."""
    class Editor:
        def __init__(self):
            self.identity=DesktopIdentity("notepad",201,7,125,r"C:\Windows\System32\notepad.exe","test-scope")
            self.text="";self.path="";self.digest=""
        def _window(self):return self.identity.hwnd
        def _require_foreground(self):return self.identity.hwnd
        def capture(self):
            return DesktopFrame(self.identity,"editor",time.monotonic(),"editor",b"",100,100,
                                (),True,self.text,"",self.path,self.digest)
        def close(self):pass

    def run_case(self,folder,*,corrupt=False,existing=False,fixed=False):
        from skydive_assist.document_workflow import _parent_snapshot
        # This fixture creates and owns its temporary directory. On Windows
        # tempfile may supply a short-name alias; select the actual canonical
        # directory just as the production explicit local chooser must. Keep
        # the independent parent identity and no-alias validation unchanged.
        folder=folder.resolve(strict=True)
        browser=FakeBrowser();editor=self.Editor();contexts=[];focused=[None];switches=[]
        def current(target):
            if focused[0]!=target.identity.hwnd:raise Rejected("Fixture exact window not foreground.")
            return focused[0]
        browser._require_foreground=lambda:current(browser)
        editor._require_foreground=lambda:current(editor)
        def foreground(target,cancel):
            self.assertFalse(cancel.is_set());focused[0]=target.identity.hwnd
        def scoped_switch(old,new,cancel,guard):
            self.assertTrue(guard());self.assertFalse(cancel.is_set())
            self.assertEqual(focused[0],old.identity.hwnd)
            switches.append((old.identity.hwnd,new.identity.hwnd));focused[0]=new.identity.hwnd
            return True
        scope=ControlSession(authorized=True,approved_apps=("chrome","notepad"),
            approved_hosts=("www.google.com","docs.python.org"),allow_provider_frames=True,
            **({"output_path":str(folder/"learning notes.txt")} if fixed else {"output_folder":str(folder)}))
        def planner(transcript,context,**kw):
            self.assertTrue(kw["pre_send"]());contexts.append(context)
            return ControlProposal("summarize","Verified test summary.")
        runner=ControlRunner(scope,output_path=scope.output_path,output_parents=_parent_snapshot(folder/"scope-sentinel.txt"),planner=planner,
                             switch_foreground=scoped_switch)
        def run(text,rev):
            cmd=scope.begin_command(text,rev,rev,voice_current=lambda:True)
            return runner.run(cmd,threading.Event(),foreground=foreground,guard_ok=lambda:True,
                              bind_broker=lambda _:True,emit=lambda *a:None)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=browser):
            run("Search Python",1);run("Summarize this page",2)
        self.assertEqual(scope.summary_text,"Verified test summary.")
        target=folder/"learning notes.txt"
        if existing:target.write_bytes(b"untouched existing fixture")
        class Broker:
            def __init__(self,auth,target,**kw):
                self.auth=auth;self.target=target;self.completed=False;self.count=0
            def observe(self):return self.target.capture()
            def stop(self):pass
            def step(self,action,frame):
                self.count+=1
                if action.kind=="replace_text":
                    self.target.text=action.text
                else:
                    self.target.path=self.auth.save_path
                    data=self.target.text.encode("utf-8")
                    # Fixture deliberately gives plausible native-reported
                    # hash while bytes are corrupted in negative case.
                    self.target.digest=sha256(data).hexdigest()
                    with Path(self.auth.save_path).open("xb") as stream:
                        stream.write(b"wrong fixture bytes." if corrupt else data)
                    self.completed=True
                return DesktopReceipt(self.target.capture(),action,self.completed,self.count,0.0)
        with patch("skydive_assist.desktop_native.launch_fresh_app") as launch, \
             patch("skydive_assist.desktop_native.DesktopTarget",return_value=editor), \
             patch("skydive_assist.control_runner.DesktopBroker",Broker), \
             patch("skydive_assist.control_runner._same_path",side_effect=lambda a,b:a==b):
            # This portable fixture uses a real POSIX temp path, not a
            # Windows UIA adapter. Exact lexical path equality substitutes
            # only for the Windows-only path comparison; bytes are NOT mocked.
            if existing or corrupt:
                with self.assertRaises(Rejected):run("Save summary as learning notes.txt",3)
                if existing:launch.assert_not_called()
                self.assertNotIn("save",[r.kind for r in scope.receipts])
            else:
                if fixed:
                    with self.assertRaises(Rejected):run("Save summary on a USB drive",3)
                    launch.assert_not_called()
                result=run("Save summary" if fixed else "Save summary as learning notes.txt",4 if fixed else 3)
                self.assertTrue(result.saved);self.assertEqual(result.verified_actions,("launch","draft","save"))
                self.assertIn("learning notes.txt",result.message)
                self.assertIs(runner.notepad,editor)
                # Returning from the verified saved Notepad uses the exact
                # two-window scope switch, not a duplicate browser launch.
                switched=run("Switch to Chrome",5 if fixed else 4)
                self.assertEqual(switched.verified_actions,("switch",))
                self.assertEqual(switches,[(browser.identity.hwnd,editor.identity.hwnd),
                                           (editor.identity.hwnd,browser.identity.hwnd)])
                self.assertEqual(focused[0],browser.identity.hwnd)
                returned=run("Switch to Notepad",6 if fixed else 5)
                self.assertEqual(returned.verified_actions,("switch",))
                self.assertEqual(switches,[(browser.identity.hwnd,editor.identity.hwnd),
                                           (editor.identity.hwnd,browser.identity.hwnd),
                                           (browser.identity.hwnd,editor.identity.hwnd)])
                with self.assertRaises(Rejected):run("Save summary as another.txt",7 if fixed else 6)
                self.assertFalse((folder/"another.txt").exists())
        if existing:self.assertEqual(target.read_bytes(),b"untouched existing fixture")
        elif corrupt:self.assertEqual(target.read_bytes(),b"wrong fixture bytes.")
        else:self.assertEqual(target.read_bytes(),b"Verified test summary.")
        # Exact named save never sent filename or file content to planner.
        self.assertEqual(len(contexts),1)

    def test_explicit_named_output_readback_actual_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp))
    def test_unqualified_fixed_save_is_direct_and_refuses_unknown_destination(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp),fixed=True)
    def test_existing_named_file_no_native_dispatch_or_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp),existing=True)
    def test_false_native_receipt_cannot_attest_wrong_actual_file_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp),corrupt=True)


@unittest.skipUnless(sys.platform=="win32","Actual Windows native direct-summary file boundary")
class ActualWindowsDirectSummaryTests(unittest.TestCase):
    """Real native NTFS output through ControlRunner. Browser/model source is synthetic."""
    def run_case(self,folder,*,existing=False,pre_cancel=False):
        from skydive_assist.direct_summary_output import DirectSummaryOutput
        folder=folder.resolve(strict=True)
        target=folder/"learning notes.txt"
        output=DirectSummaryOutput(str(folder),confirmed=True)
        self.addCleanup(output.close)
        scope=ControlSession(authorized=True,approved_apps=("chrome",),
            approved_hosts=("www.google.com","docs.python.org"),allow_provider_frames=True,
            output_folder=str(folder),direct_file_save=True,workspace_identity=output.identity_key)
        browser=FakeBrowser();contexts=[]
        source_text="अभ्यास • Python\nBonjour 😀"
        def planner(transcript,context,**kw):
            self.assertTrue(kw["pre_send"]());contexts.append(context)
            return ControlProposal("summarize",source_text)
        runner=ControlRunner(scope,direct_output=output,planner=planner)
        self.addCleanup(runner.close)
        stop=threading.Event()
        def run(text,rev):
            command=scope.begin_command(text,rev,rev,voice_current=lambda:True)
            return runner.run(command,stop,foreground=lambda *a:None,guard_ok=lambda:True,
                              bind_broker=lambda *_:self.fail("No editor broker authorized in direct mode"),emit=lambda *a:None)
        with patch("skydive_assist.public_browser.launch_public_browser",return_value=browser), \
             patch("skydive_assist.desktop_native.launch_fresh_app") as editor:
            run("Search Python",1);run("Summarize this page",2)
            self.assertEqual(scope.summary_text,source_text)
            for text in ("Save summary as learning notes.txt","Save summary in Notepad","Save summary directly as ../escape.txt"):
                with self.assertRaises(Rejected):run(text,3)
            self.assertFalse(target.exists())
            if existing:target.write_bytes(b"preserve existing")
            if pre_cancel:stop.set()
            if existing or pre_cancel:
                with self.assertRaises(Rejected):run("Save summary directly as learning notes.txt",4)
                self.assertNotIn("direct_save",[r.kind for r in scope.receipts])
            else:
                result=run("Save summary directly as learning notes.txt",4)
                self.assertEqual(result.verified_actions,("direct_save",));self.assertTrue(result.saved)
                self.assertIn("Notepad was not opened",result.message)
                self.assertEqual(target.read_bytes(),source_text.encode("utf-8"))
                self.assertEqual(sha256(target.read_bytes()).hexdigest(),sha256(source_text.encode("utf-8")).hexdigest())
                with self.assertRaises(Rejected):run("Save summary directly as another.txt",5)
                self.assertFalse((folder/"another.txt").exists())
            editor.assert_not_called()
        self.assertEqual(len(contexts),1)  # only synthetic browser summary, no save planner
        if existing:self.assertEqual(target.read_bytes(),b"preserve existing")
        if pre_cancel:self.assertFalse(target.exists())
        runner.close()

    def _test_folder(self):
        tmp=tempfile.TemporaryDirectory(prefix="AeroDirect")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)
    def test_actual_native_summary_new_utf8_file_from_scoped_runner(self):
        self.run_case(self._test_folder())
    def test_actual_native_existing_file_never_overwritten(self):
        self.run_case(self._test_folder(),existing=True)
    def test_actual_native_cancel_before_creation(self):
        self.run_case(self._test_folder(),pre_cancel=True)


class PlanningAndCancellationTests(unittest.TestCase):
    def test_malformed_or_extra_schema_rejected(self):
        for raw in ('{"kind":"launch","argument":"chrome","extra":1}', '{"kind":"launch","kind":"done","argument":""}', '{"kind":"run_shell","argument":"x"}', '{"kind":"done","argument":"false"}'):
            with self.assertRaises(Rejected):parse_control_proposal(raw,('launch','done'))
    def test_transport_blocked_after_scope_expiry(self):
        transport=Mock()
        with patch.dict(os.environ,{'GEMINI_API_KEY':'synthetic-test'},clear=True),self.assertRaises(Rejected):
            plan_control_step('Chrome kholo',{},allowed_kinds=('launch',),guard_ok=lambda:True,remote_consent=True,pre_send=lambda:False,transport=transport)
        transport.assert_not_called()
    def test_actual_native_cancellation_object_linked(self):
        outer=threading.Event();now=[1.]
        cancel=_LinkedCancellation(outer,2.,lambda:now[0]);self.assertFalse(cancel.is_set())
        now[0]=2.;self.assertTrue(cancel.is_set());self.assertTrue(cancel.wait(0))
        now[0]=1.;outer.set();self.assertTrue(cancel.is_set())

class ActualControllerIngressTests(unittest.TestCase):
    def test_sealed_callback_enters_actual_controller_worker_route_once(self):
        import queue
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
        from skydive_assist.live_guidance import FinalVoiceCommand
        from skydive_assist.command_turn import CommandTurn
        from tests.test_final_voice_command import seal
        ctl=ConcurrentDesktopController.__new__(ConcurrentDesktopController)
        ctl.coordinator=ConcurrentSessionCoordinator();ctl.media_lease=ctl.coordinator.start('media')
        ctl.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        ctl.control_runner=Mock();ctl.control_final_pending=None;ctl.media_events=queue.Queue()
        ctl.voice_revision=4;ctl.stop_requested=False;ctl.command_turn=CommandTurn(final_capture=True)
        ctl._busy=lambda:False;ctl._start=Mock(return_value=True);ctl._display=Mock()
        revision=seal(ctl.command_turn);turn=ctl.command_turn.take_sealed()
        self.assertTrue(ctl.command_turn.complete_final(turn,'Chrome kholo'))
        dto=FinalVoiceCommand(revision,'Chrome kholo')
        self.assertFalse(ctl._on_final_command(ctl.media_lease,FinalVoiceCommand(revision,'Open Notepad')))
        self.assertTrue(ctl._on_final_command(ctl.media_lease,dto))
        lease,kind,(actual,vr)=ctl.media_events.get_nowait();self.assertEqual(kind,'control_final')
        ctl.control_final_pending=(lease,actual,vr);ctl._dispatch_control_final()
        ctl._start.assert_called_once();self.assertEqual(ctl._start.call_args.args[0],'control-agent')
        ctl.control_final_pending=(lease,actual,vr);ctl._dispatch_control_final()
        ctl._start.assert_called_once()
        ctl.command_turn.press()
        self.assertFalse(ctl._on_final_command(lease,dto))

    def test_control_result_exact_lease_generation_and_voice_gate_only(self):
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
        from skydive_assist.live_guidance import FinalVoiceCommand
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.control_runner import ControlResult
        from tests.test_final_voice_command import seal
        ctl=ConcurrentDesktopController.__new__(ConcurrentDesktopController)
        ctl.coordinator=ConcurrentSessionCoordinator();ctl.media_lease=ctl.coordinator.start('media')
        ctl.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        ctl.control_runner=Mock();ctl.bar=Mock();ctl.bar.set_control_result.return_value=True
        ctl.voice_revision=4;ctl.generation=12;ctl.cancel=threading.Event();ctl.stop_requested=False
        ctl.command_turn=CommandTurn(final_capture=True)
        revision=seal(ctl.command_turn);turn=ctl.command_turn.take_sealed()
        self.assertTrue(ctl.command_turn.complete_final(turn,'What is visible?'))
        dto=FinalVoiceCommand(revision,'What is visible?')
        result=ControlResult((),'Read-only explanation.',summary='Visible heading',source='www.google.com')
        value=(ctl.control_session,ctl.control_runner,dto,4,12,result)
        self.assertTrue(ctl._accept_control_result(ctl.media_lease,value))
        ctl.bar.set_control_result.assert_called_once_with(explanation='Visible heading',source='www.google.com',choices=())
        ctl.command_turn.press();self.assertFalse(ctl._accept_control_result(ctl.media_lease,value))
        ctl.bar.set_control_result.assert_called_once()

    def test_optional_local_receipt_queue_is_exact_enum_once_and_mute_revokes(self):
        from types import SimpleNamespace
        from skydive_assist.concurrent_controller import ConcurrentDesktopController
        from skydive_assist.session_coordinator import ConcurrentSessionCoordinator
        from skydive_assist.live_guidance import FinalVoiceCommand,LocalReceiptRequest
        from skydive_assist.command_turn import CommandTurn
        from skydive_assist.control_runner import ControlResult
        from skydive_assist.local_receipt_speech import ReceiptSpeechStatus
        from tests.test_final_voice_command import seal
        ctl=ConcurrentDesktopController.__new__(ConcurrentDesktopController)
        ctl.coordinator=ConcurrentSessionCoordinator();ctl.media_lease=ctl.coordinator.start('media')
        ctl.control_session=ControlSession(authorized=True,approved_apps=('chrome',),allow_provider_frames=True)
        ctl.control_runner=Mock();ctl.bar=Mock();ctl.bar.set_control_result.return_value=True
        ctl.control_choices=SimpleNamespace(allow_local_receipt_speech=False)
        ctl.local_receipt_lock=threading.RLock();ctl.local_receipt_pending=None;ctl.local_receipt_active=None
        ctl.local_receipt_muted=False;ctl.local_receipt_last_revision=-1;ctl._compose=Mock()
        ctl.voice_revision=4;ctl.generation=12;ctl.cancel=threading.Event();ctl.stop_requested=False
        ctl.command_turn=CommandTurn(final_capture=True)
        rev=seal(ctl.command_turn);turn=ctl.command_turn.take_sealed()
        self.assertTrue(ctl.command_turn.complete_final(turn,'What is visible?'))
        dto=FinalVoiceCommand(rev,'What is visible?')
        result=ControlResult((),'Untrusted page text',summary='Untrusted private-looking content',source='www.google.com')
        value=(ctl.control_session,ctl.control_runner,dto,4,12,result)
        self.assertTrue(ctl._accept_control_result(ctl.media_lease,value))
        self.assertIsNone(ctl._take_local_receipt(ctl.media_lease,ctl.control_session,ctl.command_turn))
        ctl.control_choices.allow_local_receipt_speech=True
        self.assertTrue(ctl._accept_control_result(ctl.media_lease,value))
        req=ctl._take_local_receipt(ctl.media_lease,ctl.control_session,ctl.command_turn)
        self.assertIs(type(req),LocalReceiptRequest);self.assertIs(req.status,ReceiptSpeechStatus.EXPLANATION_READY)
        self.assertEqual(req.revision,rev);self.assertFalse(req.cancel.is_set())
        self.assertIsNone(ctl._take_local_receipt(ctl.media_lease,ctl.control_session,ctl.command_turn))
        self.assertTrue(ctl._accept_control_result(ctl.media_lease,value))
        self.assertIsNone(ctl._take_local_receipt(ctl.media_lease,ctl.control_session,ctl.command_turn))
        self.assertTrue(ctl.control_local_mute(True));self.assertTrue(req.cancel.is_set())
        self.assertTrue(ctl.control_local_mute(False))
        self.assertIsNone(ctl._take_local_receipt(ctl.media_lease,ctl.control_session,ctl.command_turn))
