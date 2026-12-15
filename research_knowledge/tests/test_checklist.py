import json
import subprocess
import sys
import unittest
from datetime import date
from functools import partial
from pathlib import Path

from research_knowledge import V1_BUSINESSES, V1_STAGES, checklist

legacy = partial(checklist, version="v1")


class ChecklistTests(unittest.TestCase):
    def ids(self, **options):
        return [card["id"] for card in legacy("company", **options)["cards"]]

    def test_unknown_profile(self):
        self.assertEqual(self.ids(), ["company"])
        self.assertEqual(self.ids(business="other", stage="mature"), ["company"])
        self.assertEqual(self.ids(business="memory"), ["company", "supply"])

    def test_operating_memory_and_certification(self):
        self.assertEqual(self.ids(business="memory", stage="mature"),
                         ["company", "supply", "mature", "memory"])
        self.assertEqual(self.ids(business="memory", stage="certification"),
                         ["company", "supply", "certification"])

    def test_equipment(self):
        self.assertEqual(self.ids(business="equipment", stage="ramp"),
                         ["company", "supply", "ramp", "equipment"])

    def test_all_routes_have_complete_and_distinct_questions(self):
        seen = set()
        plans = [legacy("account")]
        plans.extend(legacy("company", business=b, stage=s) for b in V1_BUSINESSES for s in V1_STAGES)
        for plan in plans:
            questions = []
            for card in plan["cards"]:
                seen.add(card["id"])
                for row in card["checks"]:
                    self.assertEqual(set(row), {"question", "evidence", "counterexample", "missing"})
                    self.assertTrue(all(row.values()))
                    questions.append(row["question"])
            self.assertEqual(len(questions), len(set(questions)))
        files = (Path(__file__).resolve().parents[1] / "v1").glob("*.md")
        self.assertEqual(seen, {f.stem for f in files})

    def test_no_future_method(self):
        with self.assertRaises(ValueError):
            checklist("company", as_of=date(2026, 3, 10))
        self.assertEqual(legacy("account", as_of=date(2026, 12, 15))["version"], "v1")

    def test_bad_profile(self):
        for subject, options in [("account", {"business":"memory"}), ("company", {"stage":"../x"}),
                                 ("company", {"business":"bad"}), ("trade", {})]:
            with self.subTest(subject=subject, options=options), self.assertRaises(ValueError):
                checklist(subject, **options)

    def test_cli(self):
        result = subprocess.check_output([sys.executable, "-B", "-m", "research_knowledge", "account"],
                                         cwd=Path(__file__).resolve().parents[2])
        self.assertEqual(json.loads(result), checklist("account"))
