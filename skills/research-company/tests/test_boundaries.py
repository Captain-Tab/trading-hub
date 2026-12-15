import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from unittest.mock import patch

import test_company as fixtures
import test_integration
from research import run, social_event
from research_core import digest
from test_company import MU, QQQ, END


class Boundaries(fixtures.unittest.TestCase):
    setUp = fixtures.Research.setUp
    request = test_integration.Integration.request
    filing = fixtures.Research.filing
    tool = fixtures.Research.tool
    performance = fixtures.Research.performance
    quote = fixtures.Research.quote

    def test_missing_session_and_holiday(self):
        req = self.request()
        rows = req["inputs"][MU]["market"]["sourceData"]["rows"]
        rows.pop(-2)
        partial = run(req,self.root)
        self.assertEqual((partial["phase"],partial["technical"]["missing"]),("partial",1))
        self.assertNotIn("sma",partial["technical"])
        self.assertNotIn("path",partial)
        complete = run(dict(req,holidays=["2026-03-18"]),self.root)
        self.assertEqual(complete["phase"],"complete")
        self.assertIn("path",complete)
        stale = run(dict(req,cutoff="2026-04-01T00:00:00Z"),self.root)
        self.assertEqual(stale["technical"]["missing"],3)

    def test_mixed_periods(self):
        req = self.request()
        old,new,_ = req["inputs"][MU]["company"]["sourceData"]["filings"]
        old["values"]["revenue"]["start"]="2024-07-01"
        new["values"]["grossProfit"]["start"]="2025-07-01"
        new["values"]["netIncome"]["start"]="2025-10-02"
        report = run(req,self.root)
        for key in ("grossMargin","netMargin","revenueGrowth"):
            self.assertIn(key,report["gaps"])
            self.assertNotIn(key,report["metrics"]["metrics"])
        self.assertIn("operatingMargin",report["metrics"]["metrics"])
        self.assertNotIn("path",report)

    def test_version_metadata(self):
        a,b = self.quote([90,100,110],sync=True), self.quote([90,100,110],QQQ,sync=True)
        self.assertIn("version",self.performance(a,b,sync=True))
        with self.assertRaisesRegex(ValueError,"口径"):
            self.performance(dict(a,adjustment="adjusted"),dict(b,adjustment="adjusted"),sync=True)

    def test_social_replay_and_legacy_author(self):
        (self.root/"data").mkdir()
        event = dict(fixtures.EVENT,evidenceIds=["1","2"])
        with closing(sqlite3.connect(self.root/"data/social.sqlite")) as db:
            db.executescript("""
                CREATE TABLE events(id,version,payload);
                CREATE TABLE accounts(handle,author);
                CREATE TABLE posts(id,author,published,obtained,conflict);
                INSERT INTO accounts VALUES('sample','123');
                INSERT INTO posts VALUES('1','123',1,2,0),('2','123',1,3,0);
            """)
            db.execute("INSERT INTO events VALUES('e1',1,?)",(json.dumps(event),))
            db.commit()
            with patch("research.subprocess.run") as node:
                node.return_value.returncode=0
                node.return_value.stdout=b'{"requests":0}'
                with self.assertRaisesRegex(ValueError,"尚未采集"):
                    social_event(self.root,"e1",1,"1970-01-01T00:00:00.003Z")
                node.assert_not_called()
                self.assertEqual(social_event(self.root,"e1",1,END)["author"],"123")
                db.execute("UPDATE posts SET author='456' WHERE id='2'")
                db.commit()
                with self.assertRaisesRegex(ValueError,"作者"):
                    social_event(self.root,"e1",1)
                self.assertEqual(json.loads(db.execute("SELECT payload FROM events").fetchone()[0]),event)

    def test_legacy_assess_outside_project(self):
        script = ("import sys; sys.path[:0] = sys.argv[1:]; from judgment import assess; "
                  "print(assess({}, set())['level'])")
        result = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c", script, fixtures.ROOT / "tools",
             fixtures.ROOT / "skills/research-company/scripts"], cwd=self.root, text=True)
        self.assertEqual(result.strip(), "yellow")

    def test_independent_consensus(self):
        req = dict(self.request(),sync=False,save=False)
        report = run(req,self.root)
        source = report["current"]["accession"]
        quote = report["versions"]["market"]
        record = dict(kind="consensus",instrument=MU,metric="sales",period="FY26",unit="USD",value=7,
                      uri="https://example.org/estimates",publisher="Example",knownAt="2026-03-10T00:00:00Z")
        forecast = dict(metric="sales",period="FY26",unit="USD",value=9,firstIndicator="orders",source=source)
        method = dict(chain=["raw","chip","SSD"],alternative="other",counterexample="demand",
                      capture="price",pricedIn="multiple",bottleneckRisk="capacity",
                      signals=[dict(metric=m,source=source) for m in ("price","volume")],
                      tests=[dict(metric=m,operator="<",threshold=10,date="2026-06-01",action="review")
                             for m in ("sales","orders")],active=True,dilutionCovered=True,stage="mature",
                      gates={k:dict(status="pass",source=source) for k in ("bottleneck","awareness","valuation")},
                      forecast=forecast,consensus=dict(forecast,value=7,source=digest(record)),consensusEvidence=record)
        def level(**overrides):
            return run(dict(req,method=dict(method,**overrides)),self.root)["judgment"]["level"]
        self.assertEqual(level(),"green")
        due = dict(method["tests"][0], date="2026-03-20")
        other = method["tests"][1]
        self.assertEqual(level(tests=[due, other]), "yellow")
        self.assertEqual(level(tests=[dict(due, date="2020-01-01"), other]), "yellow")
        review = dict(accession=source, version=report["versions"]["company"], location="revenue",
                      direction="support", reason="核对原披露的销售额", checkedAt="2026-03-19T12:00:00Z")
        past = dict(due, date="2026-03-19", review=review)
        self.assertEqual(level(tests=[past, other]), "green")
        for invalid in (dict(review, checkedAt="bad"), dict(review, metric="orders")):
            self.assertEqual(level(tests=[*method["tests"], dict(past, review=invalid)]), "yellow")
        self.assertEqual(level(tests=[dict(past, review=dict(review, version="bad")), other]), "yellow")
        self.assertEqual(level(tests=[due, other], veto=["真实否决"]), "red")
        for direction in ("unknown", "oppose", "conflict"):
            gate = dict(method["gates"]["bottleneck"], review=dict(review, direction=direction))
            self.assertEqual(level(gates=dict(method["gates"], bottleneck=gate)), "yellow")
        incomplete = run(dict(req,save=True,method=dict(method,consensusEvidence=None)),self.root)
        self.assertEqual(incomplete["phase"],"partial")
        self.assertNotIn("path",incomplete)
        saved = run(dict(req,save=True,method=method),self.root)
        archived = json.loads((self.root/saved["path"]).read_text())
        self.assertEqual(archived["references"][-1]["digest"],digest(record))
        self.assertNotIn("consensusEvidence",archived)
        run(dict(req,sync=True),self.root)
        local = run(dict(req,inputs={},save=True,method=method),self.root)
        archived = json.loads((self.root/local["path"]).read_text())
        self.assertFalse(archived["references"][0]["reusable"])
        self.assertNotIn("method",archived)
        self.assertEqual(level(consensus=dict(forecast,source=quote),forecast=dict(forecast,source=quote)),"yellow")
        self.assertEqual(level(consensus=dict(method["consensus"],value=42)),"yellow")
        for invalid in (dict(record,knownAt=END),dict(record,instrument=QQQ),dict(record,uri=report["quoteSource"]),dict(record,uri=report["quoteSource"]+"#same")):
            self.assertEqual(level(consensusEvidence=invalid,consensus=dict(method["consensus"],source=digest(invalid))),"yellow")
