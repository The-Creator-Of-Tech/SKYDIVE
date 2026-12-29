import unittest
from skydive_assist.task_voice_review import match_task_to_transcript as match

class VoiceReviewTests(unittest.TestCase):
    def test_exact_supported_user_intent(self):
        self.assertTrue(match("open_notepad","","Please open Notepad"))
        self.assertTrue(match("notepad_draft","hello world","Open Notepad and type hello world"))
        self.assertTrue(match("notepad_draft","hello world","Type hello world","notepad"))
        self.assertTrue(match("chrome_search","python tutorials","Search Python tutorials"))
        self.assertTrue(match("open_chrome","","Chrome kholo"))
        self.assertTrue(match("open_notepad","","Notepad kholna"))
        self.assertTrue(match("notepad_draft","hello","Notepad me hello likho"))
        self.assertTrue(match("save_notepad","","Desktop par save kar do","notepad"))
        self.assertFalse(match("save_notepad","","save kar do","chrome"))
    def test_reject_model_fabrication_and_unsupported(self):
        self.assertFalse(match("notepad_draft","secret invented","Type hello world","notepad"))
        self.assertFalse(match("open_notepad","","What is the weather?"))
        self.assertFalse(match("open_chrome","unexpected","Open Chrome"))
        self.assertFalse(match("run_shell","whoami","Run shell whoami"))
        self.assertFalse(match("chrome_search","unrelated site","search Python tutorials"))
        self.assertFalse(match("notepad_draft","hello","hello"))
