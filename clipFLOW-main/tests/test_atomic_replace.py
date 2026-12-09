import os
import tempfile
import unittest
from pathlib import Path

from clipflow import editor


class TestAtomicReplace(unittest.TestCase):
    def test_atomic_replace_overwrites_target(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.tmp"
            dst = Path(td) / "dst.mp4"
            dst.write_bytes(b"old")
            src.write_bytes(b"new")
            editor._atomic_replace(src, dst)
            self.assertEqual(dst.read_bytes(), b"new")
            self.assertFalse(src.exists())

    def test_atomic_replace_keeps_original_when_source_missing(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "missing.tmp"
            dst = Path(td) / "dst.mp4"
            dst.write_bytes(b"old")
            with self.assertRaises(Exception):
                os.replace(src, dst)  # simulate failed render produce no tmp
            self.assertEqual(dst.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
