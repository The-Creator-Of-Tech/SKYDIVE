"""Actual file readback tests and native approved document workflow integration."""
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skydive_assist.document_workflow import (
    DocumentContext, DocumentWorkflow, _parent_snapshot, _require_local_windows_drive,
    _selected_path, _verify_saved_bytes,
)
from skydive_assist.notes import save_note
from skydive_assist.session import Action, Rejected, Session
from skydive_assist.win32 import WorkspaceTarget, set_dpi_awareness


class DocumentWorkflowBoundaryTests(unittest.TestCase):
    def test_requires_explicit_confirmation_and_actual_owned_target(self):
        with self.assertRaises(Rejected):
            DocumentWorkflow.begin(None)
        with self.assertRaises(Rejected):
            DocumentWorkflow.begin(None, confirmed=True)
        context = DocumentContext("task", "target", 1, 2, "Document")
        with self.assertRaises(FrozenInstanceError):
            context.target_id = "other"

    def test_real_exclusive_file_and_independent_exact_utf8_readback(self):
        with TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "selected.txt"
            note = "Aero draft\nदूसरी पंक्ति"
            expected = note.encode("utf-8")
            self.assertEqual(_selected_path(path), path)
            save_note(path, note)
            digest, count = _verify_saved_bytes(path, expected)
            self.assertEqual(digest, sha256(expected).hexdigest())
            self.assertEqual(count, len(expected))
            self.assertEqual(path.read_bytes(), expected)
            with self.assertRaises(Rejected):
                save_note(path, "Do not overwrite")
            self.assertEqual(path.read_bytes(), expected)
            # Exact readback also rejects equal-size but different bytes.
            with self.assertRaises(Rejected):
                _verify_saved_bytes(path, b"x" * len(expected))

    def test_relative_or_non_text_path_is_rejected(self):
        with self.assertRaises(Rejected):
            _selected_path("relative.txt")
        with TemporaryDirectory() as directory:
            with self.assertRaises(Rejected):
                _selected_path(Path(directory).resolve() / "not-text.py")
            with self.assertRaises(Rejected):
                _selected_path(Path(directory).resolve() / ".." / "other.txt")

    def test_windows_drive_type_gate_is_explicitly_local(self):
        # Pure policy unit test with a mocked GetDriveTypeW response. No Windows
        # drive access or actual network mapping is simulated as a real test.
        for result in (2, 3):
            with patch("skydive_assist.document_workflow._get_windows_drive_type", return_value=result) as query:
                _require_local_windows_drive("C:")
                query.assert_called_once_with("C:\\")
        for result in (0, 1, 4, 5, 6):
            with patch("skydive_assist.document_workflow._get_windows_drive_type", return_value=result):
                with self.assertRaises(Rejected):
                    _require_local_windows_drive("Z:")
        with patch("skydive_assist.document_workflow._get_windows_drive_type", side_effect=OSError):
            with self.assertRaises(Rejected):
                _require_local_windows_drive("Z:")

    def test_parent_replacement_after_validation_rejects_readback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            selected_parent = root / "selected"
            selected_parent.mkdir()
            output = selected_parent / "document.txt"
            initial_parents = _parent_snapshot(output)
            selected_parent.rename(root / "original")
            selected_parent.mkdir()
            # A different ordinary directory with the same lexical path and
            # matching file bytes is still not the initially approved identity.
            save_note(output, "matching bytes")
            with self.assertRaises(Rejected):
                _verify_saved_bytes(output, b"matching bytes", initial_parents)
            self.assertEqual(output.read_bytes(), b"matching bytes")

    @unittest.skipIf(sys.platform == "win32", "Creating Windows symlinks can require extra privileges")
    def test_parent_symlink_rejected_before_creation_or_readback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            actual = root / "actual"
            actual.mkdir()
            alias = root / "directory-link"
            alias.symlink_to(actual, target_is_directory=True)
            selected = alias / "nested.txt"
            with self.assertRaises(Rejected):
                _selected_path(selected)
            self.assertFalse((actual / selected.name).exists())
            save_note(actual / selected.name, "private")
            with self.assertRaises(Rejected):
                _verify_saved_bytes(selected, b"private")
            self.assertEqual((actual / selected.name).read_bytes(), b"private")

    @unittest.skipIf(sys.platform == "win32", "Creating Windows symlinks can require extra privileges")
    def test_readback_rejects_replacement_symlink(self):
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "real.txt"
            alias = Path(directory).resolve() / "alias.txt"
            target.write_bytes(b"private")
            alias.symlink_to(target)
            with self.assertRaises(Rejected):
                _verify_saved_bytes(alias, b"private")


@unittest.skipUnless(sys.platform == "win32", "Requires a real Windows graphical session")
class NativeDocumentWorkflowTests(unittest.TestCase):
    def test_approved_creation_revision_verified_save_and_no_overwrite(self):
        set_dpi_awareness()
        target = WorkspaceTarget()
        self.addCleanup(target.close)
        session = Session()
        session.select(target)
        workflow = DocumentWorkflow.begin(target, confirmed=True, purpose="Integration document")
        self.assertEqual(workflow.progress.stage, "blank")
        self.assertEqual(workflow.progress.revision, 0)
        self.assertEqual(target.state()["note"], "")

        def approve_text(text):
            frame, revision, generation = session.capture()
            self.assertEqual(frame.target, workflow.context.target_id)
            proposal = session.propose(Action("type", "note", text), revision, generation)
            native_before = target.state()["note"]
            with self.assertRaises(Rejected):
                workflow.apply_approved_edit(target, session, replace(proposal))
            self.assertEqual(target.state()["note"], native_before)
            progress = workflow.apply_approved_edit(target, session, proposal)
            self.assertEqual(target.state()["note"], text)
            self.assertEqual(progress.note_sha256, sha256(text.encode("utf-8")).hexdigest())
            return proposal, progress

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            output = root / "document.txt"
            with self.assertRaises(Rejected):
                workflow.save_verified(output, target)
            self.assertFalse(output.exists())

            old_proposal, progress = approve_text("First draft\nInitial notes")
            self.assertEqual((progress.stage, progress.revision), ("drafted", 1))
            with self.assertRaises(Rejected):
                workflow.apply_approved_edit(target, session, old_proposal)
            with self.assertRaises(Rejected):
                DocumentWorkflow.begin(target, confirmed=True)

            final_note = "Revised draft\nSecond line — verified"
            _, progress = approve_text(final_note)
            self.assertEqual((progress.stage, progress.revision), ("revised", 2))
            self.assertEqual(progress.note_chars, len(final_note))

            # User manually changes native document after approval; workflow
            # must not silently save content that was never tracked as approved.
            target.import_note_by_user("Untracked manual edit")
            with self.assertRaises(Rejected):
                workflow.save_verified(output, target)
            self.assertFalse(output.exists())
            _, progress = approve_text(final_note)
            self.assertEqual(progress.stage, "revised")

            # Caller cannot save another target's content against this task.
            with self.assertRaises(Rejected):
                workflow.save_verified(output, None)
            self.assertFalse(output.exists())
            existing = root / "existing.txt"
            existing.write_bytes(b"must keep this")
            with self.assertRaises(Rejected):
                workflow.save_verified(existing, target)
            self.assertEqual(existing.read_bytes(), b"must keep this")
            self.assertEqual(workflow.progress.stage, "revised")

            result = workflow.save_verified(output, target)
            expected = final_note.encode("utf-8")
            self.assertEqual(Path(result.path), output)
            self.assertEqual(result.bytes_written, len(expected))
            self.assertEqual(result.sha256, sha256(expected).hexdigest())
            self.assertEqual(output.read_bytes(), expected)
            self.assertEqual(result.progress.stage, "saved")
            self.assertEqual(workflow.progress.stage, "saved")
            self.assertEqual(workflow.cancel().stage, "saved")
            with self.assertRaises(Rejected):
                workflow.save_verified(root / "another.txt", target)
            self.assertFalse((root / "another.txt").exists())
