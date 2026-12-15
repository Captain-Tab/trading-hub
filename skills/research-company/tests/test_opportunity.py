"""用未预设关系的材料验证线索和交付边界。"""
import json
from unittest.mock import patch

from research import run
from research_data import execute
from research_collect.tests.support import Fixtures
from test_discovery import END, nvda, request
from test_follow_up import breakdown, current


def sample():
    req = breakdown()
    doc = current(req)
    doc.pop("relationships")
    doc["passages"] = {"Supply note": "We purchase optical modules from Atlas Optics and Northstar Systems."}
    return req


class Opportunity(Fixtures):
    def test_unmapped_issuer_and_negative(self):
        req = sample()
        doc = current(req)
        doc["passages"]["Alternatives"] = "We no longer purchase from Old Vendor. We may buy from Future Supply."
        rows = run(req,self.root)["analysis"]["candidates"]
        self.assertEqual([c["name"] for c in rows],["Atlas Optics","Northstar Systems"])
        self.assertTrue(all(c["relation"]=="textLead" for c in rows))
        self.assertFalse(any("table" in r for r in run(req,self.root)["facts"] if "relation" in r))
        self.assertFalse(run(dict(req,cutoff=doc["knownAt"]),self.root)["analysis"]["candidates"])
        doc["passages"] = {"Hardware":"We use Bluebird GPUs and Solstice TPUs."}
        result = run(req,self.root)["analysis"]
        self.assertEqual([c["name"] for c in result["candidates"]],["Bluebird","Solstice"])
        self.assertIn("alternative",result["followUp"])
        doc["passages"] = {"Products":"Our suppliers operate globally. Sales grew."}
        self.assertFalse(run(req,self.root)["analysis"]["candidates"])

    def test_local_requires_scope(self):
        self.source()
        self.post("x:1",text="We procure wafers from Pioneer Works and Micron.",entityIds=["mu"])
        self.post("x:2",text="We procure wafers from Outside Works.")
        self.post("x:3",text="We procure wafers from Truncated Supply."+"z"*20001,entityIds=["mu"])
        req = dict(request("MU",723125,[]), inputs={},discover=True)
        preview = run(req,self.root)["analysis"]
        self.assertFalse(preview["candidates"])
        self.assertNotIn("localText",preview)
        req["readLocalText"]=True
        result = run(req,self.root)["analysis"]
        candidates = result["candidates"]
        self.assertEqual(result["localText"]["read"],1)
        self.assertEqual(result["localText"]["listed"],2)
        self.assertEqual(result["localText"]["skipped"][0]["id"],"x:3")
        self.assertEqual([c["name"] for c in candidates],["Pioneer Works"])
        self.assertEqual(candidates[0]["ref"]["id"],"x:1")
        replay = run(dict(req,asOf=END),self.root)["analysis"]
        self.assertFalse(replay["candidates"])
        self.assertEqual(replay["localText"]["phase"],"blocked")
        self.assertFalse(run(dict(req,cutoff="2026-01-01T00:00:00Z"),self.root)["analysis"]["candidates"])

    def test_local_text_distinguishes_empty_unmatched_and_truncated(self):
        self.source()
        req = dict(request("MU",723125,[]),inputs={},discover=True,readLocalText=True)
        def coverage():
            result = run(req,self.root)["analysis"]
            self.assertFalse(result["candidates"])
            return result["localText"]
        empty = coverage()
        self.assertEqual((empty["phase"],empty["listed"],empty["read"]),("complete",0,0))
        self.post("x:1",text="No names."+"z"*19991,entityIds=["mu"])
        unmatched = coverage()
        self.assertEqual((unmatched["phase"],unmatched["listed"],unmatched["read"]),("complete",1,1))
        self.post("x:2",text="We buy from Hidden Supplier."+"z"*20001,entityIds=["mu"])
        partial = coverage()
        self.assertEqual((partial["phase"],partial["listed"],partial["read"]),("partial",2,1))
        self.assertEqual([(s["id"],s["reason"]) for s in partial["skipped"]],[("x:2","truncated")])
        self.assertNotIn("Hidden Supplier",str(partial))

    def test_local_read_failure_preserves_verified_report(self):
        self.source()
        self.call("entity","create","nvda",data={"name":"NVIDIA","type":"company","aliases":["NVDA"]})
        self.post("x:1",text="We buy from Hidden Supplier.",entityIds=["nvda"])
        req = dict(nvda(),discover=True,readLocalText=True,save=True)
        row = next(r for r in reversed(run(req,self.root)["facts"]) if r["location"]=="revenue")
        ref = {k:row[k] for k in ("accession","version","location")}
        req["claims"] = [dict(id="sales",text="营收为正",kind="fact",instrument=req["instrument"],
                              period=row["period"],unit="USD",refs=[ref],
                              condition=dict(metric="revenue",operator=">",threshold=0))]

        def intercept(query,context):
            if query.get("mode") == "full":
                return response
            return execute(query,context=context)

        for response,reason in [({"phase":"blocked"},"unavailable"),
                                ({"phase":"complete","entityIds":["nvda"],"sha256":"changed"},"binding_changed")]:
            with patch("supplement.execute",side_effect=intercept):
                result = run(req,self.root)
            self.assertEqual(result["phase"],"complete")
            self.assertFalse(result["analysis"]["candidates"])
            saved = json.loads((self.root/result["path"]).read_text())["analysis"]["localText"]
            self.assertEqual((saved["phase"],saved["read"],saved["skipped"][0]["reason"]),("partial",0,reason))

    def test_local_limits_report_unread_scope(self):
        self.source()
        req = dict(request("MU",723125,[]),inputs={},discover=True,readLocalText=True)
        for i in range(21):
            self.post(f"x:{100+i}",text="No names.",entityIds=["mu"])
        page = run(req,self.root)["analysis"]["localText"]
        self.assertEqual((page["phase"],page["read"],page["hasMore"]),("partial",20,True))
        self.post("x:999",text="We buy from Atlas, Beta, Gamma, Delta, Sigma and Lambda.",entityIds=["mu"])
        result = run(req,self.root)["analysis"]
        self.assertEqual(len(result["candidates"]),5)
        limited = result["localText"]
        self.assertEqual((limited["phase"],limited["read"],limited["limitReached"]),("partial",1,True))

    def test_parallel_products_and_chinese(self):
        req = sample()
        current(req)["passages"] = {
            "Products":"We use ABC Helios, Bluebird GPUs and Bluebird GPUs. Our team never bought from Beta.",
            "采购":"本期向甲乙科技公司采购。计划从未来集团采购。"}
        a = run(req,self.root)["analysis"]
        self.assertEqual(a["followUp"]["routesToVerify"],["ABC","Bluebird","甲乙科技公司"])
        self.assertTrue(all("section" in c["ref"] for c in a["candidates"]))

    def test_invalid_inputs_and_legacy_position(self):
        req = breakdown()
        ref = run(req,self.root)["analysis"]["candidates"][0]["ref"]
        self.assertEqual(ref["location"],current(req)["relationships"][0]["location"])
        self.assertEqual(ref["factLocation"],"relationships/0")
        with self.assertRaises(ValueError):
            run(dict(req,discover=False,opportunityReview={}),self.root)
        current(req)["passages"] = {"": "We buy from Gamma."}
        with self.assertRaises(ValueError):
            run(req,self.root)

    def test_delivery_needs_matching_evidence(self):
        req = sample()
        preview = run(req,self.root)
        def claim(name,location):
            row = next(x for x in preview["facts"] if x["location"]==location)
            ref = {k:row[k] for k in ("accession","version","location")}
            return dict(id=name,instrument=req["instrument"],kind="fact",period=row["period"],
                        text=name,refs=[dict(ref,direction="support",reason="核对申报原文")])
        sales = claim("收入增长","revenue")
        sales.update(unit="USD",condition=dict(metric="revenue",operator=">",threshold=1382000000))
        req.update(save=True,claims=[sales],opportunityReview=dict(candidate="Atlas Optics",driver="收入增长"))
        incomplete = run(req,self.root)
        self.assertEqual(incomplete["phase"],"partial")
        self.assertNotIn("path",incomplete)
        link = claim("供应关系",preview["analysis"]["candidates"][0]["ref"]["location"])
        req["claims"].append(link)
        note = req["opportunityReview"]
        note.update(link="供应关系",transmission="订单到利润留存仍需核实",alternative="Northstar Systems",
                    pricing="缺少可比价格，只排调查顺序",counterexample="降价抵消销量",revisit="下次分部毛利披露")
        done = run(req,self.root)
        self.assertEqual(done["phase"],"complete",done["gaps"])
        self.assertNotIn("We purchase", (self.root/done["path"]).read_text())
        note["candidate"]="Northstar Systems"
        self.assertEqual(run(req,self.root)["phase"],"partial")
        note["candidate"]="Atlas Optics"
        current(req)["passages"]["Supply note"] += " Contract expired."
        self.assertEqual(run(req,self.root)["phase"],"partial")
        current(req)["passages"] = current(sample())["passages"]
        link["refs"][0]["direction"]="oppose"
        self.assertEqual(run(req,self.root)["phase"],"partial")
        note["link"]="收入增长"
        self.assertEqual(run(req,self.root)["phase"],"partial")

    def test_investment_does_not_prove_procurement(self):
        req = breakdown()
        current(req)["relationships"][0]["role"]="investor"
        preview = run(req,self.root)
        row = next(x for x in preview["facts"] if x["location"]=="relationships/0")
        ref = {k:row[k] for k in ("accession","version","location")}
        req["claims"] = [dict(id="资本",instrument=req["instrument"],kind="fact",period=row["period"],
                              text="投资方",refs=[dict(ref,direction="support",reason="核对投资名单")])]
        req["opportunityReview"] = dict(candidate="NVIDIA",link="资本",driver="收入",transmission="待核",
                                        alternative="自研",pricing="未知",counterexample="降价",revisit="下季")
        result = run(req,self.root)["analysis"]
        self.assertEqual(result["claims"][0]["status"],"support")
        self.assertTrue(any("投资" in gap for gap in result["opportunityReview"]["gaps"]))
