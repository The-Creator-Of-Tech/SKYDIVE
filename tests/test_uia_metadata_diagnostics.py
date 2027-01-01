"""Synthetic local metadata diagnostics; no desktop, input or network."""
import unittest
from unittest.mock import Mock, PropertyMock

from skydive_assist.semantic_window import _verified_native_handle
from skydive_assist.control_session import Rejected


class MetadataDiagnosticTests(unittest.TestCase):
    def rejected(self, element, tag, **options):
        with self.assertRaises(Rejected) as err:
            _verified_native_handle(element, **options)
        self.assertIn(tag, str(err.exception))
        self.assertNotIn("PRIVATE_FIXTURE", str(err.exception))
        self.assertTrue(err.exception.__suppress_context__ or
                        err.exception.__context__ is None)

    def test_getter_error_has_fixed_redacted_stage(self):
        element = Mock()
        type(element).CurrentNativeWindowHandle = PropertyMock(
            side_effect=RuntimeError("PRIVATE_FIXTURE"))
        self.rejected(element, "UIA-HANDLE-READ", allow_virtual=True)

    def test_corroboration_error_has_fixed_redacted_stage(self):
        element = Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.side_effect = RuntimeError("PRIVATE_FIXTURE")
        self.rejected(element, "UIA-HANDLE-CORROBORATE", allow_virtual=True)

    def test_reread_error_has_fixed_redacted_stage(self):
        element = Mock()
        type(element).CurrentNativeWindowHandle = PropertyMock(
            side_effect=[None, RuntimeError("PRIVATE_FIXTURE")])
        element.GetCurrentPropertyValueEx.return_value = 0
        self.rejected(element, "UIA-HANDLE-RECHECK", allow_virtual=True)

    def test_unverified_zero_is_identifiable_without_value_leak(self):
        element = Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value = "PRIVATE_FIXTURE"
        self.rejected(element, "UIA-HANDLE-UNVERIFIED", allow_virtual=True)

    def test_change_during_read_has_fixed_stage(self):
        element = Mock()
        type(element).CurrentNativeWindowHandle = PropertyMock(side_effect=[None, 17])
        element.GetCurrentPropertyValueEx.return_value = 0
        self.rejected(element, "UIA-HANDLE-CHANGED", allow_virtual=True)

    def test_invalid_input_type_is_redacted(self):
        element = Mock(CurrentNativeWindowHandle="PRIVATE_FIXTURE")
        self.rejected(element, "UIA-HANDLE-INVALID", allow_virtual=True)
        element.GetCurrentPropertyValueEx.assert_not_called()

    def test_explicit_valid_handles_are_unchanged(self):
        for value in (0, 17):
            element = Mock(CurrentNativeWindowHandle=value)
            self.assertEqual(_verified_native_handle(element), value)
            element.GetCurrentPropertyValueEx.assert_not_called()

    def test_null_child_with_corroborated_zero_is_unchanged(self):
        element = Mock(CurrentNativeWindowHandle=None)
        element.GetCurrentPropertyValueEx.return_value = 0
        self.assertEqual(_verified_native_handle(element, allow_virtual=True), 0)
        element.GetCurrentPropertyValueEx.assert_called_once_with(30020, True)
