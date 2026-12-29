import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from skydive_assist.notes import load_note, save_note, validate_note
from skydive_assist.session import Rejected

class NoteTests(unittest.TestCase):
    def test_real_round_trip(self):
        with TemporaryDirectory() as directory:
            src=Path(directory)/"source.txt"
            dst=Path(directory)/"new.txt"
            src.write_bytes("Line one\r\nनमस्ते\r\n".encode("utf-8"))
            content=load_note(src)
            self.assertEqual(content,"Line one\nनमस्ते\n")
            save_note(dst,content)
            self.assertEqual(dst.read_bytes(),content.encode("utf-8"))
    def test_no_overwrite(self):
        with TemporaryDirectory() as directory:
            p=Path(directory)/"original.txt"
            p.write_text("original")
            with self.assertRaises(Rejected): save_note(p,"replacement")
            self.assertEqual(p.read_text(),"original")
    def test_block_non_text(self):
        with TemporaryDirectory() as directory:
            p=Path(directory)/"binary.txt"
            p.write_bytes(b"\xff\x00")
            with self.assertRaises(Rejected): load_note(p)
            with self.assertRaises(Rejected): save_note(Path(directory)/"bad.exe","note")
    def test_bounds(self):
        for value in ("x"*8001,"x\x00","x\t"):
            with self.subTest(value=value[:20]),self.assertRaises(Rejected):
                validate_note(value)
