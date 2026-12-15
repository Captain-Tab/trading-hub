import sqlite3
from contextlib import closing
from unittest.mock import patch
import test_company as fixtures
from test_company import MU,QQQ,END,EVENT,valuation
from research import run


class Integration(fixtures.unittest.TestCase):
    setUp = fixtures.Research.setUp
    filing = fixtures.Research.filing

    def request(self):
        old = self.filing(1,"2025-01-01T00:00:00Z",100,"2024-12-31")
        new = self.filing(2,"2026-03-18T23:00:00Z",120)
        news = self.filing(3,"2026-03-18T20:00:00Z",0,"2026-03-18","8-K")
        news["values"]={}
        for report in (old,new):
            for key,tag in (("shares","CommonStockSharesOutstanding"),("cash","CashAndCashEquivalentsAtCarryingValue"),
                            ("debt","LongTermDebtAndCapitalLeaseObligations"),("assetsCurrent","AssetsCurrent"),
                            ("liabilitiesCurrent","LiabilitiesCurrent"),("grossProfit","GrossProfit"),
                            ("netIncome","NetIncomeLoss"),("operatingIncome","OperatingIncomeLoss"),
                            ("cashFlowYtd","NetCashProvidedByUsedInOperatingActivities"),
                            ("capexYtd","PaymentsToAcquirePropertyPlantAndEquipment")):
                start = None if key in ("shares","cash","debt","assetsCurrent","liabilitiesCurrent") else report["values"]["revenue"]["start"]
                report["values"][key]=dict(tag=tag,value=10,unit="shares" if key=="shares" else "USD",start=start)
        def market(key):
            return dict(sourceData=dict(source="https://example.org/bars",adjustment="close",instrument=key,
                        rows=[[day,i,i,i,i] for day,i in zip(fixtures.DAYS+["2026-03-13","2026-03-16","2026-03-17","2026-03-18","2026-03-19"],[100,90,110,102,103,104,105,106])]))
        company=dict(sourceData=dict(instrument=MU,cik=723125,name="Test",filings=[old,new,news]))
        return dict(instrument=MU,cutoff=END,period=3,valuation=valuation(),sync=True,save=True,
                    inputs={MU:dict(company=company,market=market(MU)),QQQ:dict(market=market(QQQ))})

    def test_overview01(self):
        req = self.request()
        later = run(req,self.root)
        first = fixtures.call("company-data",dict(instrument=MU,cutoff=EVENT["knownAt"]),self.root)
        self.assertEqual(len(first["reports"]),1)
        self.assertNotEqual(first["reports"][0]["accession"],later["current"]["accession"])
        self.assertFalse(first["announcements"])

    def test_s07(self):
        req = self.request()
        preview = run({**req,"save":False,"sync":False},self.root)
        self.assertFalse(list(self.root.iterdir()))
        result = run(req,self.root)
        self.assertFalse((self.root/"data/social.sqlite").exists())
        self.assertFalse((self.root/"data/research.sqlite").exists())
        self.assertEqual(preview["metrics"],result["metrics"])
        self.assertIn("implied",result["valuation"]["results"]["base"])
        self.assertEqual(result["valuation"]["assumptions"]["referencePrice"]["value"],
                         result["technical"]["observations"][-1]["close"])
        self.assertEqual(result["metrics"]["metrics"]["revenueGrowth"]["value"],"0.2")
        self.assertTrue((self.root/result["path"]).exists())
        req.pop("inputs")
        self.assertEqual(run(req,self.root)["path"],result["path"])

    def test_save_only(self):
        req = self.request()
        result = run({**req,"sync":False},self.root)
        saved = fixtures.json.loads((self.root/result["path"]).read_text())
        self.assertFalse((self.root/"data").exists())
        self.assertNotIn("observations",saved["technical"])
        self.assertNotIn("current",saved)
        self.assertEqual(len(saved["references"]),2)
        self.assertTrue(all(not ref["reusable"] for ref in saved["references"]))

    def test_s08(self):
        req = self.request()
        run(req,self.root)
        req.update(kind="comparison",eventId="e1",eventVersion=1,benchmark=QQQ,sessions=2)
        original = dict(EVENT)
        with patch("research.social_event",return_value=original):
            result = run(req,self.root)
            self.assertEqual(run(req,self.root)["path"],result["path"])
        self.assertEqual(original,EVENT)
        self.assertEqual(len(result["later"]),1)
        with closing(sqlite3.connect(self.root/"data/market.sqlite")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots WHERE kind='performance'").fetchone()[0],1)


class Entrypoints(fixtures.unittest.TestCase):
    def test_independent_cli(self):
        import json
        import subprocess
        import sys
        from research_core import NAMES, ROOT
        req = Integration().request()
        def command(name,payload,success=True):
            p = subprocess.run([sys.executable,"-B",ROOT/"tools"/name/"run.py"],
                               input=json.dumps(payload),text=True,capture_output=True)
            if success:
                self.assertEqual(p.returncode,0,p.stderr)
                result = json.loads(p.stdout)
                self.assertIn(result["phase"],("partial","complete"))
                return result
            self.assertNotEqual(p.returncode,0)
        for name in NAMES:
            command(name,{},False)
        def source(key,store):
            return command(store+"-data",dict(instrument=key,cutoff=END,**req["inputs"][key][store]))
        market=source(MU,"market")
        company=source(MU,"company")
        command("market-analysis",dict(instrument=MU,market=market,period=3,cutoff=END))
        command("financial-metrics",dict(company=company,cutoff=END))
        command("valuation",valuation())
        command("event-performance",dict(event=EVENT,instrument=MU,market=market,
                                         benchmark=source(QQQ,"market"),cutoff=END,sessions=2))
