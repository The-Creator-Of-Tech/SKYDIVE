import unittest
from unittest.mock import Mock, patch
import os
from skydive_assist.setup_ui import ProviderSetup, configure_session_key, clear_session_key
from skydive_assist import live_access, provider_credentials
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


class _Value:
    def __init__(self,value=""):
        self.value=value
    def set(self,value):
        self.value=value
    def get(self):
        return self.value


class ProviderDiagnosticLifecycleTests(unittest.TestCase):
    """Run actual provider wizard callbacks with deterministic local UI/worker fixtures."""

    def setUp(self):
        runtime=patch.multiple(provider_credentials,_key=None,_status="")
        runtime.start();self.addCleanup(runtime.stop)
        # The wizard lifecycle fixtures must never read/delete a person's
        # real app-specific Windows credential when run on their computer.
        vault=patch.object(provider_credentials,"_vault",return_value=Mock())
        self.vault=vault.start();self.addCleanup(vault.stop)
        key_env=patch.dict(os.environ,{"GEMINI_API_KEY":"offline-original-key"})
        key_env.start()
        self.addCleanup(key_env.stop)
        self.dialog=ProviderSetup.__new__(ProviderSetup)
        self.dialog.status=_Value()
        self.dialog.key=_Value()
        self.dialog.access_status=_Value()
        self.dialog._access_generation=0
        self.dialog._access_cancel=None
        self.dialog.access_button=Mock()
        self.dialog.offline_button=Mock()
        self.dialog.dialog=Mock()
        self.dialog.dialog.winfo_exists.return_value=True
        self.dialog.root=Mock()
        self.callbacks=[]
        self.workers=[]
        self.dialog.root.after.side_effect=lambda _,fn:self.callbacks.append(fn)
        self.dialog.change=Mock()
        def thread(*,target,**kwargs):
            return Mock(start=lambda:self.workers.append(target))
        self.thread=patch("skydive_assist.setup_ui.threading.Thread",side_effect=thread)
        self.thread.start()
        self.addCleanup(self.thread.stop)
        self.access=patch.object(live_access,"check_live_access",return_value=live_access._VISIBLE)
        self.check=self.access.start()
        self.addCleanup(self.access.stop)

    def test_current_click_displays_actual_metadata_outcome(self):
        self.dialog.check_access()
        self.assertEqual(len(self.workers),1)
        self.workers.pop(0)()
        self.callbacks.pop(0)()
        self.assertEqual(self.dialog.access_status.get(),live_access._VISIBLE)
        self.assertEqual(self.check.call_args.kwargs["key"],"offline-original-key")
        self.dialog.access_button.configure.assert_called_with(state="normal")

    def test_forgetting_key_discards_completed_unpolled_result(self):
        self.dialog.check_access()
        self.workers.pop(0)()
        self.dialog.forget()
        self.callbacks.pop(0)()
        self.assertNotIn("GEMINI_API_KEY",os.environ)
        self.assertIn("No key configured",self.dialog.status.get())
        self.assertEqual(self.dialog.access_status.get(),"")
        self.assertTrue(self.check.call_args.kwargs["cancel"].is_set())
        self.dialog.offline_button.configure.assert_called_with(text="Continue offline")

    def test_failed_windows_forget_displays_offline_and_unconfirmed_vault_warning(self):
        self.dialog.check_access();self.workers.pop(0)()
        self.vault.side_effect=Rejected("fixture vault unavailable")
        with patch.object(provider_credentials.sys,"platform","win32"):
            self.dialog.forget()
        self.callbacks.pop(0)()
        self.assertEqual(provider_credentials.get_session_key(),"")
        self.assertNotIn("GEMINI_API_KEY",os.environ)
        self.assertIn("No key configured",self.dialog.status.get())
        self.assertIn("could not confirm deletion",self.dialog.status.get())
        self.assertIn("may remain saved",self.dialog.status.get())
        self.assertEqual(self.dialog.access_status.get(),"")
        self.assertTrue(self.check.call_args.kwargs["cancel"].is_set())
        self.dialog.offline_button.configure.assert_called_with(text="Continue offline")

    def test_changed_key_does_not_become_earlier_clicks_credential(self):
        self.dialog.check_access()
        self.dialog.key.set("offline-replacement-key")
        self.dialog.use()
        self.workers.pop(0)()
        self.dialog.dialog.winfo_exists.return_value=False
        self.callbacks.pop(0)()
        self.assertEqual(provider_credentials.get_session_key(),"offline-replacement-key")
        self.assertNotIn("GEMINI_API_KEY",os.environ)
        self.assertEqual(self.check.call_args.kwargs["key"],"offline-original-key")
        self.assertTrue(self.check.call_args.kwargs["cancel"].is_set())
        self.assertEqual(self.dialog.access_status.get(),"")

    def test_old_poll_does_not_clear_new_diagnostic(self):
        self.dialog.check_access()
        self.dialog.forget()
        self.dialog.check_access()
        old,new=self.workers
        poll_old,poll_new=self.callbacks
        old()
        poll_old()
        self.assertIn("Checking Google",self.dialog.access_status.get())
        self.dialog.access_button.configure.assert_called_with(state="disabled")
        self.check.return_value=live_access._NO_KEY
        new()
        poll_new()
        self.assertEqual(self.dialog.access_status.get(),live_access._NO_KEY)
        self.assertEqual(self.check.call_args.kwargs["key"],"")

    def test_close_cancels_check_without_forgetting_configured_key(self):
        self.dialog.check_access()
        self.dialog.offline()
        self.workers.pop(0)()
        self.assertEqual(os.environ["GEMINI_API_KEY"],"offline-original-key")
        self.assertTrue(self.check.call_args.kwargs["cancel"].is_set())
        self.dialog.dialog.destroy.assert_called_once()
