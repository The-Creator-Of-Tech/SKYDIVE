import unittest
from skydive_assist.session import Action, Frame, Session, Rejected, RequestEpoch, parse_direct

class ControlledDouble:
    """Test double only. Native behavior is verified separately on Windows."""
    def __init__(self):
        self.id="test"
        self.contents=b"frame"
        self.actions=[]
        self.fail=False
        self.semantic=""
    def capture(self):
        if self.fail:
            raise Rejected("capture failed")
        return Frame(self.id,self.contents,10,10,("note","count","reset"),state_digest=self.semantic)
    def execute(self, action, observed):
        self.actions.append(action)
        self.contents+=b"changed"
    def close(self):
        pass

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.target=ControlledDouble()
        self.now=1
        self.session=Session(clock=lambda:self.now)
        self.session.select(self.target)
    def proposal(self, action=Action("click","count")):
        _,revision,generation=self.session.capture()
        return self.session.propose(action,revision,generation)
    def test_execute_only_after_approval(self):
        p=self.proposal()
        self.assertEqual(self.target.actions,[])
        self.session.approve(p.token)
        self.assertEqual(self.target.actions,[Action("click","count")])
    def test_no_approval_replay(self):
        p=self.proposal()
        self.session.approve(p.token)
        with self.assertRaises(Rejected):
            self.session.approve(p.token)
        self.assertEqual(len(self.target.actions),1)
    def test_bad_token(self):
        p=self.proposal()
        with self.assertRaises(Rejected): self.session.approve("lost")
        with self.assertRaises(Rejected): self.session.approve(p.token)
        self.assertEqual(self.target.actions,[])
    def test_pause_revokes_all(self):
        p=self.proposal()
        self.session.pause()
        with self.assertRaises(Rejected): self.session.approve(p.token)
        with self.assertRaises(Rejected): self.session.capture()
        self.session.resume()
        self.assertNotEqual(self.session.generation,p.generation)
        self.assertEqual(self.target.actions,[])
    def test_stop_and_late_result(self):
        _,r,g=self.session.capture()
        self.session.stop()
        with self.assertRaises(Rejected): self.session.propose(Action("click","count"),r,g)
        with self.assertRaises(Rejected): self.session.resume()
    def test_stale_revision(self):
        _,r,g=self.session.capture()
        self.session.capture()
        with self.assertRaises(Rejected): self.session.propose(Action("click","count"),r,g)
    def test_expired_approval(self):
        p=self.proposal()
        self.now=22
        with self.assertRaises(Rejected): self.session.approve(p.token)
    def test_changed_pixels(self):
        p=self.proposal()
        self.target.contents=b"manual change"
        with self.assertRaises(Rejected): self.session.approve(p.token)
        self.assertEqual(self.target.actions,[])
    def test_known_complete_native_state_tolerates_caret_paint(self):
        self.target.semantic="same documented native content"
        pending=self.proposal()
        self.target.contents=b"caret paint only"
        self.session.approve(pending.token)
        self.assertEqual(self.target.actions,[Action("click","count")])
    def test_known_complete_native_state_change_rejects_even_with_same_pixels(self):
        self.target.semantic="before"
        pending=self.proposal()
        self.target.semantic="changed offscreen note"
        with self.assertRaises(Rejected):
            self.session.approve(pending.token)
        self.assertEqual(self.target.actions,[])
    def test_changed_target(self):
        p=self.proposal()
        self.target.id="replaced"
        with self.assertRaises(Rejected): self.session.approve(p.token)
    def test_new_selection_invalidates(self):
        p=self.proposal()
        self.session.select(ControlledDouble())
        with self.assertRaises(Rejected): self.session.approve(p.token)
    def test_reject(self):
        p=self.proposal()
        self.session.reject()
        with self.assertRaises(Rejected): self.session.approve(p.token)
    def test_failed_capture_invalidates_prior_revision(self):
        _,r,g=self.session.capture()
        self.target.fail=True
        with self.assertRaises(Rejected): self.session.capture()
        with self.assertRaises(Rejected): self.session.propose(Action("click","count"),r,g)
    def test_invalid_action_fields(self):
        for action in (Action("shell","count"),Action("click","other"),Action("click","note"),
                       Action("click","count","x"),Action("type","note",""),
                       Action("type","note","a"*8001),Action("type","note","hello\x1b"),
                       Action("type","note","x\t"),Action("type",[],"x")):
            with self.subTest(action=action),self.assertRaises(Rejected):
                action.validate()
    def test_multiline_document_action_is_text_not_keystrokes(self):
        action=Action("type","note","Line one\nLine two")
        action.validate()
        p=self.proposal(action)
        self.session.approve(p.token)
        self.assertEqual(self.target.actions,[action])
    def test_state_digest_detects_offscreen_edit(self):
        a=Frame("test",b"same",10,10,("note",),state_digest="original")
        b=Frame("test",b"same",10,10,("note",),state_digest="changed")
        self.assertNotEqual(a.digest,b.digest)
        self.assertNotEqual(a.approval_digest,b.approval_digest)
    def test_input_unicode(self):
        action=parse_direct("type नमस्ते")
        self.assertEqual(action,Action("type","note","नमस्ते"))
    def test_offline_does_not_invent(self):
        with self.assertRaises(Rejected): parse_direct("open settings then delete something")
    def test_type_review(self):
        p=self.proposal(Action("type","note","Practice"))
        self.assertEqual(p.action.text,"Practice")
        self.session.approve(p.token)
        self.assertEqual(self.target.actions,[p.action])
    def test_capture_layout_bound_to_digest(self):
        a=Frame("test",b"same",10,10,("note",),(("note",(0,0,2,2)),))
        b=Frame("test",b"same",10,10,("note",),(("note",(0,0,3,3)),))
        self.assertNotEqual(a.digest,b.digest)
    def test_direct_clicks(self):
        self.assertEqual(parse_direct("Click Count button"),Action("click","count"))
        self.assertEqual(parse_direct("press reset"),Action("click","reset"))


class RequestEpochTests(unittest.TestCase):
    def test_new_request_rejects_old_queued_result_same_frame(self):
        epoch = RequestEpoch()
        previous = epoch.invalidate()
        newer = epoch.invalidate()
        self.assertFalse(epoch.accepts(previous))
        self.assertTrue(epoch.accepts(newer))
    def test_reject_and_offline_redirection_invalidate_worker(self):
        epoch = RequestEpoch()
        old = epoch.invalidate()
        epoch.invalidate()
        self.assertFalse(epoch.accepts(old))
