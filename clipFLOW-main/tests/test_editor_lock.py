import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from clipflow import jobs


class TestLibraryLock(unittest.TestCase):
    def test_save_library_is_atomic_and_keeps_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            lib = data_dir / "library.json"
            with mock.patch.object(jobs.config, "DATA", data_dir), mock.patch.object(jobs.config, "ROOT", root):
                jobs.save_library([{"id": "1", "title": "a"}])
                self.assertTrue(lib.exists())
                items = json.loads(lib.read_text(encoding="utf-8"))
                self.assertEqual(items[0]["id"], "1")
                # concurrent-ish writes should not corrupt json
                errs = []
                def w(i):
                    try:
                        jobs.save_library([{"id": str(i)}])
                    except Exception as e:
                        errs.append(e)
                threads = [threading.Thread(target=w, args=(i,)) for i in range(5)]
                for t in threads: t.start()
                for t in threads: t.join()
                self.assertEqual(errs, [])
                json.loads(lib.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
