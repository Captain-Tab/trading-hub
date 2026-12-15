import json
from unittest.mock import patch

import test_company as fixtures
import test_integration
from research import run
from test_company import MU, END


class Operating(fixtures.unittest.TestCase):
    setUp = fixtures.Research.setUp
    filing = fixtures.Research.filing

    def request(self):
        company = test_integration.Integration.request(self)["inputs"][MU]["company"]
        return dict(kind="operating", instrument=MU, cutoff=END, question="收入能否支持扩张？",
                    inputs={MU: dict(company=company)})

    def claim(self, report):
        row = next(r for r in report["facts"] if r["location"] == "revenue" and r["value"] == 120)
        ref = dict(accession=row["accession"], version=row["version"], location="revenue",
                   direction="support", reason="该期收入为正")
        return dict(id="income", kind="fact", text="本期收入为正", instrument=MU, period=row["period"],
                    unit="USD", refs=[ref])

    def test_preview_and_scope(self):
        req = self.request()
        initial = run(req, self.root)
        self.assertEqual(initial["phase"], "partial")
        self.assertTrue(initial["analysis"]["method"]["questions"])
        self.assertNotIn("valuation", initial)
        self.assertEqual(initial["metrics"]["metrics"]["revenueGrowth"]["value"], "0.2")
        self.assertEqual(initial["analysis"]["method"]["growth_pct"], 20)
        self.assertEqual(initial["analysis"]["method"]["screen"], "unknown")
        self.assertEqual(initial, run(dict(req, label="volume_ramp"), self.root))
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "完整报告"):
            run(dict(req, valuation={}), self.root)
        with self.assertRaises((KeyError, ValueError)):
            run(dict(req, kind="company"), self.root)

    def test_only_announcement_and_missing_local(self):
        req = self.request()
        data = req["inputs"][MU]["company"]["sourceData"]
        data["filings"] = [data["filings"][-1]]
        report = run(dict(req, save=True), self.root)
        self.assertEqual((report["phase"], len(report["filings"])), ("partial", 1))
        self.assertIn("缺少截止前财报", report["gaps"])
        self.assertNotIn("path", report)
        local = run(dict(req, inputs={}), self.root)
        self.assertEqual(local["phase"], "partial")
        self.assertFalse(list(self.root.iterdir()))

    def test_snapshot_version_and_method_date(self):
        req = self.request()
        req["inputs"][MU]["company"]["version"] = "wrong"
        with self.assertRaisesRegex(ValueError, "版本"):
            run(dict(req, sync=True), self.root)
        self.assertFalse((self.root / "data").exists())
        req = self.request()
        report = run(dict(req, historicalMethod=True), self.root)
        self.assertEqual(report["phase"], "partial")
        self.assertTrue(any("方法版本" in gap for gap in report["gaps"]))
        self.assertTrue(report["facts"])

    def test_ytd_revenue_cannot_support_a_quarter(self):
        req = self.request()
        current = req["inputs"][MU]["company"]["sourceData"]["filings"][1]
        current["values"]["revenue"]["start"] = "2025-01-01"
        preview = run(req, self.root)
        claim = self.claim(preview)
        result = run(dict(req, claims=[claim], save=True), self.root)
        self.assertIn("revenueGrowth", result["metrics"]["gaps"])
        self.assertEqual(result["analysis"]["claims"][0]["status"], "unknown")
        self.assertIn("期间", result["analysis"]["claims"][0]["gaps"][0])
        self.assertNotIn("path", result)

    def test_only_visible_prior_versions_can_be_compared(self):
        req = self.request()
        preview = run(dict(req, sync=True), self.root)
        claim = self.claim(preview)
        first = run(dict(req, inputs={}, claims=[claim], save=True), self.root)
        version = (self.root / first["path"]).stem.split("-")[1]
        stamp = first["facts"][0]["collectedAt"]
        replay = dict(req, inputs={}, claims=[claim], reviewOf=version, cutoff="2026-04-01T00:00:00Z")
        early = run(dict(replay, asOf=stamp), self.root)
        self.assertNotIn("review", early["analysis"])
        self.assertEqual(early["phase"], "partial")
        late = run(dict(replay, asOf="2099-01-01T00:00:00Z"), self.root)
        self.assertEqual(late["analysis"]["review"]["previous"], version)
        external = run(dict(req, claims=[claim], save=True), self.root)
        summary = (self.root / external["path"]).stem.split("-")[1]
        restricted = run(dict(replay, reviewOf=summary, asOf="2099-01-01T00:00:00Z"), self.root)
        self.assertNotIn("review", restricted["analysis"])
        self.assertEqual(restricted["phase"], "partial")

    def test_independent_claims(self):
        req = self.request()
        claim = self.claim(run(req, self.root))
        other = dict(claim, id="other", refs=[dict(claim["refs"][0], accession="absent")])
        result = run(dict(req, claims=[claim, other], save=True), self.root)
        self.assertEqual([c["status"] for c in result["analysis"]["claims"]], ["support", "unknown"])
        self.assertEqual(result["phase"], "partial")
        self.assertNotIn("path", result)
        unknown = dict(claim, kind="hypothesis", text="能否支持扩张", alternative="可能需要新增融资",
                       refs=[dict(claim["refs"][0], direction="unknown", reason="收入不能证明现金充足")])
        result = run(dict(req, claims=[unknown]), self.root)
        self.assertEqual(result["phase"], "complete")
        self.assertEqual(result["analysis"]["claims"][0]["status"], "unknown")

    def test_external_save_failure_retry_and_replay(self):
        req = self.request()
        claim = self.claim(run(req, self.root))
        req.update(save=True, claims=[claim])
        with patch("research.os.link", side_effect=OSError("发布失败")):
            with self.assertRaises(OSError):
                run(req, self.root)
        self.assertFalse(list(self.root.rglob("*.json")))
        result = run(req, self.root)
        stored = self.root / result["path"]
        archived = json.loads(stored.read_text())
        self.assertFalse(archived["references"][0]["reusable"])
        self.assertNotIn("facts", archived)
        self.assertNotIn("该期收入为正", stored.read_text())
        self.assertFalse((self.root / "data").exists())
        with self.assertRaisesRegex(ValueError, "只能使用"):
            run(dict(req, asOf=END), self.root)
        self.assertTrue(stored.exists())

    def test_pinned_review_preserves_history(self):
        req = self.request()
        preview = run(dict(req, sync=True), self.root)
        claim = self.claim(preview)
        req.update(inputs={}, claims=[claim], save=True)
        first = run(req, self.root)
        path = self.root / first["path"]
        before = path.read_bytes()
        self.assertEqual(first["path"], run(req, self.root)["path"])
        version = path.stem.split("-")[1]
        with self.assertRaisesRegex(ValueError, "时点"):
            run(dict(req, reviewOf=version), self.root)
        changed = dict(claim, refs=[dict(claim["refs"][0], direction="unknown", reason="需要核对收入确认")])
        revised = run(dict(req, cutoff="2026-04-01T00:00:00Z", reviewOf=version, claims=[changed]), self.root)
        self.assertNotEqual(first["path"], revised["path"])
        self.assertEqual(revised["analysis"]["review"]["previous"], version)
        self.assertEqual(revised["analysis"]["review"]["changes"][0]["before"], "support")
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(ValueError):
            run(dict(req, reviewOf="../company"), self.root)

    def test_explicit_condition_beats_input_label(self):
        req = self.request()
        claim = self.claim(run(req, self.root))
        test = dict(metric="revenue", operator="<", threshold=0)
        claim.update(condition=test, text="收入为负", status="support")
        result = run(dict(req, claims=[claim]), self.root)["analysis"]["claims"][0]
        self.assertEqual((result["status"], result["refs"][0]["value"]), ("oppose", 120))
        for op, expected in (("==", "support"), (">", "oppose"), ("<=", "support"),
                             (">=", "support"), ("!=", "oppose")):
            other = dict(claim, condition=dict(test, operator=op, threshold=120))
            self.assertEqual(run(dict(req, claims=[other]), self.root)["analysis"]["claims"][0]["status"], expected)
        for bad in (True, "10", float("nan")):
            other = dict(claim, condition=dict(test, threshold=bad))
            with self.assertRaises(ValueError):
                run(dict(req, claims=[other]), self.root)

    def test_verify_forecast_and_recheck(self):
        from research_data.tests.support import Library
        library = Library()
        library.root, library.clock, library.count = self.root, "2025-09-10T00:00:00Z", 0
        library.transport = library.directory = None
        library.source()
        library.call("content", "create", "x:1", data=dict(text="Future sales over 100", sourceId="123",
                     platform="x", published=library.clock))
        library.call("event", "append", data=dict(id="e", version=1, subject="MU", claim="营收高于100",
                     type="news", knownAt="2026-01-02T00:00:00Z", occurredAt=library.clock, evidenceIds=["x:1"]))
        req = self.request()
        preview = run(req, self.root)
        claim = self.claim(preview)
        claim.update(kind="prediction", origin=dict(resource="event", id="e", version=1),
                     condition=dict(metric="revenue", operator=">", threshold=100))
        # 披露在发言之后，但报告期已结束。
        result = run(dict(req, save=True, claims=[claim]), self.root)
        self.assertEqual(result["phase"], "partial")
        self.assertNotIn("path", result)
        self.assertIn("观察期", result["gaps"][0])
        library.call("event", "append", data=dict(id="before", version=1, subject="MU", claim="营收高于100",
                     type="news", knownAt=library.clock, occurredAt=library.clock, evidenceIds=["x:1"]))
        claim.update(origin=dict(resource="event", id="before", version=1))
        req.update(save=True, claims=[claim])
        first = run(req, self.root)
        path = self.root / first["path"]
        stored = json.loads(path.read_text())
        self.assertEqual(stored["analysis"]["claims"][0]["origin"]["id"], "before")
        self.assertNotIn("Future sales", path.read_text())
        later = dict(req, reviewOf=path.stem.split("-")[1], cutoff="2026-04-01T00:00:00Z")
        self.assertEqual(run(later, self.root)["analysis"]["review"]["changes"], [])
        edited = dict(claim, condition=dict(claim["condition"], threshold=150))
        self.assertNotIn("path", run(dict(later, claims=[edited]), self.root))
        library.call("content", "remove", "x:1", expectedRevision=library.call("content", key="x:1")["revision"])
        withdrawn = run(later, self.root)
        self.assertNotIn("path", withdrawn)
        self.assertNotIn("review", withdrawn["analysis"])
        self.assertEqual(withdrawn["analysis"]["claims"][0]["status"], "unknown")
