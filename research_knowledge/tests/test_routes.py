import unittest
from datetime import date

from research_knowledge import _catalog, checklist
from research_knowledge.routing import (BOTTLENECKS, BUSINESSES, FINANCIALS, PHASES, ROLES,
                                       RISKS, STAGES, financial_type, screen)


def ids(**options):
    return [item["id"] for item in checklist("company", **options)["cards"]]


class RouteTest(unittest.TestCase):
    def test_known_problems(self):
        plan = checklist("company", business="fabless_designer", stage="volume_ramp", sic="3674")
        self.assertEqual(plan["version"], "v2")
        cards = {c["id"]: c["checks"] for c in plan["cards"]}
        self.assertIn("HBM", str(cards["fabless_designer"]))
        self.assertEqual(len(cards["supply"]), 13)
        self.assertIn("volume_ramp", cards)
        self.assertNotIn("memory", ids(business="memory", stage="sampling"))
        self.assertIn("memory", ids(business="memory", stage="mature"))
        self.assertIn("decline", ids(business="other", stage="decline"))
        self.assertEqual(ids(business="equipment_test", stage="qualification"),
                         ids(business="equipment", stage="certification"))

    def test_financial_routes(self):
        for sic, kind in (("6021","bank"), (6200,"broker"), (6300,"insurer"), (6798,"reit"),
                          (6799,"financial_other"), (4900,"utility"), (6500,"real_estate"), (3674,"general")):
            self.assertEqual(financial_type(sic, "auto"), kind)
        self.assertNotIn("general", ids(sic=6021))
        self.assertNotIn("supply", ids(financial="insurer"))
        self.assertNotIn("company", ids(sic=6021))
        self.assertIn("核心一级资本", str(checklist("company", sic=6021)["cards"]))
        self.assertEqual(checklist("company", sic=6021)["screen"], "not_applicable")

    def test_no_silent_inference(self):
        self.assertEqual(checklist("company")["screen"], "unknown")
        self.assertEqual(checklist("company")["financialBasis"], "default")
        for opts in (dict(sic="123"), dict(sic=6798, financial="bank"),
                     dict(sic=6021, business="memory"), dict(indicators={"growth_pct":float("nan")}),
                     dict(indicators={"growth_pct":True}), dict(indicators={"unexpected":1}),
                     dict(stage="bad"), dict(risk="../../oops"), dict(version="v1", role="anchor")):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                ids(**opts)
        with self.assertRaises(ValueError):
            checklist("etf", sic=6021)
        with self.assertRaises(ValueError):
            checklist("industry", as_of=date(2026, 3, 10))

    def test_financial_signal_independent_of_product(self):
        for growth, expected in ((9, "loss_no_growth"), (10,"loss_transition"),
                                 (24.99,"loss_transition"), (25,"ramp")):
            plan = checklist("company", business="upstream_material", stage="sampling",
                             indicators={"profit_ttm":-1,"growth_pct":growth})
            self.assertEqual((plan["productStage"],plan["screen"]), ("sampling",expected))
            self.assertNotIn("volume_ramp", [i["id"] for i in plan["cards"]])
        self.assertEqual(screen(dict(profit_ttm=-1)), "unknown")
        self.assertEqual(screen(dict(profit_ttm=1,growth_pct=5,pe_ttm=12,profit_growth_pct=100)), "cyclical_high")

    def test_catalog_reachable(self):
        seen = set()
        for business in BUSINESSES:
            for stage in STAGES:
                result = ids(business=business, stage=stage)
                self.assertEqual(len(result), len(set(result)))
                seen.update(result)
        for field, values in (("financial",FINANCIALS),("role",ROLES),("risk",RISKS),("bottleneck",BOTTLENECKS)):
            for value in values:
                seen.update(ids(**{field:value}))
        for profit, growth in ((-1,9),(-1,10),(-1,25),(1,1)):
            seen.update(ids(indicators=dict(profit_ttm=profit,growth_pct=growth)))
        seen.update(ids(indicators=dict(profit_ttm=1,growth_pct=5,pe_ttm=10,profit_growth_pct=150)))
        for subject in ("account", "industry", "etf"):
            seen.update(c["id"] for c in checklist(subject)["cards"])
        cards = _catalog("v2")
        self.assertEqual(set(cards), seen)
        questions = [row["question"] for c in cards.values() for row in c["checks"]]
        self.assertEqual(len(questions), len(set(questions)))
        self.assertTrue(set(PHASES) <= seen)
