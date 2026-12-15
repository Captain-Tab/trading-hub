"""公开报表摘录与隔离的构造采集输入，分开验证。"""
import json
from importlib import import_module
from importlib.util import find_spec
from unittest import skipUnless

from research import run
from research_collect import Context
from research_collect.tests.support import Fixtures

TAGS = import_module("company-data.run").TAGS
END = "2026-12-15T09:00:00Z"


def figures(start, **values):
    return {name: dict(value=amount*1_000_000, unit="USD", tag=TAGS[name],
                       start=None if name in ("receivables","inventory","assets","liabilities") else start)
            for name, amount in values.items()}


def request(ticker, cik, filings):
    key = f"NASDAQ:{ticker}:STOCK:USD"
    data = dict(instrument=key, cik=cik, name=ticker, filings=filings)
    return dict(kind="operating", instrument=key, cutoff=END, question="增长能否兑现为利润？",
                inputs={key: dict(company=dict(sourceData=data))})


def filing(cik, accession, form, end, accepted, doc, values, **kwargs):
    url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-','')}/{doc}"
    return dict(form=form, period=end, knownAt=accepted, accession=accession, source=url, values=values, **kwargs)


def nvda():
    old = filing(1045810,"0001045810-25-000230","10-Q","2025-10-26","2025-11-19T16:36:17-05:00",
                 "nvda-20251026.htm", figures("2025-07-28", revenue=57006, operatingIncome=36010,
                                             receivables=33391, inventory=19784))
    old["values"].update(figures("2025-01-27", netIncomeYtd=77107, cashFlowYtd=66530))
    annual = filing(1045810,"0001045810-26-000021","10-K","2026-01-25","2026-02-25T16:42:19-05:00",
                    "nvda-20260125.htm", figures("2025-01-27", netIncome=120067, cashFlowYtd=102718))
    new = filing(1045810,"0001045810-26-000101","10-Q","2026-10-25","2026-12-09T16:41:29-05:00",
                 "nvda-20261025.htm", figures("2026-07-27", revenue=115844, operatingIncome=77520,
                                             receivables=81033, inventory=39724))
    new["values"].update(figures("2026-01-26", netIncomeYtd=183297, cashFlowYtd=122675))
    return request("NVDA",1045810,[old,annual,new])


def ant():
    rows = [("2025-07-01","2025-09-30",1382,-3089,-12138),
            ("2025-10-01","2025-12-31",2040,-2836,-16858),
            ("2026-01-01","2026-03-31",4731,-1667,-14439),
            ("2026-04-01","2026-06-30",11555,974,-66309),
            ("2026-07-01","2026-09-30",16956,-567,-23291)]
    quarters = [dict(period=end,values=figures(start,revenue=rev,operatingIncome=op,netIncome=profit))
                for start,end,rev,op,profit in rows]
    last = quarters.pop()
    last["values"].update(figures(None,assets=154320,liabilities=146683))
    doc = filing(2130357,"0001628280-26-074944","424B4",last["period"],"2026-11-19T06:05:50-05:00",
                 "anthropicpbc-424b4.htm",last["values"],basis="actual",comparatives=quarters,
                 location="Quarterly results / Consolidated balance sheet data")
    return request("ANT",2130357,[doc])


class Discovery(Fixtures):
    def test_nvda(self):
        req = nvda()
        report = run(req,self.root)
        health = report["analysis"]["health"]
        self.assertEqual(report["analysis"]["method"]["screen"],"operating")
        self.assertEqual(health["values"]["netIncomeTtm"],226257000000)
        self.assertAlmostEqual(health["values"]["cashConversion"],158863/226257)
        self.assertAlmostEqual(health["values"]["receivablesGapPp"],39.46547,places=4)
        self.assertIn("receivablesGapPp",health["alerts"])
        self.assertNotIn("inventoryGapPp",health["alerts"])
        self.assertIn("operatingLeverage",health["leads"])
        self.assertEqual(health["phase"],"partial")
        rows = req["inputs"][req["instrument"]]["company"]["sourceData"]["filings"]
        rows[-1]["values"]["netIncomeYtd"]["start"]="2026-02-01"
        self.assertEqual(run(req,self.root)["analysis"]["method"]["screen"],"unknown")
        self.assertNotIn("receivablesGapPp",run(dict(req,cutoff=rows[-1]["knownAt"]),self.root)["analysis"]["health"]["alerts"])

    def test_ant(self):
        req = ant()
        report = run(req,self.root)
        health = report["analysis"]["health"]
        self.assertEqual(report["analysis"]["method"]["screen"],"ramp")
        self.assertEqual(report["analysis"]["method"]["productStage"],"unknown")
        self.assertEqual(health["values"]["netIncomeTtm"],-120897000000)
        self.assertIn("profitReversal",health["alerts"])
        self.assertIn("liabilitiesRatio",health["alerts"])
        self.assertNotIn("operatingLeverage",health["leads"])
        self.assertEqual(run(dict(req,cutoff="2026-11-19T11:05:50Z"),self.root)["facts"],[])
        doc = req["inputs"][req["instrument"]]["company"]["sourceData"]["filings"][0]
        doc["basis"]="proForma"
        with self.assertRaises(ValueError):
            run(req,self.root)

    def test_leads_use_visible_entities_only(self):
        self.source()
        self.call("entity","create","partner",data=dict(name="Partner",type="company"))
        self.post("x:1",entityIds=["mu","partner"])
        self.post("x:2",text="MU partner")
        req = request("MU",723125,[])
        req.update(inputs={},discover=True)
        result = run(req,self.root)["analysis"]["candidates"]
        self.assertEqual([(r["id"],r["ref"]["id"]) for r in result],[("partner","x:1")])
        self.assertFalse(run(dict(req,cutoff="2026-01-01T00:00:00Z"),self.root)["analysis"]["candidates"])
        self.assertFalse(run(dict(req,asOf="2026-01-01T00:00:00Z"),self.root)["analysis"]["candidates"])

    @skipUnless(find_spec("yaml") and find_spec("defusedxml"), "需要 research_collect 的现有依赖")
    def test_bounded_public_supplement(self):
        key = "NASDAQ:MU:STOCK:USD"
        accession = "0000000123-26-000001"
        self.endpoint("sec",method="sec",format="json",locator="0000000123",cik="0000000123",
                      accession=accession,documentId="mu.htm",documentType="10-Q",reportDate="2025-12-31")
        calls = []
        def transport(url):
            calls.append(url)
            rows = dict(form=["10-Q"],accessionNumber=[accession],primaryDocument=["mu.htm"],
                        reportDate=["2025-12-31"],acceptanceDateTime=["2026-01-01T00:00:00Z"],items=[""])
            if "submissions" in url:
                return json.dumps(dict(cik=123,tickers=["MU"],exchanges=["Nasdaq"],name="Test",
                                       filings=dict(recent=rows))).encode()
            item = dict(accn=accession,start="2025-10-01",end="2025-12-31",form="10-Q",val=10)
            gaap = {TAGS["revenue"]:dict(units=dict(USD=[item]))}
            return json.dumps(dict(cik=123,facts={"us-gaap":gaap})).encode()
        ctx = Context(self.root,agent="Research test",transport=transport)
        req = dict(kind="operating",instrument=key,question="收入？",cutoff=END,
                   supplement=dict(endpointId="sec",since="2025-01-01T00:00:00Z"))
        self.assertEqual(run(req,self.root)["supplement"]["requests"],0)
        for change in (dict(asOf=END),dict(fetchMode="local_only"),dict(save=True),dict(sync=True),
                       dict(cutoff="2026-01-01T00:00:00Z"),dict(instrument="NASDAQ:OTHER:STOCK:USD")):
            self.assertEqual(run(dict(req,**change),self.root,sec_context=ctx)["supplement"]["requests"],0)
        self.assertFalse(calls)
        result = run(req,self.root,sec_context=ctx)
        self.assertEqual(result["supplement"]["requests"],2,result)
        self.assertEqual(result["facts"][0]["value"],10)
        self.assertEqual(len(calls),2)
        self.assertFalse((self.root/"data/company.sqlite").exists())
        self.assertNotIn("attachments",json.dumps(result))
        reused = dict(req,inputs={key:dict(company=dict(sourceData=result["supplement"]["sourceData"]))})
        self.assertEqual(run(reused,self.root,sec_context=ctx)["supplement"]["requests"],0)
        self.assertEqual(len(calls),2)
        self.assertEqual(result["supplement"]["missing"],["netIncome"])
        self.assertEqual(result["supplement"]["phase"],"partial")
        row = result["facts"][0]
        ref = {k:row[k] for k in ("accession","version","location")}
        claim = dict(id="sales",text="收入为正",kind="fact",instrument=key,unit="USD",period=row["period"],
                     refs=[ref],condition=dict(metric="revenue",operator=">",threshold=0))
        pinned = dict(reused,claims=[claim],discover=True)
        pinned.pop("supplement")
        pinned["inputs"][key]["company"]["version"] = result["versions"]["company"]
        checked = run(pinned,self.root,sec_context=ctx)
        self.assertEqual(checked["analysis"]["claims"][0]["status"],"support")
        self.assertEqual(len(calls),2)
        auto = dict(req,supplement=dict(since=req["supplement"]["since"],period="Q1",documentType="10-Q",
                                        fields=["revenue"]))
        ipo = dict(auto,supplement=dict(auto["supplement"],documentType="424B4"))
        self.assertEqual(run(ipo,self.root,sec_context=ctx)["supplement"]["reason"],"unsupported_document_type")
        self.assertEqual(run(auto,self.root,sec_context=ctx)["supplement"]["phase"],"complete")
        self.assertEqual(len(calls),4)
        run(dict(reused,sync=True),self.root)
        self.assertEqual(run(auto,self.root,sec_context=ctx)["supplement"]["phase"],"local")
        self.assertEqual(len(calls),4)
        unchanged = run(req,self.root,sec_context=ctx)
        self.assertEqual(unchanged["supplement"]["reason"],"no_usable_increment")
        self.assertEqual(unchanged["facts"][0]["value"],10)
        self.assertEqual(len(calls),6)
        self.call("endpoint","disable","sec",expectedRevision=self.call("endpoint",key="sec")["revision"])
        self.assertEqual(run(req,self.root,sec_context=ctx)["supplement"]["requests"],0)
        self.assertEqual(len(calls),6)

    def test_duplicate_input_and_unprofitable_growth(self):
        req = ant()
        doc = req["inputs"][req["instrument"]]["company"]["sourceData"]["filings"][0]
        doc["comparatives"].append(doc["comparatives"][0])
        with self.assertRaisesRegex(ValueError,"比较季度"):
            run(req,self.root)
        doc["comparatives"].pop()
        doc["comparatives"].pop(1)
        health = run(req,self.root)["analysis"]["health"]
        self.assertIn("netIncomeTtm",health["missing"])
        self.assertIn("costTransfer",health["leads"])
        self.assertNotIn("cashConversion",health["alerts"])

    def test_working_capital_base_and_cash_counterexample(self):
        req = nvda()
        old,annual,new = req["inputs"][req["instrument"]]["company"]["sourceData"]["filings"]
        old["values"]["receivables"]["value"] = 0
        new["values"]["cashFlowYtd"]["value"] = 1
        new["values"]["inventory"]["value"] *= 3
        health = run(req,self.root)["analysis"]["health"]
        self.assertIn("cashConversion",health["alerts"])
        self.assertIn("inventoryGapPp",health["alerts"])
        self.assertIn("receivablesGapPp",health["missing"])
        self.assertNotIn("receivablesGapPp",health["alerts"])

    def test_claim_is_not_financial_coverage(self):
        req = nvda()
        report = run(req,self.root)
        row = next(r for r in report["facts"] if r["location"]=="revenue" and r["period"]=="2026-10-25")
        ref = {k:row[k] for k in ("accession","version","location")}
        claim = dict(id="revenue",text="营收为正",kind="fact",instrument=req["instrument"],unit="USD",
                     period=row["period"],refs=[ref],condition=dict(metric="revenue",operator=">",threshold=0))
        checked = run(dict(req,claims=[claim],requiredMetrics=["currentRatio"],save=True),self.root)
        self.assertEqual(checked["analysis"]["claims"][0]["status"],"support")
        self.assertEqual(checked["phase"],"partial")
        self.assertNotIn("path",checked)
        self.assertEqual(run(dict(req,claims=[claim],requiredMetrics=["cashConversion"]),self.root)["phase"],"complete")

    def test_sec_duration_selection(self):
        # 以真实原值构造 SEC 响应结构，不向线上请求。
        req = nvda()
        key = req["instrument"]
        source = req["inputs"][key]["company"]
        reports = source["sourceData"]["filings"]
        indexed = dict(form=[],reportDate=[],accessionNumber=[],primaryDocument=[],acceptanceDateTime=[],items=[])
        gaap = {}
        reports[-1]["values"].update(figures("2026-07-27",netIncome=65287))
        for report in reports:
            indexed["form"].append(report["form"])
            indexed["reportDate"].append(report["period"])
            indexed["accessionNumber"].append(report["accession"])
            indexed["primaryDocument"].append(report["source"].split("/")[-1])
            indexed["acceptanceDateTime"].append(report["knownAt"])
            indexed["items"].append("")
            for item in report["values"].values():
                series = gaap.setdefault(item["tag"],dict(units=dict(USD=[])))["units"]["USD"]
                series.append(dict(accn=report["accession"],form=report["form"],val=item["value"],
                                   start=item["start"],end=report["period"]))
        submissions = dict(cik=1045810,name="NVIDIA",tickers=["NVDA"],exchanges=["Nasdaq"],filings=dict(recent=indexed))
        facts = dict(cik=1045810,facts={"us-gaap":gaap})
        source["sourceData"] = import_module("company-data.run").sec_source(
            submissions,facts,key,"2025-09-01T00:00:00Z",END)
        result = run(req,self.root)
        actual = {r["location"]:r["value"] for r in result["facts"] if r["period"]=="2026-10-25"}
        self.assertEqual(actual["netIncome"],65287000000)
        self.assertEqual(actual["netIncomeYtd"],183297000000)
        self.assertEqual(result["analysis"]["health"]["values"]["netIncomeTtm"],226257000000)
