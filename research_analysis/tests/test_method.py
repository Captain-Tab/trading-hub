import unittest

from research_analysis import company_method

END = "2026-03-20T00:00:00Z"


class MethodTests(unittest.TestCase):
    def test_units_do_not_assign_product_stage(self):
        for value, unit in (("0.25", "ratio"), (25, "percent")):
            result = company_method(END, growth=value, unit=unit, profit_ttm=-1, stage="sampling")
            self.assertEqual(result["growth_pct"], 25)
            self.assertEqual((result["screen"], result["productStage"]), ("ramp", "sampling"))
            self.assertTrue(result["retrospective"])
        self.assertFalse(company_method("2026-12-15T00:00:00Z")["retrospective"])

    def test_missing_zero_invalid(self):
        for options in (dict(growth=25, profit_ttm=-1), dict(growth=25, unit="percent")):
            self.assertEqual(company_method(END, **options)["screen"], "unknown")
        self.assertEqual(company_method(END, growth=0, unit="ratio", profit_ttm=-1)["screen"], "loss_no_growth")
        for value in (True, "NaN", "Infinity", "bad"):
            with self.assertRaises(ValueError):
                company_method(END, growth=value, unit="ratio", profit_ttm=-1)

    def test_stages_and_industry(self):
        for old, new in (("certification", "qualification"), ("ramp", "volume_ramp"), ("mature", "steady_state")):
            self.assertEqual(company_method(END, stage=old)["productStage"], new)
        for stage in ("rnd", "sampling", "qualification", "volume_ramp", "steady_state", "decline", "unknown"):
            self.assertEqual(company_method(END, stage=stage)["productStage"], stage)
        result = company_method(END, sic=6021)
        self.assertEqual((result["financial"], result["screen"]), ("bank", "not_applicable"))
        self.assertIn("bank", result["cards"])
        with self.assertRaisesRegex(ValueError, "没有可用"):
            company_method(END, historical=True)
