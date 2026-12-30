"""UI authorization boundary exercised with genuine temporary OS output.

The controller and dialog are test fixtures; no provider, user interaction,
application automation or complete real desktop task is claimed.
"""
import hashlib
import gc
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock
from skydive_assist.workspace_panel import WorkspaceOutputPanel


class WorkspacePanelTests(unittest.TestCase):
    def panel(self, root):
        p = object.__new__(WorkspaceOutputPanel)
        p.closed = False
        p.events = queue.Queue()
        p.root_path = str(Path(root).resolve())
        p.kind = Mock(); p.kind.get.return_value = "text"
        p.relative = Mock(); p.relative.get.return_value = "proof.txt"
        p.body = Mock(); p.body.get.return_value = "Hindi: नमस्ते\nExact text"
        p.review_exact = Mock(return_value=True)
        p.status = Mock()
        p.create_button = Mock()
        c = p.controller = Mock()
        c._busy.return_value = False
        c.hotkey.available = True
        c.generation = 10
        c.voice_revision = 0
        c.cancel = threading.Event()
        c._review_generation.side_effect = lambda:c.generation
        c._review_valid.side_effect = lambda n:n==c.generation and not c.cancel.is_set()
        def start(kind, work, *_args, review_generation):
            if kind != "workspace-output" or not c._review_valid(review_generation):
                return False
            c.generation += 1
            c.kind = kind
            def run():
                try:
                    c.result = work(c.cancel, c.generation)
                except Exception as exc:
                    c.worker_failure = exc
            c.worker = threading.Thread(target=run)
            c.worker.start()
            return True
        c._start.side_effect = start
        return p

    def test_exact_approved_new_utf8_file_real_bytes(self):
        with tempfile.TemporaryDirectory(prefix="aero-output-panel-") as d:
            p = self.panel(d)
            self.assertTrue(p.create())
            p.controller.worker.join(5)
            self.assertFalse(p.controller.worker.is_alive())
            self.assertIs(p.controller.result, True)
            exact = p.body.get.return_value.encode("utf-8")
            self.assertEqual((Path(d)/"proof.txt").read_bytes(), exact)
            gen, kind, receipt = p.events.get_nowait()
            self.assertEqual(kind, "verified")
            self.assertEqual(gen, p.controller.generation)
            self.assertEqual(receipt.sha256, hashlib.sha256(exact).hexdigest())
            review = p.review_exact.call_args.args[0]
            self.assertEqual(review.text, p.body.get.return_value)
            self.assertEqual(review.parts, ("proof.txt",))

    def test_declined_exact_review_never_starts_or_creates(self):
        with tempfile.TemporaryDirectory(prefix="aero-output-decline-") as d:
            p = self.panel(d); p.review_exact.return_value = False
            self.assertFalse(p.create())
            p.controller._start.assert_not_called()
            self.assertFalse((Path(d)/"proof.txt").exists())

    def test_stop_or_new_voice_during_review_never_authorizes(self):
        for reason in ("stop", "voice"):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory(prefix="aero-output-cancel-") as d:
                p = self.panel(d)
                def modal(_review):
                    if reason == "stop":
                        p.controller.generation += 1
                        p.controller.cancel.set()
                    else:
                        p.controller.voice_revision += 1
                    return True
                p.review_exact.side_effect = modal
                self.assertFalse(p.create())
                p.controller._start.assert_not_called()
                self.assertFalse((Path(d)/"proof.txt").exists())

    def test_no_root_no_authority(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.panel(d); p.root_path = None
            self.assertFalse(p.create())
            p.review_exact.assert_not_called()
            p.controller._start.assert_not_called()


@unittest.skipUnless(__import__('sys').platform == 'win32', 'Actual Windows Tk layout test')
class ActualTkWorkspaceLayout(unittest.TestCase):
    def test_output_and_lower_controls_reachable_in_short_window(self):
        import tkinter as tk
        from unittest.mock import patch
        from skydive_assist.agent_panel import AgentPanel
        # Unittest cleanups are LIFO: destroy child and root first, then
        # collect unreachable Tcl/Tk graphs here on their original owner
        # thread. Do not defer finalization until a later workspace worker.
        self.addCleanup(gc.collect)
        root=tk.Tk(); self.addCleanup(root.destroy)
        root.withdraw()
        c=Mock(); c.root=root; c._busy.return_value=False
        c.generation=1; c.cancel=threading.Event(); c.kind=None
        # Actual widgets and geometry, no external app enumeration/input.
        with patch.object(AgentPanel,'refresh',return_value=None):
            agent=AgentPanel(c)
        agent.window.geometry('780x700'); root.update()
        def dispose_agent():
            try:
                agent.close(parent_closing=True)
            finally:
                c.root=None
        self.addCleanup(dispose_agent)
        def inside(widget):
            viewport=agent.content_canvas
            return (widget.winfo_viewable() and viewport.winfo_viewable()
                    and widget.winfo_rooty() >= viewport.winfo_rooty()
                    and widget.winfo_rooty()+widget.winfo_height() <= viewport.winfo_rooty()+viewport.winfo_height())
        agent.content_canvas.yview_moveto(0); root.update()
        self.assertTrue(inside(agent.workspace_button))
        agent.content_canvas.yview_moveto(1); root.update()
        self.assertTrue(inside(agent.draft_button))
        agent.content_canvas.yview_moveto(0); root.update()
        agent.workspace_button.invoke(); root.update()
        output=agent.workspace_panel
        self.assertTrue(output.window.winfo_viewable())
        self.assertIsNone(output.root_path)
        self.assertTrue(output.create_button.instate(['disabled']))
        output.close()
