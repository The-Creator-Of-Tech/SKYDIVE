"""Independent local evidence projection tests (real PNG, synthetic native DTO)."""
from dataclasses import replace
from io import BytesIO
import base64
import json
import unittest

from PIL import Image
from skydive_assist.desktop_broker import DesktopIdentity, DesktopFrame, DesktopAffordance
from skydive_assist.public_browser import BrowserObservation, BrowserLink
from skydive_assist.control_screen import prepare_control_screen
from skydive_assist.session import Rejected


class ControlScreenTests(unittest.TestCase):
    def setUp(self):
        image = BytesIO()
        Image.new("RGB",(400,220),"navy").save(image,format="PNG")
        self.now = [100.0]
        self.active = [True]
        self.identity=DesktopIdentity("chrome",101,3,123,r"C:\Program Files\Chrome\chrome.exe","scope-test")
        url = "https://www.google.com/search?q=learn+python"
        self.frame=DesktopFrame(self.identity,"revision-1",99.8,"digest-local",image.getvalue(),400,220,(
            DesktopAffordance("chrome_address",(0,0,400,32),url),
            DesktopAffordance("chrome_results",(0,33,400,220))),True,"",url)
        self.link=BrowserLink("link-"+"a"*24,"Python docs https://docs.python.org/reference",
                              "https://docs.python.org/reference",(20,40,340,65),True)
        self.outside=BrowserLink("link-"+"b"*24,"Outside label",
                                 "https://learn.example.net/python",(20,90,120,120),False)
        self.obs=BrowserObservation(self.frame,(self.link,self.outside),
                                    ("Python का tutorial", "Reference https://docs.python.org/reference"))
        self.hosts=("www.google.com","docs.python.org")

    def prepare(self, observation=None, **updates):
        kwargs=dict(identity=self.identity,approved_hosts=self.hosts,
                    allow_provider_frames=True,guard_ok=lambda:self.active[0],
                    clock=lambda:self.now[0])
        kwargs.update(updates)
        return prepare_control_screen(observation or self.obs, **kwargs)

    def test_exact_fresh_png_and_bounded_visible_public_projection(self):
        payload=self.prepare()
        self.assertEqual(base64.b64decode(payload.image_b64),self.frame.png)
        metadata=payload.context
        self.assertEqual(metadata["source"],"current_public_chrome_visible_only_untrusted")
        self.assertEqual(metadata["host"],"www.google.com")
        self.assertEqual(metadata["dimensions"],[400,220])
        self.assertEqual(metadata["visible_text"][0],"Python का tutorial")
        self.assertEqual(metadata["links"],[{"id":self.link.id,
                                             "label":"Python docs [visible URL omitted]",
                                             "host":"docs.python.org"}])
        self.assertEqual(metadata["outside_approved_link_count"],1)
        serialized=json.dumps(metadata,ensure_ascii=False)
        for value in (self.frame.verified_url,self.link.url,self.outside.url,
                      self.identity.executable,self.identity.nonce,self.frame.state_digest,
                      self.outside.label):
            self.assertNotIn(value,serialized)
        metadata["links"].clear()
        self.assertEqual(len(payload.context["links"]),1)
        self.assertTrue(payload.check_delivery(lambda:True,clock=lambda:self.now[0]))

    def test_scope_guard_before_after_and_immediately_before_delivery(self):
        for result in (False,None,1):
            with self.subTest(result=result),self.assertRaises(Rejected):
                self.prepare(guard_ok=lambda:result)
        for consent in (False,None,1):
            with self.subTest(consent=consent),self.assertRaises(Rejected):
                self.prepare(allow_provider_frames=consent)
        calls=[0]
        def revoke_during_preparation():
            calls[0]+=1
            return calls[0]<2
        with self.assertRaises(Rejected):
            self.prepare(guard_ok=revoke_during_preparation)
        payload=self.prepare()
        self.active[0]=False
        with self.assertRaises(Rejected):
            payload.check_delivery(lambda:self.active[0],clock=lambda:self.now[0])

    def test_stale_future_identity_or_bad_png_rejected(self):
        for bad in (replace(self.frame,captured_at=80.0),replace(self.frame,captured_at=101.0),
                    replace(self.frame,identity=replace(self.identity,hwnd=7)),
                    replace(self.frame,png=b"fake"),replace(self.frame,width=401)):
            with self.subTest(frame=bad.state_digest),self.assertRaises(Rejected):
                self.prepare(replace(self.obs,frame=bad))
        payload=self.prepare()
        self.now[0]=111
        with self.assertRaises(Rejected):
            payload.check_delivery(lambda:True,clock=lambda:self.now[0])

    def test_hidden_saved_or_unapproved_current_page_data_not_projected(self):
        for changes in ({"saved_path":r"C:\private.txt"},{"saved_sha256":"secret"},{"verified_text":"secret"},
                        {"verified_url":"https://bank.mycompany.com/login"},
                        {"verified_url":"https://docs.python.org/account"},
                        {"verified_url":"https://docs.python.org/?token=secret"},
                        {"settled":False}):
            with self.subTest(changes=changes),self.assertRaises(Rejected):
                self.prepare(replace(self.obs,frame=replace(self.frame,**changes)))

    def test_link_ambiguity_scope_disagreement_and_bounds_rejected(self):
        for links in ((self.link,self.link),
                      (replace(self.link,allowed=False),),
                      (replace(self.outside,allowed=True),),
                      (replace(self.link,bounds=(1,0,10,15)),),
                      (replace(self.link,url="https://docs.python.org/login"),),
                      (replace(self.link,id="secret/raw"),),
                      (replace(self.link,label="bad\x00"),)):
            with self.subTest(link_count=len(links)),self.assertRaises(Rejected):
                self.prepare(replace(self.obs,links=links))

    def test_text_limits_and_invalid_control_characters(self):
        for values in (("x"*501,),("unsafe\x00",),tuple("a"*500 for _ in range(17)),
                       tuple("a" for _ in range(1025))):
            with self.subTest(count=len(values)),self.assertRaises(Rejected):
                self.prepare(replace(self.obs,visible_text=values))

    def test_verified_blank_is_available_for_first_search_not_fake_text(self):
        blank=replace(self.frame,verified_url="about:blank",settled=False,
                      affordances=(DesktopAffordance("chrome_address",(0,0,400,32),"about:blank"),))
        payload=self.prepare(BrowserObservation(blank))
        self.assertIsNone(payload.context["host"])
        self.assertEqual(payload.context["links"],[])
        self.assertEqual(payload.context["visible_text"],[])
        with self.assertRaises(Rejected):
            self.prepare(BrowserObservation(blank,visible_text=("private?",)))
