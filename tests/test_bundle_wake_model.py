"""Portable archive policy tests; fixtures do not represent the official model."""
import hashlib
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile


_SPEC=importlib.util.spec_from_file_location("bundle_wake_model",Path(__file__).resolve().parents[1]/"packaging"/"bundle_wake_model.py")
bundle=importlib.util.module_from_spec(_SPEC);_SPEC.loader.exec_module(bundle)


def archive(extra=(),omit=None):
    raw=BytesIO()
    with zipfile.ZipFile(raw,"w",zipfile.ZIP_DEFLATED) as out:
        for item in sorted(bundle._REQUIRED-{omit}):out.writestr(bundle.MODEL+"/"+item,b"model-fixture")
        out.writestr(bundle.MODEL+"/README",b"original notice bytes\n")
        for entry,data in extra:out.writestr(entry,data)
    return raw.getvalue()


class BundleWakeModelTests(unittest.TestCase):
    def entries(self,data):
        with zipfile.ZipFile(BytesIO(data)) as parsed:return bundle._entries(parsed)

    def test_complete_tree_exact_original_paths(self):
        entries=self.entries(archive())
        self.assertEqual({relative for _,_,relative in entries},bundle._REQUIRED|{"README"})

    def test_traversal_windows_alias_and_case_collision_rejected(self):
        for name in ("../escape","/absolute","C:/absolute",bundle.MODEL+"/../escape",bundle.MODEL+"/a:stream",
                     bundle.MODEL+"/file.",bundle.MODEL+"/file ",bundle.MODEL+"/AUX.txt",
                     bundle.MODEL+"/AM/final2.mdl",bundle.MODEL+"/readme",bundle.MODEL+"/README/subfile",
                     bundle.MODEL+"/CON .txt",bundle.MODEL+"/NUL .txt",bundle.MODEL+"/AUX .abc",
                     bundle.MODEL+"/COM1 .bin",bundle.MODEL+"/LPT2 .txt"):
            with self.subTest(name=name),self.assertRaises(ValueError):self.entries(archive(((name,b"bad"),)))

    def test_raw_backslash_zip_member_rejected_on_all_platforms(self):
        # ZipInfo/writestr may normalize '\\' when constructing a fixture on
        # Windows. Replace the same-length filename in both raw ZIP headers,
        # so the regression tests the actual malformed archive, not its writer.
        safe=(bundle.MODEL+"/a/evil").encode("ascii")
        malformed=(bundle.MODEL+"/a\\evil").encode("ascii")
        data=archive(((safe.decode("ascii"),b"bad"),))
        self.assertEqual(data.count(safe),2)
        data=data.replace(safe,malformed)
        self.assertEqual(data.count(malformed),2)
        with zipfile.ZipFile(BytesIO(data)) as parsed:
            self.assertIn(malformed.decode("ascii"),[member.orig_filename for member in parsed.infolist()])
            with self.assertRaises(ValueError):bundle._entries(parsed)

    def test_links_reparse_and_missing_required_components_rejected(self):
        for attributes in ((stat.S_IFLNK|0o777)<<16,0x400,(stat.S_IFIFO|0o600)<<16):
            item=zipfile.ZipInfo(bundle.MODEL+"/link");item.external_attr=attributes
            with self.assertRaises(ValueError):self.entries(archive(((item,b"target"),)))
        with self.assertRaises(ValueError):self.entries(archive(omit="am/final.mdl"))

    def test_archive_bounds(self):
        with patch.object(bundle,"_MAX_EXPANDED",10),self.assertRaises(ValueError):self.entries(archive())
        with patch.object(bundle,"_MAX_ENTRIES",2),self.assertRaises(ValueError):self.entries(archive())

    def test_hash_before_extract_and_exact_manifest_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);source=p/"model.zip";app=p/"application";app.mkdir()
            data=archive();source.write_bytes(data)
            with self.assertRaisesRegex(ValueError,"checksum"):
                bundle.extract_bundle(source,app)
            self.assertFalse((app/"models").exists())
            # Only the explicitly synthetic tests substitute a fixture hash;
            # production entry point always pins the real official archive.
            checksum=hashlib.sha256(data).hexdigest()
            with patch.object(bundle,"ARCHIVE_SHA256",checksum),patch("builtins.print"):
                bundle.extract_bundle(source,app)
                with self.assertRaisesRegex(ValueError,"overwrite"):bundle.extract_bundle(source,app)
            models=app/"models";root=models/bundle.MODEL
            manifest=json.loads((models/(bundle.MODEL+".sha256.json")).read_text())
            self.assertEqual(manifest["archive_sha256"],checksum)
            self.assertEqual(manifest["model"],bundle.MODEL)
            self.assertEqual({str(f.relative_to(root).as_posix()):hashlib.sha256(f.read_bytes()).hexdigest()
                              for f in root.rglob("*") if f.is_file()},manifest["files"])
            self.assertEqual((root/"README").read_bytes(),b"original notice bytes\n")


if __name__=="__main__":unittest.main()
