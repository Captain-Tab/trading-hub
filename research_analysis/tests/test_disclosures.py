"""SEC 原文人工摘录与核对方向。出处和取数范围见第四期 B 验收文档。"""
import unittest
from decimal import Decimal

from research_analysis import company_method
from research_analysis.evidence import evaluate_claims
from tools.research_core import digest


def disclosure(ticker, accession, period, accepted, location, values):
    return dict(instrument=ticker, accession=accession, period=period, knownAt=accepted,
                location=location, value=values, version=digest([accession, location, values]))


def check(source, text, direction, reason, cutoff, alternative):
    ref = {k: source[k] for k in ("accession", "location", "version")}
    claim = dict(id="case", instrument=source["instrument"], period=source["period"], kind="hypothesis",
                 text=text, refs=[dict(ref, direction=direction, reason=reason)], alternative=alternative)
    return evaluate_claims([claim], [source], cutoff)[0]


class DisclosureTests(unittest.TestCase):
    def test_mu_sales_not_price(self):
        source = disclosure("MU", "0000723125-26-000006", "2026-02-26", "2026-03-18T23:00:06Z",
                            "MD&A · NAND", dict(salesGrowthPct=82, priceGrowth="70% 高段", shipments="低个位数增长"))
        def review(end):
            return check(source, "NAND 销售额上升", "support", "管理层披露销售额环比增长 82%", end, "位元出货也增加")
        self.assertEqual(review("2026-03-10T00:00:00Z")["status"], "unknown")
        self.assertEqual(review("2026-03-20T00:00:00Z")["status"], "support")
        price = check(source, "均价涨幅等于销售额涨幅", "oppose", "售价增幅低于 82%",
                      "2026-03-20T00:00:00Z", "数量变化")
        self.assertEqual(price["status"], "oppose")

    def test_amd_segment(self):
        source = disclosure("AMD", "0000002488-26-000123", "2026-06-27", "2026-08-04T17:40:01-04:00",
                            "MD&A · Data Center", dict(growthPct=107, products=["EPYC", "Instinct"]))
        result = check(source, "GPU 独自贡献分部增长", "unknown", "未拆分 107% 增长中的单品贡献",
                       "2026-08-06T00:00:00Z", "EPYC 也带来需求")
        self.assertEqual((result["status"], result["sourceCount"]), ("unknown", 1))
        self.assertIn("fabless_designer", company_method("2026-08-06T00:00:00Z", business="fabless_designer")["cards"])

    def test_axti_denominator_and_cash_flow(self):
        source = disclosure("AXTI", "0001437749-26-027677", "2026-06-30", "2026-08-13T16:16:33-04:00",
                            "三个月损益表与六个月现金流量表", dict(revenueThousands=[47589, 17974],
                            basicWeightedThousands=[61227, 43710], cashFromOperationsSixMonthsThousands=-900))
        current, previous = source["value"]["revenueThousands"]
        shares, old_shares = source["value"]["basicWeightedThousands"]
        self.assertEqual(round((current * old_shares / (previous * shares) - 1) * 100, 2), 89.02)
        result = check(source, "扩张可由内部现金覆盖", "unknown", "半年经营现金净流出，单季每股收入不代表现金",
                       "2026-08-14T00:00:00Z", "外部融资支持扩张")
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(result["gaps"])

    def test_jpm_capital_is_not_credit_quality(self):
        source = disclosure("JPM", "0001628280-26-008131", "2025-12-31", "2026-02-13T16:20:00-05:00",
                            "Standardized CET1", ["14.6", "15.7"])
        current, previous = map(Decimal, source["value"])
        self.assertEqual(current - previous, Decimal("-1.1"))
        end = "2026-02-14T00:00:00Z"
        self.assertEqual(company_method(end, sic=6021)["financial"], "bank")
        result = check(source, "资产质量恶化", "unknown", "只核对资本比率，未核对可比信用损失", end, "风险加权资产增长")
        self.assertEqual(result["status"], "unknown")
