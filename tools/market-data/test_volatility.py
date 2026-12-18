import unittest
from decimal import Decimal

from volatility import HOUR, measure


def fixture(count=72):
    bars = [dict(s="xyz:ANT", i="1h", t=i*HOUR, T=(i+1)*HOUR-1,
                 o="100", h="101", l="99", c="100", v="1") for i in range(count)]
    return dict(symbol="xyz:ANT", cutoff=count*HOUR, bars=bars, issues=[], missing=[])


class VolatilityTest(unittest.TestCase):
    def test_horizon_and_direction(self):
        data = fixture()
        data["bars"][0].update(h="110", l="100")
        data["bars"][1]["l"] = "80"
        result = measure(data, 1, 6)
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["samples"][-1], dict(start=0, range24Pct=30, upPct=10, downPct=0))
        self.assertEqual(result["stats"]["range24Pct"], dict(p25=2, p50=2, p75=16))
        self.assertEqual(result["elapsedRangePct"], 2)
        self.assertEqual(measure(data, 2)["samples"][-1]["downPct"], 20)

    def test_gap_price_and_partial_block(self):
        data = fixture(73)
        data["bars"][-1].update(o="113", h="114", l="113", c="113")
        result = measure(data, 12)
        self.assertEqual(round(result["atr1h"], 4), Decimal("2.8571"))
        self.assertEqual(result["atr4h"], 2)
        data["cutoff"] -= 1
        self.assertEqual(measure(data, 12), measure(fixture(), 12))

    def test_short_or_bad_history(self):
        data = fixture(14)
        result = measure(data, 12, 18)
        for key in ("atr1h", "atr4h", "elapsedRangePct"):
            self.assertIsNone(result[key])
        self.assertIsNone(result["stats"]["upPct"])
        for bad in (dict(missing=[0]), dict(issues=["timeout"]), dict(cutoff=15*HOUR),
                    dict(bars=data["bars"][:3]+data["bars"][4:]), dict(symbol="xyz:CL")):
            with self.assertRaises(ValueError):
                measure({**data, **bad}, 12)
        for hours in (0, 25, True, 1.5):
            with self.assertRaises(ValueError):
                measure(data, hours)
