"""Pinned upstream byte preservation in every actual source checkout."""
import hashlib
from pathlib import Path
import unittest


class FreefallSourceProvenance(unittest.TestCase):
    def test_exact_vendored_source_and_both_license_bytes(self):
        root=Path(__file__).resolve().parents[1]
        expected={
            'third_party/freefall/LICENSE':'88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad',
            'skydive_assist/vendor_freefall_audio/LICENSE':'88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad',
            'skydive_assist/vendor_freefall_audio/vad.py':'e4a014a4d1e84a27e97f5f5759635a98a398b0b4eb98108fa55001aec1e442ae',
            'skydive_assist/vendor_freefall_audio/utterance.py':'a0ee739ff8e15521b5b6576809b2d0b8688c139ef1648705c7026b4e0f1e88e0',
        }
        for path,sha in expected.items():
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((root/path).read_bytes()).hexdigest(),sha)
        self.assertIn('548a00995765f6f5c8c3d8b6a3b9ddf98026ba88',
                      (root/'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8'))
