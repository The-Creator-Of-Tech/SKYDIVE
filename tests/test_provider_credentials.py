"""Synthetic in-memory and native exact-target WinCred acceptance."""
import os
import sys
import unittest
import uuid
from unittest.mock import Mock,patch
from skydive_assist import provider_credentials as creds
from skydive_assist.session import Rejected

class CredentialTests(unittest.TestCase):
    def setUp(self):
        reset=patch.multiple(creds,_key=None,_status="")
        reset.start();self.addCleanup(reset.stop)
        env=patch.dict(os.environ,{},clear=True)
        env.start();self.addCleanup(env.stop)

    def test_explicit_save_reload_forget_no_environment_write(self):
        vault=Mock()
        vault.read.return_value="synthetic-marker-only"
        with patch.object(creds,"_vault",return_value=vault),patch.object(creds.sys,"platform","win32"):
            creds.remember_key("synthetic-marker-only")
            vault.write.assert_called_once_with("synthetic-marker-only")
            self.assertEqual(creds.get_session_key(),"synthetic-marker-only")
            self.assertNotIn("GEMINI_API_KEY",os.environ)
            creds.clear_session_key()
            creds.load_remembered_key()
            self.assertEqual(creds.get_session_key(),"synthetic-marker-only")
            vault.read.assert_called_once_with()
            creds.forget_key()
            vault.delete.assert_called_once_with()
            self.assertFalse(creds.get_session_key())

    def test_session_only_no_vault_calls_and_validation(self):
        with patch.object(creds,"_vault") as vault:
            creds.set_session_key("synthetic-session-key")
            self.assertNotIn("GEMINI_API_KEY",os.environ)
            with self.assertRaises(Rejected):creds.remember_key("bad")
            vault.assert_not_called()
            self.assertEqual(creds.get_session_key(),"synthetic-session-key")

    def test_legacy_env_input_is_not_persisted_automatically(self):
        with patch.dict(os.environ,{"GEMINI_API_KEY":"legacy-synthetic"}),patch.object(creds,"_vault") as vault:
            creds.load_remembered_key()
            self.assertEqual(creds.get_session_key(),"legacy-synthetic")
            vault.assert_not_called()

    def test_failures_are_truthful_and_never_expose_secret(self):
        vault=Mock()
        vault.write.side_effect=RuntimeError("private marker should not escape")
        vault.read.side_effect=RuntimeError("private marker should not escape")
        vault.delete.side_effect=RuntimeError("private marker should not escape")
        with patch.object(creds,"_vault",return_value=vault),patch.object(creds.sys,"platform","win32"):
            with self.assertRaisesRegex(Rejected,"Secure save failed"):
                creds.remember_key("synthetic-key-only")
            self.assertFalse(creds.get_session_key())
            creds.load_remembered_key()
            self.assertIn("could not be loaded",creds.credential_status())
            creds.set_session_key("synthetic-key-only")
            with self.assertRaisesRegex(Rejected,"may remain saved"):
                creds.forget_key()
            self.assertFalse(creds.get_session_key())
            self.assertNotIn("private marker",creds.credential_status())

    @unittest.skipUnless(sys.platform=="win32","actual Windows Credential Manager native acceptance required")
    def test_actual_windows_own_disposable_marker(self):
        # Only a unique disposable QA target, never the product credential.
        try:creds._vault()
        except Rejected:self.skipTest("ordinary Windows current-user credential vault unavailable")
        class QAOnly(creds._WindowsVault):
            target=creds._TARGET+"/qa/"+uuid.uuid4().hex
        marker="synthetic-qa-"+uuid.uuid4().hex
        vault=QAOnly()
        try:
            self.assertIsNone(vault.read())
            vault.write(marker)
            self.assertEqual(QAOnly().read(),marker)
        finally:vault.delete()
        self.assertIsNone(QAOnly().read())
