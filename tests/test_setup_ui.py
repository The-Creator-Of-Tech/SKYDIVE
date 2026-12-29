import unittest
from unittest.mock import patch
import os
from skydive_assist.setup_ui import configure_session_key, clear_session_key
from skydive_assist.session import Rejected
from skydive_assist.win32 import _workspace_environment

class ProviderSetupTests(unittest.TestCase):
    def test_key_only_in_selected_process_mapping(self):
        environment={"OTHER":"keep"}
        configure_session_key("unit-test-key-only",environment)
        self.assertEqual(environment["GEMINI_API_KEY"],"unit-test-key-only")
        clear_session_key(environment)
        self.assertEqual(environment,{"OTHER":"keep"})
    def test_invalid_key_leaves_previous_value(self):
        environment={"GEMINI_API_KEY":"unit-test-original"}
        for key in ("","abc","not a key","x\nabcdefg","x"*513):
            with self.subTest(key=key[:20]),self.assertRaises(Rejected):
                configure_session_key(key,environment)
            self.assertEqual(environment["GEMINI_API_KEY"],"unit-test-original")
    def test_child_environment_no_model_or_generic_secret(self):
        with patch.dict(os.environ,{"SystemRoot":r"C:\Windows","GEMINI_API_KEY":"fake",
                                     "UNRELATED_TOKEN":"fake","PYTHONPATH":"untrusted"},clear=True):
            self.assertEqual({k.upper():v for k,v in _workspace_environment().items()},
                             {"SYSTEMROOT":r"C:\Windows"})
