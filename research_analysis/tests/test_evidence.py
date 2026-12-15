import unittest

from research_analysis.evidence import evaluate_claims

TIME = "2026-03-18T23:00:06Z"
END = "2026-03-18T23:00:07Z"
OBTAINED = "2026-12-14T00:00:00Z"
SOURCE = dict(accession="a", version="v1", location="sales", instrument="MU", period="2026-02-26",
              knownAt=TIME, collectedAt=OBTAINED, unit="USD", value=20)
REF = dict(accession="a", version="v1", location="sales", direction="support", reason="销售额为正")
CLAIM = dict(id="sales", kind="fact", text="销售额为正", instrument="MU", period="2026-02-26",
             unit="USD", refs=[REF])


class EvidenceTests(unittest.TestCase):
    def check(self, refs, sources=None, **options):
        return evaluate_claims([dict(CLAIM, refs=refs)], sources or [SOURCE], options.pop("cutoff", END), **options)[0]

    def test_original_time_and_duplicates(self):
        for cutoff, as_of, count in ((TIME, None, 0), (END, None, 1), (END, OBTAINED, 0),
                                     (END, "2026-12-14T00:00:01Z", 1)):
            result = self.check([dict(REF, knownAt="2000-01-01T00:00:00Z")] * 3, cutoff=cutoff, as_of=as_of)
            self.assertEqual(result["sourceCount"], count)
            self.assertEqual(result["status"], "support" if count else "unknown")

    def test_invalid_references_do_not_spread(self):
        for change in (dict(version="v0"), dict(location="no"), dict(accession="b"), dict(reason="")):
            bad = dict(CLAIM, id="bad", refs=[dict(REF, **change)], status="support")
            first, second = evaluate_claims([bad, CLAIM], [SOURCE], END)
            self.assertEqual((first["status"], second["status"]), ("unknown", "support"))
            self.assertTrue(first["gaps"])
        for change in (dict(period="2025-02-26"), dict(instrument="XX"), dict(unit="shares")):
            self.assertEqual(self.check([REF], [dict(SOURCE, **change)])["status"], "unknown")
        with self.assertRaises(ValueError):
            evaluate_claims([CLAIM, CLAIM], [SOURCE], END)

    def test_conflicts_and_unknown(self):
        opposite = dict(REF, direction="oppose", reason="同一期间的另一份原文不支持")
        self.assertEqual(self.check([opposite])["status"], "oppose")
        self.assertEqual(self.check([REF, opposite])["status"], "unknown")
        both = self.check([REF, dict(opposite, accession="b")], [SOURCE, dict(SOURCE, accession="b")])
        self.assertEqual((both["status"], both["sourceCount"]), ("conflict", 2))
        undecided = self.check([dict(REF, direction="unknown", reason="不能区分产品贡献")])
        self.assertEqual((undecided["status"], undecided["gaps"]), ("unknown", []))

    def test_reference_value_and_review_clock(self):
        for change in (dict(value=True), dict(value=21), dict(checkedAt=END), dict(checkedAt="2026-01-01T00:00:00Z")):
            self.assertEqual(self.check([dict(REF, **change)])["status"], "unknown")
        self.assertEqual(self.check([dict(REF, value=20, checkedAt=TIME)])["status"], "support")
        missing = dict(CLAIM, gaps=["未找到产品交付明细"])
        self.assertEqual(evaluate_claims([missing], [SOURCE], END)[0]["status"], "unknown")

    def test_review_can_disprove_the_claim(self):
        against = dict(REF, direction="oppose", reason="已核对反证")
        test = dict(date="2026-03-18", metric="sales", action="复查收入", review=dict(against, checkedAt=TIME))
        result = evaluate_claims([dict(CLAIM, refs=[against], tests=[test])], [SOURCE], END)[0]
        self.assertEqual((result["status"], result["gaps"]), ("oppose", []))

    def test_review_boundaries(self):
        rule = dict(date="2026-03-18", metric="sales", action="复查收入")
        for stamp, expected in ((None, "unknown"), (TIME, "support"), (END, "unknown"),
                                ("2026-03-18T02:00:00Z", "unknown")):
            test = dict(rule, review=dict(REF, checkedAt=stamp))
            result = evaluate_claims([dict(CLAIM, tests=[test])], [SOURCE], END)[0]
            self.assertEqual(result["status"], expected)
