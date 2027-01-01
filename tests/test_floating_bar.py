"""Portable state/validation tests and genuine Tk control integration."""
import math
import sys
import tkinter as tk
import unittest
from io import BytesIO

from skydive_assist import floating_bar as f


class FloatingStateTests(unittest.TestCase):
    def test_default_floating_palette_is_neutral_and_warning_colors_distinct(self):
        for name in ("SHELL","FIELD","EDGE","TEXT","MUTED","TEAL","BLUE"):
            color=getattr(f,name)
            channels=tuple(int(color[i:i+2],16) for i in (1,3,5))
            self.assertEqual(len(set(channels)),1,name)
        self.assertNotEqual(f.AMBER,f.TEXT)
        self.assertNotEqual(f.RED,f.TEXT)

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

    def test_actual_meter_stamp_deduplicates_ui_polls_and_expires_from_capture_time(self):
        from skydive_assist.audio_meter import AudioMeter
        import struct
        now=[0.]
        clock=lambda:now[0]
        meter=AudioMeter(clock)
        state=f._BarState(clock)
        state.status_update("Applying","acting")
        state.set_media_phase("listening")
        meter.observe("mic",struct.pack("<h",8192))
        _,level,sample=meter.reading_sample()
        self.assertTrue(state.add_level(level,sample))
        now[0]=.1
        for _ in range(8):
            self.assertFalse(state.add_level(level,sample))
        self.assertEqual(state.levels(),(.25,))
        meter.observe("mic",struct.pack("<h",8192))
        _,level,sample=meter.reading_sample()
        self.assertTrue(state.add_level(level,sample))
        self.assertEqual(state.levels(),(.25,.25))
        now[0]=.65
        self.assertEqual(state.levels(),(.25,))
        now[0]=.71
        self.assertEqual(state.levels(),())

    def test_wave_geometry_centered_real_measurements_only(self):
        self.assertEqual(f._wave_columns(()),())
        self.assertEqual(f._wave_columns((.25,))[0][0],f.METER_WIDTH/2)
        points=f._wave_columns((.0,.25,1.),True)
        self.assertEqual(tuple(x for x,_ in points),(16.,20.,24.))
        self.assertEqual(tuple(h for _,h in points),tuple(f._meter_half_height(v) for v in (.0,.25,1.)))
        self.assertEqual(len(f._wave_columns((.5,)*20)),f.METER_BARS)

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

    def test_privacy_critical_flags_precede_long_provider_caption(self):
        class Label:
            def configure(self, **kw):
                self.kw = kw

        bar = f.FloatingBar.__new__(f.FloatingBar)
        bar._state = f._BarState(lambda: 100.0)
        bar._state.privacy = "Long provider caption " * 8
        bar._state.live_scoped_frames = True
        bar._state.followup_reply_deadline = 109.0
        bar.privacy_label = Label()
        bar._render_privacy()
        self.assertTrue(bar.privacy_label.kw["text"].startswith("Frames • Reply 9s • "))
        self.assertEqual(bar.privacy_label.kw["fg"], f.AMBER)
        bar._state.live_scoped_frames = False
        bar._state.followup_reply_deadline = None
        bar._render_privacy()
        self.assertEqual(bar.privacy_label.kw["text"], bar._state.privacy)
        self.assertEqual(bar.privacy_label.kw["fg"], f.MUTED)

    def test_exact_review_rejects_truncation_and_control_characters(self):
        exact = "Replace note with:\nExample\tcontent"
        self.assertEqual(f._proposal_text(exact), exact)
        for malformed in (None, "", " ", "text\x1b", "x"*(f.MAX_PROPOSAL+1)):
            self.assertIsNone(f._proposal_text(malformed))

    def test_control_result_preserves_long_explanation_and_order_without_urls(self):
        explanation = "Visible tutorial details. " * 30 + "\nहिन्दी notes for user."
        value=f._control_result_text(explanation, "docs.python.org",
            ("First tutorial", "Second tutorial https://docs.python.org/private", "तीसरा"))
        self.assertIn(explanation,value)
        self.assertIn("Source: docs.python.org",value)
        self.assertIn("• First tutorial\n• Second tutorial [address omitted]\n• तीसरा",value)
        self.assertNotIn("/private",value)
        self.assertIn("not buttons",value)
        self.assertIn("Unranked list",value)
        self.assertIn("Not proof of an action or a spoken reply",value)

    def test_control_result_rejects_unbounded_or_malformed_fields(self):
        for source in ("https://docs.python.org/path", None, "unknown.window", "C:\\private.txt", "localhost"):
            if source=="unknown.window":
                continue  # Shape validation is not domain ownership proof.
            self.assertIsNone(f._control_result_text("Observed",source))
        for value in ("", "unsafe\x1b", "x"*(f.MAX_CONTROL_RESULT+1)):
            self.assertIsNone(f._control_result_text(value,"Selected app"))
        for titles in (["title"], ("unsafe\x1b",), ("x"*513,), ("title",)*13):
            self.assertIsNone(f._control_result_text(None,"Selected app",titles))
        self.assertIsNone(f._control_result_text(None,"Selected app"))
        value=f._control_result_text("email a@example.com\nPassword: example_secret\nC:\\Users\\Test\\file.txt", "Selected app")
        for secret in ("a@example.com", "example_secret", "file.txt"):
            self.assertNotIn(secret,value)

    def test_drag_clamped_to_screen(self):
        self.assertEqual(f._position(-20, -50, 680, 120, 1280, 720), (0, 0))
        self.assertEqual(f._position(2000, 1000, 680, 120, 1280, 720), (600, 600))
        self.assertEqual(f._position(150, 20, 680, 120, 1280, 720), (150, 20))


    def test_concurrent_media_caption_and_privacy_latch(self):
        state = f._BarState(lambda: 0.0)
        self.assertFalse(state.active())
        state.status_update("Applying", "acting")
        self.assertTrue(state.active())
        self.assertEqual(state.media_caption(), "")
        self.assertTrue(state.set_media_phase("listening"))
        self.assertEqual(state.media_caption(), "Mic")
        state.add_level(.2)
        self.assertFalse(state.set_media_phase("listening"))
        self.assertEqual(state.levels(), (.2,))
        state.status_update("Stopped task", "stopped")
        self.assertTrue(state.active())  # Independent media still sharing.
        self.assertTrue(state.set_media_phase("speaking"))
        self.assertEqual(state.media_caption(), "Voice")
        self.assertEqual(state.levels(), ())
        state.status_update("Voice reply", "speaking")
        self.assertEqual(state.media_caption(), "")
        state.set_media_phase(None)
        state.status_update("All stopped", "stopped")
        self.assertFalse(state.active())

    def test_grant_visibility_latch_independent_of_media_or_task(self):
        state=f._BarState(lambda:0.0)
        self.assertFalse(state.active())
        state.control_active=True
        state.status_update("Between commands", "idle")
        self.assertTrue(state.active())
        state.control_active=False
        self.assertFalse(state.active())

    def test_held_gesture_is_one_matching_pair_and_abort_revokes(self):
        # Pure dispatch boundary; real Tk visibility tested separately below.
        class Button:
            def configure(self, **_kw):
                pass
        events=[]
        bar=f.FloatingBar.__new__(f.FloatingBar)
        bar._closed=False
        bar._state=f._BarState()
        bar._hold_button=Button()
        bar._hold_available=True
        bar._hold_callbacks=tuple(lambda name=name:events.append(name)
                                  for name in ("press","release","abort"))
        bar._held_input=None
        bar._hold_press("mouse")
        self.assertEqual(events,[])
        bar._state.control_active=True
        bar._hold_press("space")
        bar._hold_press("space")
        bar._hold_press("mouse")
        bar._hold_release("mouse")
        self.assertEqual(events,["press"])
        bar._hold_release("space")
        bar._hold_release("space")
        self.assertEqual(events,["press","release"])
        bar._hold_press("mouse")
        bar._abort_hold()
        bar._hold_release("mouse")
        self.assertEqual(events,["press","release","press","abort"])
        bar._hold_available=False
        bar._hold_press("mouse")
        self.assertEqual(len(events),4)

    def test_local_mute_dispatch_never_creates_authority_or_claims_state(self):
        seen=[]
        bar=f.FloatingBar.__new__(f.FloatingBar)
        bar._closed=False
        bar._state=f._BarState()
        bar._callbacks={"local_mute":lambda val:seen.append(val), "stop":lambda:seen.append("stop")}
        bar._receipt_voice_authorized=False
        bar._receipt_voice_muted=True
        bar._state.control_active=True
        self.assertFalse(bar._toggle_local_mute())
        self.assertEqual(seen,[])
        bar.set_local_receipt_voice(authorized=True,muted=False)
        bar._toggle_local_mute()
        self.assertEqual(seen,[True])
        self.assertFalse(bar._receipt_voice_muted)  # Controller must report state.
        bar.set_local_receipt_voice(True,True)
        bar._toggle_local_mute()
        self.assertEqual(seen,[True,False])
        bar._state.control_active=False
        bar.set_local_receipt_voice(True,False)
        self.assertFalse(bar._receipt_voice_authorized)
        self.assertTrue(bar._receipt_voice_muted)
        self.assertFalse(bar._toggle_local_mute())
        with self.assertRaises(ValueError):
            bar.set_local_receipt_voice(1,False)

    def test_hands_free_pause_request_never_creates_mic_permission(self):
        seen=[]
        bar=f.FloatingBar.__new__(f.FloatingBar)
        bar._closed=False
        bar._state=f._BarState()
        bar._held_input=None
        bar._callbacks={"hands_free_pause":lambda val:seen.append(val)}
        bar.set_hands_free(True,False)
        self.assertFalse(bar._hands_free_active)
        self.assertFalse(bar._toggle_hands_free_pause())
        bar._state.control_active=True
        bar.set_hands_free(True,False)
        bar._toggle_hands_free_pause()
        self.assertEqual(seen,[True])
        self.assertFalse(bar._hands_free_paused)
        bar.set_hands_free(True,True)
        bar._toggle_hands_free_pause()
        self.assertEqual(seen,[True,False])
        bar.set_hands_free(False,False)
        self.assertFalse(bar._toggle_hands_free_pause())
        with self.assertRaises(ValueError):
            bar.set_hands_free(1,False)

    def test_actual_live_frames_independently_latch_visibility(self):
        state=f._BarState(lambda:0.0)
        self.assertFalse(state.active())
        state.live_scoped_frames=True
        self.assertTrue(state.active())
        state.control_active=False
        state.status_update("Stopped","stopped")
        self.assertTrue(state.active())
        state.live_scoped_frames=False
        self.assertFalse(state.active())

    def test_result_guide_consumes_one_local_gesture_and_requires_current_result(self):
        seen=[]
        bar=f.FloatingBar.__new__(f.FloatingBar)
        bar._closed=False
        bar._state=f._BarState()
        bar._callbacks={"result_guide":lambda:seen.append("ring")}
        bar._control_result=None
        bar._result_guide_available=False
        bar.set_result_guide_available(True)
        self.assertFalse(bar._show_result_guide())
        bar._state.control_active=True
        bar._control_result="Verified local control"
        bar.set_result_guide_available(True)
        bar._show_result_guide()
        self.assertFalse(bar._show_result_guide())
        self.assertEqual(seen,["ring"])
        bar._control_result=None
        bar.set_result_guide_available(True)
        self.assertFalse(bar._show_result_guide())

    def test_read_only_reply_countdown_never_extends_deadline(self):
        now=[100.]
        state=f._BarState(lambda:now[0])
        state.followup_reply_deadline=110.
        self.assertEqual(state.reply_seconds(),10)
        now[0]=109.3
        self.assertEqual(state.reply_seconds(),1)
        now[0]=110.
        self.assertEqual(state.reply_seconds(),0)
        self.assertIsNone(state.followup_reply_deadline)
        bar=f.FloatingBar.__new__(f.FloatingBar)
        bar._closed=False
        bar._state=state
        bar._hands_free_active=True
        bar._hands_free_paused=False
        bar._state.control_active=True
        # No real local visible UI means no handshake and no retained slot.
        self.assertIs(bar.set_followup_reply_open(True,118.),False)
        self.assertEqual(state.reply_seconds(),0)
        with self.assertRaises(ValueError):
            bar.set_followup_reply_open(1)

    def test_waveform_display_is_monotonic_scaling_of_real_samples(self):
        levels = [0, .002, .02, .1, .5, 1]
        heights = [f._meter_half_height(level) for level in levels]
        self.assertEqual(heights, sorted(heights))
        self.assertEqual(heights[0], .5)
        self.assertEqual(heights[-1], 9)
        self.assertGreater(heights[2], .5 + .02 * 8.5)

    def test_details_transition_eases_and_terminates_at_exact_geometry(self):
        opening = f._transition_heights(f.COMPACT_HEIGHT, f.EXPANDED_HEIGHT)
        closing = f._transition_heights(f.EXPANDED_HEIGHT, f.COMPACT_HEIGHT)
        self.assertEqual(len(opening), f.DETAILS_TRANSITION_STEPS)
        self.assertEqual(opening, tuple(sorted(opening)))
        self.assertEqual(closing, tuple(sorted(closing, reverse=True)))
        self.assertEqual(opening[-1], f.EXPANDED_HEIGHT)
        self.assertEqual(closing[-1], f.COMPACT_HEIGHT)
        self.assertGreater(opening[0]-f.COMPACT_HEIGHT, opening[-1]-opening[-2])
        self.assertEqual(f._transition_heights(200, 200), (200,))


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
            on_guide=callback("guide"), on_control=callback("control"))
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

    def test_native_control_button_visible_and_disarm_always_available(self):
        self.assertTrue(self.bar.control_button.winfo_viewable())
        self.assertIn("Control off", self.bar.control_button.cget("text"))
        self.bar.control_button.invoke()
        self.assertEqual(self.events, [("control", ())])
        self.bar.set_control_session(True, "Only approved ordinary scope")
        self.assertEqual(self.bar.control_button.cget("text"),"End control")
        self.assertTrue(self.bar._state.active())
        self.bar.set_status("Applying", "acting")
        self.assertEqual(str(self.bar.control_button.cget("state")), "normal")
        self.bar.control_button.invoke()
        self.assertEqual(self.events[-1],("control",()))
        self.bar.set_status("Between commands", "idle")
        self.bar.hide()
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events[-1],("stop",()))
        self.bar.set_control_session(False,"Revoked")
        self.root.update()
        self.assertFalse(self.bar.visible)
        self.assertEqual(self.events[-1],("restore",()))

    def test_local_result_is_read_only_and_does_not_show_or_execute_automatically(self):
        self.assertFalse(self.bar.set_control_result(explanation="Observed", source="Selected app"))
        self.bar.set_control_session(True)
        self.bar.collapse()
        self.assertTrue(self.bar.set_control_result(explanation="Visible details "*40,
            source="docs.python.org",choices=("First", "Second")))
        self.assertFalse(self.bar._expanded)
        self.assertEqual(self.events,[])
        self.assertIn("•",self.bar.expand_button.cget("text"))
        self.bar.expand()
        self.bar.result_tab.invoke()
        self.root.update()
        self.assertTrue(self.bar.result_text.winfo_viewable())
        self.assertEqual(str(self.bar.result_text.cget("state")),"disabled")
        value=self.bar.result_text.get("1.0","end")
        self.assertIn(("Visible details "*40).strip(),value)
        self.assertEqual(value.count("Visible details"),40)
        self.assertIn("• First\n• Second",value)
        self.assertEqual(self.events,[])
        self.assertTrue(self.bar.control_button.winfo_viewable())
        self.assertTrue(self.bar.privacy_label.winfo_viewable())
        self.bar.set_control_session(False)
        self.assertNotIn("Visible details",self.bar.result_text.get("1.0","end"))
        self.assertEqual(str(self.bar.result_tab.cget("state")),"disabled")
        self.assertEqual(self.bar._tab,"history")

    def test_native_status_mute_visible_only_during_current_control_grant(self):
        def record(name):
            return lambda *args:self.events.append((name,args))
        other=f.FloatingBar(self.root,record("submit"),record("mic"),record("stop"),
                            record("settings"),record("restore"),record("capture"),record("live"),
                            on_control=record("control"),on_local_mute=record("local_mute"))
        def close():
            if not other._closed:
                other.set_control_session(False)
                other.set_status("Stopped","stopped")
                other.close()
        self.addCleanup(close)
        other.show()
        self.root.update()
        self.assertFalse(other.local_mute_button.winfo_viewable())
        other.set_control_session(True)
        self.root.update()
        self.assertTrue(other.local_mute_button.winfo_viewable())
        self.assertEqual(other.local_mute_button.cget("text"),"Local status off")
        self.assertEqual(str(other.local_mute_button.cget("state")),"disabled")
        other.local_mute_button.invoke()
        self.assertEqual(self.events,[])
        other.set_local_receipt_voice(True,False)
        other.local_mute_button.invoke()
        self.assertEqual(self.events,[("local_mute",(True,))])
        self.assertEqual(other.local_mute_button.cget("text"),"Mute status")
        other.set_local_receipt_voice(True,True)
        other.local_mute_button.invoke()
        self.assertEqual(self.events[-1],("local_mute",(False,)))
        self.root.update()
        self.assertTrue(other.privacy_label.winfo_viewable())
        self.assertTrue(other.control_button.winfo_viewable())
        self.assertTrue(other._buttons["stop"].winfo_viewable())
        other.set_control_session(False)
        self.root.update()
        self.assertFalse(other.local_mute_button.winfo_viewable())

    def test_actual_hands_free_pause_is_visible_even_during_work_and_no_auto_start(self):
        def record(name):
            return lambda *args:self.events.append((name,args))
        other=f.FloatingBar(self.root,record("submit"),record("mic"),record("stop"),
                            record("settings"),record("restore"),record("capture"),record("live"),
                            on_control=record("control"),on_hands_free_pause=record("pause"))
        def close():
            if not other._closed:
                other.set_control_session(False)
                other.set_status("Stopped","stopped")
                other.close()
        self.addCleanup(close)
        other.show()
        other.set_control_session(True)
        self.root.update()
        self.assertFalse(other.hands_free_button.winfo_viewable())
        self.assertTrue(other._buttons["live"].winfo_viewable())
        self.assertEqual(self.events,[])
        other.set_hands_free(True,False)
        other.set_status("Working","acting")
        self.root.update()
        self.assertTrue(other.hands_free_button.winfo_viewable())
        self.assertFalse(other._buttons["live"].winfo_viewable())
        self.assertEqual(other.hands_free_button.cget("text"),"Pause mic")
        self.assertTrue(other._buttons["stop"].winfo_viewable())
        self.assertTrue(other.control_button.winfo_viewable())
        self.assertTrue(other.privacy_label.winfo_viewable())
        other.hands_free_button.invoke()
        self.assertEqual(self.events,[("pause",(True,))])
        self.assertEqual(other.hands_free_button.cget("text"),"Pause mic")
        other.set_hands_free(True,True)
        other.hands_free_button.invoke()
        self.assertEqual(self.events[-1],("pause",(False,)))
        self.assertEqual(other.hands_free_button.cget("text"),"Resume mic")
        other.set_control_session(False)
        self.root.update()
        self.assertFalse(other.hands_free_button.winfo_viewable())
        self.assertTrue(other._buttons["live"].winfo_viewable())

    def test_native_live_frame_indicator_remains_until_actual_stream_stops(self):
        self.bar.set_control_session(True)
        self.bar.set_live_scoped_frames(True)
        self.root.update()
        self.assertTrue(self.bar.privacy_label.winfo_viewable())
        self.assertIn("Frames",self.bar.privacy_label.cget("text"))
        self.bar.set_control_session(False)
        self.bar.hide()
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events[-1],("stop",()))
        self.bar.set_live_scoped_frames(False)
        self.root.update()
        self.assertFalse(self.bar.visible)

    def test_native_compact_privacy_stays_separate_from_long_activity(self):
        # Real mapped widgets and current state, no provider or desktop input.
        self.bar.set_control_session(True)
        self.bar.set_hands_free(True, False)
        self.bar.set_privacy("App-only consented provider" * 8)
        self.bar.set_status("Task status " * 30, "acting")
        self.bar.set_live_scoped_frames(True)
        self.root.update()
        self.assertTrue(self.bar.set_followup_reply_open(
            True, self.bar._state.clock()+9.0))
        self.root.update()
        privacy=self.bar.privacy_label
        stop=self.bar._buttons["stop"]
        control=self.bar.control_button
        for widget in (privacy,stop,control):
            self.assertTrue(widget.winfo_viewable())
            self.assertGreater(widget.winfo_width(), 1)
            self.assertGreater(widget.winfo_height(), 1)
        self.assertGreater(privacy.winfo_rooty(), control.winfo_rooty())
        self.assertTrue(privacy.cget("text").startswith("Frames • Reply"))
        self.assertEqual(str(stop.cget("state")), "normal")
        self.assertEqual(str(control.cget("state")), "normal")
        self.assertEqual(self.events, [])
        self.bar.set_live_scoped_frames(False)
        self.bar.set_control_session(False)

    def test_native_result_guide_is_one_explicit_action_without_click_authority(self):
        def record(name):
            return lambda *args:self.events.append((name,args))
        other=f.FloatingBar(self.root,record("submit"),record("mic"),record("stop"),
                            record("settings"),record("restore"),record("capture"),record("live"),
                            on_control=record("control"),on_result_guide=record("ring"))
        def close():
            if not other._closed:
                other.set_live_scoped_frames(False)
                other.set_control_session(False)
                other.set_status("Stopped","stopped")
                other.close()
        self.addCleanup(close)
        other.show()
        other.set_control_session(True)
        self.assertTrue(other.set_control_result(explanation="Current control observed",source="Selected app"))
        other.set_result_guide_available(True)
        other.expand()
        other.result_tab.invoke()
        self.root.update()
        self.assertTrue(other.result_guide_button.winfo_viewable())
        self.assertEqual(self.events,[])
        other.result_guide_button.invoke()
        other.result_guide_button.invoke()
        self.assertEqual(self.events,[("ring",())])
        other.clear_control_result()
        self.assertEqual(str(other.result_guide_button.cget("state")),"disabled")

    def test_native_reply_countdown_visible_without_hiding_stop_or_claiming_mic(self):
        self.bar.set_control_session(True)
        self.bar.set_hands_free(True,False)
        for invalid in (None,float("inf"),float("nan"),True,self.bar._state.clock()-1.,
                        self.bar._state.clock()+11.):
            self.assertIs(self.bar.set_followup_reply_open(True,invalid),False)
        self.assertIs(self.bar.set_followup_reply_open(True,self.bar._state.clock()+9.),True)
        self.root.update()
        self.assertTrue(self.bar.privacy_label.winfo_viewable())
        self.assertIn("Reply",self.bar.privacy_label.cget("text"))
        self.assertTrue(self.bar.control_button.winfo_viewable())
        self.assertTrue(self.bar._buttons["stop"].winfo_viewable())
        self.assertIsNone(self.bar._state.media_phase)
        self.assertEqual(self.events,[])
        self.bar.set_hands_free(True,True)
        self.assertNotIn("Reply",self.bar.privacy_label.cget("text"))
        self.bar.set_hands_free(True,False)
        self.bar.window.withdraw() # Actual Tk hidden state, not a mocked flag.
        self.root.update()
        self.assertIs(self.bar.set_followup_reply_open(True,self.bar._state.clock()+9.),False)
        self.assertEqual(self.bar._state.reply_seconds(),0)
        self.bar.set_control_session(False)

    def test_native_held_control_only_visible_while_grant_active(self):
        def record(name):
            return lambda *args:self.events.append((name,args))
        other=f.FloatingBar(self.root,record("submit"),record("mic"),record("stop"),
                            record("settings"),record("restore"),record("capture"),record("live"),
                            on_control=record("control"),
                            on_control_press=record("held_press"),
                            on_control_release=record("held_release"),
                            on_control_abort=record("held_abort"))
        def close():
            if not other._closed:
                other.set_control_session(False)
                other.set_status("Stopped","stopped")
                other.close()
        self.addCleanup(close)
        other.show()
        self.root.update()
        self.assertTrue(other._mic_button.winfo_viewable())
        self.assertFalse(other._hold_button.winfo_viewable())
        other.set_control_session(True)
        self.root.update()
        self.assertFalse(other._mic_button.winfo_viewable())
        self.assertTrue(other._hold_button.winfo_viewable())
        self.assertEqual(str(other._hold_button.cget("state")),"disabled")
        other._hold_press("mouse")
        self.assertEqual(self.events,[])
        other.set_control_hold_available(True)
        other._hold_press("mouse")
        self.assertEqual(other._hold_button.cget("text"),"Release")
        other._hold_release("mouse")
        self.assertEqual([n for n,_ in self.events],["held_press","held_release"])
        other._hold_press("space")
        other._abort_hold()
        other._hold_release("space")
        self.assertEqual([n for n,_ in self.events],["held_press","held_release","held_press","held_abort"])
        other.set_control_session(False)
        self.root.update()
        self.assertTrue(other._mic_button.winfo_viewable())
        self.assertFalse(other._hold_button.winfo_viewable())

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


    def test_native_real_meter_and_concurrent_task_glyph_share_bar(self):
        from skydive_assist.audio_meter import AudioMeter
        import struct
        meter=AudioMeter()
        self.bar.set_status("Applying verified task","acting")
        self.bar.set_media_activity("listening",None)
        self.assertEqual(self.bar.indicator.find_withtag("audio"),())
        self.assertEqual(len(self.bar.indicator.find_withtag("voice-state")),1)
        self.assertEqual(len(self.bar.indicator.find_withtag("task-state")),2)
        meter.observe("mic",struct.pack("<h",8192))
        phase,level,sample=meter.reading_sample()
        for _ in range(5):self.bar.set_media_activity(phase,level,sample=sample)
        self.assertEqual(len(self.bar.indicator.find_withtag("audio")),1)
        self.assertEqual(len(self.bar.indicator.find_withtag("task-state")),2)
        self.bar.set_media_activity(None,None)
        self.assertEqual(self.bar.indicator.find_withtag("audio"),())
        self.assertEqual(len(self.bar.indicator.find_withtag("task-state")),2)
        self.assertEqual(str(self.bar._buttons["stop"].cget("state")),"normal")

    def test_native_concurrent_media_remains_visible_until_media_acknowledged(self):
        self.bar.set_status("Applying verified task", "acting")
        self.bar.set_media_activity("listening", .25)
        self.assertEqual(self.bar.media_label.cget("text"), "• Mic")
        self.assertEqual(self.bar.phase_label.cget("text"), "Applying")
        self.assertEqual(self.bar._state.levels(), (.25,))
        self.bar.set_status("Action completed, media still active", "idle")
        self.bar.hide()
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events, [("stop", ())])
        self.bar.set_status("Action stopped", "stopped")
        self.root.update()
        self.assertTrue(self.bar.visible)
        self.bar.set_media_activity(None, None)
        self.root.update()
        self.assertFalse(self.bar.visible)
        self.assertEqual(self.events, [("stop", ()), ("restore", ())])
        self.assertEqual(self.bar.media_label.cget("text"), "")
        self.assertEqual(self.bar._state.levels(), ())

    def test_native_close_also_waits_for_independent_media(self):
        self.bar.set_status("Current task stopped", "idle")
        self.bar.set_media_activity("speaking", .3)
        self.bar.close()
        self.assertFalse(self.bar._closed)
        self.assertTrue(self.bar.visible)
        self.assertEqual(self.events, [("stop", ())])
        self.bar.set_status("All tasks stopped", "stopped")
        self.assertFalse(self.bar._closed)
        self.bar.set_media_activity(None, None)
        self.assertTrue(self.bar._closed)
        self.assertEqual(self.events, [("stop", ())])

    def test_native_idle_resize_does_not_delay_urgent_exact_review(self):
        self.bar.toggle_details()
        self.assertTrue(self.bar._expanded)
        self.assertIsNotNone(self.bar._resize_timer)
        self.assertGreater(self.bar.height, f.COMPACT_HEIGHT)
        self.assertLess(self.bar.height, f.EXPANDED_HEIGHT)
        self.bar.set_proposal("Explicitly reviewed action")
        self.assertEqual(self.bar.height, f.EXPANDED_HEIGHT)
        self.assertIsNone(self.bar._resize_timer)
        self.assertEqual(self.bar.proposal_text.get("1.0", "end-1c"),
                         "Explicitly reviewed action")
        self.assertEqual(str(self.bar.approve_button.cget("state")), "normal")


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
