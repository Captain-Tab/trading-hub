"""公开披露摘录及其构造反例，全部离线运行。"""
from test_discovery import ant, END, figures
from research import run
from research_core import call
from research_collect.tests.support import Fixtures


def current(req):
    return req["inputs"][req["instrument"]]["company"]["sourceData"]["filings"][-1]


def breakdown():
    req = dict(ant(), discover=True)
    doc = current(req)
    for row, compute, grant, sbc in [(doc,9863,1960,1070), (doc["comparatives"][-1],5558,0,1261)]:
        row["expenses"] = {
            label: dict(kind=kind, value=value*10**6, unit="USD", start=row["values"]["revenue"]["start"],
                        location=table)
            for label,kind,value,table in [
                ("Compute and infrastructure","operating",compute,"Quarterly results"),
                ("Non-cash charitable contributions","noncash",grant,"Adjusted operating income reconciliation"),
                ("Stock-based compensation","noncash",sbc,"Adjusted operating income reconciliation")]}
    doc["relationships"] = [dict(name="NVIDIA",role="technology",location="Compute infrastructure / NVIDIA GPUs"),
                            dict(name="Google",role="alternative",location="Compute infrastructure / Google TPUs")]
    return req


class FollowUp(Fixtures):
    def test_growth_and_cost_are_independent(self):
        req = breakdown()
        doc = current(req)
        for income in [-567,1393]:
            doc["values"]["operatingIncome"]["value"] = income*10**6
            result = run(req,self.root)
            analysis = result["analysis"]
            health = analysis["health"]
            self.assertEqual("profitReversal" in health["alerts"],income < 0)
            line = health["expenseChanges"]["Compute and infrastructure"]
            self.assertAlmostEqual(line["shareOfIncrement"],4305/5401)
            self.assertEqual(line["delta"],4305000000)
            self.assertIn("costPressure",health["alerts"])
            self.assertIn("costTransfer",health["leads"])
            self.assertEqual(analysis["followUp"]["chain"][0]["id"],"industry")
            self.assertNotIn("shareOfIncrement",health["expenseChanges"]["Non-cash charitable contributions"])
            self.assertEqual({x["name"] for x in analysis["candidates"]},{"NVIDIA","Google"})
            self.assertTrue(all(c["ref"]["version"]==result["versions"]["company"] for c in analysis["candidates"]))
        doc["values"]["revenue"]["value"] = 10000*10**6
        h = run(req,self.root)["analysis"]["health"]
        self.assertNotIn("shareOfIncrement",h["expenseChanges"]["Compute and infrastructure"])
        doc["expenses"]["Compute and infrastructure"]["value"] = 100
        self.assertNotIn("costTransfer",run(req,self.root)["analysis"]["health"]["leads"])

    def test_no_cost_inference_from_non_cash_only(self):
        req = breakdown()
        doc = current(req)
        doc["expenses"].pop("Compute and infrastructure")
        doc["values"]["operatingIncome"]["value"] = 1393000000
        doc["relationships"] = [dict(name="Capital",role="investor",location="Concurrent placement")]
        result = run(req,self.root)["analysis"]
        self.assertNotIn("costPressure",result["health"]["alerts"])
        self.assertNotIn("costTransfer",result["health"]["leads"])
        self.assertIn("不能证明采购",result["candidates"][0]["question"])
        doc["comparatives"].pop()
        self.assertFalse(run(req,self.root)["analysis"]["health"]["expenseChanges"])

    def test_revision_rechecks_alerts(self):
        req = breakdown()
        preview = run(req,self.root)
        row = next(r for r in preview["facts"] if r["location"]=="revenue")
        ref = {k:row[k] for k in ("accession","version","location")}
        claim = dict(id="sales",text="收入为正",kind="fact",instrument=req["instrument"],unit="USD",
                     period=row["period"],refs=[ref],condition=dict(metric="revenue",operator=">",threshold=0))
        saved = run(dict(req,claims=[claim],save=True),self.root)
        path = self.root/saved["path"]
        previous = path.read_bytes()
        current(req)["expenses"].pop("Compute and infrastructure")
        later = run(dict(req,reviewOf=path.stem.split("-")[1],cutoff="2026-12-16T09:00:00Z"),self.root)
        self.assertIn("costPressure",later["analysis"]["review"]["noLongerFlagged"])
        self.assertEqual(path.read_bytes(),previous)

    def test_supplier_margin_decline_and_overpricing(self):
        req = breakdown()
        doc = current(req)
        doc["relationships"] = [dict(name="Supplier",role="supplier",location="Vendor disclosure")]
        lead = run(req,self.root)["analysis"]["candidates"][0]
        self.assertEqual(lead["relation"],"supplier")
        self.assertIn("增量毛利",lead["question"])
        # 构造独立获准的供应商快照，增收但营业利润下降。
        from test_discovery import request, filing
        rows = [filing(123,f"0000000123-{year%100}-000001","10-Q",f"{year}-09-30",
                       f"{year}-11-01T00:00:00Z","supplier.htm",
                       figures(f"{year}-07-01",revenue=sales,operatingIncome=profit))
                for year,sales,profit in [(2025,100,20),(2026,200,10)]]
        supplier = run(request("SUP",123,rows),self.root)["analysis"]["health"]
        self.assertIn("marginPressure",supplier["alerts"])
        self.assertNotIn("operatingLeverage",supplier["leads"])
        price=dict(value=100,currency="USD",asOf="2026-12-14T21:00:00Z",source="synthetic")
        cases = {k:dict(revenue=r,multiple=2,dilution=0) for k,r in zip(("bear","base","bull"),(200,300,400))}
        result = call("valuation",dict(cases=cases,method="PS",period="NTM",currency="USD",shares=10,
                                       cutoff=END,referencePrice=price),self.root)
        self.assertLess(float(result["results"]["bull"]["returnRatio"]),0)

    def test_no_guessed_ticker_or_future_evidence(self):
        req = breakdown()
        doc = current(req)
        self.assertFalse(run(dict(req,cutoff=doc["knownAt"]),self.root)["analysis"]["candidates"])
        doc["relationships"] = []
        self.assertFalse(run(req,self.root)["analysis"]["candidates"])
        doc["relationships"] = [dict(name="Partner",role="beneficiary",location="Investors")]
        with self.assertRaises(ValueError):
            run(req,self.root)
        doc.pop("relationships")
        doc["expenses"]["Compute and infrastructure"]["start"]="2026-01-01"
        with self.assertRaises(ValueError):
            run(req,self.root)

    def test_cash_bridge_no_negative_conversion(self):
        req = breakdown()
        doc = current(req)
        for row,start,amount in [(doc,"2026-01-01",6569),(doc["comparatives"][0],"2025-01-01",-2024),
                                 (doc["comparatives"][1],"2025-01-01",-2637)]:
            row["values"].update(figures(start,cashFlowYtd=amount))
        health = run(req,self.root)["analysis"]["health"]
        self.assertEqual(health["values"]["cashFlowTtm"],5956000000)
        self.assertNotIn("cashConversion",health["values"])
        self.assertAlmostEqual(health["values"]["cashFlowMarginTtm"],5956/35282)
        for row in [doc,*doc["comparatives"]]:
            row["values"]["netIncome"]["value"] = 1000000000
        self.assertEqual(run(req,self.root)["analysis"]["health"]["values"]["cashConversion"],1.489)
        doc["comparatives"][1]["values"]["netIncome"]["start"] = "2025-10-10"
        shifted = run(req,self.root)["analysis"]["health"]
        self.assertEqual(shifted["values"]["netIncomeTtm"],4000000000)
        self.assertEqual(shifted["values"]["cashFlowTtm"],5956000000)
        self.assertIn("cashConversion",shifted["missing"])
        doc["comparatives"][1]["values"]["cashFlowYtd"]["start"]="2025-01-05"
        self.assertNotIn("cashFlowTtm",run(req,self.root)["analysis"]["health"]["values"])

    def test_price_reverse(self):
        for method,shares,px,revenue,multiple,dilution in [
                ("PE",24e9,123.62,500e9,13,0),("PS",13366642276,123.21,120e9,15,0.2),
                ("EV/Sales",10,35,120,3,0.1)]:
            case=dict(margin=.5,revenue=revenue,multiple=multiple,dilution=dilution)
            price=dict(value=px,currency="USD",asOf="2026-12-14T21:00:00Z",source="market")
            req=dict(currency="USD",period="NTM",cutoff=END,referencePrice=price,method=method,shares=shares,
                     netDebt=30,cases={k:case for k in ("bear","base","bull")})
            result=call("valuation",req,self.root)["results"]["base"]
            reverse=result["implied"]
            debt=30 if method=="EV/Sales" else 0
            factor=.5 if method=="PE" else 1
            self.assertAlmostEqual(float(reverse["revenue"])*multiple*factor/(px*shares*(1+dilution)+debt),1)
            self.assertAlmostEqual(float(reverse["dilutionLimit"]),float(result["equity"])/px/shares-1)
            if method=="PE":
                self.assertAlmostEqual(float(reverse["netMargin"]),.45644307692307695)
            for bad in [dict(value=0),dict(asOf=END),dict(currency="EUR")]:
                with self.assertRaises(ValueError):
                    call("valuation",dict(req,referencePrice=dict(price,**bad)),self.root)

