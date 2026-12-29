"""Portable state/validation tests and genuine Tk control integration."""
import math
import sys
import tkinter as tk
import unittest
from io import BytesIO

from skydive_assist import floating_bar as f


class FloatingStateTests(unittest.TestCase):
    def test_only_real_finite_audio_levels_visible_and_expire(self):
        now = [0.0]
        state = f._BarState(lambda: now[0])
        state.add_level(0.8)
        self.assertEqual(state.levels(), ())
        state.status_update("User permitted live voice", "listening")
        self.assertEqual(state.levels(), ())  # No synthetic listening waveform.
        for invalid in (math.nan, math.inf, -0.1, 1.1, True, "0.2"):
            state.add_level(invalid)
        self.assertEqual(state.levels(), ())
        state.add_level(0.15)
        state.add_level(0.8)
        self.assertEqual(state.levels(), (0.15, 0.8))
        now[0] = 0.7
        self.assertEqual(state.levels(), ())
        state.add_level(0.2)
        state.status_update("Actually sending request", "thinking")
        self.assertEqual(state.levels(), ())
        state.status_update("Reply audio", "speaking")
        self.assertEqual(state.levels(), ())

    def test_elapsed_is_real_and_resets_only_when_phase_changes(self):
        now = [12.0]
        state = f._BarState(lambda: now[0])
        self.assertEqual(state.elapsed(), "")
        state.status_update("Connecting", "connecting")
        now[0] = 17.8
        state.status_update("Still connecting", "connecting")
        self.assertEqual(state.elapsed(), "0:05")
        state.status_update("Voice ready", "listening")
        self.assertEqual(state.elapsed(), "0:00")
        state.status_update("Stopped", "stopped")
        self.assertEqual(state.elapsed(), "")
        with self.assertRaises(ValueError):
            state.status_update("No simulated state", "fake")

    def test_history_is_bounded_and_does_not_create_entries(self):
        values = [str(i) for i in range(40)] + [("User", "actual entry"), None]
        lines = f._history_lines(values)
        self.assertEqual(len(lines), f.MAX_HISTORY)
        self.assertEqual(lines[-1], "User: actual entry")
        self.assertEqual(f._history_lines(None), ())
        self.assertEqual(f._history_lines("not entries"), ())
        self.assertLessEqual(len(f._history_lines(["x"*4000])[0]), f.MAX_HISTORY_LINE)

    def test_exact_review_rejects_truncation_and_control_characters(self):
        exact = "Replace note with:\nExample\tcontent"
        self.assertEqual(f._proposal_text(exact), exact)
        for malformed in (None, "", " ", "text\x1b", "x"*(f.MAX_PROPOSAL+1)):
            self.assertIsNone(f._proposal_text(malformed))

    def test_drag_clamped_to_screen(self):
        self.assertEqual(f._position(-20, -50, 680, 120, 1280, 720), (0, 0))
        self.assertEqual(f._position(2000, 1000, 680, 120, 1280, 720), (600, 600))
        self.assertEqual(f._position(150, 20, 680, 120, 1280, 720), (150, 20))


@unittest.skipUnless(sys.platform == "win32", "Native Tk window tested on hosted Windows")
class NativeFloatingTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.events = []

        def callback(name):
            def call(*args):
                self.events.append((name, args))
            return call

        self.bar = f.FloatingBar(
            self.root, callback("submit"), callback("mic"), callback("stop"),
            callback("settings"), callback("restore"), callback("capture"),
            callback("live"), on_approve=callback("approve"),
            on_reject=callback("reject"), on_select=callback("select"),
            on_guide=callback("guide"))
        self.addCleanup(self.clean_bar)
        self.bar.show()
        self.root.update()

    def clean_bar(self):
        if not self.bar._closed:
            self.bar.set_status("Stopped", "stopped")
            self.bar.close()

    def test_real_top_level_controls_delegate_only_requested_actions(self):
        self.assertTrue(self.bar.visible)
        self.assertEqual(str(self.bar.window.attributes("-topmost")), "1")
        self.assertTrue(self.bar.window.overrideredirect())
        self.assertEqual(self.events, [])
        self.bar.set_input("Count once")
        self.bar.submit_button.invoke()
        self.assertEqual(self.events, [("submit", ("Count once",))])
        for name in ("select", "capture", "mic", "live", "settings", "stop", "restore"):
            self.bar._buttons[name].invoke()
        self.root.update()
        self.assertFalse(self.bar.visible)
        self.assertEqual([name for name, _ in self.events],
                         ["submit", "select", "capture", "mic", "live", "settings",
                          "stop", "restore"])

    def test_exact_approval_and_real_preview(self):
        from PIL import Image
        out = BytesIO()
        Image.new("RGB", (100, 60), "orange").save(out, format="PNG")
        self.bar.set_preview(out.getvalue())
        self.root.update()
        self.assertIsNotNone(self.bar._preview)
        self.assertTrue(self.bar._expanded)
        self.assertEqual(self.bar._tab, "review")
        self.bar.collapse()
        self.bar.set_preview(out.getvalue())
        self.assertFalse(self.bar._expanded)
        exact = "Replace note with:\n" + "line\n"*80
        self.bar.set_proposal(exact)
        self.assertEqual(self.bar.proposal_text.get("1.0", "end-1c"), exact)
        self.assertEqual(str(self.bar.approve_button.cget("state")), "normal")
        self.bar.approve_button.invoke()
        self.bar.approve_button.invoke()
        self.assertEqual(self.events, [("approve", ())])
        self.bar.set_proposal("x" * (f.MAX_PROPOSAL + 1))
        self.assertEqual(str(self.bar.approve_button.cget("state")), "disabled")
        self.bar.reject_button.invoke()
        self.assertEqual(self.events[-1], ("reject", ()))
        self.bar.set_preview(None)
        self.assertIsNone(self.bar._preview)

    def test_hide_active_voice_requests_stop_but_keeps_indicator_until_ack(self):
        self.bar.set_status("Actual live session", "listening")
        self.bar.set_privacy("Mic active: approved app")
        self.bar.set_audio_level(0.5)
        self.assertEqual(self.bar._state.levels(), (0.5,))
        self.bar.hide()
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events, [("stop", ())])
        self.bar.hide()
        self.assertEqual(len(self.events), 1)
        self.bar.set_status("Actual cleanup pending", "stopping")
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.bar.set_status("Stopped", "stopped")
        self.root.update()
        self.assertFalse(self.bar.visible)
        self.assertEqual(self.bar._state.levels(), ())
        self.assertEqual(self.events, [("stop", ()), ("restore", ())])

    def test_guide_requires_actual_pending_point_and_is_one_click(self):
        self.bar.guide_button.invoke()
        self.assertEqual(self.events, [])
        self.bar.set_guide_available(True)
        self.bar.guide_button.invoke()
        self.bar.guide_button.invoke()
        self.assertEqual(self.events, [("guide", ())])
        self.bar.set_guide_available(True)
        self.bar.set_status("Busy", "capturing")
        self.bar.guide_button.invoke()
        self.assertEqual(self.events, [("guide", ())])
        self.bar.set_guide_available(False)

    def test_close_active_does_not_hide_until_terminal(self):
        self.bar.set_status("Actual request", "thinking")
        self.bar.close()
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events, [("stop", ())])
        self.bar.set_status("Stopped", "stopped")
        self.assertTrue(self.bar._closed)
        self.assertFalse(self.bar.visible)


if __name__ == "__main__":
    unittest.main()

class ConcurrentMeterTests(unittest.TestCase):
    def test_real_media_samples_while_actual_action_phase(self):
        now=[0.]
        state=f._BarState(lambda:now[0])
        state.status_update("Applying native task","acting")
        state.add_level(.7)
        self.assertEqual(state.levels(),())
        state.set_media_phase("listening")
        state.add_level(.3)
        self.assertEqual(state.levels(),(.3,))
        state.status_update("Checking native result","thinking")
        self.assertEqual(state.levels(),(.3,))
        now[0]=1.
        self.assertEqual(state.levels(),())
        state.set_media_phase(None)
        state.add_level(.9)
        self.assertEqual(state.levels(),())
