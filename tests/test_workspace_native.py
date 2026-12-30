"""Portable validation and genuine opt-in-free Windows temp-workspace tests.

No user files, provider, or external application are used. Windows cases
exercise actual NTFS and native handles; portable tests only validate inputs.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import unittest

from skydive_assist import workspace_native as native
from skydive_assist.session import Rejected


class WorkspaceNativeBoundary(unittest.TestCase):
    def test_root_rejects_paths_not_canonical_local_drive_subfolder(self):
        for value in (None, "", "relative", "C:", "C:\\", "C:folder", "C://folder",
                      r"\\server\share\Folder", r"\\?\C:\Folder", r"\\.\C:\Folder",
                      r"C:\Good\..\Else", r"C:\Good\.",r"C:\Good\\Bad",
                      r"C:\GOOD~1",r"C:\AUX",r"C:\LPT¹.txt","C:\\Bad ",
                      "C:\\A:stream","C:\\.hidden"):
            with self.subTest(value=value),self.assertRaises(Rejected):
                native._root_components(value)
        self.assertEqual(native._root_components(r"c:\Users\Example Folder"),("C:\\",("Users","Example Folder")))
        self.assertEqual(native._root_components("C:/Users/Example Folder"),("C:\\",("Users","Example Folder")))

    def test_windows_backend_does_not_simulate_on_other_platform(self):
        if sys.platform=="win32":
            return
        with self.assertRaisesRegex(Rejected,"requires Windows"):
            native.WorkspaceRoot(r"C:\Example")


@unittest.skipUnless(sys.platform=="win32","Actual Windows native filesystem test")
class ActualWindowsWorkspace(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix="AeroWorkspaceTest")
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.selected=self.base/"Selected"
        self.selected.mkdir()
        self.outside=self.base/"Outside"
        self.outside.mkdir()

    def test_actual_exclusive_directory_and_utf8_file_readback(self):
        content="अभ्यास • Python\r\nBonjour 😀\n"
        with native.WorkspaceRoot(str(self.selected)) as root:
            self.assertTrue(root.check())
            result=root.create_directory(("Learning",))
            self.assertEqual((result.kind,result.parts,result.size,result.sha256),
                             ("directory",("Learning",),0,None))
            self.assertTrue((self.selected/"Learning").is_dir())
            self.assertEqual(list((self.selected/"Learning").iterdir()),[])
            result=root.create_text(("Learning","Notes.txt"),content)
            data=content.encode("utf-8")
            self.assertEqual((result.kind,result.parts,result.size,result.sha256),
                             ("text",("Learning","Notes.txt"),len(data),sha256(data).hexdigest()))
            self.assertEqual((self.selected/"Learning"/"Notes.txt").read_bytes(),data)
            root.create_text(("Blank.txt",),"")
            self.assertEqual((self.selected/"Blank.txt").read_bytes(),b"")
            for action in (
                lambda:root.create_text(("Learning","Notes.txt"),"replacement"),
                lambda:root.create_text(("Learning","NOTES.TXT"),"replacement"),
                lambda:root.create_directory(("Learning",)),
                lambda:root.create_text(("Missing","New.txt"),"no auto parent"),
                lambda:root.create_text(("Learning","Notes.txt:other"),"stream"),
                lambda:root.create_text(("..","Outside","Escape.txt"),"escape"),
                lambda:root.create_text(("Learning","New.exe"),"executable"),
                lambda:root.create_text(("CON.txt",),"reserved"),
            ):
                with self.assertRaises(Rejected):
                    action()
            self.assertTrue(root.check())
        self.assertEqual((self.selected/"Learning"/"Notes.txt").read_bytes(),data)
        self.assertFalse((self.selected/"Missing").exists())
        self.assertEqual(list(self.outside.iterdir()),[])
        self.assertEqual(sorted(p.name for p in self.selected.iterdir()),["Blank.txt","Learning"])
        with self.assertRaises(Rejected):
            root.check()
        with self.assertRaises(Rejected):
            root.create_directory(("Closed",))

    def test_actual_junction_and_existing_file_link_never_followed(self):
        import _winapi
        destination=self.outside/"Original.txt"
        destination.write_text("outside",encoding="utf-8")
        junction=self.selected/"Junction"
        _winapi.CreateJunction(str(self.outside),str(junction))
        self.assertTrue(junction.is_dir())
        try:
            with native.WorkspaceRoot(str(self.selected)) as root:
                for action in (
                    lambda:root.create_text(("Junction","Escape.txt"),"escape"),
                    lambda:root.create_directory(("Junction","EscapeDir")),
                    lambda:root.create_directory(("Junction",)),
                ):
                    with self.assertRaises(Rejected):
                        action()
            with self.assertRaises(Rejected):
                native.WorkspaceRoot(str(junction))
            self.assertEqual(list(self.outside.iterdir()),[destination])
            self.assertEqual(destination.read_text(encoding="utf-8"),"outside")
        finally:
            junction.rmdir()  # remove owned test junction, never target directory

    def test_actual_file_and_directory_symlinks_refused(self):
        source=self.outside/"Original.txt"
        source.write_text("outside",encoding="utf-8")
        link=self.selected/"Existing.txt"
        folder_link=self.selected/"LinkDir"
        try:
            os.symlink(source,link)
            os.symlink(self.outside,folder_link,target_is_directory=True)
        except OSError as exc:
            if getattr(exc,"winerror",None)==1314:
                self.skipTest("Windows host has no symlink creation privilege/developer mode.")
            raise
        try:
            with native.WorkspaceRoot(str(self.selected)) as root:
                with self.assertRaises(Rejected):
                    root.create_text(("Existing.txt",),"replacement")
                with self.assertRaises(Rejected):
                    root.create_text(("LinkDir","Escape.txt"),"escape")
            with self.assertRaises(Rejected):
                native.WorkspaceRoot(str(folder_link))
            self.assertEqual(source.read_text(encoding="utf-8"),"outside")
            self.assertFalse((self.outside/"Escape.txt").exists())
        finally:
            link.unlink()
            folder_link.rmdir()

    def test_actual_root_pin_and_cancellation(self):
        moved=self.base/"Moved"
        with native.WorkspaceRoot(str(self.selected)) as root:
            with self.assertRaises(OSError):
                self.selected.rename(moved)
            self.assertTrue(root.check())
            with self.assertRaises(Rejected):
                root.create_directory(("Never",),cancelled=lambda:True)
            self.assertFalse((self.selected/"Never").exists())
            path=self.selected/"Cancelled.txt"
            with self.assertRaisesRegex(Rejected,"Output may have been created"):
                root.create_text(("Cancelled.txt",),"Never write",cancelled=path.exists)
            self.assertEqual(path.read_bytes(),b"")
            self.assertFalse(moved.exists())
        self.selected.rename(moved)
        self.assertTrue(moved.is_dir())


if __name__=="__main__":
    unittest.main()
