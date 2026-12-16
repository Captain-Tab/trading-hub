"""在隔离库复算研究输入和证据边界。综合判断另见逐场景记录。"""
import hashlib
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / name) for name in (
    "tools", "skills/research-company/scripts", "skills/research-company/tests")]

from expectations import bind, millions
from research import run
from research_analysis.company import relationship_counts
from research_collect import Context
from research_collect.tests.support import Fixtures
from research_core import call, digest
from test_discovery import END, TAGS, ant, nvda, request, figures, filing
from test_expectations import COST, NVDA, historical
from test_follow_up import current
from test_opportunity import supply_case


class Discovery(Fixtures):
    def setUp(self):
        super().setUp()
        self.source()
        self.requests = []
        self.searches = []

    def materials(self, rows):
        for index,(issuer,text) in enumerate(rows,1):
            if not self.call("entity","query",filters={"text":issuer})["items"]:
                self.call("entity","create",issuer,data=dict(name=issuer,type="company"))
            self.post(f"x:{index}",text=text,entityIds=[issuer])

    def read(self, **filters):
        self.searches.append(filters)
        args = dict(filters=filters,cutoff=END)
        brief = self.call("content","query",mode="brief",**args)
        rows = []
        for row in brief["items"]:
            ref = {k:row[k] for k in ("version","acquisitionId")}
            full = self.call("content","get",row["id"],mode="full",cutoff=END,**ref)
            self.assertEqual(full["sha256"],row["sha256"])
            rows.append(full)
        return rows

    def test_s01(self):
        q = historical(NVDA)
        event = q["expectations"]["events"][0]
        with patch("research.supplement") as supplement, patch("research.publish") as publish:
            row = bind(event,q,self.root)
            self.assertEqual(millions(row),39331)
            self.assertEqual(row["target"]["instrument"],NVDA)
            self.assertLess(row["published"],q["cutoff"])
            supplement.assert_not_called()
            publish.assert_not_called()

    def test_s04(self):
        self.materials([("alpha","ALPHA 扩建机房"),("beta","BETA 为 ALPHA 供应电源"),
                        ("gamma","GAMMA 为 BETA 供应整流器")])
        with patch("research.call") as tools:
            self.assertEqual(len(self.read(entityId="alpha")),1)
            first, = self.read(text="电源")
            second, = [r for r in self.read(text=first["entityIds"][0].upper()) if r["id"]!=first["id"]]
            self.assertIn("ALPHA",first["text"])
            self.assertIn("BETA",second["text"])
            self.assertEqual((first["id"],second["id"]),("x:2","x:3"))
            tools.assert_not_called()

    def test_s18(self):
        self.materials([("alpha","机房扩建需要电源"),("beta","乙为机房扩建供应电源"),("gamma","丙生产家用电源")])
        supply = {r["id"] for r in self.read(text="电源")}
        project = {r["id"] for r in self.read(text="机房")}
        self.assertEqual(supply & project,{"x:1","x:2"})
        self.assertEqual(supply - project,{"x:3"})

    def test_s05(self):
        contract = "合同 K1 由 BETA 供应电源，2025-12-31 到期"
        self.materials([("beta",contract)]+[("press","转载 "+contract)]*3+
                       [("alpha","客户已自研电源并替代原供应商 BETA")])
        rows = self.read(text="电源")
        self.assertEqual(len(rows),5)
        self.assertEqual({r["text"].removeprefix("转载 ") for r in rows if "K1" in r["text"]},{contract})
        self.assertIn("自研",self.read(entityId="alpha")[0]["text"])

    def sec_preview(self):
        accession = "0000000123-26-000001"
        self.endpoint("sec",method="sec",format="json",locator="0000000123",cik="0000000123",
                      accession=accession,documentId="mu.htm",documentType="10-Q",reportDate="2025-12-31")
        return dict(kind="operating",instrument="NASDAQ:MU:STOCK:USD",question="收入？",cutoff=END,
                    supplement=dict(endpointId="sec",since="2025-01-01T00:00:00Z",fields=["revenue"]))

    def sec_transport(self, url):
        self.requests.append(url)
        accession = "0000000123-26-000001"
        if "submissions" in url:
            rows = dict(form=["10-Q"],accessionNumber=[accession],primaryDocument=["mu.htm"],
                        reportDate=["2025-12-31"],acceptanceDateTime=["2026-01-01T00:00:00Z"],items=[""])
            return json.dumps(dict(cik=123,tickers=["MU"],exchanges=["Nasdaq"],name="Test",
                                   filings=dict(recent=rows))).encode()
        item = dict(accn=accession,start="2025-10-01",end="2025-12-31",form="10-Q",val=10)
        return json.dumps(dict(cik=123,facts={"us-gaap":{TAGS["revenue"]:dict(units=dict(USD=[item]))}})).encode()

    def test_s06(self):
        req = self.sec_preview()
        ctx = Context(self.root,agent="Research test",transport=self.sec_transport)
        self.assertEqual(run(req,self.root)["supplement"]["requests"],0)
        result = run(req,self.root,sec_context=ctx)
        self.assertEqual(result["supplement"]["phase"],"complete")
        version = result["versions"]["company"]
        pinned = dict(version=version,sourceData=result["supplement"]["sourceData"])
        req.pop("supplement")
        req["inputs"] = {req["instrument"]:dict(company=pinned)}
        checked = run(req,self.root,sec_context=ctx)
        self.assertEqual(checked["facts"][0]["value"],10)
        self.assertEqual(checked["versions"]["company"],version)
        self.assertEqual(len(self.requests),2)
        self.assertFalse((self.root/"data/company.sqlite").exists())
        self.assertFalse((self.root/"study").exists())
        print("S6",version,len(self.requests))

    def test_s07(self):
        self.materials([("alpha","甲向 BETA 和 GAMMA 采购"),("beta","乙当前交付")])
        self.assertIn("GAMMA",self.read(entityId="alpha")[0]["text"])
        self.assertIn("交付",self.read(entityId="beta")[0]["text"])
        ctx = Context(self.root,agent="Research test",transport=self.sec_transport)
        q = dict(self.sec_preview(),fetchMode="local_only")
        self.assertEqual(run(q,self.root,sec_context=ctx)["supplement"]["reason"],"local_only")
        self.assertEqual(self.searches,[dict(entityId="alpha"),dict(entityId="beta")])
        self.assertFalse(self.requests)
        self.assertFalse((self.root/"study").exists())

    def test_s08(self):
        cutoff, replay = "2026-05-31T00:00:00Z","2026-06-01T00:00:00Z"
        self.clock = cutoff
        early = "2026-05-30T23:59:59Z"
        for i,published in enumerate([early,cutoff,early],1):
            self.call("content","create",f"x:{i}",data=dict(text=f"material {i}",sourceId="123",
                      platform="x",published=published))
        self.clock = replay
        self.post("x:4",text="material 4")
        self.clock = "2026-06-02T00:00:00Z"
        self.call("content","remove","x:3",expectedRevision=self.call("content","get","x:3")["revision"])
        for end,point,expected in [(cutoff,replay,["x:1"]),("2026-05-31T00:00:01Z",replay,["x:1","x:2"]),
                                   (cutoff,"2026-06-01T00:00:01Z",["x:1","x:4"])]:
            result = self.call("content","query",mode="full",cutoff=end,asOf=point)
            self.assertEqual(sorted(x["id"] for x in result["items"]),expected)
            self.assertNotIn("material 3",str(result))
        q = dict(self.sec_preview(),asOf=replay,discover=True,readLocalText=True)
        output = run(q,self.root,sec_context=Context(self.root,agent="Research test",transport=self.sec_transport))
        self.assertEqual(output["analysis"]["localText"]["reason"],"historical_replay")
        self.assertFalse(self.requests)

    def test_s19(self):
        self.materials([("alpha","甲提及 MU、GAMMA 和 DELTA"),("gamma","丙的本地披露")])
        req = self.sec_preview()
        self.assertIn("DELTA",self.read(entityId="alpha")[0]["text"])
        def fail(url):
            self.requests.append(url)
            raise OSError("隔离模拟")
        for transport,phase,count in [(self.sec_transport,"complete",2),(fail,"partial",1)]:
            self.requests.clear()
            ctx = Context(self.root,agent="Research test",transport=transport)
            result = run(req,self.root,sec_context=ctx)["supplement"]
            self.assertEqual((result["phase"],len(self.requests)),(phase,count))
            self.assertTrue(all("0000000123" in url for url in self.requests))
            if phase=="partial":
                self.assertIn("revenue",result["missing"])
                self.assertNotIn("runId",result)
            self.assertEqual(self.read(entityId="gamma")[0]["id"],"x:2")
        self.assertNotIn(dict(entityId="delta"),self.searches)
        self.assertFalse((self.root/"data/company.sqlite").exists())
        self.assertFalse((self.root/"study").exists())

    def test_s10(self):
        q = supply_case(self.root)
        old = filing(123,"0000000123-25-000001","10-Q","2025-09-30","2025-11-01T00:00:00Z",
                     "prior.htm",figures("2025-07-01",revenue=100,grossProfit=20))
        q["inputs"][q["instrument"]]["company"]["sourceData"]["filings"].insert(0,old)
        q.pop("claims")
        q.pop("opportunityReview")
        facts = run(q,self.root)["facts"]
        def amounts(metric):
            return [x["value"]//1000000 for x in facts if x["location"]==metric]
        self.assertEqual(amounts("revenue"),[100,130])
        self.assertEqual(amounts("grossProfit"),[20,18])
        for pair,delta in [((8,10),3),((3,15),-2)]:
            self.assertEqual(sum(pair),amounts("grossProfit")[-1])
            self.assertEqual(pair[0]-5,delta)

    def test_s11(self):
        missing = dict(request("ALPHA",456,[]),inputs={},discover=True)
        beta = supply_case(self.root)
        gamma = historical(COST)
        first = run(missing,self.root)
        second = run(beta,self.root)
        third = run(gamma,self.root)
        self.assertFalse(first["facts"])
        self.assertNotIn("expectations",second["analysis"])
        self.assertEqual(second["analysis"]["opportunityReview"]["phase"],"complete")
        self.assertEqual(third["analysis"]["expectations"]["comparisons"][0]["status"],"compared")
        repeat = run(beta,self.root)
        self.assertEqual(repeat["versions"],second["versions"])
        self.assertEqual(repeat["facts"],second["facts"])

    def test_s20(self):
        self.materials([("alpha","ALPHA 为 GAMMA 供货"),("beta","BETA 为 ALPHA 供货"),
                        ("gamma","GAMMA 为 BETA 供货"),("press","转载 BETA 为 ALPHA 供货"),
                        ("press","转载 BETA 为 ALPHA 供货")])
        pending,seen,edges = ["ALPHA"],set(),set()
        while pending:
            buyer = pending.pop()
            if buyer in seen:
                continue
            seen.add(buyer)
            for row in self.read(text=buyer):
                # 构造句式的明确角色，生产中由研究者回读原文。
                seller,customer = row["text"].removeprefix("转载 ").removesuffix(" 供货").split(" 为 ")
                if customer==buyer:
                    edges.add((seller,buyer))
                    pending.append(seller)
        self.assertEqual(len(self.searches),3)
        self.assertEqual(edges,{("ALPHA","GAMMA"),("BETA","ALPHA"),("GAMMA","BETA")})
        self.clock = "2026-09-01T00:00:00Z"
        before = self.call("content","get","x:2",mode="full")
        self.call("content","update","x:2",data=dict(text="BETA 终止向 ALPHA 供货"),
                  expectedRevision=before["revision"])
        old = self.call("content","get","x:2",mode="full",cutoff=self.clock)
        self.assertEqual(old["sha256"],before["sha256"])
        self.assertIn("终止",self.read(entityId="beta")[0]["text"])

    def test_s22(self):
        edge = dict(source="B",target="A",role="supplier",product="power",window="Q3",status="confirmed")
        new = dict(edge,window="Q4",status="unchecked")
        rows = [edge,dict(edge,path="other"),dict(edge,target="C",status="rejected"),
                dict(edge,product="cooling",status="insufficient"),new]
        result = relationship_counts(rows)
        self.assertEqual(result,dict(confirmed=1,rejected=1,insufficient=1,unchecked=1,
                                     total=4,checked=3,rate=1/3))
        self.assertIsNone(relationship_counts([new,dict(new,target="D")])["rate"])
        with self.assertRaises(ValueError):
            relationship_counts([edge,dict(edge,status="rejected")])

    def test_s13(self):
        q = supply_case(self.root)
        report = run(q,self.root)
        sales = next(r["value"] for r in report["facts"] if r["location"]=="revenue")
        self.assertEqual(Decimal(sales)/100000000-1,Decimal("0.30"))
        self.assertNotIn("expectations",report["analysis"])
        self.assertFalse(self.read(text="BETA"))
        self.assertNotIn("valuation",report)

    def valuation(self, price, quote_time="2026-12-14T21:00:00Z", multiple="2"):
        cases = {k:dict(revenue=str(v),multiple=multiple,dilution="0")
                 for k,v in zip(("bear","base","bull"),(80,120,180))}
        quote = dict(value=str(price),currency="USD",asOf=quote_time,source="constructed")
        return call("valuation",dict(period="NTM",method="PS",currency="USD",shares="10",cutoff=END,
                    referencePrice=quote,cases=cases),self.root)["results"]

    def test_s14(self):
        cases = self.valuation(50)
        self.assertEqual(cases["base"]["implied"]["revenue"],"250")
        self.assertEqual(cases["bull"]["perShare"],"36")
        self.assertEqual(cases["bull"]["returnRatio"],"-0.28")
        with self.assertRaises(ValueError):
            self.valuation(50,END)

    def test_s15(self):
        from judgment import expectation
        q = supply_case(self.root)
        result = run(q,self.root)
        self.assertEqual(result["analysis"]["opportunityReview"]["phase"],"complete")
        for kept in q["claims"]:
            other = run(dict(q,claims=[kept],save=True),self.root)
            self.assertEqual(other["analysis"]["opportunityReview"]["phase"],"partial")
            self.assertEqual(other["analysis"]["claims"][0]["status"],"support")
            self.assertNotIn("path",other)
        record = dict(period="NTM",unit="USD million",metric="revenue",value=100)
        forecast = dict(record,value=120,source="orders",firstIndicator="delivery")
        for basis in (record,dict(record,period="Q1")):
            consensus = dict(basis,source=digest(basis))
            compared = expectation(forecast,consensus,["orders"],basis)
            if basis["period"]=="NTM":
                self.assertEqual(compared["difference"],"20")
            else:
                self.assertEqual(compared,{"missing":"共识不可比"})
            cases = self.valuation(21)
            self.assertEqual(cases["base"]["implied"]["revenue"],"105")
            self.assertEqual([cases[k]["perShare"] for k in ("bear","base","bull")],["16","24","36"])
        self.assertLess(Decimal(self.valuation(21,multiple="1.5")["base"]["returnRatio"]),0)

    def test_s21(self):
        for i in range(8):
            source_id = str(1000+i)
            self.call("source","create",source_id,data=dict(handle=f"Agency{i}",externalId=source_id,platform="x"))
            self.post(f"x:{i+1}",source=source_id,text="peer coverage")
            if i<2:
                self.post(f"x:{i+10}",source=source_id,text="candidate coverage")
        self.post("x:30",source="1000",text="candidate update")
        full = {r["sourceId"] for r in self.read(text="candidate")}
        peer = {r["sourceId"] for r in self.read(text="peer")}
        self.assertEqual((len(full),len(peer)),(2,8))
        limited = {r["sourceId"] for r in self.read(text="candidate",sourceId="1000")}
        self.assertLess(len(limited),len(full))
        self.assertNotEqual(self.searches[-1].keys(),self.searches[-2].keys())

    def test_s02(self):
        q = dict(nvda(),discover=True)
        report = run(q,self.root)
        values = report["analysis"]["health"]["values"]
        self.assertAlmostEqual(values["receivablesGapPp"],39.46546824)
        self.assertEqual(report["analysis"]["candidates"],[])
        self.assertAlmostEqual(values["cashConversion"],158863/226257)
        q["cutoff"] = current(q)["knownAt"]
        self.assertNotIn("receivablesGapPp",run(q,self.root)["analysis"]["health"]["alerts"])

    def test_s12(self):
        q = historical(COST)
        item = run(q,self.root)["analysis"]["expectations"]["comparisons"][0]["result"]
        self.assertEqual(q["expectations"]["events"][0]["record"]["weeks"],16)
        self.assertEqual((item["actual"],item["baseline"],item["difference"]),("79697","79910","-213"))
        self.assertEqual(int(item["actual"])-78185,1512)
        self.assertEqual(78185-int(item["baseline"]),-1725)

    def anthropic_input(self):
        line = os.getenv("HUB_ANT_SENTENCE")
        if not line:
            self.skipTest("需本次获准的 424B4 临时原句，不能用预填关系代验")
        self.assertEqual(hashlib.sha256(line.encode()).hexdigest(),
                         "4be013afa31416f8ba89d77c2a166eeb7edee4b5987636023108745c46b8f2b1")
        q = dict(ant(),discover=True)
        self.assertNotIn("relationships",current(q))
        self.assertFalse(run(q,self.root)["analysis"]["candidates"])
        current(q)["passages"] = {"424B4 / multi-chip compute architecture":line}
        return q

    def test_s03(self):
        q = self.anthropic_input()
        report = run(q,self.root)
        leads = report["analysis"]["candidates"]
        self.assertEqual([r["name"] for r in leads],["AWS","Google","NVIDIA","AMD"])
        self.assertEqual({r["relation"] for r in leads},{"textLead"})
        self.assertEqual(len({(r["ref"]["accession"],r["ref"]["section"]) for r in leads}),1)
        print("S3",report["versions"]["company"],[(r["name"],r["ref"]["location"]) for r in leads])

    def test_s16(self):
        q = self.anthropic_input()
        report = run(q,self.root)
        lead = next(c for c in report["analysis"]["candidates"] if c["name"]=="NVIDIA")
        ref = {key:lead["ref"][key] for key in ("accession","version","location")}
        use = dict(id="use",kind="fact",text="披露提到在多种硬件上运行工作负载",
                   instrument=q["instrument"],period=lead["ref"]["period"],
                   refs=[dict(ref,direction="support",reason="使用范围见架构原句，未披露采购份额")])
        verified = run(dict(q,claims=[use]),self.root)
        self.assertEqual(verified["analysis"]["claims"][0]["status"],"support")
        self.assertNotIn("opportunityReview",verified["analysis"])
        candidate = dict(nvda(),discover=True,cutoff=q["cutoff"])
        facts = run(candidate,self.root)["facts"]
        old,new = [r for r in facts if r["location"]=="revenue"]
        own = dict(id="sales",kind="fact",instrument=candidate["instrument"],period=new["period"],
                   text="营业收入高于上年同期",unit="USD",
                   refs=[{k:new[k] for k in ("accession","version","location")}],
                   condition=dict(metric="revenue",operator=">",threshold=old["value"]))
        own_report = run(dict(candidate,claims=[own]),self.root)
        self.assertEqual(own_report["analysis"]["claims"][0]["status"],"support")
        self.assertEqual([old["value"],new["value"]],[57006000000,115844000000])
        self.assertFalse(own_report["analysis"]["candidates"])
        print("S16",lead["ref"]["accession"],new["accession"],new["period"],new["version"])


def freeze_sample(folder, symbol, query, conclusion, follow_up=None):
    """仅供对照验收使用。留存输入摘要与可比数值，不写原件。"""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        analysis = run(query,Path(directory))["analysis"]
    result = dict(subject={"symbol":symbol})
    def write(name, value):
        with (folder/name).open("x",encoding="utf8") as output:
            json.dump(value,output,sort_keys=True,indent=2,ensure_ascii=False)
    write(symbol+"-symbol.json",result)
    hub = dict(cutoff=query["cutoff"],input=digest(query),conclusion=conclusion,followUp=follow_up)
    if symbol=="COST":
        hub["comparison"] = analysis["expectations"]["comparisons"][0]["result"]
    else:
        doc = current(query)
        prior = doc["comparatives"] if "comparatives" in doc else query["inputs"][query["instrument"]]["company"]["sourceData"]["filings"][:-1]
        def revenue(item):
            return item["values"]["revenue"]["value"]
        summary = dict(revenue_yoy_pct=(revenue(doc)/revenue(prior[0])-1)*100)
        if symbol=="ANT":
            summary["revenue_qoq_pct"] = (revenue(doc)/revenue(prior[-1])-1)*100
        result["fundamentals"] = dict(summary=summary)
        hub.update(values=analysis["health"]["values"],leads=[r["name"] for r in analysis["candidates"]])
    write(symbol+".json",result)
    write(symbol+"-hub.json",hub)
