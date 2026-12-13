import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import Result, Snapshot, STATUSES, allowed


class Contract(unittest.TestCase):
    def test_closed(self):
        for status in (*STATUSES, "unknown"):
            self.assertEqual(allowed(Result(status, ("text",))), status == "PASS")
        self.assertFalse(allowed(Result("PASS")))
        self.assertFalse(allowed(Result("PASS", ("text",), missing=("page",))))

    def test_redaction(self):
        s = Snapshot("private", "private", b"private", "private", Result("BLOCK"), "1")
        self.assertNotIn("private", str(s.record()))
        self.assertEqual(s.record()["size"], 7)

    def test_batch(self):
        from check import inspect_bytes, match_batch
        a, b = [inspect_bytes("s", f"{x}.txt", x.encode()) for x in "ab"]
        self.assertEqual(list(match_batch([a,b],[b.record(),a.record()])), ["a","b"])
        self.assertEqual(list(match_batch([a,b],[a.record(),a.record()])), [None,None])
