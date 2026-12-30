"""Synthetic backend contract checks; actual Windows filesystem evidence separate."""
from hashlib import sha256
import threading
import unittest
from unittest.mock import Mock,patch

from skydive_assist import direct_summary_output as output
from skydive_assist.session import Rejected
from skydive_assist.workspace_output import WorkspaceEvidence


ROOT=r"C:\Users\Fixture\Selected"
TEXT="Verified summary: शिक्षा\n"


class DirectSummaryOutputTests(unittest.TestCase):
    def setUp(self):
        self.backend=Mock(root_path=ROOT,_chain=[(123,(7,42),ROOT)])
        self.backend.check.return_value=True
        self.backend.create_text.side_effect=lambda parts,text,**kw:WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        self.factory=patch.object(output,"WorkspaceRoot",return_value=self.backend)
        self.open=self.factory.start();self.addCleanup(self.factory.stop)
        self.cancel=threading.Event()

    def make(self):return output.DirectSummaryOutput(ROOT,confirmed=True)

    def test_explicit_arm_pins_exact_root_and_opaque_identity(self):
        with self.assertRaises(Rejected):output.DirectSummaryOutput(ROOT)
        self.open.assert_not_called()
        target=self.make();self.open.assert_called_once_with(ROOT)
        self.assertEqual(target.root,ROOT);self.assertTrue(target.check())
        self.assertRegex(target.identity_key,r"^workspace-[0-9a-f]{32}$")
        self.assertNotIn(ROOT,target.identity_key)
        self.backend._chain=[(123,(7,99),ROOT)]
        with self.assertRaises(Rejected):target.check()
        target.close();target.close();self.backend.close.assert_called_once_with()

    def test_exact_new_leaf_actual_evidence_contract_one_use(self):
        target=self.make()
        evidence=target.create("Learning notes.txt",TEXT,self.cancel,guard_ok=lambda:True)
        self.assertEqual(evidence,WorkspaceEvidence(("Learning notes.txt",),"text",len(TEXT.encode()),sha256(TEXT.encode()).hexdigest()))
        args,kwargs=self.backend.create_text.call_args
        self.assertEqual(args,(("Learning notes.txt",),TEXT))
        self.assertTrue(callable(kwargs["cancelled"]))
        self.backend.close.assert_called_once_with()
        with self.assertRaises(Rejected):target.create("Another.txt",TEXT,self.cancel,guard_ok=lambda:True)
        self.backend.create_text.assert_called_once()

    def test_unsafe_leaf_or_empty_summary_never_reaches_backend(self):
        for name,text in (("../escape.txt",TEXT),(r"folder\nested.txt",TEXT),
                          ("CON .txt",TEXT),("file.txt:stream",TEXT),("file.exe",TEXT),("file.txt","")):
            target=self.make()
            with self.assertRaises(Rejected):target.create(name,text,self.cancel,guard_ok=lambda:True)
        self.backend.create_text.assert_not_called()

    def test_cancel_or_guard_denial_before_create_has_no_dispatch(self):
        target=self.make();self.cancel.set()
        with self.assertRaisesRegex(Rejected,"before native creation"):target.create("Notes.txt",TEXT,self.cancel,guard_ok=lambda:True)
        self.cancel.clear();target=self.make()
        with self.assertRaisesRegex(Rejected,"before native creation"):target.create("Notes.txt",TEXT,self.cancel,guard_ok=lambda:False)
        self.backend.create_text.assert_not_called()

    def test_wrong_native_evidence_or_cancel_after_dispatch_uncertain(self):
        target=self.make();self.backend.create_text.return_value=WorkspaceEvidence(("Wrong.txt",),"text",1,"0"*64)
        self.backend.create_text.side_effect=lambda *a,**k:self.backend.create_text.return_value
        with self.assertRaisesRegex(Rejected,"may have been created"):target.create("Notes.txt",TEXT,self.cancel,guard_ok=lambda:True)
        def cancel_native(parts,text,*,cancelled):
            self.cancel.set();self.assertTrue(cancelled())
            return WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        self.backend.create_text.side_effect=cancel_native;target=self.make()
        with self.assertRaisesRegex(Rejected,"may have been created"):target.create("Notes.txt",TEXT,self.cancel,guard_ok=lambda:True)

    def test_close_while_writer_active_revokes_without_closing_under_worker(self):
        entered=threading.Event();release=threading.Event();results=[]
        target=self.make()
        def native(parts,text,*,cancelled):
            entered.set();release.wait(1)
            self.assertTrue(cancelled())
            return WorkspaceEvidence(parts,"text",len(text.encode()),sha256(text.encode()).hexdigest())
        self.backend.create_text.side_effect=native
        def run():
            try:target.create("Notes.txt",TEXT,self.cancel,guard_ok=lambda:True)
            except Rejected as exc:results.append(str(exc))
        worker=threading.Thread(target=run)
        try:
            worker.start();self.assertTrue(entered.wait(1));target.close()
            self.backend.close.assert_not_called()
        finally:release.set();worker.join(1)
        self.assertFalse(worker.is_alive());self.assertEqual(len(results),1)
        self.assertIn("may have been created",results[0]);self.backend.close.assert_called_once_with()


if __name__=="__main__":unittest.main()
