"""Actual Linux workspace I/O plus explicit portable validation/denial tests.

These tests use real disposable local directories, actual exclusive creates,
actual bytes and hashes. Cancellation/readback faults are injected only to
exercise failure paths; no Windows native or provider success asserted here.
"""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from skydive_assist.session import Rejected
from skydive_assist.workspace_output import (WorkspaceOutput, WorkspaceEvidence,
    parse_relative, validate_parts, validate_text, MAX_TEXT_BYTES, MAX_REVIEW_AGE)


class ValidationTests(unittest.TestCase):
    def test_plain_relative_unicode_and_exact_utf8(self):
        self.assertEqual(parse_relative(r"Learning\हिन्दी.txt","text"),("Learning","हिन्दी.txt"))
        self.assertEqual(validate_text("Line 1\r\nनमस्ते\t!"),"Line 1\r\nनमस्ते\t!".encode())
        self.assertEqual(validate_text(""),b"")

    def test_reject_transversal_devices_aliases_and_unsafe_text(self):
        for bad in ("", "/absolute.txt", r"\root.txt", r"C:\out.txt", "../escape.txt", "folder/../escape.txt",
                    "dir//text.txt", "dir/./text.txt", "NUL.txt", "CON", "COM1.txt", "LPT².txt", "a:stream.txt",
                    "~SHORT.txt", "file.txt ", ".hidden.txt", " folder.txt", "x\x00.txt", "a?.txt", "a.exe",
                    "e\u0301.txt", "a/b/", "/"):
            with self.subTest(bad=bad),self.assertRaises(Rejected):parse_relative(bad,"text")
        for bad in ((),["x"],("x",)*9,("x"*129,), (1,), ("a/b",), ("a\\b",)):
            with self.subTest(bad=bad),self.assertRaises(Rejected):validate_parts(bad)
        for bad in ("a\x00", "a\x1b", "\ud800", "x"*(MAX_TEXT_BYTES+1), "न"*(MAX_TEXT_BYTES//2), b"x"):
            with self.subTest(bad=bad),self.assertRaises(Rejected):validate_text(bad)


@unittest.skipUnless(sys.platform=="linux" and os.geteuid()!=0,"Actual non-admin Linux no-follow filesystem integration")
class RealLinuxOutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.root=self.base/"Workspace"
        self.root.mkdir(mode=0o700)
        self.core=WorkspaceOutput(str(self.root))
        self.addCleanup(self.core.close)

    def output(self,kind,relative,text="",cancelled=lambda:False):
        review=self.core.prepare(kind,relative,text)
        approval=self.core.approve(review,confirmed=True)
        return self.core.execute(review,approval,cancelled=cancelled)

    def test_actual_text_unique_verified_bytes_in_explicit_existing_folder(self):
        # The test fixture creates this directory, not the output backend.
        # Linux cannot attest a newly created directory's identity atomically.
        learning=self.root/"Learning"
        learning.mkdir(mode=0o700)
        self.core.close();self.core.close()  # idempotent
        self.core=WorkspaceOutput(str(learning));self.addCleanup(self.core.close)
        text="Real exact output\nनमस्ते\r\n"
        r=self.output("text","notes.txt",text)
        actual=(learning/"notes.txt").read_bytes()
        self.assertEqual(actual,text.encode())
        self.assertEqual(r,WorkspaceEvidence(("notes.txt",),"text",len(actual),sha256(actual).hexdigest()))
        with self.assertRaises(Rejected):self.core.prepare("text","another.txt","x")
        self.assertFalse((learning/"another.txt").exists())

    def test_linux_directory_creation_refused_before_same_uid_substitution_hook(self):
        # If a vulnerable mkdir-then-open implementation creates Target,
        # the callback moves the new directory and substitutes an existing
        # empty directory. The fail-closed backend must never call mkdir or
        # the actor, or claim success for the preexisting inode.
        existing=self.root/"Existing"
        existing.mkdir(mode=0o700)
        original=existing.stat().st_ino
        target=self.root/"Target"
        created=[]
        real_mkdir=os.mkdir
        def mkdir_hook(*args,**kwargs):
            result=real_mkdir(*args,**kwargs)
            created.append(True)
            return result
        def actor():
            if created:
                target.rename(self.root/"Newly-created-moved")
                existing.rename(target)
            return False
        with patch("skydive_assist.workspace_output.os.mkdir",side_effect=mkdir_hook) as mkdir:
            with self.assertRaisesRegex(Rejected,"directory creation is unavailable"):
                self.core.prepare("directory","Target")
            with self.assertRaisesRegex(Rejected,"directory creation is unavailable"):
                self.core._backend.create_directory(("Target",),cancelled=actor)
            mkdir.assert_not_called()
        self.assertEqual(created,[])
        self.assertFalse(target.exists())
        self.assertEqual(existing.stat().st_ino,original)

    def test_existing_file_and_directory_preserved(self):
        existing=self.root/"notes.txt";existing.write_bytes(b"preserve me")
        with self.assertRaises(Rejected):self.output("text","notes.txt","do not overwrite")
        self.assertEqual(existing.read_bytes(),b"preserve me")
        folder=self.root/"Folder";folder.mkdir(mode=0o700)
        self.core=WorkspaceOutput(str(self.root));self.addCleanup(self.core.close)
        with self.assertRaises(Rejected):self.output("directory","Folder")
        self.assertTrue(folder.is_dir())

    def test_relative_parent_must_exist_no_automatic_recursive_create(self):
        with self.assertRaises(Rejected):self.output("text","missing/file.txt","body")
        self.assertFalse((self.root/"missing").exists())

    def test_symlink_destination_and_parent_cannot_escape(self):
        outside=self.base/"Outside";outside.mkdir(mode=0o700)
        sentinel=outside/"unchanged.txt";sentinel.write_bytes(b"sentinel")
        (self.root/"link").symlink_to(outside,target_is_directory=True)
        with self.assertRaises(Rejected):self.output("text","link/new.txt","body")
        self.assertFalse((outside/"new.txt").exists())
        self.core=WorkspaceOutput(str(self.root));self.addCleanup(self.core.close)
        (self.root/"dest.txt").symlink_to(sentinel)
        with self.assertRaises(Rejected):self.output("text","dest.txt","body")
        self.assertEqual(sentinel.read_bytes(),b"sentinel")
        self.assertTrue((self.root/"dest.txt").is_symlink())
        link_root=self.base/"LinkRoot";link_root.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(Rejected):WorkspaceOutput(str(link_root))

    def test_existing_subfolder_requires_new_root_and_link_replacement_rejected(self):
        parent=self.root/"Notes";parent.mkdir(mode=0o700)
        outside=self.base/"Outside";outside.mkdir(mode=0o700)
        # Nested paths are blocked on Linux rather than assuming a dir_fd
        # parent cannot be renamed outside its selected root concurrently.
        with self.assertRaisesRegex(Rejected,"direct child"):
            self.core.prepare("text","Notes/a.txt","summary")
        self.core.close()
        self.core=WorkspaceOutput(str(parent));self.addCleanup(self.core.close)
        review=self.core.prepare("text","a.txt","summary")
        approval=self.core.approve(review,confirmed=True)
        parent.rename(self.root/"OldNotes")
        parent.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(Rejected):self.core.execute(review,approval)
        self.assertFalse((outside/"a.txt").exists())
        self.assertFalse((self.root/"OldNotes"/"a.txt").exists())

    def test_root_identity_replaced_after_approval(self):
        review=self.core.prepare("text","a.txt","content")
        approval=self.core.approve(review,confirmed=True)
        old=self.base/"OldWorkspace";self.root.rename(old)
        self.root.mkdir(mode=0o700)
        with self.assertRaises(Rejected):self.core.execute(review,approval)
        self.assertFalse((self.root/"a.txt").exists())
        self.assertFalse((old/"a.txt").exists())

    def test_no_local_approval_or_forged_approval_no_output(self):
        review=self.core.prepare("text","a.txt","content")
        with self.assertRaises(Rejected):self.core.approve(review,confirmed=1)
        approval=self.core.approve(review,confirmed=True)
        with self.assertRaises(Rejected):self.core.execute(review,replace(approval))
        self.assertFalse((self.root/"a.txt").exists())
        with self.assertRaises(Rejected):self.core.execute(review,approval)

    def test_review_changed_or_expired_cannot_reuse_approval(self):
        review=self.core.prepare("text","old.txt","old")
        approval=self.core.approve(review,confirmed=True)
        self.core.prepare("text","new.txt","new")
        with self.assertRaises(Rejected):self.core.execute(review,approval)
        self.assertEqual(list(self.root.iterdir()),[])
        now=[100.]
        self.core=WorkspaceOutput(str(self.root),clock=lambda:now[0]);self.addCleanup(self.core.close)
        review=self.core.prepare("text","stale.txt","body")
        approval=self.core.approve(review,confirmed=True)
        now[0]+=MAX_REVIEW_AGE+1
        with self.assertRaises(Rejected):self.core.execute(review,approval)
        self.assertFalse((self.root/"stale.txt").exists())

    def test_cancel_before_creation_no_file(self):
        with self.assertRaises(Rejected):self.output("text","cancelled.txt","body",cancelled=lambda:True)
        self.assertFalse((self.root/"cancelled.txt").exists())

    def test_cancellation_after_actual_partial_write_no_false_success_no_delete(self):
        cancelled=[False]
        real_write=os.write
        def write_then_cancel(fd,data):
            result=real_write(fd,data)
            cancelled[0]=True
            return result
        with patch("skydive_assist.workspace_output.os.write",side_effect=write_then_cancel):
            with self.assertRaisesRegex(Rejected,"may have been created"):
                self.output("text","partial.txt","a"*5000,cancelled=lambda:cancelled[0])
        path=self.root/"partial.txt"
        self.assertTrue(path.is_file())  # never automatically delete after an effect
        self.assertEqual(path.read_bytes(),b"a"*4096)
        self.assertTrue(cancelled[0])

    def test_replaced_same_content_file_never_attests_other_object(self):
        # This deterministic same-UID actor replaces a newly created file
        # immediately before independent readback with a preexisting file
        # containing identical bytes. Keep the exclusive-create descriptor
        # open, so its identity cannot be recycled while verifying readback.
        target=self.root/"output.txt"
        replacement=self.root/"preexisting.txt"
        data=b"exact same bytes"
        replacement.write_bytes(data)
        replacement_identity=(replacement.stat().st_dev,replacement.stat().st_ino)
        writer=[None]
        original_identity=[None]
        attacked=[]
        real_open=os.open
        def open_with_actor(path,flags,*args,**kwargs):
            if path=="output.txt" and flags & os.O_EXCL:
                fd=real_open(path,flags,*args,**kwargs)
                writer[0]=fd
                st=os.fstat(fd)
                original_identity[0]=(st.st_dev,st.st_ino)
                return fd
            if path=="output.txt" and not flags & os.O_EXCL:
                self.assertIsNotNone(writer[0])
                st=os.fstat(writer[0])  # original writer MUST still be pinned
                self.assertEqual((st.st_dev,st.st_ino),original_identity[0])
                self.assertEqual(st.st_nlink,1)
                os.replace(replacement,target)  # test-only concurrent actor
                self.assertEqual(os.fstat(writer[0]).st_nlink,0)
                attacked.append(True)
            return real_open(path,flags,*args,**kwargs)
        with patch("skydive_assist.workspace_output.os.open",side_effect=open_with_actor):
            with self.assertRaisesRegex(Rejected,"may have been created"):
                self.output("text","output.txt",data.decode())
        self.assertEqual(attacked,[True])
        self.assertNotEqual(original_identity[0],replacement_identity)
        self.assertEqual((target.stat().st_dev,target.stat().st_ino),replacement_identity)
        self.assertEqual(target.read_bytes(),data)  # no auto-delete or overwrite cleanup

    def test_private_directory_mode_and_shared_parent_rejection(self):
        shared=self.root/"Shared";shared.mkdir(mode=0o700);shared.chmod(0o777)
        with self.assertRaises(Rejected):WorkspaceOutput(str(shared))
        self.assertFalse((shared/"file.txt").exists())

    def test_root_and_absolute_paths_not_accepted(self):
        with self.assertRaises(Rejected):WorkspaceOutput("/")
        with self.assertRaises(Rejected):WorkspaceOutput("relative-root")
        with self.assertRaises(Rejected):self.core.prepare("text",str(self.base/"escape.txt"),"body")
        self.assertFalse((self.base/"escape.txt").exists())


if __name__=="__main__":unittest.main()
