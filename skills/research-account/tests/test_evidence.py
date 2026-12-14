import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from evidence import preview_evidence


def evidence(hour, kind, text):
    return dict(knownAt=f"2026-03-10T0{hour}:00:00Z", source=f"source-{hour}", kind=kind, text=text)


class Evidence(unittest.TestCase):
    def test_empty_preview(self):
        preview = preview_evidence([])
        self.assertEqual(preview["phase"],"partial")
        self.assertTrue(preview["gaps"])

    def test_two_posts_and_summary(self):
        preview = preview_evidence([evidence(3,"转述","摘要"), evidence(1,"原文","首次观点"),
                                    evidence(2,"原文","补充观点")])
        self.assertEqual([row["kind"] for row in preview["timeline"]], ["原文","原文","转述"])
        self.assertEqual(preview["fills"], [])
        self.assertIsNone(preview["profit"])

    def test_claim_is_not_execution(self):
        claim = evidence(1,"原文","自述加仓")
        close = dict(evidence(2,"成交","平仓"), verified=True)
        preview = preview_evidence([claim,close])
        self.assertEqual(preview["timeline"],[claim])
        self.assertEqual(preview["fills"],[close])
        with self.assertRaises(ValueError):
            preview_evidence([dict(close,verified=False)])
