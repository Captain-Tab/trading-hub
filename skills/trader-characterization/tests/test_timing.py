import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from timing import summarize


class TimingTests(unittest.TestCase):
    def test_revisions_are_counted_once_per_interval(self):
        marks = ["start 0", "sources 1000000000", "analysis 1250000000", "writing 2500000000",
                 "verification 3000000000", "writing 3250000000"]
        self.assertEqual(summarize(marks), {
            "sources": 1, "analysis": 0.25, "writing": 1.5, "verification": 0.5, "total": 3.25,
        })

    def test_invalid_marks(self):
        for marks in ([], ["start 1"], ["analysis 1", "writing 2"],
                      ["start 2", "sources 1"], ["start 1", "start 2"],
                      ["start 1", "analysis 2"], ["start 1", "unknown 2"], ["start 1", "writing ?"]):
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                summarize(marks)
