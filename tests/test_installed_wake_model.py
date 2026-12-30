"""Portable installed model tree checks; synthetic files are not a Vosk model."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skydive_assist import installed_wake_model as bundle
from skydive_assist.session import Rejected
from skydive_assist import offline_wake_selftest


class InstalledWakeModelTests(unittest.TestCase):
    def fixture(self,root):
        root=Path(root)
        model=root/"models"/bundle.MODEL_NAME
        files={"am/final.mdl":b"synthetic payload","conf/model.conf":b"synthetic config",
               "conf/mfcc.conf":b"synthetic mfcc","graph/HCLr.fst":b"synthetic HCLr",
               "graph/Gr.fst":b"synthetic Gr","README":b"synthetic notice"}
        for name,data in files.items():
            path=model/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        manifest=model.parent/bundle._MANIFEST
        obj={"model":bundle.MODEL_NAME,"archive_sha256":bundle.ARCHIVE_SHA256,
             "files":{name:hashlib.sha256(data).hexdigest() for name,data in files.items()}}
        manifest.write_text(json.dumps(obj),encoding="utf-8")
        return model,manifest,obj

    def test_windows_reserved_device_and_trailing_aliases_rejected(self):
        for name in ("am/CON","am/con.txt","graph/AUX.fst","PRN.json","nul.anything.more",
                     "am/COM1.mdl","graph/lpt9.fst","CONIN$","CONOUT$","am/model.","am/model "):
            with self.subTest(name=name):self.assertFalse(bundle._valid_name(name))
        for name in ("am/final.mdl","graph/HCLr.fst","graph/ordinary-com1.fst","README"):
            self.assertTrue(bundle._valid_name(name))
    def test_exact_tree_returns_fixed_model_only(self):
        with TemporaryDirectory() as root:
            model,_,_=self.fixture(root)
            self.assertEqual(bundle._validate_bundled_tree(root),model)
            with patch.object(bundle,"_fixed_candidate",return_value=model):
                self.assertEqual(bundle.bundled_model_dir(),str(model))

    def test_changed_missing_extra_wrong_manifest_and_no_silent_fallback(self):
        for mode in ("changed","missing","extra","wrong_hash","duplicate_name","path_escape","missing_required","empty_required"):
            with self.subTest(mode=mode),TemporaryDirectory() as root:
                model,manifest,obj=self.fixture(root)
                if mode=="changed":(model/"am/final.mdl").write_bytes(b"changed")
                elif mode=="missing":(model/"README").unlink()
                elif mode=="extra":(model/"unexpected").write_bytes(b"x")
                elif mode=="wrong_hash":obj["archive_sha256"]="0"*64
                elif mode=="duplicate_name":obj["files"]["readme"]=obj["files"]["README"]
                elif mode=="path_escape":obj["files"]["../outside"]="0"*64
                elif mode=="missing_required":obj["files"].pop("am/final.mdl")
                elif mode=="empty_required":
                    (model/"am/final.mdl").write_bytes(b"")
                    obj["files"]["am/final.mdl"]=hashlib.sha256(b"").hexdigest()
                manifest.write_text(json.dumps(obj),encoding="utf-8")
                with self.assertRaises(Rejected):bundle._validate_bundled_tree(root)
                with patch.object(bundle,"_fixed_candidate",return_value=model):
                    self.assertIsNone(bundle.bundled_model_dir())
                    with self.assertRaises(Rejected):bundle.verify_selected_bundled_path(str(model))

    def test_symlink_or_reparse_file_never_follows_model_outside_scope(self):
        with TemporaryDirectory() as root:
            model,_,_=self.fixture(root)
            outside=Path(root)/"outside"
            outside.write_bytes(b"synthetic payload")
            (model/"am/final.mdl").unlink()
            try:(model/"am/final.mdl").symlink_to(outside)
            except (OSError,NotImplementedError):self.skipTest("Local symlink unavailable")
            with self.assertRaises(Rejected):bundle._validate_bundled_tree(root)

    def test_nonfrozen_or_nonwindows_does_not_search_cwd_or_env(self):
        with patch.object(bundle.sys,"frozen",False,create=True):
            self.assertIsNone(bundle.bundled_model_dir())
        with patch.object(bundle.sys,"platform","linux"),patch.object(bundle.sys,"frozen",True,create=True):
            self.assertIsNone(bundle.bundled_model_dir())

    def test_explicit_external_folder_does_not_inherit_bundled_grant(self):
        with TemporaryDirectory() as root:
            model,_,_=self.fixture(root)
            external=Path(root)/"external"
            external.mkdir()
            (model/"README").write_bytes(b"corrupt")
            with patch.object(bundle,"_fixed_candidate",return_value=model):
                bundle.verify_selected_bundled_path(str(external)) # separate explicit local folder

    def test_installed_acoustic_cli_refuses_nonfrozen_source_before_model_load(self):
        with patch.object(offline_wake_selftest.sys,"frozen",False,create=True), \
                patch.object(offline_wake_selftest,"bundled_model_dir") as resolver:
            self.assertEqual(offline_wake_selftest.run_wake_selftest("untrusted"),2)
            resolver.assert_not_called()
