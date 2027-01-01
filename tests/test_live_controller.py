"""Controller P0 gates: mocks are transport/UI boundaries, not hardware acceptance."""
import os
import threading
import unittest
from unittest.mock import Mock,patch
from skydive_assist.desktop_app import DesktopController

class LiveControllerTests(unittest.TestCase):
    def controller(self):
        c=object.__new__(DesktopController)
        c.lock=threading.Lock()
        c.generation=1
        c.stop_requested=False
        c.target=None
        c.preview_frame=None
        c._busy=Mock(return_value=False)
        c._show_error=Mock()
        c._choose_live_mode=Mock(return_value=("audio",120))
        c._foreground=Mock()
        c._emit=Mock()
        c._start=Mock()
        def invoke(kind,fn,phase,message,privacy,**kw):
            fn(threading.Event(),1)
            return True
        c._start.side_effect=invoke
        return c

    def test_missing_key_without_target_has_specific_diagnostic_no_media(self):
        c=self.controller()
        with patch.dict(os.environ,{},clear=True),patch("skydive_assist.desktop_app.run_live") as live:
            self.assertFalse(c.live())
        c._choose_live_mode.assert_not_called()
        c._start.assert_not_called()
        live.assert_not_called()
        self.assertIn("LIVE-KEY",c._show_error.call_args.args[0])
        self.assertNotIn("Select a supported app",c._show_error.call_args.args[0])

    def test_audio_only_without_target_never_captures(self):
        c=self.controller()
        with patch.dict(os.environ,{"GEMINI_API_KEY":"unit-test-fake-key"},clear=True),patch("skydive_assist.desktop_app.run_live") as live:
            self.assertTrue(c.live())
        c._choose_live_mode.assert_called_once_with(False)
        c._foreground.assert_not_called()
        self.assertIsNone(live.call_args.args[1])
        self.assertIsNone(live.call_args.kwargs["frame_source"])
        self.assertEqual(live.call_args.kwargs["seconds"],120)
        self.assertIn("Mic only",c._start.call_args.args[4])
        c._show_error.assert_not_called()

    def test_decline_never_starts_audio_worker(self):
        c=self.controller()
        c._choose_live_mode.return_value=None
        with patch.dict(os.environ,{"GEMINI_API_KEY":"unit-test-fake-key"},clear=True),patch("skydive_assist.desktop_app.run_live") as live:
            self.assertFalse(c.live())
        live.assert_not_called()
        c._start.assert_not_called()

    def test_screen_attachment_without_preview_rejected(self):
        c=self.controller()
        c._choose_live_mode.return_value=("screen",120)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"unit-test-fake-key"},clear=True),patch("skydive_assist.desktop_app.run_live") as live:
            self.assertFalse(c.live())
        live.assert_not_called()
        c._start.assert_not_called()
        self.assertIn("LIVE-SCREEN",c._show_error.call_args.args[0])

    def test_audio_only_with_existing_target_never_captures_or_sends_screen(self):
        c=self.controller()
        c.target=Mock()
        c.preview_frame=Mock(identity=c.target.identity)
        with patch.dict(os.environ,{"GEMINI_API_KEY":"unit-test-fake-key"},clear=True),patch("skydive_assist.desktop_app.run_live") as live:
            self.assertTrue(c.live())
        c._choose_live_mode.assert_called_once_with(True)
        c._foreground.assert_not_called()
        c.target.capture.assert_not_called()
        self.assertIsNone(live.call_args.args[1])
        self.assertIsNone(live.call_args.kwargs["frame_source"])

    def test_terminal_live_error_remains_visible_after_actual_worker_cleanup(self):
        import queue
        c=object.__new__(DesktopController)
        c.closing=False
        c.lock=threading.Lock()
        c.generation=4
        c.stop_requested=False
        c.latest=None
        c.cancel=threading.Event()
        c.events=queue.Queue()
        c.kind="live"
        c.phase="connecting"
        c.privacy="Mic only → Gemini"
        c.preview_frame=None
        c.worker=Mock()
        c.worker.is_alive.return_value=True
        c._native_pending=Mock(return_value=False)
        c._busy=lambda:c.worker.is_alive()
        from skydive_assist.audio_meter import AudioMeter
        c.meter=AudioMeter()
        c._terminal_media_status=None
        c._display=Mock()
        c._remember=Mock()
        c.bar=Mock()
        c.root=Mock()
        message="LIVE-AUTH: API authentication failed; check key."
        c.events.put((4,"error",message))
        with patch("skydive_assist.desktop_app.capture_callback_pending",return_value=False):
            c.poll()
            self.assertEqual(c._display.call_args.args[0],"stopping")
            self.assertIn(message,c._display.call_args.args[1])
            self.assertEqual(c._terminal_media_status,("error",message))
            c.worker.is_alive.return_value=False
            c.poll()
        self.assertEqual(c._display.call_args.args,("error",message,"No screen / mic shared"))
        self.assertIsNone(c._terminal_media_status)
        c.bar.show_activity.assert_called()


class NativeSimpleLiveStartTests(unittest.TestCase):
    """Exercise actual Tk dialog buttons and values; no microphone or network."""
    def test_standard_start_and_collapsed_advanced_reset_do_not_share_screen(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest("Native display unavailable: "+str(exc))
        try:
            root.geometry("400x200")
            c=object.__new__(DesktopController)
            c.root=root
            c._dialog_parent=lambda:root
            for select_advanced in (False,True):
                checks=[]
                def widgets(parent):
                    for child in parent.winfo_children():
                        yield child
                        yield from widgets(child)
                def click():
                    dialogs=[w for w in root.winfo_children() if isinstance(w,tk.Toplevel)]
                    if not dialogs:
                        root.after(20,click)
                        return
                    d=dialogs[-1]
                    items=list(widgets(d))
                    radios=[w for w in items if isinstance(w,ttk.Radiobutton)]
                    def button(text):
                        return next(w for w in items if isinstance(w,ttk.Button) and w.cget("text")==text)
                    try:
                        d.update_idletasks()
                        checks.append(not any(w.winfo_ismapped() for w in radios))
                        if select_advanced:
                            button("Advanced").invoke()
                            d.update_idletasks()
                            checks.append(any(w.winfo_ismapped() for w in radios))
                            next(w for w in radios if w.cget("value")=="screen").invoke()
                            button("Hide advanced").invoke()
                            d.update_idletasks()
                            checks.append(not any(w.winfo_ismapped() for w in radios))
                        button("Start (consent)").invoke()
                    except BaseException as exc:
                        checks.append(exc)
                        d.destroy()
                root.after(50,click)
                self.assertEqual(c._choose_live_mode(True,compatibility=True),("audio",120))
                self.assertEqual(checks,[True,True,True] if select_advanced else [True])
        finally:
            root.destroy()
