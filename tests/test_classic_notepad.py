"""Optional genuine native Notepad integration, not a mock or simulation."""
import io
import os
import sys
import unittest
from unittest.mock import patch

from PIL import Image
from skydive_assist.classic_notepad import (
    BLANK_TITLE, ClassicNotepadTarget, ClassicNotepadUnavailable,
    _blank_title, _minimal_environment,
)
from skydive_assist.session import Action, Rejected, Session
from skydive_assist.win32 import set_dpi_awareness


class ClassicNotepadBoundaryTests(unittest.TestCase):
    def test_title_allows_only_original_blank_title(self):
        self.assertTrue(_blank_title(BLANK_TITLE))
        self.assertTrue(_blank_title("*" + BLANK_TITLE))
        for title in ("", "**" + BLANK_TITLE, "some.txt - Notepad", "*some.txt - Notepad",
                      "Untitled - Other", "Old draft - Notepad"):
            with self.subTest(title=title):
                self.assertFalse(_blank_title(title))

    def test_spawn_environment_omits_provider_secrets_and_python_injection(self):
        with patch.dict(os.environ, {"SystemRoot": "C:\\Windows", "GEMINI_API_KEY": "fake",
                                     "OPENAI_API_KEY": "fake", "OTHER_TOKEN": "fake",
                                     "PYTHONPATH": "untrusted"}, clear=True):
            self.assertEqual({key.upper(): value for key,value in _minimal_environment().items()}, {"SYSTEMROOT": "C:\\Windows"})


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AERO_TEST_CLASSIC_NOTEPAD") == "1",
                     "Opt-in Windows graphical CI (AERO_TEST_CLASSIC_NOTEPAD=1) required")
class NativeClassicNotepadTests(unittest.TestCase):
    def test_new_blank_native_notepad_edit_and_detach(self):
        # This test never inspects or attaches any existing editor process. If
        # modern Notepad is launched through a handoff the production target
        # rejects it, and no test action is reported as passing.
        set_dpi_awareness()
        try:
            target = ClassicNotepadTarget()
        except ClassicNotepadUnavailable as exc:
            self.skipTest(str(exc))

        def cleanup():
            target.close()
            # This opt-in hosted test owns a synthetic, unsaved process only.
            # Never terminate any discovered/other Notepad process. Production
            # close() always leaves the user's editor open.
            if target.proc.poll() is None:
                target.proc.terminate()
                target.proc.wait(timeout=5)
        self.addCleanup(cleanup)
        session = Session()
        session.select(target)

        initial, revision, generation = session.capture()
        with Image.open(io.BytesIO(initial.png)) as image:
            self.assertEqual(image.size, (initial.width, initial.height))
        self.assertEqual(initial.controls, ("note",))
        self.assertEqual(target.state(), {"note": ""})

        # A count/reset click does not exist in Notepad and cannot be approved.
        with self.assertRaises(Rejected):
            session.propose(Action("click", "count"), revision, generation)
        self.assertEqual(target.state(), {"note": ""})

        note = "Aero native integration\nSecond line"
        proposal = session.propose(Action("type", "note", note), revision, generation)
        self.assertEqual(target.state(), {"note": ""})
        session.approve(proposal.token)
        self.assertEqual(target.state(), {"note": note})
        self.assertNotEqual(target.capture().digest, initial.digest)
        with self.assertRaises(Rejected):
            session.approve(proposal.token)

        fresh, revision, generation = session.capture()
        pending = session.propose(Action("type", "note", "stale write"), revision, generation)
        target.import_note_by_user("New manually selected test note")
        with self.assertRaises(Rejected):
            session.approve(pending.token)
        self.assertEqual(target.state(), {"note": "New manually selected test note"})
        with self.assertRaises(Rejected):
            target.execute(Action("type", "note", "stale direct write"), fresh)

        target.close()
        self.assertIsNone(target.proc.poll(), "Detaching must leave the user's draft running")
        with self.assertRaises(Rejected):
            target.capture()
