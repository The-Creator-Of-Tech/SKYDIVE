import threading
import unittest
from unittest.mock import Mock
from skydive_assist.desktop_app import _request_selected_activation,_request_scoped_activation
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

class ScopedActivationTests(unittest.TestCase):
    def pair(self):
        a=Mock(); b=Mock(); a.identity.hwnd=41; b.identity.hwnd=42
        a._window.return_value=41; b._window.return_value=42
        return a,b
    def test_exact_distinct_app_activation_verified(self):
        a,b=self.pair(); fg=[41]; act=Mock(side_effect=lambda hwnd:fg.__setitem__(0,hwnd))
        self.assertTrue(_request_scoped_activation(a,b,threading.Event(),lambda:fg[0],act,lambda:True))
        act.assert_called_once_with(42)
    def test_stop_or_third_window_never_requests_switch(self):
        for cancelled in (False,True):
            a,b=self.pair(); stop=threading.Event();act=Mock()
            if cancelled: stop.set()
            self.assertFalse(_request_scoped_activation(a,b,stop,lambda:41 if cancelled else 99,act,lambda:True))
            act.assert_not_called()
    def test_changed_target_rejects_without_activation(self):
        a,b=self.pair(); b._window.return_value=99;act=Mock()
        with self.assertRaises(Rejected):
            _request_scoped_activation(a,b,threading.Event(),lambda:41,act,lambda:True)
        act.assert_not_called()
    def test_unrelated_foreground_after_request_never_success(self):
        a,b=self.pair(); fg=[41];act=Mock(side_effect=lambda hwnd:fg.__setitem__(0,99))
        self.assertFalse(_request_scoped_activation(a,b,threading.Event(),lambda:fg[0],act,lambda:True))
        act.assert_called_once_with(42)
