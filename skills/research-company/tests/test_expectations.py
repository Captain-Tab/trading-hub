"""历史公开摘录与隔离反例。"""
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import test_company
from research import run
from research_core import digest

NVDA = "NASDAQ:NVDA:STOCK:USD"
COST = "NASDAQ:COST:STOCK:USD"
TARGET = dict(instrument=NVDA, year=2025, quarter=4, start="2024-10-28", end="2025-01-26",
              currency="USD", scope="consolidated", metric="revenue")
RELEASE = "2025-02-26T21:20:00Z"
PRE = "2025-02-25T21:35:00Z"
CUTOFF = "2025-02-28T00:00:00Z"
GUIDE = "https://investor.nvidia.com/news/press-release-details/2024/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2025/default.aspx"


def evidence(kind, value, published, target=TARGET, **options):
    record = dict(target=target, kind=kind, value=str(value), published=published,
                  version=published, unit="million", location="Q4 revenue",
                  publisher="issuer", uri="https://example.org/" + kind,
                  excerpt=f"Q4 revenue {value}")
    if kind == "consensus":
        record.update(publisher="wire", provider="survey", grade="reported")
    if value is None:
        del record["value"]
    record.update(options)
    return dict(record=record, digest=digest(record))


def request(events=None, consensus=None, target=TARGET, **options):
    query = dict(target=target, events=events if events is not None else [evidence("actual", 120, RELEASE)],
                 consensus=consensus if consensus is not None else [evidence("consensus", 110, PRE)])
    query.update(options)
    return dict(kind="operating", instrument=target["instrument"], question="季度合并收入与事前预期差多少？",
                cutoff=CUTOFF, expectations=query)


def historical(ticker):
    if ticker == NVDA:
        actual = evidence("actual", 39331, RELEASE, publisher="NVIDIA",
                          uri="https://investor.nvidia.com/news/press-release-details/2025/NVIDIA-Announces-Financial-Results-for-Fourth-Quarter-and-Fiscal-2025/default.aspx",
                          timeSource="https://www.globenewswire.com/news-release/2025/02/26/3033384/0/en/NVIDIA-Announces-Financial-Results-for-Fourth-Quarter-and-Fiscal-2025.html",
                          location="Q4 Fiscal 2025 GAAP / Revenue", excerpt="Revenue $39,331")
        estimate = evidence("consensus", "38.05", PRE, unit="billion", provider="LSEG",
                            publisher="Reuters", uri="https://www.marketscreener.com/quote/stock/NVIDIA-CORPORATION-57355629/news/Market-Talk-Nvidia-s-Q4-earnings-of-massive-importance-to-stocks-49159467/",
                            location="Q4 earnings / expected revenue", excerpt="$38.05 billion")
        return request([actual], [estimate], event=RELEASE)
    target = dict(TARGET, instrument=COST, year=2024, start="2024-05-13", end="2024-09-01")
    release = "2024-09-26T20:15:00Z"
    actual = evidence("actual", 79697, release, target, publisher="Costco",
                      uri="https://investor.costco.com/news/news-details/2024/Costco-Wholesale-Corporation-Reports-Fourth-Quarter-and-Fiscal-Year-2024-Operating-Results/default.aspx",
                      timeSource="https://www.globenewswire.com/news-release/2024/09/26/2954153/0/en/costco-wholesale-corporation-reports-fourth-quarter-and-fiscal-year-2024-operating-results.html",
                      location="16 Weeks Ended September 1, 2024 / Total revenue",
                      weeks=16, excerpt="Total revenue 79,697")
    estimate = evidence("consensus", "79.91", "2024-09-25T11:17:00Z", target,
                        revised="2024-09-25T13:18:00Z", version="2024-09-25T13:18:00Z",
                        unit="billion", provider="FactSet", publisher="Dow Jones",
                        uri="https://ca.marketscreener.com/quote/stock/COSTCO-WHOLESALE-CORPORAT-4866/news/Costco-Wholesale-4Q-Earnings-Profit-Expected-to-Rise-Earnings-Preview-47937329/",
                        location="Earnings preview / REVENUE", excerpt="$79.91 billion")
    return dict(request([actual], [estimate], target, event=release), cutoff="2024-09-28T00:00:00Z")


class Expectations(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def compare(self, req):
        return run(req, self.root)["analysis"]["expectations"]

    def test_materials(self):
        for key, days in [(NVDA, 91), (COST, 112)]:
            q = historical(key)["expectations"]
            target = q["target"]
            self.assertEqual((date.fromisoformat(target["end"]) - date.fromisoformat(target["start"])).days+1, days)
            record = q["consensus"][0]["record"]
            self.assertLess(record.get("revised", record["published"]), q["event"])
            for field in ("provider", "version"):
                copy = dict(record)
                del copy[field]
                self.assertNotEqual(digest(copy), q["consensus"][0]["digest"])

    def test_binding(self):
        from expectations import bind, validate_target
        for key in (NVDA, COST):
            req = historical(key)
            q = req["expectations"]
            validate_target(q["target"], key)
            actual = q["events"][0]
            self.assertEqual(bind(actual, req, self.root)["value"], actual["record"]["value"])
            with self.assertRaises(ValueError):
                bind(dict(actual, digest="wrong"), req, self.root)
            with self.assertRaises(ValueError):
                bind(actual, dict(req, asOf=CUTOFF), self.root)
        with self.assertRaises(ValueError):
            validate_target(dict(TARGET, start="2024-01-01"), NVDA)

    def test_selection(self):
        from expectations import before, window
        self.assertTrue(before(window(dict(published=PRE)), window(dict(published=RELEASE))))
        self.assertFalse(before(window(dict(published=RELEASE)), window(dict(published=RELEASE))))
        self.assertFalse(before(window(dict(published=PRE, revised=RELEASE)), window(dict(published=RELEASE))))

    def test_amounts(self):
        from expectations import amount, delta
        for value, unit in [("10000000", "USD"), ("10000", "thousand"), ("10", "million"), ("0.01", "billion")]:
            self.assertEqual(amount(dict(value=value, unit=unit)), 10_000_000)
        self.assertEqual(delta(Decimal("10000000000000000.01"), Decimal("10000000000000000"))["difference"], "0.01")
        for bad in [True, float("nan"), "NaN", "Infinity", "1e90000"]:
            with self.assertRaises(ValueError):
                amount(dict(value=bad, unit="USD"))

    def test_entry(self):
        old = request()
        old.pop("expectations")
        self.assertNotIn("expectations", run(old, self.root)["analysis"])
        report = run(dict(request(consensus=[]), save=True), self.root)
        part = report["analysis"]["expectations"]
        self.assertEqual(part["actual"]["value"], "120")
        self.assertEqual(part["comparisons"][0]["status"], "unknown")
        self.assertTrue(report["gaps"])
        self.assertFalse(list(self.root.iterdir()))

    def test_contract(self):
        text = (test_company.ROOT / "tools/research.md").read_text()
        req = json.loads(text.split('id="expectations"')[1].split('```json')[1].split('```')[0])
        self.assertEqual(self.compare(req)["comparisons"][0]["status"], "unknown")

    def check_history(self, ticker, difference, percent, provider):
        req = historical(ticker)
        out = self.compare(req)
        result = out["comparisons"][0]
        self.assertEqual(result["provider"], provider)
        self.assertEqual(result["result"]["difference"], difference)
        self.assertEqual(round(Decimal(result["result"]["ratio"])*100, 2), Decimal(percent))
        self.assertEqual(result["refs"][0]["grade"], "reported")
        for field in ("provider", "version"):
            altered = deepcopy(req)
            item = altered["expectations"]["consensus"][0]
            del item["record"][field]
            item["digest"] = digest(item["record"])
            missing = self.compare(altered)
            self.assertEqual(missing["actual"], out["actual"])
            self.assertNotIn("result", missing["comparisons"][0])

    def test_e01(self):
        self.check_history(NVDA, "1281", "3.37", "LSEG")

    def test_e02(self):
        self.check_history(COST, "-213", "-0.27", "FactSet")
        for field, change in (("metric", "netSales"), ("start", "2023-09-04"), ("start", "2024-06-03")):
            req = historical(COST)
            actual = req["expectations"]["events"][0]
            actual["record"]["target"] = dict(actual["record"]["target"], **{field: change})
            actual["digest"] = digest(actual["record"])
            self.assertEqual(self.compare(req)["comparisons"][0]["status"], "incomparable")
        self.assertEqual(79697-78185, 1512)

    def test_e10(self):
        req = historical(NVDA)
        report = run(dict(req, save=True), self.root)
        self.assertEqual(report["phase"], "partial")
        self.assertIn("缺少截止前财报", report["gaps"])
        self.assertNotIn("path", report)
        self.assertEqual(report["analysis"]["expectations"]["comparisons"][0]["status"], "compared")
        for field in ("uri", "title"):
            req["expectations"]["events"] = [{field: "https://example.org/only"}]
            self.assertEqual(self.compare(req)["comparisons"][0]["status"], "unknown")
        self.assertFalse(list(self.root.iterdir()))

    def test_e03(self):
        day = "2025-02-26"
        actual = evidence("actual", 120, day+"T12:00:00Z")
        for stamp, offset, status in [
                (day+"T11:59:00Z", None, "compared"),
                (day+"T20:00:00+08:00", None, "incomparable"),
                (day+"T12:01:00Z", None, "incomparable"),
                (day, None, "unknown"), (day, "Z", "unknown"),
                ("2025-02-25", "Z", "compared")]:
            source = evidence("consensus", 110, stamp, offset=offset)
            item = self.compare(request([actual], [source]))["comparisons"][0]
            self.assertEqual(item["status"], status, stamp)
        self.assertNotIn("actual", self.compare(dict(request(), cutoff=RELEASE)))

    def test_e04(self):
        events = [evidence("preliminary", 120, "2025-02-26T08:00:00Z"),
                  evidence("actual", 120, RELEASE),
                  evidence("restated", 100, "2025-02-27T10:00:00Z")]
        estimates = [evidence("consensus", 110, PRE), evidence("consensus", 119, "2025-02-26T11:00:00Z")]
        for i, end in enumerate([RELEASE, "2025-02-27T00:00:00Z", CUTOFF]):
            out = self.compare(dict(request(events, estimates), cutoff=end))
            self.assertEqual(out["comparisons"][0]["result"]["difference"], "10")
            self.assertEqual(len(out["revisions"]), i)
        self.assertEqual(out["revisions"][-1]["change"], "-20")
        events[0] = evidence("preliminary", None, "2025-02-26T08:00:00Z",
                             low="118", high="122", excerpt="118 to 122")
        out = self.compare(request(events, estimates))
        self.assertEqual(out["actual"]["low"], "118")
        self.assertNotIn("result", out["comparisons"][0])

    def test_e05(self):
        def source(value=110, **changes):
            return evidence("consensus", value, PRE, **changes)

        rows = [source(), source(publisher="other"), source(provider="second", version="v2")]
        items = self.compare(request(consensus=rows))["comparisons"]
        self.assertEqual(len(items), 2)
        self.assertEqual(sorted(len(i["refs"]) for i in items), [1, 2])
        mixed = self.compare(request(consensus=rows+[source(111)]))["comparisons"]
        self.assertEqual({i["provider"]: i["status"] for i in mixed},
                         {"second": "compared", "survey": "unknown"})
        for bad in [source(revised=RELEASE), source(provider=""), source(location=""),
                    source(provider="anonymous"), source(grade="analyst"),
                    evidence("consensus", 110, CUTOFF)]:
            self.assertNotIn("result", self.compare(request(consensus=[bad]))["comparisons"][0])
        self.assertNotIn("result", self.compare(request(consensus=rows, version="missing"))["comparisons"][0])

    def test_e11(self):
        revision = evidence("restated", 100, "2025-02-27T10:00:00Z")
        for q in [request(events=[revision]), request(missingEarlier=True)]:
            self.assertNotIn("result", self.compare(q)["comparisons"][0])
        restored = self.compare(request([revision, evidence("actual", 120, RELEASE)]))
        self.assertEqual(restored["comparisons"][0]["result"]["difference"], "10")
        self.assertEqual(restored["coverage"], "earliestVerified")
        self.assertEqual(self.compare(request(event=RELEASE))["coverage"], "specified")

    def test_e12(self):
        rows = [evidence("consensus", 110, PRE), evidence("consensus", 112, "2025-02-26T08:00:00Z"),
                evidence("consensus", 119, "2025-02-27T01:00:00Z")]
        for mismatch in [dict(instrument=COST), dict(start="2024-01-01"), dict(scope="segment"), dict(year=2024)]:
            rows.append(evidence("consensus", 114, "2025-02-26T10:00:00Z", dict(TARGET, **mismatch)))
        for options, diff in [({}, "8"), ({"version": PRE}, "10")]:
            result = self.compare(request(consensus=rows, **options))
            self.assertEqual(self.compare(request(consensus=rows[::-1], **options)), result)
            self.assertEqual(result["comparisons"][0]["result"]["difference"], diff)
            self.assertEqual(len(result["excluded"]), 5)

    def test_baselines(self):
        guide = evidence("guidance", 120, PRE)
        part = self.compare(request(guidance=[guide]))
        self.assertEqual(part["comparisons"][1]["result"]["difference"], "0")

    def test_e06(self):
        original = evidence("guidance", "37.5", "2024-11-20", offset="-05:00", unit="billion",
                            tolerance="2", uri=GUIDE, publisher="NVIDIA", location="Q4 Outlook",
                            excerpt="$37.5 billion, plus or minus 2%")
        correction = evidence("guidance", None, PRE, low="39000", high="39500", publisher="NVIDIA",
                              excerpt="39000 to 39500")
        req = historical(NVDA)
        guides = [original, correction]
        req["expectations"]["guidance"] = guides
        _, first, last = self.compare(req)["comparisons"]
        self.assertEqual(first["result"]["difference"], "1831")
        self.assertEqual(first["result"]["boundaryDifference"], "1081")
        self.assertEqual((first["result"]["low"], first["result"]["high"]), ("36750", "38250"))
        self.assertEqual(last["result"]["position"], "inside")
        for value in (39000, 39500):
            out = self.compare(request([evidence("actual", value, RELEASE, publisher="NVIDIA")], guidance=guides))
            self.assertEqual(out["comparisons"][-1]["result"]["position"], "inside")
        guides.append(evidence("guidance", None, "2025-02-26T01:00:00Z", publisher="NVIDIA",
                               withdrawn=True, excerpt="Outlook withdrawn"))
        last = self.compare(req)["comparisons"][-1]
        self.assertNotIn("result", last)
        self.assertIn("撤回", last["reason"])

    def test_e07(self):
        def result(value, **opts):
            return self.compare(request([evidence("actual", 10, RELEASE)],
                                        [evidence("consensus", value, PRE, **opts)]))["comparisons"][0]
        zero = result("0.01", unit="billion")["result"]
        self.assertEqual((zero["difference"], zero["ratio"]), ("0", "0"))
        for value in (0, -2):
            out = result(value)["result"]
            self.assertEqual(out["difference"], str(10-value))
            self.assertNotIn("ratio", out)
        for bad in (result(10, target=dict(TARGET, currency="EUR")), result(10, unit="?"),
                    result("NaN"), result(None)):
            self.assertNotIn("result", bad)

    def test_e13(self):
        def forecast(**options):
            opts = dict(frozenAt=PRE, condition="orders delivered", met=True, observation="orders-1")
            return evidence("forecast", 117, PRE, **{**opts, **options})

        for item, status in [(forecast(), "compared"), (forecast(met=False), "unknown"),
                             (forecast(frozenAt=RELEASE), "incomparable"),
                             (forecast(target=dict(TARGET, quarter=3)), "incomparable"),
                             (forecast(observation=""), "unknown")]:
            original = digest(item)
            consensus, check = self.compare(request(forecast=[item]))["comparisons"]
            self.assertEqual(check["status"], status)
            self.assertEqual(consensus["result"]["difference"], "10")
            self.assertEqual(digest(item), original)

    def test_e09(self):
        from test_integration import Integration
        from test_operating import Operating
        forecast = evidence("forecast", 117, PRE, frozenAt=PRE, condition="delivered", met=True, observation="a")
        out = self.compare(request(forecast=[forecast], guidance=[evidence("guidance", 118, PRE)]))
        self.assertEqual([r["result"]["difference"] for r in out["comparisons"]], ["10", "2", "3"])
        legacy = dict(Integration().request(), save=False, sync=False)
        source = run(legacy, self.root)["current"]["accession"]
        base = dict(period="FY26", unit="USD", metric="sales")
        record = dict(base, kind="consensus", instrument=legacy["instrument"], value=110, publisher="test",
                      knownAt=PRE, uri="https://example.org/independent")
        method = dict(forecast=dict(base, value=117, source=source, firstIndicator="orders"),
                      consensus=dict(base, value=110, source=digest(record)), consensusEvidence=record)
        old = run(dict(legacy, method=method), self.root)
        self.assertEqual(old["judgment"]["expectation"]["difference"], "7")
        self.assertNotIn("expectations", run(Operating().request(), self.root)["analysis"])

    def store(self, item, number, acquired="2025-02-27T00:00:00Z"):
        from research_data.tests.support import Library
        lib = Library()
        lib.setUp()
        self.addCleanup(lib.doCleanups)
        lib.root = self.root
        lib.clock = acquired
        record = item["record"]
        key = f"x:{number}"
        lib.call("content", "create", key, operationId=str(number), data=dict(text=json.dumps(record), sourceId="123",
                                                     platform="x", published=record["published"]))
        detail = lib.call("content", key=key)
        return dict(ref={k: detail[k] for k in ("id", "version", "sha256", "acquisitionId")})

    def stored_request(self):
        req = request()
        for index, key in enumerate(("events", "consensus"), 1):
            req["expectations"][key] = [self.store(req["expectations"][key][0], index)]
        return dict(req, asOf=CUTOFF)

    def archive_request(self):
        from test_operating import Operating
        op = Operating()
        base = op.request()
        synced = run(dict(base, sync=True), self.root)
        version = synced["versions"]["company"]
        target = dict(TARGET, instrument=test_company.MU, start="2025-10-01", end="2025-12-31")
        event = dict(companyVersion=version, accession="0000723125-26-000002")
        estimate = evidence("consensus", 110, "2026-03-01T00:00:00Z", target,
                            unit="USD", excerpt="private-sentinel revenue 110")
        part = request([event], [estimate], target)["expectations"]
        return dict(base, claims=[op.claim(synced)], expectations=part,
                    inputs={test_company.MU: dict(company=dict(version=version))})

    def test_storage(self):
        self.assertEqual(self.compare(self.stored_request())["comparisons"][0]["status"], "compared")
        req = self.archive_request()
        out = run(req, self.root)
        self.assertEqual(out["phase"], "complete", out["gaps"])
        self.assertEqual(out["analysis"]["expectations"]["actual"]["value"], "120")
        req["expectations"]["events"][0]["accession"] = "missing"
        self.assertEqual(self.compare(req)["comparisons"][0]["status"], "unknown")

    def test_e08(self):
        from research_data.storage import database
        req = self.stored_request()
        q = req["expectations"]
        q["forecast"] = [self.store(evidence("forecast", 117, PRE, frozenAt=PRE,
                                             observation="abc", condition="met", met=True), 3)]
        q["guidance"] = [self.store(evidence("guidance", 115, PRE), 4)]
        valid = self.compare(req)
        self.assertEqual([r["status"] for r in valid["comparisons"]], ["compared"]*3)
        before = {p: p.read_bytes() for p in self.root.rglob("*.sqlite")}
        with patch("socket.socket.connect", side_effect=AssertionError) as net, patch("research.publish") as save:
            for stamp in ("2025-02-26T23:59:59Z", "2025-02-27T00:00:00Z"):
                self.assertNotIn("actual", self.compare(dict(req, asOf=stamp)))
            for field in ("events", "consensus", "forecast", "guidance"):
                copy = deepcopy(req)
                copy["expectations"][field][0]["ref"]["sha256"] = "0"*64
                self.assertTrue(run(copy, self.root)["gaps"])
                self.assertIn("unknown", [x["status"] for x in self.compare(copy)["comparisons"]])
            self.assertNotIn("actual", self.compare(dict(request(), asOf=CUTOFF)))
            self.compare(request(consensus=[]))
            self.assertFalse(net.called or save.called)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.sqlite")})
        from expectations import execute
        with patch("expectations.execute", side_effect=lambda *a, **k: dict(execute(*a, **k), truncated=True)):
            self.assertNotIn("actual", self.compare(req))
        with database(self.root, write=True) as db:
            db.execute("UPDATE objects SET restricted=1 WHERE id='x:2'")
        restricted = self.compare(req)
        self.assertNotIn("survey", json.dumps(restricted))
        self.assertEqual(restricted["comparisons"][0]["status"], "unknown")
        with database(self.root, write=True) as db:
            db.execute(
                "UPDATE objects SET hidden=1 WHERE id='x:1'")
        self.assertNotIn("actual", self.compare(req))

    def test_e16(self):
        from research import operating_report, operating_archive, publish, archive_path
        req = self.archive_request()
        preview = operating_report(req, self.root)
        self.assertFalse((self.root/"study").exists())
        frozen = operating_archive(dict(req, save=True), preview)
        key = req["instrument"]
        self.assertNotIn("private-sentinel", json.dumps(frozen))
        self.assertFalse(frozen["analysis"]["expectations"]["comparisons"][0]["refs"][0]["reusable"])
        target = archive_path(self.root, key, "operating", digest(frozen))
        with patch("research.os.link", side_effect=OSError("write failed")), self.assertRaises(OSError):
            publish(self.root, key, "operating", frozen)
        self.assertFalse(target.exists())
        path = publish(self.root, key, "operating", frozen)
        original = target.read_bytes()
        with patch("research.os.link", side_effect=AssertionError):
            self.assertEqual(publish(self.root, key, "operating", frozen), path)
        later = dict(req, cutoff="2026-04-01T00:00:00Z", reviewOf=digest(frozen))
        review = run(later, self.root)
        self.assertFalse(review["analysis"]["review"]["expectationsChanged"])
        replay = run(dict(later, asOf="2099-01-01T00:00:00Z", save=True), self.root)
        self.assertNotIn("review", replay["analysis"])
        self.assertNotIn("path", replay)
        self.assertEqual(target.read_bytes(), original)
        target.write_bytes(b"conflict")
        with self.assertRaisesRegex(ValueError, "冲突"):
            publish(self.root, key, "operating", frozen)
        self.assertEqual(target.read_bytes(), b"conflict")

    def test_e17(self):
        for key in (test_company.QQQ, "NYSE:TEST:STOCK:USD"):
            with self.assertRaisesRegex(ValueError, "Nasdaq"):
                run(dict(request(), instrument=key), self.root)
        q = request()
        q["expectations"]["target"] = [TARGET, TARGET]
        self.assertEqual(self.compare(q)["comparisons"][0]["status"], "unknown")
        self.assertEqual(self.compare(request(consensus=[]))["comparisons"][0]["status"], "unknown")
        old = self.archive_request()
        old.pop("expectations")
        first = run(dict(old, save=True), self.root)
        version = Path(first["path"]).stem.split("-")[1]
        new = run(dict(old, cutoff="2026-04-01T00:00:00Z", reviewOf=version), self.root)
        self.assertEqual(new["analysis"]["review"]["previous"], version)

    def pricing(self):
        cases = {key: dict(revenue="1000", multiple=str(n), dilution="0")
                 for key, n in zip(("bear", "base", "bull"), (1, 2, 4))}
        return dict(target=TARGET, published=PRE, sharesAt=PRE, sharesSource="test filing",
                    assumptionSource="constructed", valuation=dict(
                        period="FY2025", method="PS", shares="100", currency="USD", cases=cases,
                        referencePrice=dict(value="20", asOf=PRE, currency="USD", source="test quote")))

    def test_pricing(self):
        from expectations import pricing_requirements
        req = request()
        inputs = self.pricing()
        output = pricing_requirements(req, inputs, self.root)
        self.assertEqual(output["assumptions"]["cutoff"], RELEASE)
        self.assertNotIn("cutoff", inputs["valuation"])

    def test_e14(self):
        from expectations import pricing_requirements
        req = request(consensus=[])
        inputs = self.pricing()
        result = pricing_requirements(req, inputs, self.root)
        self.assertEqual([Decimal(result["results"][name]["implied"]["revenue"]) for name in ("bear", "base", "bull")],
                         [2000, 1000, 500])
        self.assertEqual(result["assumptions"]["period"], "FY2025")
        self.assertNotIn("result", self.compare(req)["comparisons"][0])
        for field in ("sharesAt", "published"):
            self.assertIn("missing", pricing_requirements(req, dict(inputs, **{field: RELEASE}), self.root))
        self.assertIn("missing", pricing_requirements(dict(req, asOf=CUTOFF), inputs, self.root))
        self.assertIn("missing", pricing_requirements(req, {}, self.root))
        for field in ("shares", "referencePrice"):
            v = deepcopy(inputs)
            del v["valuation"][field]
            self.assertIn("missing", pricing_requirements(req, v, self.root))
        inputs["valuation"]["referencePrice"]["asOf"] = RELEASE
        self.assertIn("missing", pricing_requirements(req, inputs, self.root))

    def test_e15(self):
        req = self.archive_request()
        output = run(req, self.root)
        part = output["analysis"]["expectations"]
        self.assertEqual(part["comparisons"][0]["result"]["difference"], "0.00001")
        metrics = output["metrics"]["metrics"]
        self.assertEqual(Decimal(metrics["revenueGrowth"]["value"]), Decimal("0.2"))
        self.assertEqual(metrics["grossMargin"]["inputs"], ["10", "120"])
        self.assertLess(Decimal(metrics["grossMargin"]["value"]), Decimal("0.10"))
        req["expectations"]["consensus"] = []
        missing = run(req, self.root)
        self.assertEqual(missing["metrics"], output["metrics"])
        self.assertNotIn("result", missing["analysis"]["expectations"]["comparisons"][0])

    def test_repeat(self):
        for symbol in (NVDA, COST):
            reports = [run(historical(symbol), self.root) for _ in range(2)]
            self.assertEqual(reports[0], reports[1])
            part = reports[0]["analysis"]["expectations"]
            raw = historical(symbol)["expectations"]
            actual = int(raw["events"][0]["record"]["value"])
            expected = int(raw["consensus"][0]["record"]["value"].replace(".", "")) * 10
            self.assertEqual(part["comparisons"][0]["result"]["difference"], str(actual-expected))
            self.assertEqual(part["coverage"], "specified")
            self.assertEqual(reports[0]["phase"], "partial")
            self.assertNotIn("path", reports[0])

    def test_uncertain_initial_and_observation(self):
        revised = evidence("actual", 120, PRE, revised=RELEASE)
        broken = dict(evidence("preliminary", 115, PRE), digest="wrong")
        actual = evidence("actual", 120, RELEASE)
        clash = evidence("actual", 120, RELEASE, unit="billion")
        for rows in ([revised], [broken, actual], [actual, clash]):
            part = self.compare(request(events=rows))
            self.assertEqual(part["comparisons"][0]["status"], "unknown")
        old = evidence("forecast", 117, PRE, frozenAt=PRE, met=True, condition="a", observation="same")
        new = evidence("forecast", 118, PRE, frozenAt=PRE, met=True, condition="b", observation="same")
        valid = evidence("forecast", 105, PRE, frozenAt=PRE, met=True, condition="c", observation="other")
        part = self.compare(request(forecast=[old, new, valid]))
        self.assertEqual(sorted(i["status"] for i in part["comparisons"]), ["compared", "compared", "unknown"])

    def test_revoked_prior_and_late_capture(self):
        from research_data.storage import database
        req = self.archive_request()
        part = req["expectations"]
        stored = self.store(part["consensus"][0], 17)
        part["consensus"] = [stored]
        initial = run(dict(req, save=True), self.root)
        version = Path(initial["path"]).stem.split("-")[1]
        later = dict(req, cutoff="2026-04-03T00:00:00Z", reviewOf=version)
        self.assertIn("review", run(later, self.root)["analysis"])
        with database(self.root, write=True) as db:
            db.execute("UPDATE objects SET restricted=1 WHERE id='x:17'")
        part["consensus"] = [evidence("consensus", 115, "2026-03-01T00:00:00Z",
                                      part["target"], unit="USD")]
        restricted = run(dict(later, save=True), self.root)
        self.assertNotIn("review", restricted["analysis"])
        self.assertNotIn("path", restricted)
        self.assertNotIn("private-sentinel", json.dumps(restricted))

    def test_contradictory_sources(self):
        req = historical(NVDA)
        q = req["expectations"]
        mixed = deepcopy(q["consensus"][0]["record"])
        mixed["uri"] = q["events"][0]["record"]["uri"] + "#preview"
        q["consensus"] = [dict(record=mixed, digest=digest(mixed))]
        self.assertNotIn("result", self.compare(req)["comparisons"][0])
        for missing in ("version", "provider"):
            req = historical(COST)
            req["expectations"][missing] = ""
            self.assertNotIn("result", self.compare(req)["comparisons"][0])

    def test_snapshot_and_pricing_replay(self):
        from expectations import pricing_requirements
        req = self.stored_request()
        saved = self.store(dict(record=self.pricing()), 5)
        self.assertEqual(pricing_requirements(req, saved, self.root)["phase"], "complete")
        self.assertIn("missing", pricing_requirements(dict(req, asOf="2025-02-27T00:00:00Z"), saved, self.root))
        for provider, status in (("survey", "compared"), ("issuer", "unknown"), ("N/A", "unknown")):
            record = evidence("consensus", 110, PRE, grade="snapshot", provider=provider, publisher=provider)
            self.assertEqual(self.compare(request(consensus=[record]))["comparisons"][0]["status"], status)

    def test_repair_event_boundary(self):
        from expectations import pricing_requirements
        early = "2025-02-26T08:00:00Z"
        estimates = [evidence("consensus", 110, PRE), evidence("consensus", 119, "2025-02-26T11:00:00Z")]
        for revised in ("2025-02-26T22:00:00Z", CUTOFF):
            changed = evidence("preliminary", 121, early, revised=revised, version="edited")
            events = [evidence("actual", 120, RELEASE), changed]
            req = request(events, estimates)
            with self.subTest(revised=revised):
                self.assertNotIn("actual", self.compare(req))
                self.assertIn("missing", pricing_requirements(req, self.pricing(), self.root))
                events.append(evidence("preliminary", 120, early))
                out = self.compare(req)
                self.assertEqual(out["comparisons"][0]["result"]["difference"], "10")
                self.assertEqual("edited" in {r["version"] for r in out["revisions"]}, revised != CUTOFF)
                self.assertEqual(out, self.compare(request(events[::-1], estimates[::-1])))

    def test_repair_revision_isolation(self):
        events = [evidence("actual", 120, RELEASE),
                  evidence("restated", 100, "2025-02-27T10:00:00Z", unit="?")]
        out = self.compare(request(events))
        self.assertEqual(out["comparisons"][0]["result"]["difference"], "10")
        self.assertIn("changeMissing", out["revisions"][0])
        self.assertNotIn("change", out["revisions"][0])
        req = self.archive_request()
        q = req["expectations"]
        q["events"].append(evidence("restated", 100, "2026-03-19T00:00:00Z", q["target"], unit="?"))
        report = run(dict(req, save=True), self.root)
        self.assertEqual(report["analysis"]["expectations"]["comparisons"][0]["status"], "compared")
        self.assertEqual(report["phase"], "partial")
        self.assertNotIn("path", report)

    def test_repair_consensus_eligibility(self):
        old = evidence("consensus", 110, PRE)
        later = "2025-02-26T08:00:00Z"
        for bad in (evidence("consensus", 112, later, unit="?"), evidence("consensus", None, later),
                    evidence("consensus", 112, later, uri="https://example.org/actual")):
            with self.subTest(record=bad["record"]):
                req = request(consensus=[bad, old])
                out = self.compare(req)
                self.assertEqual(out["comparisons"][0]["result"]["difference"], "10")
                self.assertTrue(out["excluded"])
                req["expectations"]["version"] = later
                self.assertNotIn("result", self.compare(req)["comparisons"][0])
        conflict = [old, evidence("consensus", 112, later), evidence("consensus", 113, later)]
        self.assertEqual(self.compare(request(consensus=conflict))["comparisons"][0]["status"], "unknown")

    def test_repair_guidance_identity(self):
        first = evidence("guidance", 110, PRE, version="v1")
        later = "2025-02-26T08:00:00Z"

        def guides(other):
            out = self.compare(request(guidance=[other, first]))
            self.assertEqual(out["comparisons"][0]["result"]["difference"], "10")
            return out["comparisons"][1:]

        for other in [evidence("guidance", 115, later, version="v1"),
                      evidence("guidance", None, later, version="v1", withdrawn=True)]:
            self.assertEqual([i["status"] for i in guides(other)], ["unknown"])
        duplicate = guides(evidence("guidance", "0.11", later, version="v1", unit="billion"))
        self.assertEqual(len(duplicate), 1)
        self.assertEqual(len(duplicate[0]["refs"]), 2)
        self.assertEqual(duplicate[0]["result"]["difference"], "10")

    def test_repair_quote_identity(self):
        from expectations import pricing_requirements
        for field in ("inputs", "valuation", "referencePrice", "base"):
            inputs = self.pricing()
            valuation = inputs["valuation"]
            row = {"inputs": inputs, "valuation": valuation, "referencePrice": valuation["referencePrice"],
                   "base": valuation["cases"]["base"]}[field]
            with self.subTest(field=field):
                row["instrument"] = COST
                self.assertIn("missing", pricing_requirements(request(), inputs, self.root))
                row["instrument"] = NVDA
                self.assertEqual(pricing_requirements(request(), inputs, self.root)["phase"], "complete")

    def saved_review(self, req):
        saved = run(dict(req, save=True), self.root)
        return dict(deepcopy(req), save=True, reviewOf=Path(saved["path"]).stem.split("-")[1],
                    cutoff="2026-04-03T00:00:00Z")

    def test_repair_forecast_identity(self):
        req = self.archive_request()
        target = req["expectations"]["target"]
        stamp = "2026-03-01T00:00:00Z"

        def prediction(value, condition, observation="a"):
            return evidence("forecast", value, stamp, target, frozenAt=stamp, unit="USD",
                            observation=observation, condition=condition, met=True)

        original = prediction(117, "orders")
        req["expectations"]["forecast"] = [original]
        later = self.saved_review(req)
        for altered in (prediction(117, "sales"), prediction(119, "orders")):
            later["expectations"]["forecast"] = [altered]
            out = run(later, self.root)
            self.assertNotIn("path", out)
            self.assertNotIn("review", out["analysis"])
            self.assertNotIn("result", out["analysis"]["expectations"]["comparisons"][-1])
        later["expectations"]["forecast"] = [original, prediction(119, "sales", "b")]
        self.assertIn("path", run(later, self.root))

    def test_repair_prior_evidence(self):
        req = self.archive_request()
        later = self.saved_review(req)
        q = later["expectations"]
        old = q.pop("consensus")
        current = self.compare(req)["actual"]
        q["guidance"] = [evidence("guidance", 115, "2026-03-01T00:00:00Z", q["target"],
                                  publisher=current["publisher"], unit="USD")]
        for replacement in (None, [evidence("consensus", 112, "2026-03-02T00:00:00Z", q["target"], unit="USD")]):
            if replacement:
                q["consensus"] = replacement
            out = run(later, self.root)
            self.assertNotIn("path", out)
            self.assertNotIn("review", out["analysis"])
            self.assertEqual(out["phase"], "partial")
            self.assertEqual(out["analysis"]["expectations"]["comparisons"][-1]["status"], "compared")
        q["consensus"].extend(old)
        self.assertIn("path", run(later, self.root))

    def test_source_identity_and_selection(self):
        a = evidence("consensus", 110, PRE, provider="LSEG")
        b = evidence("consensus", 115, PRE, provider=" lseg ")
        other = evidence("consensus", 113, PRE, provider="FactSet")
        req = request(consensus=[a, b, other])
        rows = self.compare(req)["comparisons"]
        self.assertEqual([(i["provider"], i["status"]) for i in rows],
                         [("FactSet", "compared"), ("LSEG", "unknown")])
        req["expectations"]["provider"] = " LsEg "
        self.assertEqual(self.compare(req)["comparisons"], rows[1:])
        same = evidence("consensus", 110, PRE, provider="LSEG ", publisher="other")
        merged = self.compare(request(consensus=[a, same]))["comparisons"]
        self.assertEqual(len(merged), 1)
        self.assertEqual({r["publisher"] for r in merged[0]["refs"]}, {"wire", "other"})
        self.assertEqual(merged, self.compare(request(consensus=[same, a]))["comparisons"])

    def test_mixed_guidance_publishers(self):
        valid = evidence("guidance", 110, PRE)
        foreign = evidence("guidance", 115, PRE, publisher="third party")
        withdrawn = evidence("guidance", None, "2025-02-26T08:00:00Z", withdrawn=True)
        out = self.compare(request(guidance=[foreign, valid]))
        self.assertEqual(out["comparisons"][1]["result"]["difference"], "10")
        self.assertTrue(out["excluded"])
        self.assertEqual(self.compare(request(guidance=[foreign]))["comparisons"][1]["status"], "incomparable")
        out = self.compare(request(guidance=[withdrawn, foreign, valid]))
        self.assertEqual([r["status"] for r in out["comparisons"]], ["compared", "compared", "unknown"])
        self.assertIn("撤回", out["comparisons"][-1]["reason"])

    def test_sampling_day_offset(self):
        for day, offset, expected in [("2025-02-24", "Z", True), ("2025-02-25", "+08:00", True),
                                      ("2025-02-24", None, False), ("2025-02-26", "Z", False)]:
            with self.subTest(day=day, offset=offset):
                row = evidence("consensus", 110, PRE, sampledAt=day, offset=offset)
                selected = self.compare(request(consensus=[row]))["comparisons"][0]
                self.assertEqual("result" in selected, expected)

    def review_with_preliminary(self, stored=True):
        req = self.archive_request()
        q = req["expectations"]
        first = evidence("preliminary", 120, "2026-03-18T08:00:00Z", q["target"], unit="USD", publisher="Test")
        ref = self.store(first, 35, "2026-03-19T00:00:00Z") if stored else first
        q["events"].append(ref)
        later = self.saved_review(req)
        current = later["expectations"]
        current["events"].pop()
        current["consensus"].append(evidence("consensus", 119, "2026-03-18T11:00:00Z",
                                             q["target"], unit="USD"))
        return later, ref

    def test_review_event_and_price(self):
        from expectations import pricing_requirements
        later, first = self.review_with_preliminary()
        initial = digest(later)
        out = run(later, self.root)
        self.assertEqual(digest(later), initial)
        self.assertIn("path", out)
        result = out["analysis"]["expectations"]
        self.assertEqual(result["actual"]["published"], "2026-03-18T08:00:00Z")
        self.assertEqual(result["comparisons"][0]["result"]["difference"], "0.00001")
        inputs = dict(self.pricing(), target=later["expectations"]["target"])
        quote = inputs["valuation"]["referencePrice"]
        quote["asOf"] = "2026-03-18T12:00:00Z"
        self.assertIn("missing", pricing_requirements(later, inputs, self.root))
        quote["asOf"] = "2026-03-18T07:00:00Z"
        self.assertEqual(pricing_requirements(later, inputs, self.root)["phase"], "complete")
        later["expectations"]["events"].append(first)
        self.assertEqual(result, self.compare(dict(later, save=False)))
        later["expectations"]["events"] = []
        restored = self.compare(dict(later, save=False))
        self.assertEqual(restored["actual"], result["actual"])
        self.assertEqual(restored["revisions"], result["revisions"])

    def test_review_event_restricted_or_late(self):
        from expectations import pricing_requirements
        from research_data.storage import database
        later, first = self.review_with_preliminary()
        inputs = dict(self.pricing(), target=later["expectations"]["target"])
        with database(self.root, write=True) as db:
            db.execute("UPDATE objects SET restricted=1 WHERE id=?", (first["ref"]["id"],))
        for req in [later, dict(later, asOf="2026-03-19T00:00:00Z")]:
            out = run(req, self.root)
            self.assertEqual(out["phase"], "partial")
            self.assertNotIn("path", out)
            self.assertNotIn("actual", out["analysis"]["expectations"])
            self.assertNotIn(first["ref"]["id"], json.dumps(out))
            self.assertIn("missing", pricing_requirements(req, inputs, self.root))

    def test_review_missing_temporary_event(self):
        from expectations import pricing_requirements
        later, first = self.review_with_preliminary(stored=False)
        out = run(later, self.root)
        self.assertNotIn("actual", out["analysis"]["expectations"])
        self.assertNotIn("path", out)
        inputs = dict(self.pricing(), target=later["expectations"]["target"])
        self.assertIn("missing", pricing_requirements(later, inputs, self.root))
        later["expectations"]["events"].append(first)
        self.assertIn("path", run(later, self.root))

    def test_review_stored_consensus_versions(self):
        req = self.archive_request()
        q = req["expectations"]
        old = q["consensus"][0]
        ref = self.store(old, 36, "2026-03-19T00:00:00Z")
        q["consensus"] = [ref]
        later = self.saved_review(req)
        current = later["expectations"]
        altered = evidence("consensus", 115, old["record"]["published"], q["target"], unit="USD")
        for records in ([altered], [ref, altered], [altered, ref]):
            current["consensus"] = records
            out = run(later, self.root)
            self.assertEqual(out["analysis"]["expectations"]["comparisons"][0]["status"], "unknown")
            self.assertNotIn("path", out)
        current["consensus"] = [evidence("consensus", 112, "2026-03-02T00:00:00Z", q["target"],
                                          unit="USD", provider=" SURVEY ")]
        out = run(later, self.root)
        self.assertIn("path", out)
        row = out["analysis"]["expectations"]["comparisons"][0]
        self.assertEqual(row["result"]["difference"], "0.000008")
        self.assertEqual(row["history"][0]["ref"], ref["ref"])

    def test_review_independent_provider_survives_missing_original(self):
        req = self.archive_request()
        q = req["expectations"]
        second = evidence("consensus", 108, "2026-03-01T08:00:00Z", q["target"], unit="USD", provider="other")
        q["consensus"].append(second)
        later = self.saved_review(req)
        later["expectations"]["consensus"] = [second]
        out = run(later, self.root)
        self.assertNotIn("path", out)
        self.assertNotIn("review", out["analysis"])
        rows = out["analysis"]["expectations"]["comparisons"]
        self.assertEqual([r["result"]["difference"] for r in rows if r["status"] == "compared"], ["0.000012"])
        self.assertIn("unknown", [r["status"] for r in rows])

    def test_review_replay_acquisition_boundary(self):
        from expectations import pricing_requirements
        req = self.archive_request()
        q = req["expectations"]
        early = evidence("preliminary", 120, "2026-03-18T08:00:00Z", q["target"], unit="USD", publisher="Test")
        acquired = "2099-01-01T00:00:00Z"
        q["events"].append(self.store(early, 40, acquired))
        q["consensus"] = [self.store(q["consensus"][0], 41, "2026-03-19T00:00:00Z")]
        inputs = self.store(dict(record=dict(self.pricing(), target=q["target"])), 42, "2026-03-19T00:00:00Z")
        later = dict(self.saved_review(req), save=False)
        later["expectations"]["events"].pop()
        later["expectations"]["consensus"] = []
        for stamp in ("2098-12-31T23:59:59Z", acquired):
            replay = dict(later, asOf=stamp)
            self.assertNotIn("actual", self.compare(replay))
            self.assertIn("missing", pricing_requirements(replay, inputs, self.root))
        replay = dict(later, asOf="2099-01-01T00:00:01Z")
        self.assertEqual(self.compare(replay)["comparisons"][0]["result"]["difference"], "0.00001")
        self.assertEqual(pricing_requirements(replay, inputs, self.root)["assumptions"]["cutoff"],
                         "2026-03-18T08:00:00Z")

    def test_pricing_day_offset(self):
        from expectations import pricing_requirements
        inputs = dict(self.pricing(), sharesAt="2025-02-26", offset="+08:00")
        self.assertEqual(pricing_requirements(request(), inputs, self.root)["phase"], "complete")
        for offset in ("-05:00", None):
            changed = dict(inputs, offset=offset)
            self.assertIn("missing", pricing_requirements(request(), changed, self.root))

    def test_review_stored_guidance_and_prediction(self):
        req = self.archive_request()
        q = req["expectations"]
        stamp = "2026-03-01T00:00:00Z"
        acquired = "2026-03-19T00:00:00Z"
        guide = evidence("guidance", 110, stamp, q["target"], unit="USD", publisher="Test")
        prediction = evidence("forecast", 117, stamp, q["target"], unit="USD", frozenAt=stamp,
                              observation="orders", condition="delivered", met=True)
        q["guidance"] = [self.store(guide, 50, acquired)]
        q["forecast"] = [self.store(prediction, 51, acquired)]
        later = self.saved_review(req)
        later["expectations"].pop("forecast")
        later["expectations"].pop("guidance")
        out = run(later, self.root)
        self.assertIn("path", out)
        self.assertFalse(out["analysis"]["review"]["expectationsChanged"])
        withdrawn = evidence("guidance", None, "2026-03-02T00:00:00Z", q["target"], publisher="Test",
                             withdrawn=True, excerpt="withdrawn")
        later["expectations"]["guidance"] = [withdrawn]
        out = run(later, self.root)
        self.assertNotIn("path", out)
        rows = out["analysis"]["expectations"]["comparisons"]
        self.assertEqual([row["status"] for row in rows], ["compared", "compared", "unknown", "compared"])
        self.assertIn("撤回", rows[2]["reason"])
        self.assertEqual(rows[-1]["result"]["difference"], "0.000003")

    def test_mixed_forecast_eligibility(self):
        req = self.archive_request()
        q = req["expectations"]
        release = self.compare(req)["actual"]["published"]

        def prediction(key, frozen, target=q["target"]):
            return evidence("forecast", 117, PRE, target, unit="USD", observation=key,
                            frozenAt=frozen, condition="delivered", met=True)

        good = prediction("A", PRE)
        late = prediction("B", release)
        other_quarter = prediction("B", PRE, dict(q["target"], quarter=3))
        for records in ([good, late], [late, good], [good, other_quarter],
                        [good, prediction("B", "2026-03-19T12:00:00Z")]):
            q["forecast"] = records
            out = run(dict(req, save=True), self.root)
            self.assertEqual(out["phase"], "partial")
            self.assertNotIn("path", out)
            rows = out["analysis"]["expectations"]["comparisons"]
            self.assertEqual(rows[0]["status"], "compared")
            self.assertEqual(rows[1]["result"]["difference"], "0.000003")
            self.assertEqual((rows[2]["observation"], rows[2]["status"]), ("B", "incomparable"))
            self.assertNotIn("result", rows[2])
            self.assertTrue(any("forecast" in gap for gap in out["gaps"]))
        q["forecast"] = [late, prediction("C", "2026-03-18")]
        rows = self.compare(req)["comparisons"][1:]
        self.assertEqual([(r["observation"], r["status"]) for r in rows],
                         [("B", "incomparable"), ("C", "unknown")])
        q["forecast"] = [good, late, prediction("B", PRE)]
        out = run(dict(req, save=True), self.root)
        self.assertIn("path", out)
        self.assertEqual([r["status"] for r in out["analysis"]["expectations"]["comparisons"]],
                         ["compared"] * 3)

    def test_sampling_metadata(self):
        for ticker in (NVDA, COST):
            result = self.compare(historical(ticker))
            self.assertNotIn("samplingStatus", result["actual"])
            row = result["comparisons"][0]
            self.assertEqual(row["status"], "compared")
            self.assertEqual(row["refs"][0]["samplingStatus"], "unknown")
            self.assertNotIn("sampledAt", row["refs"][0])
        old = evidence("consensus", 109, "2025-02-24T09:00:00Z", sampledAt=None)
        new = evidence("consensus", 110, PRE, sampledAt="2025-02-25T08:00:00Z")
        row = self.compare(request(consensus=[new, old]))["comparisons"][0]
        self.assertEqual(row["refs"][0]["sampledAt"], "2025-02-25T08:00:00Z")
        self.assertNotIn("samplingStatus", row["refs"][0])
        self.assertEqual(row["history"][0]["samplingStatus"], "unknown")

    def test_sampling_legacy_review(self):
        from research import operating_archive, operating_report, publish
        req = self.archive_request()
        frozen = operating_archive(dict(req, save=True), operating_report(req, self.root))
        ref = frozen["analysis"]["expectations"]["comparisons"][0]["refs"][0]
        ref.pop("samplingStatus", None)
        version = digest(frozen)
        path = self.root / publish(self.root, req["instrument"], "operating", frozen)
        later = dict(req, reviewOf=version, cutoff="2026-04-03T00:00:00Z")
        out = run(later, self.root)
        self.assertFalse(out["analysis"]["review"]["expectationsChanged"])
        self.assertEqual(digest(json.loads(path.read_bytes())), version)
