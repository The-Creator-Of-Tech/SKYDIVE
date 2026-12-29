import threading
import unittest
from unittest.mock import Mock
from skydive_assist.desktop_app import _request_selected_activation
from skydive_assist.session import Rejected

class ActivationTests(unittest.TestCase):
    def test_ordinary_user_initiated_exact_activation(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=44
        activate=Mock()
        foreground=Mock(side_effect=[10,10,44])
        owner=Mock(return_value=123)
        self.assertTrue(_request_selected_activation(target,threading.Event(),foreground,owner,activate,123))
        target._window.assert_called_once()
        activate.assert_called_once_with(44)
    def test_foreground_unrelated_never_steal(self):
        target=Mock()
        target.identity.hwnd=44
        activate=Mock()
        self.assertFalse(_request_selected_activation(target,threading.Event(),lambda:10,lambda _:999,activate,123))
        target._window.assert_not_called()
        activate.assert_not_called()
    def test_intervening_user_focus_cancels(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=44
        activate=Mock()
        self.assertFalse(_request_selected_activation(target,threading.Event(),Mock(side_effect=[10,11]),lambda _:123,activate,123))
        activate.assert_not_called()
    def test_stop_and_identity_rejection(self):
        target=Mock()
        target.identity.hwnd=44
        target._window.return_value=45
        activate=Mock()
        with self.assertRaises(Rejected):
            _request_selected_activation(target,threading.Event(),lambda:10,lambda _:123,activate,123)
        stop=threading.Event()
        stop.set()
        with self.assertRaises(Rejected):
            _request_selected_activation(target,stop,lambda:10,lambda _:123,activate,123)
        activate.assert_not_called()
