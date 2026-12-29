"""Real native integration, no simulated pixels or input."""
import sys
import unittest
import io
from PIL import Image
from skydive_assist.session import Session, Action, Rejected
from skydive_assist.win32 import WorkspaceTarget, set_dpi_awareness

@unittest.skipUnless(sys.platform=="win32","Requires a Windows native graphical session")
class NativeTests(unittest.TestCase):
    def setUp(self):
        set_dpi_awareness()
        self.target=WorkspaceTarget()
        self.addCleanup(self.target.close)
        self.session=Session()
        self.session.select(self.target)
    def apply(self,action):
        frame,r,g=self.session.capture()
        self.session.approve(self.session.propose(action,r,g).token)
        return frame
    def test_native_capture_note_and_counter(self):
        before=self.target.capture()
        image=Image.open(io.BytesIO(before.png))
        self.assertEqual(image.size,(before.width,before.height))
        self.assertLess(len(before.png),4_000_000)
        self.assertEqual(self.target.state(),{"note":"","count":0})
        self.apply(Action("type","note","Native test\nSecond line"))
        self.assertEqual(self.target.state()["note"],"Native test\nSecond line")
        self.assertNotEqual(self.target.capture().digest,before.digest)
        self.apply(Action("click","count"))
        self.assertEqual(self.target.state()["count"],1)
        self.apply(Action("click","count"))
        self.assertEqual(self.target.state()["count"],2)
        self.apply(Action("click","reset"))
        self.assertEqual(self.target.state()["count"],0)
    def test_reject_and_pause_no_effect(self):
        _,r,g=self.session.capture()
        first=self.session.propose(Action("click","count"),r,g)
        self.session.reject()
        with self.assertRaises(Rejected): self.session.approve(first.token)
        self.assertEqual(self.target.state()["count"],0)
        _,r,g=self.session.capture()
        p=self.session.propose(Action("click","count"),r,g)
        self.session.pause()
        with self.assertRaises(Rejected): self.session.approve(p.token)
        self.assertEqual(self.target.state()["count"],0)
    def test_closed_target_fails(self):
        _,r,g=self.session.capture()
        p=self.session.propose(Action("click","count"),r,g)
        self.target.close()
        with self.assertRaises(Rejected): self.session.approve(p.token)

    def test_real_console_approval_flow(self):
        import tkinter as tk
        from skydive_assist.legacy_console import Console
        root = tk.Tk()
        console = Console(root)
        try:
            root.update()
            console.select()
            console.capture()
            self.assertIsNotNone(console.frame)
            console.prompt.set("type Console test")
            console.request()
            self.assertIsNotNone(console.proposal)
            self.assertEqual(console.target.state()["note"], "")
            console.approve_button.invoke()
            self.assertEqual(console.target.state()["note"], "Console test")
            self.assertIsNone(console.proposal)
            console.stop()
            self.assertIn("Stopped", console.status.get())
        finally:
            console.close()


    def test_user_selected_document_import_and_export(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from skydive_assist.notes import load_note, save_note
        with TemporaryDirectory() as directory:
            src=Path(directory)/"source.txt"
            dst=Path(directory)/"export.txt"
            src.write_text("One\nTwo",encoding="utf-8")
            self.session.pause()
            self.target.import_note_by_user(load_note(src))
            self.assertEqual(self.target.state()["note"],"One\nTwo")
            save_note(dst,self.target.state()["note"])
            self.assertEqual(dst.read_text(encoding="utf-8"),"One\nTwo")
