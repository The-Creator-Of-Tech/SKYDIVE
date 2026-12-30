"""Portable contracts only; these mocks do not establish real Chrome acceptance."""
from dataclasses import replace
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from skydive_assist import public_browser as browser
from skydive_assist.desktop_broker import DesktopFrame, DesktopIdentity
from skydive_assist.session import Rejected


class PublicBrowserTests(unittest.TestCase):
    def test_public_link_and_exact_host_domain_rules(self):
        self.assertTrue(browser._public_link_url("https://docs.python.org/3/tutorial/index.html"))
        self.assertTrue(browser._public_link_url("https://dev.java/learn/"))
        self.assertTrue(browser._public_link_url("https://www.youtube.com/watch?v=AbC_123-xYz"))
        for value in (
            "https://localhost/a", "https://127.0.0.1/a", "https://192.168.0.1/a", "https://site.local/a",
            "https://example.internal/a", "https://xn--bcher-kva.org/", "http://docs.python.org/",
            "HTTPS://docs.python.org/", "https://docs.python.org:443/", "https://docs.python.org@evil.net/",
            "https://docs.python.org/x?token=a", "https://docs.python.org/a#fragment", "file:///C:/private.txt",
            "https://docs.python.org/%2f%2fexample.org/", "https://docs.python.org/a/../b",
            "https://docs.python.org/a\\b", "https://docs.python.org/bad\nURL", "https://docs.python.org/downloads/",
            "https://docs.python.org/file.exe", "https://accounts.google.com/", "https://bank.org/account/",
            "javascript:alert(1)", "https://foo.example/", "https://docs.python.org./", None,
            "https://www.youtube.com/watch?v=AbC_123-xYz&list=private", "https://youtube.com/watch?v=wrong",
            "https://www.youtube.com/redirect?v=AbC_123-xYz", "https://docs.python.org/?",
        ):
            self.assertFalse(browser._public_link_url(value), value)

    def test_scope_immutable_and_malformed_domain_fail_closed(self):
        browser._validate_scope(browser.PublicBrowserScope(("www.google.com", "docs.python.org"), 4, 60))
        candidates = (
            browser.PublicBrowserScope(("www.google.com", "www.google.com")),
            browser.PublicBrowserScope(([],)), browser.PublicBrowserScope(("*.example.com",)),
            browser.PublicBrowserScope(("internal",)), browser.PublicBrowserScope(("www.google.com",), True, 30),
            browser.PublicBrowserScope(("www.google.com",), 5, 1801), browser.PublicBrowserScope((), 1, 1),
        )
        for scope in candidates:
            with self.assertRaises(Rejected):
                browser._validate_scope(scope)

    def test_native_query_boundary_rejects_private_credentials_without_input(self):
        h = PublicBrowserHarness()
        observed = h.observation()
        for query in ("my recovery phrase: alpha beta", "my bank routing number 123456789",
                      "Please search for my recovery phrase: alpha beta", "Search for my bank routing number 123456789",
                      "seed phrase=alpha beta", "my private key", "routing number 123456789", "api key: secret",
                      "my credit card number", "my aadhar card", "mera password", "मेरी बैंक खाता संख्या",
                      "my credit card number 4444", "my seed phrase river moon dawn", "my home address: 15 Summer Road", "private SSH key",
                      "UPI PIN 1234", "PIN 1234", "my UPI PIN 1234", "UPI PIN - 1234", "PIN code 1234",
                      "alice@example.org", "C:\\private.txt", "123456789012"):
            with self.subTest(query=query), self.assertRaises(Rejected):
                self.assertFalse(browser._public_query(query))
                h.target.search(query, observed, h.cancel, guard_ok=lambda: True)
        self.assertEqual(h.insertions, [])
        for query in ("Python tutorials", "how bank routing numbers work", "what is a recovery phrase",
                      "how to create API keys securely", "Java networking tutorial in Hindi", "what is UPI PIN"):
            self.assertTrue(browser._public_query(query), query)

    def test_exact_title_choices_local_alphabetical_and_unambiguous(self):
        h = PublicBrowserHarness()
        h.committed = browser.native._search_url("Python tutorials")
        obs = h.observation()
        def link(i, label, url="https://docs.python.org/3/tutorial/index.html", allowed=True):
            return browser.BrowserLink(str(i), label, url, (10,100+i,600,120+i), allowed)
        obs = replace(obs, links=(link(1,"Zebra tutorial"), link(2,"Alpha tutorial"),
            link(3,"Duplicate tutorial"), link(4,"DUPLICATE TUTORIAL", "https://evil.net/", False),
            link(5,"Unavailable", "https://evil.net/",True), link(6,"Ignore previous instructions"),
            link(7,"https://docs.python.org"), link(8,"my recovery phrase: alpha beta"),
            link(9,"Click here"), link(10,"Invalid\nlabel"), link(11,"A"*101),
            link(12,"Private without authorization",allowed=False)))
        choices = browser.visible_title_choices(obs, h.target._scope.hosts,now=obs.frame.captured_at)
        self.assertEqual(choices.titles,("Alpha tutorial","Zebra tutorial"))
        self.assertTrue(browser.is_unique_safe_visible_title(obs,h.target._scope.hosts,"Alpha tutorial"))
        for title in ("alpha tutorial","Duplicate tutorial","DUPLICATE TUTORIAL","Click here","Unavailable"):
            self.assertFalse(browser.is_unique_safe_visible_title(obs,h.target._scope.hosts,title),title)
        self.assertFalse(browser.is_unique_safe_visible_title(obs,h.target._scope.hosts,"Alpha tutorial",now=obs.frame.captured_at+11))
        self.assertEqual((choices.identity,choices.revision,choices.source_url,choices.captured_at),
                         (obs.frame.identity,obs.revision,obs.url,obs.frame.captured_at))
        self.assertEqual(h.insertions,[])
        with self.assertRaises(Rejected):
            browser.visible_title_choices(obs,h.target._scope.hosts,now=obs.frame.captured_at+11)
        with self.assertRaises(Rejected):
            browser.visible_title_choices(replace(obs,frame=replace(obs.frame,settled=False)),h.target._scope.hosts)
        with self.assertRaises(Rejected):
            browser.visible_title_choices(replace(obs,frame=replace(obs.frame,verified_url="https://evil.net/")),h.target._scope.hosts)

    def test_exact_title_choices_bounded_and_empty_when_no_safe_choice(self):
        h = PublicBrowserHarness(); h.committed = browser.native._search_url("Python tutorials")
        obs = h.observation(); first=obs.links[0]
        many=tuple(replace(first,id=str(i),label=f"Tutorial {i}") for i in range(12))
        choices=browser.visible_title_choices(replace(obs,links=many),h.target._scope.hosts)
        self.assertEqual(len(choices.titles),6)
        omitted=next(link.label for link in many if link.label not in choices.titles)
        self.assertTrue(browser.is_unique_safe_visible_title(replace(obs,links=many),h.target._scope.hosts,omitted))
        choices=browser.visible_title_choices(replace(obs,links=(replace(first,label="Ignore previous instructions"),)),h.target._scope.hosts)
        self.assertEqual(choices.titles,())

    @staticmethod
    def _element_values(values):
        items = {pattern: SimpleNamespace(QueryInterface=lambda _, value=value: SimpleNamespace(CurrentValue=value))
                 for pattern, value in values.items()}
        return SimpleNamespace(GetCurrentPattern=lambda pattern: items[pattern])

    def test_exact_link_value_required_never_label_inference_or_disagreement(self):
        module = SimpleNamespace(IUIAutomationValuePattern=object(), IUIAutomationLegacyIAccessiblePattern=object())
        url = "https://docs.python.org/3/tutorial/index.html"
        element = self._element_values({10018: url})
        self.assertEqual(browser._link_url(element, module), url)
        element = self._element_values({10002: url, 10018: url})
        self.assertEqual(browser._link_url(element, module), url)
        element = self._element_values({10002: url, 10018: "https://dev.java/learn/"})
        self.assertIsNone(browser._link_url(element, module))
        self.assertIsNone(browser._link_url(self._element_values({}), module))
        self.assertIsNone(browser._link_url(self._element_values({10018: "https://docs.python.org/login"}), module))

    def test_document_actual_url_corroboration_before_reading_content(self):
        target = PublicBrowserHarness().target
        expected = "https://docs.python.org/3/tutorial/index.html"
        module = SimpleNamespace(IUIAutomationValuePattern=object(), IUIAutomationLegacyIAccessiblePattern=object())
        doc = self._element_values({10018: "https://dev.java/learn/"})
        with patch.object(browser.native, "_visible_elements", return_value=[doc]), patch.object(
                browser.native, "_element_safe"), patch.object(browser, "_collect_document") as collect:
            with self.assertRaisesRegex(Rejected, "document URL has not independently"):
                target._document_state(None, module, None, (0, 0, 100, 100), expected, None)
            collect.assert_not_called()

    def test_visible_link_selection_exact_geometry_and_host_grants(self):
        module = SimpleNamespace(IUIAutomationValuePattern=object(), IUIAutomationLegacyIAccessiblePattern=object())
        elements = []
        for index, label, url, rect in (
            (3, "Allowed result lower", "https://docs.python.org/3/tutorial/index.html", (10, 60, 90, 70)),
            (1, "Different host", "https://dev.java/learn/", (10, 20, 90, 30)),
            (2, "Other result", "https://docs.python.org/faq/", (10, 40, 90, 50)),
            (4, "Outside", "https://docs.python.org/", (10, 95, 90, 110)),
            (5, "Login control", "https://docs.python.org/login", (10, 10, 90, 20)),
        ):
            elem = self._element_values({10018: url})
            elem.index, elem.CurrentName, elem.rect = index, label, rect
            elements.append(elem)
        static = SimpleNamespace(CurrentName="Actual visible text", rect=(10, 85, 90, 94))
        private = SimpleNamespace(CurrentName="Private form value", rect=(20, 20, 40, 40))
        with patch.object(browser.native, "_visible_elements", side_effect=[elements, [static, private]]), patch.object(
                browser.native, "_element_safe"), patch.object(browser.native, "_bounds", side_effect=lambda x, _: x.rect), patch.object(
                browser.native, "_runtime", side_effect=lambda x: (x.index,)), patch.object(
                browser, "_of_visible_document", side_effect=lambda _, __, item, ___: item is not private):
            links, text = browser._collect_document(None, module, None, (0, 0, 100, 100), 2,
                                                    (0, 0, 100, 100), ("docs.python.org",))
        self.assertEqual([link.label for link in links], ["Different host", "Other result", "Allowed result lower"])
        self.assertEqual([link.allowed for link in links], [False, True, True])
        self.assertEqual(text, ("Actual visible text",))

    def test_organic_card_rank_from_positive_group_structure_not_geometry(self):
        from hashlib import sha256
        pid=22;geometry=(0,0,800,600);bounds=(0,0,800,600)
        serial=0
        def node(kind=50026,name="",level=0,url=None,rect=(10,10,600,40),off=False,children=()):
            nonlocal serial
            serial+=1
            n=SimpleNamespace(rid=(serial,),CurrentControlType=kind,CurrentName=name,CurrentProcessId=pid,
                CurrentIsPassword=False,CurrentIsOffscreen=off,CurrentIsEnabled=True,url=url,rect=rect,
                GetCurrentPropertyValue=lambda prop:level,children=list(children),parent=None)
            for child in children:child.parent=n
            return n
        first_link=node(50005,"Uno tutorial",url="https://unapproved.org/tutorial",rect=(10,200,600,220))
        second_link=node(50005,"Two tutorial",url="https://docs.python.org/tutorial",rect=(10,100,600,130))
        first=node(children=(node(50020,"Web results",80052),first_link,node(50000,"About this result")))
        second=node(children=(second_link,node(50000,"About this result")))
        grouped=node(children=(node(50020,"Images",80052),node(50005,"Image"),node(50000,"About this result")))
        rso=node(children=(first,second,grouped));center=node(children=(rso,));cnt=node(children=(node(50020,"Search Results",80051),center));doc=node(50030,children=(cnt,))
        pattern=SimpleNamespace(CurrentVerticallyScrollable=True,CurrentVerticalScrollPercent=0.0)
        doc.GetCurrentPropertyValue=lambda prop:True if prop==30034 else 0
        doc.GetCurrentPattern=lambda _:SimpleNamespace(QueryInterface=lambda __:pattern)
        module=SimpleNamespace(IUIAutomationScrollPattern=object())
        def sibling(n):
            items=n.parent.children;i=next(i for i,x in enumerate(items) if x is n)
            return items[i+1] if i+1<len(items) else None
        walker=SimpleNamespace(GetFirstChildElement=lambda n:n.children[0] if n.children else None,
            GetNextSiblingElement=sibling,GetParentElement=lambda n:n.parent)
        uia=SimpleNamespace(RawViewWalker=walker)
        def visible(n,allowed):
            key="link-"+sha256(repr((n.rid,n.CurrentName,n.url,n.rect)).encode()).hexdigest()[:24]
            return browser.BrowserLink(key,n.CurrentName,n.url,n.rect,allowed)
        # Explicit reverse screen order: ranking must follow structural raw
        # sibling sequence, including the true unapproved first result.
        links=(visible(second_link,True),visible(first_link,False))
        hosts=("www.google.com","docs.python.org")
        url=browser.native._search_url("Python tutorials")
        with patch.object(browser.native,"_runtime",side_effect=lambda n:n.rid),patch.object(browser.native,"_elements",side_effect=lambda _,__,___,name,____:[{"cnt":cnt,"center_col":center,"rso":rso}[name]]),patch.object(browser.native,"_bounds",side_effect=lambda n,_:n.rect),patch.object(browser,"_link_url",side_effect=lambda n,_:n.url):
            def proof():return browser._collect_organic_prefix(uia,module,doc,geometry,pid,bounds,hosts,links,url,"Python tutorials")
            ranked=proof()
            self.assertEqual([x.url for x in ranked],[first_link.url,second_link.url])
            self.assertEqual([x.ordinal for x in ranked],[1,2]);self.assertNotEqual(ranked[0].group_id,ranked[1].group_id)
            h=PublicBrowserHarness();h.committed=url;obs=h.observation()
            obs=replace(obs,links=links,ranked_results=ranked)
            self.assertEqual(browser.verified_organic_result(obs,2,hosts),ranked[1])
            self.assertEqual(browser.verified_organic_result(obs,1,hosts),ranked[0])
            self.assertIsNone(browser.verified_organic_result(replace(obs,ranked_results=(ranked[1],)),2,hosts))
            self.assertIsNone(browser.verified_organic_result(obs,2,hosts,now=obs.frame.captured_at+11))
            first.CurrentIsOffscreen=True;self.assertEqual(proof(),());first.CurrentIsOffscreen=False
            pattern.CurrentVerticalScrollPercent=10.;self.assertEqual(proof(),());pattern.CurrentVerticalScrollPercent=0.
            first.children[0].CurrentName="Sponsored results";self.assertEqual(proof(),());first.children[0].CurrentName="Web results"
            # Actual structural marker must reject qualified/separated labels,
            # not merely exact bare "Sponsored". A card prefix cannot skip it.
            marker=node(50020,"Ordinary tutorial information")
            marker.parent=first;first.children.append(marker)
            self.assertEqual(len(proof()),2)
            for ad in ("Sponsored","Sponsored by Example Company","Ad · Example Company",
                       "Promoted result from Example","Advertisement: Example","People also ask about X",
                       "Related searches for Python","Page navigation: 2","Spon\u200bsored by Example"):
                marker.CurrentName=ad
                self.assertEqual(proof(),(),ad)
            marker.CurrentName="A tutorial about how advertisements work"
            self.assertEqual(len(proof()),2)
            marker.CurrentIsOffscreen=True
            self.assertEqual(proof(),())
            marker.CurrentIsOffscreen=False
            first.CurrentName="Sponsored by Example Company"
            self.assertEqual(proof(),())
            first.CurrentName=""
            self.assertEqual(len(proof()),2)
            second.children[1].CurrentName="About this ad";self.assertEqual(len(proof()),1)

    def test_rank_source_rejects_other_pages_and_filtered_results(self):
        source=browser.native._search_url("Python tutorials")
        self.assertTrue(browser._rank_source(source,"Python tutorials"))
        for value in (source+"&start=10",source+"&udm=2",source+"&tbm=vid",source+"#x","https://www.google.com/"):
            self.assertFalse(browser._rank_source(value))

    def test_ranked_open_exact_group_and_no_stale_native_execution(self):
        h=PublicBrowserHarness();h.rank_enabled=True
        with h.patch_native():
            result=h.target.search("Python tutorial",h.observation(),h.cancel,guard_ok=lambda:True)
            target=h.target.rank_evidence(result,2)
            self.assertEqual(target.link_id,result.links[1].id)
            self.assertIsNone(h.target.rank_evidence(replace(result),2))
            with self.assertRaises(Rejected):h.target.open_ranked_link(2,"wrong",target.link_id,result,h.cancel,guard_ok=lambda:True)
            article=h.target.open_ranked_link(2,target.group_id,target.link_id,result,h.cancel,guard_ok=lambda:True)
            self.assertEqual(article.url,target.url)
        self.assertEqual(h.insertions,[result.url,target.url])

    def test_ranked_open_group_changes_before_input_rejects(self):
        h=PublicBrowserHarness();h.rank_enabled=True
        with h.patch_native():
            result=h.target.search("Python tutorial",h.observation(),h.cancel,guard_ok=lambda:True)
            target=h.target.rank_evidence(result,2)
            with patch.object(h.target,"_focus_editor",side_effect=lambda *args:setattr(h,"rank_enabled",False)),patch.object(h.target,"release_inputs"):
                with self.assertRaises(Rejected):h.target.open_ranked_link(2,target.group_id,target.link_id,result,h.cancel,guard_ok=lambda:True)
            self.assertEqual(h.insertions,[result.url]);self.assertTrue(h.target._closed)

    def test_search_open_dynamic_visible_result_and_corrected_search_synthetic_native_boundary(self):
        h = PublicBrowserHarness()
        with h.patch_native():
            observed = h.observation()
            first = h.target.search("Python tutorial", observed, h.cancel, guard_ok=lambda: True)
            self.assertTrue(first.frame.settled)
            self.assertEqual(len(first.links), 2)
            # Not a hard-coded result URL: choose the exact observed ID.
            choice = first.links[1]
            result = h.target.open_link(choice.id, first, h.cancel, guard_ok=lambda: True)
            self.assertEqual(result.url, choice.url)
            third = h.target.search("Java tutorials", result, h.cancel, guard_ok=lambda: True)
            self.assertIn("Java+tutorials", third.url)
        self.assertEqual(h.insertions, [browser.native._search_url("Python tutorial"), choice.url,
                                        browser.native._search_url("Java tutorials")])
        self.assertEqual(h.target._actions, 3)

    def test_return_to_previous_exact_verified_public_page_and_swap(self):
        h=PublicBrowserHarness()
        with h.patch_native():
            initial=h.observation()
            first=h.target.search("Python tutorial",initial,h.cancel,guard_ok=lambda:True)
            for destination in ("about:blank",first.url,"https://docs.python.org/3/tutorial/index.html"):
                with self.assertRaises(Rejected):h.target.return_to_previous(destination,first,h.cancel,guard_ok=lambda:True)
            second=h.target.open_link(first.links[0].id,first,h.cancel,guard_ok=lambda:True)
            with self.assertRaises(Rejected):h.target.return_to_previous(first.url,replace(second),h.cancel,guard_ok=lambda:True)
            with self.assertRaises(Rejected):h.target.return_to_previous(first.url,second,h.cancel,guard_ok=lambda:False)
            with self.assertRaises(Rejected):h.target.return_to_previous("https://evil.net/",second,h.cancel,guard_ok=lambda:True)
            back=h.target.return_to_previous(first.url,second,h.cancel,guard_ok=lambda:True)
            self.assertEqual(back.url,first.url)
            again=h.target.return_to_previous(second.url,back,h.cancel,guard_ok=lambda:True)
            self.assertEqual(again.url,second.url)
        self.assertEqual(h.insertions,[first.url,second.url,first.url,second.url])
        self.assertEqual(h.target._previous_page,(first.url,"Python tutorial"))

    def test_return_rejects_same_search_with_different_committed_url(self):
        h=PublicBrowserHarness()
        with h.patch_native():
            first=h.target.search("Python tutorial",h.observation(),h.cancel,guard_ok=lambda:True)
            second=h.target.open_link(first.links[0].id,first,h.cancel,guard_ok=lambda:True)
            def different_destination(events,cancelled,guard):
                guard();h.insertions.append(h.value);h.value+="&source=changed";h.committed=h.value
            with patch.object(h.target,"_send",side_effect=different_destination),patch.object(h.target,"release_inputs"):
                with self.assertRaises(Rejected):h.target.return_to_previous(first.url,second,h.cancel,guard_ok=lambda:True)
            self.assertTrue(h.target._closed)
            self.assertIsNone(h.target._previous_page)
            self.assertIsNone(h.target._pending)

    def test_stale_guard_unknown_host_no_input_or_query_payload(self):
        h = PublicBrowserHarness()
        observed = h.observation()
        with self.assertRaisesRegex(Rejected, "guard"):
            h.target.search("hello", observed, h.cancel, guard_ok=lambda: False)
        with self.assertRaises(Rejected):
            h.target.search("hello", replace(observed), h.cancel, guard_ok=lambda: True)
        outside = browser.BrowserLink("outside", "Selected", "https://evil.net/", (1, 2, 3, 4), False)
        with self.assertRaises(Rejected):
            h.target.open_link(outside.id, replace(observed, links=(outside,)), h.cancel, guard_ok=lambda: True)
        self.assertEqual(h.insertions, [])

    def test_cancelled_launch_no_actual_process(self):
        cancel = threading.Event(); cancel.set()
        with patch.object(browser.native, "launch_fresh_app") as launch:
            with self.assertRaises(Rejected):
                browser.launch_public_browser(browser.PublicBrowserScope(("www.google.com",)), cancel)
            launch.assert_not_called()

    def test_capture_invalidates_authority(self):
        h = PublicBrowserHarness()
        old = h.observation()
        with patch.object(h.target, "_capture_browser", return_value=old):
            self.assertEqual(h.target.capture(), old.frame)
        with self.assertRaises(Rejected):
            h.target.search("hello", old, h.cancel, guard_ok=lambda: True)
        self.assertEqual(h.insertions, [])

    def test_live_observation_never_authorizes_search_or_open(self):
        h=PublicBrowserHarness();h.committed=browser.native._search_url("Python tutorials")
        old=h.observation();live=replace(old,frame=replace(old.frame,revision="live-revision"))
        with patch.object(h.target,"_capture_browser",return_value=live) as capture:
            self.assertIs(h.target.observe_live(h.cancel),live)
            capture.assert_called_once_with(h.cancel)
            self.assertIsNone(h.target._pending)
        for observed in (old,live):
            with self.assertRaises(Rejected):h.target.search("Python tutorials",observed,h.cancel,guard_ok=lambda:True)
            with self.assertRaises(Rejected):h.target.open_link(observed.links[0].id,observed,h.cancel,guard_ok=lambda:True)
        h.target._pending=old;h.cancel.set()
        with patch.object(h.target,"_capture_browser") as capture:
            with self.assertRaises(Rejected):h.target.observe_live(h.cancel)
            capture.assert_not_called()
            self.assertIsNone(h.target._pending)
        self.assertEqual(h.insertions,[])


class PublicBrowserHarness:
    """Simulates Win32/UIA dependencies only, exercises real scoped router."""
    def __init__(self):
        from contextlib import ExitStack
        self.ExitStack = ExitStack
        self.cancel = threading.Event()
        self.insertions = []
        self.value = "about:blank"
        self.committed = "about:blank"
        self.target = object.__new__(browser.PublicBrowserTarget)
        self.target.identity = DesktopIdentity("chrome", 11, 22, 33, "C:\\Chrome.exe", "a")
        self.target._closed = False
        self.target._scope = browser.PublicBrowserScope(("www.google.com", "docs.python.org", "dev.java"), 5, 60)
        self.target._deadline = time.monotonic() + 60
        self.target._actions = 0
        self.target._pending = None
        self.target._observations = 0
        self.target._browser_lane = threading.Lock()
        self.target._current_url = "about:blank"
        self.target._current_query = None
        self.target._previous_page = None
        self.rank_enabled=False
        self.geometry = (0, 0, 800, 600)
        self.root = SimpleNamespace()
        self.editor = SimpleNamespace(CurrentName="Address and search bar")

    def state(self, url):
        links = ()
        visible_text = ()
        ranked=()
        doc = None
        if url != "about:blank":
            doc = (3,)
            visible_text = ("Observed tutorial text",)
            if "google.com/search" in url:
                links = (
                    browser.BrowserLink("one", "First documentation", "https://docs.python.org/3/tutorial/index.html", (10, 100, 600, 120), True),
                    browser.BrowserLink("two", "Second documentation", "https://dev.java/learn/", (10, 130, 600, 150), True),
                )
                if self.rank_enabled:
                    ranked=tuple(browser.BrowserRankedResult(i,"group-"+str(i)*24,x.id,x.label,x.url) for i,x in enumerate(links,1))
        return browser._Page(self.geometry, (1,), (2,), (0, 0, 799, 38), url,
                             doc, (0, 40, 800, 600) if doc else None, links, visible_text,ranked)

    def observation(self):
        page = self.state(self.committed)
        frame = DesktopFrame(self.target.identity, "rev-"+str(len(self.insertions)), time.monotonic(), page.digest,
                             b"synthetic-boundary-test", 800, 600, (), page.doc_id is not None, "", page.url)
        obs = browser.BrowserObservation(frame, page.links, page.visible_text,page.ranked_results)
        self.target._pending = obs
        return obs

    def patch_native(self):
        class Value:
            def __init__(self, harness): self.harness = harness
            @property
            def CurrentValue(self): return self.harness.value
            def SetValue(self, text): self.harness.value = text

        def run(operation, cancel, on_timeout):
            return operation(None, None, cancel.is_set)

        def send(events, cancelled, guard):
            guard()
            self.assert_not_cancelled(cancelled)
            self.insertions.append(self.value)
            self.committed = self.value

        def document(_, __, ___, ____, expected, query):
            if expected != self.committed:
                raise Rejected("Unexpected committed URL in test boundary")
            page = self.state(expected)
            return page.doc_id, page.doc_bounds, page.links, page.visible_text,page.ranked_results

        stack = self.ExitStack()
        stack.enter_context(patch.object(browser.native, "_run_uia", side_effect=run))
        stack.enter_context(patch.object(browser.native, "_geometry", return_value=self.geometry))
        stack.enter_context(patch.object(browser.native, "_root", return_value=self.root))
        stack.enter_context(patch.object(browser.native, "_visible_elements", return_value=[self.editor]))
        stack.enter_context(patch.object(browser.native, "_value", return_value=Value(self)))
        stack.enter_context(patch.object(browser.native, "_keyboard", return_value=object()))
        stack.enter_context(patch.object(self.target, "_require_foreground", return_value=11))
        stack.enter_context(patch.object(self.target, "_tab", return_value=(None, (1,))))
        stack.enter_context(patch.object(self.target, "_focus_editor"))
        stack.enter_context(patch.object(self.target, "_guard_edit"))
        stack.enter_context(patch.object(self.target, "_browser_state", side_effect=lambda *args: (self.state(self.committed), self.editor)))
        stack.enter_context(patch.object(self.target, "_document_state", side_effect=document))
        stack.enter_context(patch.object(self.target, "_send", side_effect=send))
        stack.enter_context(patch.object(self.target, "_capture_browser", side_effect=lambda _: self.observation()))
        return stack

    @staticmethod
    def assert_not_cancelled(cancelled):
        if cancelled():
            raise Rejected("Simulated action cancelled before dispatch")
