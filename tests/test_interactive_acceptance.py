"""Portable policy tests for the real observer, never actual desktop acceptance."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from qa import interactive_acceptance as qa

class AcceptanceObserverPolicyTests(unittest.TestCase):
    def test_unfamiliar_matrix_and_no_automatic_success(self):
        tasks=qa.cases("aurora practical checklist","rainwater beginner guide")
        self.assertGreaterEqual(len(tasks),10)
        self.assertEqual(len({case.id for case in tasks}),len(tasks))
        self.assertIn("PARTIAL",next(x for x in tasks if x.id=="visible-ordinal").expected)
        one=tasks[0]
        self.assertEqual(qa.result_for(one,"pass",{"chrome.exe"},{})["status"],"WITNESSED_ONLY")
        self.assertEqual(qa.result_for(one,"pass",set(),{})["status"],"PARTIALLY_WORKING")
        self.assertEqual(qa.result_for(one,"fail",{"chrome.exe"},{})["status"],"FAILED")
        self.assertFalse(qa.result_for(one,"pass",{"chrome.exe"},{})["independent_causal_voice_to_action_verified"])

    def test_file_readback_actual_bytes_no_text_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"fresh.txt"
            self.assertFalse(qa.new_file_fact(path,True,"Aurora")["verified"])
            raw="Aurora observation\nEvidence only.".encode()
            path.write_bytes(raw)
            result=qa.new_file_fact(path,True,"aurora observation")
            self.assertTrue(result["verified"])
            self.assertEqual(result["sha256"],hashlib.sha256(raw).hexdigest())
            self.assertNotIn("Aurora",repr(result))
            self.assertFalse(qa.new_file_fact(path,False,"aurora")["verified"])
            self.assertFalse(qa.new_file_fact(path,True,"nonexistent anchor")["verified"])

    def test_nonwindows_never_claims_pass_or_invokes_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"fresh"
            args=SimpleNamespace(output=str(output),revision="a"*40,exe="none",expected_sha256="b"*64)
            with patch.object(qa.sys,"platform","linux"),patch.object(qa,"WindowsObserver") as native:
                self.assertEqual(qa.run(args),2)
                native.assert_not_called()
            text=(output/"acceptance.json").read_text()
            self.assertIn('"full_acceptance": "BLOCKED"',text)
            self.assertIn('"actual_windows": false',text)
            self.assertIn('"audio_recorded": false',text)

if __name__=="__main__":unittest.main()
