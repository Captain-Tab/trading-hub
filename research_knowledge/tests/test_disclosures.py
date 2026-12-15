"""按对照报告所列 SEC 披露行复核。样本只供计算，不写入业务库。"""
from pathlib import Path
import sys
import unittest

from research_knowledge import checklist

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from research_core import call


class DisclosureTest(unittest.TestCase):
    def test_three_issuers(self):
        # 美元金额统一还原为元。快照日期仅用于筛选测试期间。
        cases = [
            ("MU", "2026-05-29", "2026-09-03", "2025-05-30", "2025-08-28",
             54_229_000_000, 11_315_000_000, 47_047_000_000, 379.27, 86.76),
            ("AMD", "2026-03-29", "2026-06-27", "2025-03-30", "2025-06-28",
             11_536_000_000, 7_685_000_000, 6_203_000_000, 50.11, 53.77),
            ("AXTI", "2026-04-01", "2026-06-30", "2025-04-01", "2025-06-30",
             47_589_000, 17_974_000, 21_366_000, 164.77, 44.90),
        ]
        for ticker, start, end, old_start, old_end, revenue, prior, gross, growth, margin in cases:
            with self.subTest(ticker=ticker):
                rows = []
                for begin, last, sales in ((old_start, old_end, prior), (start, end, revenue)):
                    rows.append(dict(period=last, form="10-Q", knownAt="2026-10-20T00:00:00Z",
                                     accession="test-" + last,
                                     values=dict(revenue=dict(value=sales, unit="USD", start=begin))))
                rows[-1]["values"]["grossProfit"] = dict(value=gross, unit="USD", start=start)
                data = dict(company=dict(version=ticker, reports=rows), cutoff="2026-10-21T00:00:00Z")
                result = call("financial-metrics", data)
                self.assertEqual(result["phase"], "partial")
                for key, expected in (("revenueGrowth", growth), ("grossMargin", margin)):
                    self.assertEqual(round(float(result["metrics"][key]["value"]) * 100, 2), expected)

    def test_axti_sales_per_share_denominator(self):
        revenue_factor = 47_589 / 17_974
        weighted = (revenue_factor / (61_227 / 43_710) - 1) * 100
        point_in_time = (revenue_factor / (65_573_212 / 46_124_935) - 1) * 100
        self.assertEqual(round(weighted, 2), 89.02)
        self.assertEqual(round(point_in_time, 2), 86.24)
        self.assertIn("加权", str(checklist("company", business="upstream_material")["cards"]))

    def test_reference_sales_scenarios(self):
        # 两组收入与倍数均为研究假设，来自对照样例。
        for shares, cases, expected in (
            (1_131_423_212, [(120e9,4,0),(200e9,5,0),(260e9,5.5,0)], [424.2444,883.8426,1263.8949]),
            (65_573_212, [(160e6,6,.1),(260e6,12,.05),(400e6,18,.05)], [13.3092,45.3147,104.5723]),
        ):
            keys = ("bear","base","bull")
            inputs = {key:dict(revenue=sales,multiple=multiple,dilution=dilution)
                      for key,(sales,multiple,dilution) in zip(keys,cases)}
            data = dict(method="P/S", currency="USD", period="2y", shares=shares, cases=inputs)
            result = call("valuation", data)
            self.assertEqual([round(float(result["results"][key]["perShare"]), 4) for key in keys], expected)
