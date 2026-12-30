"""Portable report/policy tests only; no actual SAPI or Vosk execution."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from qa import offline_language_probe as probe

class OfflineLanguageProbeTests(TestCase):
    def test_unicode_normalization_and_mismatch_not_promoted(self):
        en=probe.result("Cloudy, open Chrome","cloudy open chrome",[{"word":"cloudy","start":.12,"conf":.93,"end":.3}])
        self.assertEqual(en["status"],"PASS");self.assertTrue(en["current_ascii_wake_candidate_only"])
        hi=probe.result("क्लाउडी स्क्रीन देखो","क्लाउडी स्क्रीन देखो",[{"word":"क्लाउडी","start":.12,"conf":.93,"end":.3}])
        self.assertEqual(hi["status"],"PASS");self.assertFalse(hi["current_ascii_wake_candidate_only"])
        self.assertFalse(hi["actual_production_gate_tested"])
        self.assertEqual(probe.result("Search networking","search network",[])["status"],"REPORTED_MISMATCH")

    def test_pcm_bounds(self):
        for pcm in (b"",b"\0"*4000,b"RIFF"+b"a"*3996,b"a"*4001,b"a"*320000):
            self.assertFalse(probe.valid_pcm(pcm))
        self.assertTrue(probe.valid_pcm(b"a"*4000))

    def test_nonwindows_reports_blocked_without_native_execution(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"report.json"
            with patch.object(probe.sys,"platform","linux"),patch.object(probe,"synthesize") as synth:
                self.assertEqual(probe.run(SimpleNamespace(output=str(path))),2)
                synth.assert_not_called()
            import json
            result=json.loads(path.read_text())
            self.assertFalse(result["microphone_tested"])
            self.assertFalse(result["mixed_language_acceptance_tested"])
            self.assertEqual([x["status"] for x in result["results"]],["BLOCKED"]*3)
