"""Read-only classification evidence; no pixels, inputs, provider or desktop."""
import unittest
from unittest.mock import Mock
from skydive_assist.semantic_window import _verified_native_handle
from skydive_assist.session import Rejected


class UnsupportedDiagnostic(unittest.TestCase):
    def test_explicit_unsupported_is_still_rejected(self):
        sentinel=object()
        element=Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value=sentinel
        checker=Mock(return_value=1)
        with self.assertRaisesRegex(Rejected, "UIA-HANDLE-UNVERIFIED; PROPERTY-NOT-SUPPORTED"):
            _verified_native_handle(element,allow_virtual=True,check_unsupported=checker)
        checker.assert_called_once_with(sentinel)

    def test_invalid_nonzero_is_still_rejected(self):
        element=Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value=12345
        checker=Mock(return_value=0)
        with self.assertRaises(Rejected) as error:
            _verified_native_handle(element,allow_virtual=True,check_unsupported=checker)
        self.assertIn("UIA-HANDLE-UNVERIFIED",str(error.exception))
        self.assertNotIn("12345",str(error.exception))
        self.assertNotIn("PROPERTY-NOT-SUPPORTED",str(error.exception))

    def test_diagnostic_exception_cannot_unlock_access(self):
        element=Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value=object()
        checker=Mock(side_effect=RuntimeError("SECRET_FIXTURE"))
        with self.assertRaises(Rejected) as error:
            _verified_native_handle(element,allow_virtual=True,check_unsupported=checker)
        self.assertIn("UIA-HANDLE-UNVERIFIED",str(error.exception))
        self.assertNotIn("SECRET_FIXTURE",str(error.exception))

    def test_valid_zero_does_not_request_extra_diagnostic(self):
        element=Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value=0
        checker=Mock(return_value=1)
        self.assertEqual(_verified_native_handle(element,allow_virtual=True,check_unsupported=checker),0)
        checker.assert_not_called()
