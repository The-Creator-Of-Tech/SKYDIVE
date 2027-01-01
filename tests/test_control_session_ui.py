"""Portable validation and actual Windows Tk consent dialog tests."""
from pathlib import PureWindowsPath
import sys
import stat
import gc
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import time
import tkinter as tk
from tkinter import ttk
import unittest

from skydive_assist.control_session_ui import build_choices, standard_control_choices, review_standard_control_session, review_control_session, ControlSessionChoices, _default_wake_model_candidate, _ordinary_output_folder
from skydive_assist.session import Rejected


class LocalChoicesTests(unittest.TestCase):
    def choices(self, **updates):
        values = dict(output_path=r"C:\Users\Test\Desktop\new-summary.txt", ttl="300",
                      commands="8", actions="24", voice=True, frames=True,
                      chrome=True, notepad=True, hosts="www.google.com, Docs.Python.org",
                      path_exists=lambda _p:False)
        values.update(updates)
        return build_choices(**values)

    def test_standard_scope_has_only_explicit_browser_and_bounded_audio(self):
        for model in (None,r"C:\Aero\model"):
            result=standard_control_choices(model,model_check=lambda path:path==model)
            self.assertEqual(result.applications,("chrome",))
            self.assertEqual(result.browser_engine,"edge")
            self.assertEqual(result.domains,("www.google.com",))
            self.assertEqual((result.ttl_seconds,result.max_tasks,result.max_actions),(300,8,24))
            self.assertTrue(result.allow_provider_frames and result.allow_provider_speech)
            self.assertTrue(result.allow_semantic_intent)
            self.assertEqual(result.allow_hands_free,model is not None)
            self.assertIsNone(result.output_path)
            self.assertIsNone(result.output_folder)
            self.assertFalse(any((result.selected_structural,result.unified_control,result.allow_live_scoped_frames,
                                  result.allow_followup_reply,result.direct_file_save,result.allow_compound_research)))
        with self.assertRaises(Rejected):
            standard_control_choices("unavailable",model_check=lambda _:False)

    def test_explicit_long_standard_start_includes_only_reviewed_window_and_public_browser(self):
        result=standard_control_choices(None,selected_label="Exact reviewed app",extended_local=True)
        self.assertTrue(result.selected_structural and result.unified_control)
        self.assertEqual((result.ttl_seconds,result.max_tasks,result.max_actions),(1800,20,64))
        self.assertEqual(result.domains,("www.google.com",))
        self.assertFalse(result.allow_live_scoped_frames or result.unified_live_browser_frames or result.unified_live_selected_frames)
        self.assertIsNone(result.output_path)
        self.assertIsNone(result.output_folder)
        with self.assertRaises(Rejected):
            self.choices(ttl="1800",extended_local_session=True)
        with self.assertRaises(Rejected):
            standard_control_choices(None,selected_label="",extended_local=True)

    def test_exact_scope_and_limits(self):
        result = self.choices()
        self.assertIs(type(result), ControlSessionChoices)
        self.assertEqual(result.applications, ("chrome", "notepad"))
        self.assertEqual(result.domains, ("www.google.com", "docs.python.org"))
        self.assertEqual(result.output_path, r"C:\Users\Test\Desktop\new-summary.txt")
        self.assertEqual(PureWindowsPath(result.output_directory), PureWindowsPath(r"C:\Users\Test\Desktop"))
        self.assertEqual((result.ttl_seconds,result.max_tasks,result.max_actions), (300,8,24))
        with self.assertRaises(AttributeError):
            result.max_actions = 90

    def test_consent_required_and_scope_is_not_inferred(self):
        for change in ({"voice":False}, {"voice":1}, {"frames":False},
                       {"chrome":False,"notepad":False}):
            with self.subTest(change=change), self.assertRaises(Rejected):
                self.choices(**change)
        no_browser = self.choices(chrome=False, frames=False, hosts="localhost")
        self.assertEqual(no_browser.domains, ())
        self.assertEqual(no_browser.applications, ("notepad",))
        self.assertFalse(no_browser.allow_provider_frames)
        no_editor = self.choices(notepad=False, output_path=r"Z:\unknown.txt",
                                 path_exists=lambda _p:self.fail("Excluded output touched"))
        self.assertEqual(no_editor.applications, ("chrome",))
        self.assertIsNone(no_editor.output_path)

    def test_selected_structural_requires_exact_preview_and_distinct_consent(self):
        only = dict(chrome=False, notepad=False, selected_structural=True,
                    selected_structural_label="Reviewed Settings window")
        choice = self.choices(**only)
        self.assertTrue(choice.selected_structural)
        self.assertEqual(choice.applications, ())
        self.assertEqual(choice.domains, ())
        self.assertIsNone(choice.output_path)
        self.assertTrue(choice.allow_provider_frames)
        self.assertFalse(self.choices(selected_structural_label="Reviewed window").selected_structural)
        for label in (None, "", " ", "Review\nnext", "x"*181):
            with self.subTest(label=label), self.assertRaises(Rejected):
                self.choices(**dict(only, selected_structural_label=label))
        for mixed in ({"chrome":True}, {"notepad":True}, {"chrome":True,"notepad":True}):
            with self.subTest(mixed=mixed), self.assertRaises(Rejected):
                self.choices(**dict(only, **mixed))
        with self.assertRaises(Rejected):
            self.choices(**dict(only, frames=False))
        with self.assertRaises(Rejected):
            self.choices(**dict(only, selected_structural=False))

    def test_optional_local_receipt_speech_defaults_off_and_requires_exact_boolean(self):
        self.assertFalse(self.choices().allow_local_receipt_speech)
        self.assertTrue(self.choices(allow_local_receipt_speech=True).allow_local_receipt_speech)
        for malformed in (1, "yes", None):
            with self.subTest(malformed=malformed), self.assertRaises(Rejected):
                self.choices(allow_local_receipt_speech=malformed)

    def test_hands_free_requires_independent_opt_in_and_offline_model(self):
        model=r"C:\Users\Test\vosk-model"
        self.assertFalse(self.choices().allow_hands_free)
        self.assertIsNone(self.choices(hands_free_model_path=model,
            model_check=lambda _:self.fail("No default local model access")).hands_free_model_path)
        with self.assertRaises(Rejected):
            self.choices(allow_hands_free=True)
        with self.assertRaises(Rejected):
            self.choices(allow_hands_free="yes")
        with self.assertRaises(Rejected):
            self.choices(allow_hands_free=True,hands_free_model_path=model,
                        model_check=lambda _:False)
        choice=self.choices(allow_hands_free=True,hands_free_model_path=model,
                            model_check=lambda path:path==model)
        self.assertTrue(choice.allow_hands_free)
        self.assertEqual(choice.hands_free_model_path,model)

    def test_live_scoped_frame_mode_requires_separate_consent_and_120s(self):
        opts=dict(allow_hands_free=True, hands_free_model_path=r"C:\Test\model",
                  model_check=lambda _:True, ttl="120")
        self.assertFalse(self.choices(**opts).allow_live_scoped_frames)
        self.assertTrue(self.choices(**opts,allow_live_scoped_frames=True).allow_live_scoped_frames)
        for changes in ({"ttl":"121"}, {"allow_hands_free":False}, {"frames":False},
                        {"chrome":False,"notepad":True}):
            with self.subTest(changes=changes), self.assertRaises(Rejected):
                self.choices(**dict(opts,**changes),allow_live_scoped_frames=True)
        with self.assertRaises(Rejected):
            self.choices(**opts,allow_live_scoped_frames=1)

    def test_bundled_candidate_is_only_prefill_not_consent(self):
        candidate=r"C:\Program Files\Aero\models\vosk-model-small-en-us-0.15"
        self.assertEqual(_default_wake_model_candidate(lambda:candidate,
            check=lambda path:path==candidate),candidate)
        self.assertIsNone(_default_wake_model_candidate(lambda:None,
            check=lambda _:self.fail("No candidate should touch local path")))
        self.assertIsNone(_default_wake_model_candidate(lambda:candidate,
            check=lambda _:False))
        def offline():
            raise OSError("No model resource")
        self.assertIsNone(_default_wake_model_candidate(offline))
        choice=self.choices(hands_free_model_path=candidate,
            model_check=lambda _:self.fail("No opt-in, no model loading"))
        self.assertFalse(choice.allow_hands_free)
        self.assertIsNone(choice.hands_free_model_path)

    def test_read_only_followup_requires_separate_hands_free_and_frame_consent(self):
        opts=dict(allow_hands_free=True,hands_free_model_path=r"C:\Test\model",
                  model_check=lambda _:True)
        self.assertFalse(self.choices(**opts).allow_followup_reply)
        self.assertTrue(self.choices(**opts,allow_followup_reply=True).allow_followup_reply)
        for change in ({"allow_hands_free":False},{"frames":False},
                       {"chrome":False,"notepad":True},
                       {"chrome":False,"notepad":False,"selected_structural":True,
                        "selected_structural_label":"Reviewed Settings"}):
            with self.subTest(change=change), self.assertRaises(Rejected):
                self.choices(**dict(opts,**change),allow_followup_reply=True)
        with self.assertRaises(Rejected):
            self.choices(**opts,allow_followup_reply="yes")

    def test_output_folder_is_explicit_mutually_exclusive_and_never_implies_filename(self):
        folder=r"C:\Users\Test\Output"
        with self.assertRaises(Rejected):
            self.choices(output_folder=folder,folder_check=lambda _:True)
        with self.assertRaises(Rejected):
            self.choices(output_path=None,output_folder=folder,folder_check=lambda _:False)
        value=self.choices(output_path=None,output_folder=folder,
                           folder_check=lambda path:path==folder,
                           path_exists=lambda _:self.fail("No future filename is known"))
        self.assertIsNone(value.output_path)
        self.assertEqual(value.output_folder,folder)
        self.assertEqual(value.output_directory,folder)
        no_editor=self.choices(notepad=False,output_folder=folder,
                               folder_check=lambda _:self.fail("Unselected folder touched"))
        self.assertIsNone(no_editor.output_folder)
        self.assertIsNone(no_editor.output_path)
        self.assertIsNone(self.choices().output_folder)
        with self.assertRaises(Rejected):
            self.choices(chrome=False,frames=False,output_path=None,output_folder=folder,
                         folder_check=lambda _:True)
        exact_only=self.choices(chrome=False,frames=False)
        self.assertIsNotNone(exact_only.output_path)
        self.assertIsNone(exact_only.output_folder)

    def test_folder_ux_rejects_root_network_alias_and_nonordinary_directory(self):
        with patch("skydive_assist.control_session_ui.os.lstat") as lookup:
            lookup.return_value=SimpleNamespace(st_mode=stat.S_IFDIR,st_ino=7,st_file_attributes=0)
            for bad in ("C:\\",r"\\host\output",r"C:\dir\..\output",r"C:\NUL",
                        r"C:\dir\leaf:stream","",None):
                with self.subTest(bad=bad):
                    self.assertFalse(_ordinary_output_folder(bad))
            lookup.assert_not_called()
            self.assertTrue(_ordinary_output_folder(r"C:\Users\Test\Output"))
            lookup.return_value.st_file_attributes=0x400
            self.assertFalse(_ordinary_output_folder(r"C:\Users\Test\Output"))

    def test_direct_file_scope_explicit_default_off_chrome_only_and_folder(self):
        folder=r"C:\Users\Test\Output"
        self.assertFalse(self.choices().direct_file_save)
        direct=dict(notepad=False,output_path=None,output_folder=folder,
                    folder_check=lambda path:path==folder,direct_file_save=True)
        value=self.choices(**direct)
        self.assertTrue(value.direct_file_save)
        self.assertEqual(value.applications,("chrome",))
        self.assertEqual(value.output_folder,folder)
        self.assertIsNone(value.output_path)
        for change in ({"notepad":True},{"chrome":False},{"frames":False},
                       {"output_folder":None},{"output_path":r"C:\out.txt"},
                       {"folder_check":lambda _:False},{"direct_file_save":"yes"}):
            with self.subTest(change=change),self.assertRaises(Rejected):
                self.choices(**dict(direct,**change))

    def test_optional_structural_pair_requires_distinct_reviewed_labels_and_no_live_frames(self):
        primary=dict(chrome=False,notepad=False,selected_structural=True,
                     selected_structural_label="Reviewed Settings",
                     pinned_structural_label="Reviewed File Explorer")
        self.assertFalse(self.choices(**primary).selected_structural_pair)
        paired=self.choices(**primary,selected_structural_pair=True)
        self.assertTrue(paired.selected_structural_pair)
        self.assertTrue(paired.selected_structural)
        self.assertEqual(paired.applications,())
        self.assertTrue(paired.allow_provider_frames)
        for invalid in (None," ","Reviewed Settings"," reviewed settings "):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**dict(primary,pinned_structural_label=invalid),selected_structural_pair=True)
        with self.assertRaises(Rejected):
            self.choices(**primary,selected_structural_pair="yes")
        with self.assertRaises(Rejected):
            self.choices(**primary,selected_structural_pair=True,allow_live_scoped_frames=True,
                allow_hands_free=True,hands_free_model_path=r"C:\Test\wake",model_check=lambda _:True,ttl="120")

    def test_optional_larger_structural_set_requires_ordered_distinct_reviewed_labels(self):
        primary=dict(chrome=False,notepad=False,selected_structural=True,
                     selected_structural_label="Reviewed Settings",
                     pinned_structural_labels=("Reviewed Explorer","Reviewed Calculator"))
        self.assertFalse(self.choices(**primary).selected_structural_set)
        for pins in (("Reviewed Explorer","Reviewed Calculator"),
                     ("Reviewed Explorer","Reviewed Calculator","Reviewed Clock")):
            value=self.choices(**dict(primary,pinned_structural_labels=pins),selected_structural_set=True)
            self.assertTrue(value.selected_structural_set)
            self.assertFalse(value.selected_structural_pair)
            self.assertEqual(value.applications,())
        for invalid in ((),("one",),("one","two","three","four"),["one","two"],
                        ("one","ONE"),("one","Reviewed Settings"),("one","bad\nlabel")):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**dict(primary,pinned_structural_labels=invalid),selected_structural_set=True)
        with self.assertRaises(Rejected):
            self.choices(**primary,selected_structural_set=True,selected_structural_pair=True)
        with self.assertRaises(Rejected):
            self.choices(**primary,selected_structural_set=True,pinned_structural_label="Other")
        with self.assertRaises(Rejected):
            self.choices(**primary,selected_structural_set=True,allow_live_scoped_frames=True,
                allow_hands_free=True,hands_free_model_path=r"C:\Test\wake",model_check=lambda _:True,ttl="120")

    def test_selected_structural_direct_export_requires_explicit_single_target_folder(self):
        folder=r"C:\Users\Test\Output"
        exact=dict(chrome=False,notepad=False,selected_structural=True,
                   selected_structural_label="Reviewed Reader",output_path=None,
                   output_folder=folder,folder_check=lambda path:path==folder)
        self.assertFalse(self.choices(**exact).selected_structural_direct_save)
        value=self.choices(**exact,selected_structural_direct_save=True)
        self.assertTrue(value.selected_structural_direct_save)
        self.assertFalse(value.direct_file_save)
        self.assertEqual(value.output_folder,folder)
        self.assertEqual(value.applications,())
        for change in ({"chrome":True},{"notepad":True},{"frames":False},
                       {"selected_structural":False},{"output_folder":None},
                       {"output_path":r"C:\output.txt"},{"direct_file_save":True},
                       {"selected_structural_pair":True},{"selected_structural_set":True},
                       {"allow_live_scoped_frames":True},{"allow_followup_reply":True}):
            with self.subTest(change=change),self.assertRaises(Rejected):
                self.choices(**dict(exact,**change),selected_structural_direct_save=True)

    def test_unified_requires_both_exact_lanes_and_separate_frame_consents(self):
        base=dict(unified_control=True,selected_structural=True,
                  selected_structural_label="Reviewed Explorer",unified_browser_frames=True,
                  unified_selected_frames=True)
        granted=self.choices(**base)
        self.assertTrue(granted.unified_control)
        self.assertTrue(granted.unified_browser_frames and granted.unified_selected_frames)
        self.assertEqual(granted.applications,("chrome","notepad"))
        self.assertTrue(granted.selected_structural)
        for invalid in ({"chrome":False},{"selected_structural":False},{"frames":False},
                        {"unified_browser_frames":False},{"unified_selected_frames":False},
                        {"allow_live_scoped_frames":True},{"allow_followup_reply":True},
                        {"unified_control":False},{"selected_structural_label":None}):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**dict(base,**invalid))
        folder=r"C:\Users\Test\Output"
        selected_export=self.choices(**base,notepad=False,output_path=None,output_folder=folder,
            folder_check=lambda path:path==folder,selected_structural_direct_save=True)
        self.assertTrue(selected_export.selected_structural_direct_save)
        self.assertEqual(selected_export.applications,("chrome",))
        with self.assertRaises(Rejected):
            self.choices(**base,notepad=False,output_path=None,output_folder=folder,
                folder_check=lambda path:path==folder,selected_structural_direct_save=True,direct_file_save=True)
        browser_export=self.choices(**base,notepad=False,output_path=None,output_folder=folder,
            folder_check=lambda path:path==folder,direct_file_save=True)
        self.assertTrue(browser_export.direct_file_save)
        self.assertFalse(browser_export.selected_structural_direct_save)

    def test_multi_window_export_requires_explicit_exact_alias_subset(self):
        folder=r"C:\Users\Test\Output"
        scope=dict(chrome=False,notepad=False,output_path=None,output_folder=folder,
                   folder_check=lambda path:path==folder,selected_structural=True,
                   selected_structural_label="Reader",selected_structural_pair=True,
                   pinned_structural_label="Clock",selected_structural_direct_save=True)
        for invalid in ((),("other",),("current window","current window"),
                        ("pinned window 1",),["current window"],("CURRENT WINDOW",)):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**scope,selected_structural_export_aliases=invalid)
        pair=self.choices(**scope,selected_structural_export_aliases=("pinned window",))
        self.assertTrue(pair.selected_structural_direct_save)
        self.assertEqual(pair.selected_structural_export_aliases,("pinned window",))
        with self.assertRaises(Rejected):
            self.choices(**dict(scope,selected_structural_direct_save=False),
                         selected_structural_export_aliases=("pinned window",))
        numbered=dict(scope,selected_structural_pair=False,pinned_structural_label=None,
                      selected_structural_set=True,pinned_structural_labels=("Clock","Calculator","Settings"))
        self.assertEqual(self.choices(**numbered,selected_structural_export_aliases=("current window","pinned window 3")).selected_structural_export_aliases,
                         ("current window","pinned window 3"))
        with self.assertRaises(Rejected):
            self.choices(**numbered,selected_structural_export_aliases=("pinned window",))
        unified=dict(numbered,chrome=True,unified_control=True,unified_browser_frames=True,unified_selected_frames=True)
        self.assertTrue(self.choices(**unified,selected_structural_export_aliases=("pinned window 2",)).unified_control)
        with self.assertRaises(Rejected):
            self.choices(**dict(unified,direct_file_save=True),
                         selected_structural_export_aliases=("pinned window 2",))

    def test_retained_comparison_consent_requires_at_least_two_exact_export_aliases(self):
        opts=dict(chrome=False,notepad=False,output_path=None,output_folder=r"C:\Test\Output",
                  folder_check=lambda _:True,selected_structural=True,selected_structural_label="Reader",
                  selected_structural_pair=True,pinned_structural_label="Clock",
                  selected_structural_direct_save=True)
        aliases=("current window","pinned window")
        self.assertFalse(self.choices(**opts,selected_structural_export_aliases=aliases).allow_retained_comparison)
        self.assertTrue(self.choices(**opts,selected_structural_export_aliases=aliases,
                                     allow_retained_comparison=True).allow_retained_comparison)
        for invalid in ((),("current window",),("current window","current window"),("invalid","current window")):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**opts,selected_structural_export_aliases=invalid,allow_retained_comparison=True)
        with self.assertRaises(Rejected):
            self.choices(**opts,selected_structural_export_aliases=aliases,allow_retained_comparison=1)
        with self.assertRaises(Rejected):
            self.choices(**dict(opts,selected_structural_pair=False,pinned_structural_label=None),
                         allow_retained_comparison=True)

    def test_unified_active_lane_stream_separate_permissions_and_shared_limit(self):
        opts=dict(unified_control=True,selected_structural=True,selected_structural_label="Reviewed Reader",
                  unified_browser_frames=True,unified_selected_frames=True,
                  allow_hands_free=True,hands_free_model_path=r"C:\Test\model",
                  model_check=lambda _:True,ttl="120")
        baseline=self.choices(**opts)
        self.assertFalse(baseline.unified_live_browser_frames)
        self.assertFalse(baseline.unified_live_selected_frames)
        both=self.choices(**opts,unified_live_browser_frames=True,unified_live_selected_frames=True)
        self.assertTrue(both.unified_live_browser_frames and both.unified_live_selected_frames)
        self.assertFalse(both.allow_live_scoped_frames)
        for invalid in ({"ttl":"121"},{"allow_hands_free":False},{"unified_control":False},
                        {"unified_browser_frames":False},{"unified_selected_frames":False}):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**dict(opts,**invalid),unified_live_browser_frames=True)
        pair=dict(opts,selected_structural_pair=True,pinned_structural_label="Reviewed Clock")
        self.assertTrue(self.choices(**pair,unified_live_browser_frames=True).unified_live_browser_frames)
        with self.assertRaises(Rejected):
            self.choices(**pair,unified_live_selected_frames=True)
        export=dict(opts,notepad=False,output_path=None,output_folder=r"C:\Test\Output",
                    selected_structural_direct_save=True,folder_check=lambda _:True)
        self.assertTrue(self.choices(**export,unified_live_browser_frames=True).unified_live_browser_frames)
        with self.assertRaises(Rejected):
            self.choices(**export,unified_live_selected_frames=True)
        with self.assertRaises(Rejected):
            self.choices(**opts,unified_live_browser_frames=True,allow_live_scoped_frames=True)

    def test_compound_research_requires_explicit_browser_direct_file_scope(self):
        folder=r"C:\Test\Output"
        direct=dict(notepad=False,output_path=None,output_folder=folder,
                    folder_check=lambda path:path==folder,direct_file_save=True)
        self.assertFalse(self.choices(**direct).allow_compound_research)
        self.assertTrue(self.choices(**direct,allow_compound_research=True).allow_compound_research)
        for invalid in ({"direct_file_save":False},{"chrome":False},{"frames":False},
                        {"notepad":True},{"output_folder":None},{"output_path":r"C:\other.txt"}):
            with self.subTest(invalid=invalid),self.assertRaises(Rejected):
                self.choices(**dict(direct,**invalid),allow_compound_research=True)
        with self.assertRaises(Rejected):
            self.choices(**direct,allow_compound_research="yes")
        unified=dict(direct,unified_control=True,selected_structural=True,
                     selected_structural_label="Reviewed Reader",unified_selected_frames=True,
                     unified_browser_frames=True)
        self.assertTrue(self.choices(**unified,allow_compound_research=True).allow_compound_research)
        with self.assertRaises(Rejected):
            self.choices(**dict(unified,selected_structural_direct_save=True),
                         allow_compound_research=True)

    def test_compound_comparison_is_separate_exact_research_opt_in(self):
        folder=r"C:\Test\Output"
        direct=dict(notepad=False,output_path=None,output_folder=folder,
                    folder_check=lambda path:path==folder,direct_file_save=True)
        self.assertFalse(self.choices(**direct,allow_compound_research=True).allow_compound_comparison)
        self.assertTrue(self.choices(**direct,allow_compound_research=True,
                                     allow_compound_comparison=True).allow_compound_comparison)
        with self.assertRaises(Rejected):
            self.choices(**direct,allow_compound_comparison=True)
        with self.assertRaises(Rejected):
            self.choices(**direct,allow_compound_research=True,allow_compound_comparison=1)
        for change in ({"direct_file_save":False},{"frames":False},{"output_folder":None}):
            with self.subTest(change=change),self.assertRaises(Rejected):
                self.choices(**dict(direct,**change),allow_compound_research=True,
                             allow_compound_comparison=True)

    def test_exact_local_new_txt_only(self):
        for path in (None, "", r"..\new.txt", r"\\server\result.txt",
                     r"C:\folder\result.exe", r"C:\folder\..\result.txt",
                     r"C:\folder\result.txt:stream", r"C:\folder\CON.txt"):
            with self.subTest(path=path), self.assertRaises(Rejected):
                self.choices(output_path=path)
        with self.assertRaises(Rejected):
            self.choices(path_exists=lambda _p:True)
        def inaccessible(_path):
            raise OSError("Cannot inspect")
        with self.assertRaises(Rejected):
            self.choices(path_exists=inaccessible)

    def test_no_domain_wildcards_paths_or_duplicates(self):
        for raw in ("", "*.python.org", "https://python.org", "python.org:443",
                    "python.org/path", "python.org@bad.com", "localhost", "internal.local",
                    "127.0.0.1", "a..org", "bad-.com", "python.org, PYTHON.ORG",
                    "docs.python.org", "www.google.com, onion.onion"):
            with self.subTest(raw=raw), self.assertRaises(Rejected):
                self.choices(hosts=raw)

    def test_invalid_bounds_refused(self):
        for change in ({"ttl":"301"}, {"ttl":"0"}, {"commands":"21"},
                       {"commands":True}, {"actions":"-1"}, {"actions":"65"},
                       {"actions":"1.0"}):
            with self.subTest(change=change), self.assertRaises(Rejected):
                self.choices(**change)


@unittest.skipUnless(sys.platform=="win32", "Actual local Tk consent modal requires Windows desktop")
class ActualConsentModalTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.geometry("320x160")
        self.root.update()
        self.addCleanup(self._destroy_on_ui_thread)

    def _destroy_on_ui_thread(self):
        # Tk/Tcl must finalize on its owning test thread before later worker
        # tests allocate and trigger Python's cyclic collector.
        root=self.root
        self.root=None
        try:
            root.destroy()
        finally:
            root=None
            gc.collect()

    def test_standard_modal_start_cancel_and_advanced_are_distinct_local_choices(self):
        for caption in ("Start (consent)","Cancel","Advanced"):
            failures=[]
            deadline=time.monotonic()+4.
            def callback():
                dialogs=[w for w in self.root.winfo_children() if isinstance(w,tk.Toplevel)]
                buttons=[w for w in self._children(dialogs[0]) if isinstance(w,ttk.Button)] if dialogs else []
                desired=next((w for w in buttons if w.cget("text")==caption),None)
                if desired is None or "disabled" in desired.state() or not desired.winfo_viewable():
                    if time.monotonic()<deadline:
                        self.root.after(25,callback)
                    elif dialogs:
                        failures.append("Consent button not visible")
                        dialogs[0].destroy()
                    return
                desired.invoke()
            self.root.after(50,callback)
            sentinel=standard_control_choices(None)
            with patch("skydive_assist.control_session_ui._default_wake_model_candidate",return_value=None),patch(
                    "skydive_assist.control_session_ui.review_control_session",return_value=sentinel) as advanced:
                choice=review_standard_control_session(self.root,selected_structural_label="Exact reviewed app")
            self.assertFalse(failures)
            if caption=="Cancel":
                self.assertIsNone(choice)
                advanced.assert_not_called()
            elif caption=="Advanced":
                self.assertIs(choice,sentinel)
                advanced.assert_called_once_with(self.root,selected_structural_label="Exact reviewed app")
            else:
                self.assertEqual(choice,standard_control_choices(None,selected_label="Exact reviewed app",extended_local=True))
                advanced.assert_not_called()

    @staticmethod
    def _children(widget):
        for child in widget.winfo_children():
            yield child
            yield from ActualConsentModalTests._children(child)

    def _modal_interaction(self, interaction, **review_args):
        errors=[]
        deadline=time.monotonic()+4.0
        def callback():
            dialogs=[w for w in self.root.winfo_children() if isinstance(w,tk.Toplevel)]
            children=list(self._children(dialogs[0])) if len(dialogs)==1 else []
            footer=[w for w in children if isinstance(w,ttk.Button)
                    and w.cget("text") in ("Arm this exact session","Cancel")]
            ready=(len(footer)==2 and all(w.winfo_ismapped() and w.winfo_viewable()
                    and w.winfo_width()>1 and w.winfo_height()>1 for w in footer)
                   and not any("disabled" in w.state() for w in footer))
            # Both actual child windows can map after their Toplevel. Poll
            # readiness for a finite period, then retain strict assertions.
            if not ready and time.monotonic()<deadline:
                self.root.after(25,callback)
                return
            try:
                self.assertEqual(len(dialogs),1)
                self.assertTrue(dialogs[0].winfo_viewable(),"Consent modal never mapped")
                self.assertTrue(ready,"Both consent footer controls must map and be usable")
                interaction(dialogs[0],children)
            except BaseException as exc:
                errors.append(exc)
            finally:
                for dialog in dialogs:
                    if dialog.winfo_exists():
                        dialog.destroy()
        self.root.after(150, callback)
        self.assertIsNone(review_control_session(self.root,**review_args))
        if errors:
            raise errors[0]

    def test_close_without_arm_returns_none_and_no_authority(self):
        def cancel(dialog, children):
            btn=next(w for w in children if isinstance(w,ttk.Button) and w.cget("text")=="Cancel")
            self.assertTrue(btn.winfo_viewable())
            btn.invoke()
        self._modal_interaction(cancel)

    def test_actual_pair_scope_explicit_and_revokes_continuous_frame_option(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            structural=find(ttk.Checkbutton,"Allow structural control")
            pair=find(ttk.Checkbutton,"Also authorize the exact previously pinned")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            hands=find(ttk.Checkbutton,"Allow hands-free microphone")
            live=find(ttk.Checkbutton,"Share fresh live scoped frames")
            cancel=find(ttk.Button,"Cancel")
            titles=[w.cget("text") for w in children if isinstance(w,ttk.Label)]
            self.assertIn("Current window: Reviewed Settings",titles)
            self.assertIn("Pinned window: Reviewed File Explorer",titles)
            self.assertIn("disabled",pair.state())
            structural.invoke()
            self.assertNotIn("disabled",pair.state())
            self.assertNotIn("selected",pair.state())
            frames.invoke()
            hands.invoke()
            self.assertNotIn("disabled",live.state())
            live.invoke()
            self.assertIn("selected",live.state())
            pair.invoke()
            self.assertIn("disabled",live.state())
            self.assertNotIn("selected",live.state())
            structural.invoke()
            self.assertIn("disabled",pair.state())
            self.assertNotIn("selected",pair.state())
            cancel.invoke()
        self._modal_interaction(interact,selected_structural_label="Reviewed Settings",
                                pinned_structural_label="Reviewed File Explorer")

    def test_actual_ordered_set_lists_all_aliases_and_disables_live_frames(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            structural=find(ttk.Checkbutton,"Allow structural control")
            opted=find(ttk.Checkbutton,"Also authorize this exact ordered set")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            hands=find(ttk.Checkbutton,"Allow hands-free microphone")
            live=find(ttk.Checkbutton,"Share fresh live scoped frames")
            cancel=find(ttk.Button,"Cancel")
            titles=[w.cget("text") for w in children if isinstance(w,ttk.Label)]
            for title in ("Current window: Reviewed Settings",
                          "Pinned window 1: Reviewed Explorer",
                          "Pinned window 2: Reviewed Calculator",
                          "Pinned window 3: Reviewed Clock"):
                self.assertIn(title,titles)
            self.assertIn("disabled",opted.state())
            structural.invoke()
            self.assertNotIn("disabled",opted.state())
            self.assertNotIn("selected",opted.state())
            frames.invoke()
            hands.invoke()
            live.invoke()
            self.assertIn("selected",live.state())
            opted.invoke()
            self.assertIn("selected",opted.state())
            self.assertIn("disabled",live.state())
            self.assertNotIn("selected",live.state())
            structural.invoke()
            self.assertIn("disabled",opted.state())
            self.assertNotIn("selected",opted.state())
            cancel.invoke()
        self._modal_interaction(interact,selected_structural_label="Reviewed Settings",
            pinned_structural_labels=("Reviewed Explorer","Reviewed Calculator","Reviewed Clock"))

    def test_actual_selected_direct_summary_is_single_target_and_disables_live_frames(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            structural=find(ttk.Checkbutton,"Allow structural control")
            direct=find(ttk.Checkbutton,"Optional direct visible-content summary")
            pair=find(ttk.Checkbutton,"Also authorize the exact previously pinned")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            hands=find(ttk.Checkbutton,"Allow hands-free microphone")
            live=find(ttk.Checkbutton,"Share fresh live scoped frames")
            folder=find(ttk.Button,"Choose existing dedicated folder")
            exact=find(ttk.Button,"Choose exact new .txt")
            cancel=find(ttk.Button,"Cancel")
            self.assertIn("disabled",direct.state())
            structural.invoke()
            self.assertIn("disabled",direct.state())
            frames.invoke()
            hands.invoke()
            live.invoke()
            self.assertIn("selected",live.state())
            self.assertNotIn("disabled",direct.state())
            self.assertNotIn("selected",direct.state())
            direct.invoke()
            self.assertIn("selected",direct.state())
            self.assertNotIn("disabled",folder.state())
            self.assertIn("disabled",exact.state())
            self.assertIn("disabled",live.state())
            self.assertNotIn("selected",live.state())
            pair.invoke()
            # Changing the window grant revokes prior singleton export.
            self.assertNotIn("disabled",direct.state())
            self.assertNotIn("selected",direct.state())
            self.assertIn("disabled",folder.state())
            current_export=find(ttk.Checkbutton,"Allow summary export from current window:")
            pinned_export=find(ttk.Checkbutton,"Allow summary export from pinned window:")
            self.assertIn("disabled",current_export.state())
            direct.invoke()
            self.assertNotIn("disabled",current_export.state())
            self.assertNotIn("selected",current_export.state())
            self.assertNotIn("selected",pinned_export.state())
            self.assertIn("disabled",folder.state())
            pinned_export.invoke()
            self.assertIn("selected",pinned_export.state())
            self.assertNotIn("disabled",folder.state())
            self.assertIn("disabled",live.state())
            compare=find(ttk.Checkbutton,"Allow explicit comparison of retained summaries")
            self.assertIn("disabled",compare.state())
            current_export.invoke()
            self.assertNotIn("disabled",compare.state())
            self.assertNotIn("selected",compare.state())
            compare.invoke()
            self.assertIn("selected",compare.state())
            current_export.invoke()
            self.assertIn("disabled",compare.state())
            self.assertNotIn("selected",compare.state())
            pair.invoke()
            self.assertNotIn("selected",direct.state())
            self.assertNotIn("selected",pinned_export.state())
            self.assertIn("disabled",folder.state())
            cancel.invoke()
        self._modal_interaction(interact,selected_structural_label="Reviewed Reader",
                                pinned_structural_label="Reviewed Clock")

    def test_actual_unified_consent_clears_prior_grants_and_requires_two_separate_checks(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            unified=find(ttk.Checkbutton,"Optional unified session")
            chrome=find(ttk.Checkbutton,"Isolated ordinary browser")
            editor=find(ttk.Checkbutton,"Fresh blank Notepad")
            structural=find(ttk.Checkbutton,"Allow structural control")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            selected_frames=find(ttk.Checkbutton,"Unified: allow fresh reviewed")
            browser_frames=find(ttk.Checkbutton,"Unified: allow fresh isolated")
            arm=find(ttk.Button,"Arm this exact session")
            cancel=find(ttk.Button,"Cancel")
            self.assertNotIn("selected",unified.state())
            self.assertIn("selected",chrome.state())
            self.assertIn("selected",editor.state())
            unified.invoke()
            self.assertNotIn("selected",chrome.state())
            self.assertNotIn("selected",editor.state())
            self.assertNotIn("selected",structural.state())
            self.assertIn("disabled",frames.state())
            chrome.invoke()
            structural.invoke()
            self.assertIn("selected",chrome.state())
            self.assertIn("selected",structural.state())
            self.assertNotIn("disabled",selected_frames.state())
            self.assertNotIn("disabled",browser_frames.state())
            self.assertNotIn("selected",selected_frames.state())
            self.assertNotIn("selected",browser_frames.state())
            selected_frames.invoke()
            self.assertNotIn("selected",frames.state())
            arm.invoke()
            self.assertTrue(dialog.winfo_exists())
            browser_frames.invoke()
            self.assertIn("selected",frames.state())
            unified.invoke()
            self.assertNotIn("selected",chrome.state())
            self.assertNotIn("selected",structural.state())
            self.assertNotIn("selected",frames.state())
            self.assertIn("disabled",selected_frames.state())
            self.assertIn("disabled",browser_frames.state())
            cancel.invoke()
        self._modal_interaction(interact,selected_structural_label="Reviewed Explorer")

    def test_actual_unified_live_opt_ins_independent_and_selected_pair_disables_only_selected(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            unified=find(ttk.Checkbutton,"Optional unified session")
            chrome=find(ttk.Checkbutton,"Isolated ordinary browser")
            structural=find(ttk.Checkbutton,"Allow structural control")
            pair=find(ttk.Checkbutton,"Also authorize the exact previously pinned")
            selected_frames=find(ttk.Checkbutton,"Unified: allow fresh reviewed")
            browser_frames=find(ttk.Checkbutton,"Unified: allow fresh isolated")
            hands=find(ttk.Checkbutton,"Allow hands-free microphone")
            browser_live=find(ttk.Checkbutton,"Unified: stream fresh isolated")
            selected_live=find(ttk.Checkbutton,"Unified: stream fresh exact")
            cancel=find(ttk.Button,"Cancel")
            self.assertIn("disabled",browser_live.state())
            self.assertIn("disabled",selected_live.state())
            unified.invoke(); chrome.invoke(); structural.invoke()
            selected_frames.invoke(); browser_frames.invoke(); hands.invoke()
            self.assertNotIn("disabled",browser_live.state())
            self.assertNotIn("disabled",selected_live.state())
            self.assertNotIn("selected",browser_live.state())
            self.assertNotIn("selected",selected_live.state())
            browser_live.invoke(); selected_live.invoke()
            self.assertIn("selected",browser_live.state())
            self.assertIn("selected",selected_live.state())
            pair.invoke()
            self.assertIn("disabled",selected_live.state())
            self.assertNotIn("selected",selected_live.state())
            self.assertIn("selected",browser_live.state())
            browser_frames.invoke()
            self.assertIn("disabled",browser_live.state())
            self.assertNotIn("selected",browser_live.state())
            cancel.invoke()
        self._modal_interaction(interact,selected_structural_label="Reviewed Reader",
                                pinned_structural_label="Reviewed Clock")

    def test_actual_direct_mode_requires_frame_consent_and_excludes_editor(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            direct=find(ttk.Checkbutton,"Optional direct summary file")
            editor=find(ttk.Checkbutton,"Fresh blank Notepad")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            folder=find(ttk.Button,"Choose existing dedicated folder")
            exact=find(ttk.Button,"Choose exact new .txt")
            cancel=find(ttk.Button,"Cancel")
            self.assertIn("disabled",direct.state())
            self.assertIn("selected",editor.state())
            frames.invoke()
            self.assertNotIn("disabled",direct.state())
            direct.invoke()
            self.assertIn("selected",direct.state())
            self.assertIn("disabled",editor.state())
            self.assertNotIn("selected",editor.state())
            self.assertIn("disabled",exact.state())
            self.assertNotIn("disabled",folder.state())
            frames.invoke()
            self.assertIn("disabled",direct.state())
            self.assertNotIn("selected",direct.state())
            self.assertIn("disabled",folder.state())
            cancel.invoke()
        self._modal_interaction(interact)

    def test_actual_compound_scope_requires_folder_and_revokes_on_host_change(self):
        def interact(dialog,children):
            find=lambda kind,caption:next(w for w in children if isinstance(w,kind)
                                          and w.cget("text").startswith(caption))
            direct=find(ttk.Checkbutton,"Optional direct summary file")
            compound=find(ttk.Checkbutton,"Allow bounded compound public research")
            comparison=find(ttk.Checkbutton,"Allow explicit compound research comparison")
            frames=find(ttk.Checkbutton,"Allow fresh frames")
            folder=find(ttk.Button,"Choose existing dedicated folder")
            cancel=find(ttk.Button,"Cancel")
            host=next(w for w in children if isinstance(w,ttk.Entry) and w.get()=="www.google.com")
            self.assertIn("disabled",compound.state())
            self.assertIn("disabled",comparison.state())
            frames.invoke(); direct.invoke()
            self.assertIn("disabled",compound.state())
            with tempfile.TemporaryDirectory() as directory:
                # Real Tk control/real ordinary directory, injected local chooser
                # response to avoid requiring a physical human in CI.
                with patch("skydive_assist.control_session_ui.filedialog.askdirectory",return_value=directory):
                    folder.invoke()
                self.assertNotIn("disabled",compound.state())
                self.assertNotIn("selected",compound.state())
                compound.invoke()
                self.assertIn("selected",compound.state())
                self.assertNotIn("disabled",comparison.state())
                self.assertNotIn("selected",comparison.state())
                comparison.invoke()
                self.assertIn("selected",comparison.state())
                host.insert("end",",docs.python.org")
                self.assertNotIn("selected",compound.state())
                self.assertIn("disabled",comparison.state())
                self.assertNotIn("selected",comparison.state())
                compound.invoke()
                comparison.invoke()
                frames.invoke()
                self.assertIn("disabled",compound.state())
                self.assertNotIn("selected",compound.state())
                self.assertIn("disabled",comparison.state())
                self.assertNotIn("selected",comparison.state())
                cancel.invoke()
        self._modal_interaction(interact)

    def test_arm_button_visible_but_unchecked_consent_does_not_return(self):
        def interact(dialog, children):
            arm=next(w for w in children if isinstance(w,ttk.Button) and w.cget("text")=="Arm this exact session")
            cancel=next(w for w in children if isinstance(w,ttk.Button) and w.cget("text")=="Cancel")
            self.assertTrue(arm.winfo_viewable())
            self.assertTrue(cancel.winfo_viewable())
            # Viewable alone does not prove the footer is inside the client.
            for btn in (arm,cancel):
                self.assertGreater(btn.winfo_width(),1)
                self.assertGreater(btn.winfo_height(),1)
                self.assertGreaterEqual(btn.winfo_rooty(),dialog.winfo_rooty())
                self.assertLessEqual(btn.winfo_rooty()+btn.winfo_height(),
                                     dialog.winfo_rooty()+dialog.winfo_height())
            arm.invoke()
            self.assertTrue(dialog.winfo_exists())
            cancel.invoke()
        self._modal_interaction(interact)
