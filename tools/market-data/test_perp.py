import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from perp import history, normalize, quote
import time

STEP = 900000
COIN = "xyz:NVDA"


def sample(k, coin=COIN):
    return dict(t=k*STEP, T=(k+1)*STEP-1, s=coin, i="15m", o="100", h="300", l="99",
                c=str(100+k), v="1.5", n=1)


class MarketTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_01_22(self):
        requests = []
        def fetch(body, timeout):
            requests.append(body)
            return dict(coin=body["coin"], time=int(time.time()*1000),
                        levels=[[{"px":"133.85"}],[{"px":"133.86"}]])
        for coin in [COIN, "xyz:ANT"]:
            result = quote(self.root, coin, budget=1, fetch=fetch)
            self.assertEqual(result["book"]["levels"][0][0]["px"], "133.85")
            self.assertEqual(requests[-1], {"type":"l2Book","coin":coin})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_03_18(self):
        row = dict(sample(0, "xyz:ANT"), h="144.5", c="144")
        result = history(self.root, "xyz:ANT", "15m", STEP, 1, budget=1, fetch=lambda *_:[row])
        bar = result["bars"][0]
        self.assertGreaterEqual(float(bar["h"]), 144.5)
        self.assertFalse(float(bar["c"]) < 142)
        self.assertLess(float(bar["h"]), 145)

    def test_20(self):
        history(self.root, COIN, "15m", STEP, 1, budget=1, save=True, fetch=lambda *_:[sample(0)])
        past = history(self.root, COIN, "15m", STEP, 1, as_of=STEP)
        self.assertEqual(past["bars"], [])
        with self.assertRaises(ValueError):
            history(self.root, COIN, "15m", STEP, 1, budget=1, as_of=STEP)

    def test_26(self):
        for coin in (COIN, "xyz:ANT"):
            bars = [sample(k, coin) for k in range(17)]
            closed, issues = normalize(bars, coin, "15m", 16*STEP)
            self.assertEqual((len(closed), issues), (16, []))
            for bad in [bars[:13]+bars[14:], bars[::-1], bars+[bars[-1]]]:
                self.assertTrue(normalize(bad, coin, "15m", 16*STEP)[1])
            result = history(self.root, coin, "15m", 16*STEP, 16, fetch=lambda *_: bars, budget=1)
            self.assertEqual(result["sma"], "113")
            with self.assertRaises(ValueError):
                normalize([sample(0,"BTC")], coin, "15m", 16*STEP)

    def test_09(self):
        def fetch(req, timeout):
            self.assertEqual(req["req"]["startTime"], 98*STEP)
            return [sample(98)]
        args = self.root, COIN, "15m"
        history(*args, 98*STEP, 98, fetch=lambda *_: list(map(sample, range(98))), budget=1, save=True)
        result = history(*args, 100*STEP, 100, fetch=fetch, budget=1, save=True)
        self.assertEqual((result["calls"], result["missing"], result["sma"]), (1, [99*STEP], None))
        self.assertEqual(history(*args, 99*STEP, 99, budget=1)["calls"], 0)

    def test_14(self):
        def load(c):
            return history(self.root, COIN, "15m", STEP, 1, refresh=True, save=True,
                           budget=1, fetch=lambda *_: [dict(sample(0), c=c)])["refs"]
        old = load("100")
        self.assertEqual(old, load("100"))
        self.assertNotEqual(old, load("101"))
        replay = history(self.root, COIN, "15m", STEP, 1,
                         versions=old, as_of=int(time.time()*1000)+1)
        self.assertEqual(replay["bars"][0]["c"], "100")


    def test_restore(self):
        def save(price):
            return history(self.root, COIN, "15m", STEP, 1, refresh=True, save=True,
                           budget=1, fetch=lambda *_: [dict(sample(0), c=price)])["refs"]
        a = save("100")
        b = save("101")
        self.assertEqual(save("100"), a)
        self.assertEqual(history(self.root, COIN, "15m", STEP, 1)["refs"], a)
        self.assertEqual(history(self.root, COIN, "15m", STEP, 1, versions=b,
                                 as_of=int(time.time()*1000)+1)["refs"], b)

    def test_expired_cache(self):
        history(self.root, COIN, "15m", 5*STEP, 5, save=True, budget=1,
                fetch=lambda *_:list(map(sample,range(5))))
        with patch("perp.time.monotonic", side_effect=range(100)):
            r = history(self.root, COIN, "15m", 5*STEP, 5, seconds=1)
        self.assertIn("timeout", r["issues"])
        self.assertIsNone(r["sma"])

    def test_expired_book(self):
        book = dict(coin=COIN,time=999000,levels=[[{"px":"100"}],[{"px":"101"}]])
        context = [{"universe":[{"name":COIN}]},[{"markPx":"100"}]]
        clock = [1000]
        def fetch(body, _):
            if body["type"] == "l2Book":
                return book
            clock[0] += 2
            return context
        with patch("perp.time.time", side_effect=lambda:clock[0]):
            r = quote(self.root, COIN, budget=2, fetch=fetch, max_age_ms=2000)
        self.assertNotIn("book", r)
        self.assertNotIn("spread", r)
        self.assertIn("book:stale_or_wrong", r["issues"])
        self.assertIn("context", r)


if __name__ == "__main__":
    unittest.main()
