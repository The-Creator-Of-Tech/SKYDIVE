"""Portable metric policy only; no actual reference corpus or recognizer run."""
import unittest
try:
    from qa import recorded_benchmark as benchmark
except ImportError:
    benchmark=None  # resource module is Linux/Unix only

@unittest.skipIf(benchmark is None,"Linux offline benchmark utility")
class RecordedBenchmarkPolicyTests(unittest.TestCase):
    def test_mixed_script_preserves_hindi_marks(self):
        result=benchmark.tokens("मत खोलो Chrome, don’t click!")
        self.assertEqual(result,["मत","खोलो","chrome","dont","click"])
        self.assertTrue(benchmark.mixed(result))
        self.assertFalse(benchmark.mixed(["chrome","open"]))

    def test_word_alignment_strict_script_and_action_proxy(self):
        aligned=benchmark.edits(["मत","खोलो","chrome"],["open","chrome"])
        self.assertEqual(sum(op!="match" for op,_,_ in aligned),2)
        self.assertNotEqual(benchmark.tokens("क्रोम"),benchmark.tokens("chrome"))
        self.assertIn("मत",benchmark.CRITICAL["negation_stop"])
        self.assertIn("open",benchmark.CRITICAL["action_words"])

    def test_bounded_archive_iteration_stops_early(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        read=[]
        def members():
            for size in (1,2,3,4):
                read.append(size)
                yield SimpleNamespace(size=size)
        with patch.object(benchmark,"MAX_ARCHIVE_ENTRIES",2):
            with self.assertRaises(ValueError):benchmark.bounded_members(members())
        self.assertEqual(read,[1,2,3])
        read.clear()
        with patch.object(benchmark,"MAX_DECLARED_EXPANSION",3):
            with self.assertRaises(ValueError):benchmark.bounded_members(members())
        self.assertEqual(read,[1,2,3])
