"""用未预设关系的材料验证线索和交付边界。"""
import json
from unittest.mock import patch

from research import run
from research_core import call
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


class LocalCandidates(Fixtures):
    def setUp(self):
        super().setUp()
        self.source()
        self.req = dict(request("MU",723125,[]),inputs={},discover=True,readLocalText=True)

    def five_companies(self, tagged, earlier=False):
        names = ["Atlas Works","Beta Works","Gamma Works","Delta Works","Sky Works"]
        for i,name in enumerate(names):
            key = f"firm{i}"
            data = dict(name=name,type="company")
            if i == 4:
                data.update(name="Blue Works",aliases=["SKY Works"])
            self.call("entity","create",key,data=data)
            self.post(f"x:{8-i}",text=f"We procure wafers from {name}.",
                      entityIds=["mu",key] if tagged else ["mu"])
        if earlier:
            self.post("x:9",text="Industry news.",entityIds=["mu","firm0"])
        result = run(self.req,self.root)["analysis"]
        coverage = result["localText"]
        self.assertEqual((coverage["read"],coverage["listed"]),(5+earlier,5+earlier))
        self.assertEqual((coverage["phase"],coverage["limitReached"]),("partial",True))
        self.assertEqual(result["followUp"]["routesToVerify"],names)
        self.assertEqual([r.get("id") for r in result["candidates"]],[f"firm{i}" for i in range(5)])
        for i,row in enumerate(result["candidates"]):
            entries = [row,*row.get("additionalEvidence",[])]
            refs = [(r["relation"],r["ref"]["id"]) for r in entries]
            expected = [("textLead",f"x:{8-i}")]
            if tagged:
                expected.append(("coMention",f"x:{8-i}"))
            if earlier and not i:
                expected.insert(0,("coMention","x:9"))
            self.assertEqual(refs,expected)
            lead = next(e for e in entries if e["relation"]=="textLead")
            self.assertEqual((lead["name"],lead["ref"]["offset"]),(names[i],len("We procure wafers from ")))
            self.assertTrue(lead["ref"]["digest"])
            self.assertTrue(all({"id","version","acquisitionId"} <= e["ref"].keys() for e in entries))

    def test_text_only(self):
        self.five_companies(False)

    def test_text_and_tags(self):
        self.five_companies(True)

    def test_tag_before_text(self):
        self.five_companies(True,earlier=True)

    def test_dotted_name_never_binds_prefix(self):
        self.call("entity","create","base",data=dict(name="Atlas",type="company"))
        self.post("x:1",text="We buy from Atlas.com.",entityIds=["mu"])
        lead, = run(self.req,self.root)["analysis"]["candidates"]
        self.assertEqual(lead["name"],"Atlas.com")
        self.assertNotIn("id",lead)
        self.call("entity","create","web",data=dict(name="Atlas.com",type="company"))
        self.post("x:2",text="We buy from Atlas.com. We never buy from Atlas.",entityIds=["mu","web"])
        row, = run(self.req,self.root)["analysis"]["candidates"]
        self.assertEqual((row["id"],row["name"],row["ref"]["offset"]),("web","Atlas.com",12))
        self.assertEqual([(e["relation"],e["ref"]["id"]) for e in row["additionalEvidence"]],
                         [("coMention","x:2"),("textLead","x:1")])
        self.post("x:3",text="We buy from Atlas.com and Atlas.",entityIds=["mu"])
        rows = run(self.req,self.root)["analysis"]["candidates"]
        self.assertEqual([r["id"] for r in rows],["web","base"])

    def test_distinct_positions_share_one_seat(self):
        self.call("entity","create","vendor",data=dict(name="Atlas",type="company"))
        text = "We procure wafers from Atlas. We buy memory from Atlas."
        self.post("x:1",text=text,entityIds=["mu","vendor"])
        result = run(self.req,self.root)["analysis"]
        row, = result["candidates"]
        second, tag = row["additionalEvidence"]
        self.assertEqual((row["id"],second["id"],tag["id"]),("vendor",)*3)
        self.assertEqual((row["relation"],second["relation"],tag["relation"]),("textLead","textLead","coMention"))
        self.assertEqual(row["ref"]["offset"],text.index("Atlas"))
        self.assertEqual(second["ref"],dict(row["ref"],offset=text.rindex("Atlas")))
        self.assertEqual(result["followUp"]["routesToVerify"],["Atlas"])

    def test_self_name_is_excluded_only_when_unique(self):
        self.post("x:1",text="We buy from Micron.",entityIds=["mu"])
        self.assertFalse(run(self.req,self.root)["analysis"]["candidates"])
        self.call("entity","create","other",data=dict(name="Micron",type="company"))
        lead, = run(self.req,self.root)["analysis"]["candidates"]
        self.assertEqual(lead["name"],"Micron")
        self.assertNotIn("id",lead)
        self.post("x:2",text="We buy from Micron and MU.",entityIds=["mu","other"])
        result = run(self.req,self.root)["analysis"]
        pending, tag = result["candidates"]
        self.assertNotIn("id",pending)
        self.assertEqual((tag["id"],tag["relation"]),("other","coMention"))
        self.assertEqual(result["followUp"]["routesToVerify"],["Micron"])

    def test_homonyms_and_filing(self):
        req = dict(nvda(),discover=True,readLocalText=True)
        current(req)["relationships"] = [dict(name="Partner",role="supplier",location="Note")]
        self.call("entity","create","nvda",data=dict(name="NVDA",type="company"))
        filing = run(req,self.root)["analysis"]["candidates"]
        self.assertEqual(len(filing),1)
        for i in range(6):
            key = f"firm{i}"
            self.call("entity","create",key,data=dict(name="Atlas" if i<2 else key,type="company"))
            self.post(f"x:{8-i}",entityIds=["nvda",key])
        result = run(req,self.root)["analysis"]
        self.assertEqual(result["candidates"][:1],filing)
        self.assertEqual([c["id"] for c in result["candidates"][1:]],[f"firm{i}" for i in range(5)])
        scope = result["localText"]
        self.assertEqual((scope["listed"],scope["read"],scope["limitReached"],scope["phase"]),(6,5,True,"partial"))
        self.post("x:9",text="We buy from Atlas.",entityIds=["mu"])
        row, = run(self.req,self.root)["analysis"]["candidates"]
        self.assertNotIn("id",row)

    def test_last_seat_keeps_evidence_in_same_item(self):
        self.call("entity","create","amber",data=dict(name="Amber Works",type="company"))
        self.post("x:1",text="We buy from Atlas, Beta, Gamma, Delta, Amber Works and Lambda.",
                  entityIds=["mu","amber"])
        rows = run(self.req,self.root)["analysis"]["candidates"]
        self.assertEqual([r["name"] for r in rows],["Atlas","Beta","Gamma","Delta","Amber Works"])
        self.assertEqual(rows[-1]["additionalEvidence"][0]["relation"],"coMention")

    def test_incomplete_lookup_does_not_bind_name(self):
        self.call("entity","create","atlas",data=dict(name="Atlas",type="company"))
        self.post("x:1",text="We buy from Atlas.",entityIds=["mu","atlas"])

        def incomplete(query,context):
            result = execute(query,context=context)
            if query.get("filters",{}).get("text") == ["atlas"]:
                return dict(result,count=2)
            return result

        with patch("supplement.execute",side_effect=incomplete):
            lead, tag = run(self.req,self.root)["analysis"]["candidates"]
        self.assertNotIn("id",lead)
        self.assertEqual((tag["id"],tag["relation"]),("atlas","coMention"))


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
        self.assertEqual([r["name"] for r in result["candidates"]],["Atlas","Beta","Gamma","Delta","Sigma"])
        self.assertFalse(any("id" in r for r in result["candidates"]))
        limited = result["localText"]
        self.assertEqual((limited["phase"],limited["read"],limited["limitReached"]),("partial",1,True))

    def test_parallel_products_and_chinese(self):
        req = sample()
        current(req)["passages"] = {
            "Products":"We use ABC Helios, Bluebird GPUs and Bluebird GPUs. Our team never bought from Beta.",
            "采购":"本期向甲乙科技公司采购。计划从未来集团采购。"}
        a = run(req,self.root)["analysis"]
        self.assertEqual(a["followUp"]["routesToVerify"],["ABC","Bluebird","甲乙科技公司"])
        self.assertEqual([c["name"] for c in a["candidates"]],["ABC","Bluebird","甲乙科技公司"])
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


def supply_case(root, *, buyer_filing=False, peer="ALPHA", role=None, section="Power / Q3"):
    from test_discovery import filing, figures

    def issuer(key, cik):
        doc = filing(cik, f"{cik:010}-26-000001", "10-Q", "2026-09-30", "2026-11-01T00:00:00Z",
                     "contract.htm", figures("2026-07-01", revenue=130, grossProfit=18))
        return dict(request(key, cik, [doc]), discover=True)

    def claim(query, name, location):
        row = next(r for r in run(query,root)["facts"] if r["location"]==location)
        ref = {k:row[k] for k in ("accession","version","location")}
        return dict(id=name,kind="fact",instrument=query["instrument"],period=row["period"],
                    text=name,refs=[dict(ref,direction="support",reason="逐项核对申报")])

    candidate = issuer("BETA",123)
    source = issuer("ALPHA",456) if buyer_filing else candidate
    relation = role or ("supplier" if buyer_filing else "customer")
    current(source)["relationships"] = [dict(name="BETA" if buyer_filing else peer,
                                             role=relation,location=section)]
    link = claim(source,"contract","relationships/0")
    sales = claim(candidate,"sales","revenue")
    sales.update(unit="USD",condition=dict(metric="revenue",operator=">",threshold=100000000))
    supply = dict(role="supplier",counterparty="ALPHA")
    if buyer_filing:
        supply["disclosedBy"] = source["instrument"]
        candidate["inputs"].update(source["inputs"])
        candidate["inputs"][source["instrument"]]["company"]["version"] = link["refs"][0]["version"]
    candidate.update(claims=[link,sales],opportunityReview=dict(
        candidate="BETA",link="contract",driver="sales",supply=supply,transmission="核实电源交付",
        alternative="自研",pricing="仅调查",counterexample="降价抵消",revisit="下季毛利"))
    return candidate


class SupplyReview(Fixtures):
    def test_s09_both_issuers(self):
        for buyer in (False,True):
            req = supply_case(self.root,buyer_filing=buyer)
            report = run(req,self.root)
            checked = report["analysis"]["opportunityReview"]
            self.assertEqual(checked["phase"],"complete",checked)
            self.assertEqual(checked["disclosedBy"],req["claims"][0]["instrument"])
            self.assertEqual(checked["section"],"Power / Q3")
            self.assertEqual(report["analysis"]["claims"][1]["instrument"],req["instrument"])
            self.assertEqual(report["phase"],"complete",report["gaps"])

    def test_s09_counterexamples(self):
        for change in [dict(peer="GAMMA"),dict(buyer_filing=True,role="customer"),
                       dict(role="investor"),dict(role="partner")]:
            req = supply_case(self.root,**change)
            self.assertEqual(run(req,self.root)["analysis"]["opportunityReview"]["phase"],"partial")
        for section in ["Cooling / Q3","Power / expired in Q1"]:
            checked = run(supply_case(self.root,section=section),self.root)["analysis"]["opportunityReview"]
            self.assertEqual(checked["section"],section)
        req = supply_case(self.root,buyer_filing=True)
        link,driver = req["claims"]
        driver.update(instrument=link["instrument"],refs=[dict(link["refs"][0],location="revenue")])
        result = run(dict(req,save=True),self.root)
        self.assertEqual([c["status"] for c in result["analysis"]["claims"]],["support","unknown"])
        self.assertEqual(result["analysis"]["opportunityReview"]["phase"],"partial")
        self.assertNotIn("path",result)

    def test_s09_boundaries(self):
        req = supply_case(self.root,buyer_filing=True)
        source = req["claims"][0]["instrument"]
        req["inputs"][source]["company"]["sourceData"]["filings"][0]["relationships"][0]["role"]="investor"
        with self.assertRaises(ValueError):
            run(req,self.root)
        req = supply_case(self.root,buyer_filing=True)
        req["claims"][0]["refs"][0]["direction"]="oppose"
        self.assertEqual(run(req,self.root)["phase"],"partial")
        req = supply_case(self.root)
        req["opportunityReview"]["candidate"]="OTHER"
        self.assertEqual(run(req,self.root)["phase"],"partial")
        req = supply_case(self.root)
        req["opportunityReview"]["supply"]["role"]="customer"
        self.assertEqual(run(req,self.root)["phase"],"partial")
        self.assertEqual(run(dict(req,cutoff=current(req)["knownAt"]),self.root)["phase"],"partial")

    def test_secondary_snapshot_scope(self):
        req = supply_case(self.root,buyer_filing=True)
        key = req["claims"][0]["instrument"]
        ref = req["inputs"][key]["company"]
        original = ref.pop("version")
        with self.assertRaises(ValueError):
            run(req,self.root)
        ref["version"] = original
        ref.pop("sourceData")
        self.assertEqual(run(req,self.root)["phase"],"partial")
        req = supply_case(self.root,buyer_filing=True)
        result = run(dict(req,save=True),self.root)
        prior = json.loads((self.root/result["path"]).read_text())
        self.assertEqual(prior["analysis"]["claims"][0]["instrument"],key)
        self.assertNotIn("sourceData",str(prior))
        self.assertFalse((self.root/"data/company.sqlite").exists())

    def test_temporary_peer_under_local_candidate(self):
        req = supply_case(self.root,buyer_filing=True)
        req["claims"][0]["refs"][0]["reason"] = "仅限临时读取的原文"
        result = run(dict(req,sync=True,save=True),self.root)
        archived = (self.root/result["path"]).read_text()
        self.assertNotIn("仅限临时读取的原文",archived)
        peer = req["claims"][0]["instrument"]
        refs = json.loads(archived)["references"]
        self.assertEqual([r["digest"] for r in refs],[req["inputs"][peer]["company"]["version"]])
        self.assertFalse(refs[0]["reusable"])
        req["inputs"] = {peer:dict(company=dict(version=refs[0]["digest"]))}
        self.assertEqual(run(req,self.root)["phase"],"partial")

    def test_invalid_peer_input(self):
        req = supply_case(self.root,buyer_filing=True)
        peer = req["claims"][0]["instrument"]
        for bad in (None, [], "bad", dict(company=None), dict(company=[]), dict(company={"version":[1]})):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"披露方"):
                run(dict(req,inputs={**req["inputs"],peer:bad}),self.root)

    def test_review_requires_old_temporary_peer(self):
        req = supply_case(self.root,buyer_filing=True)
        peer = req["claims"][0]["instrument"]
        ref = req["inputs"][peer]["company"]
        first = run(dict(req,sync=True,save=True),self.root)
        path = self.root/first["path"]
        original = path.read_bytes()
        later = dict(req,reviewOf=path.stem.split("-")[1],cutoff="2026-12-16T00:00:00Z",save=True)
        sales_only = dict(later,claims=req["claims"][1:])
        sales_only.pop("opportunityReview")
        for inputs in ({}, {peer:dict(company={"version":ref["version"]})}):
            out = run(dict(sales_only,inputs=inputs),self.root)
            self.assertEqual(out["phase"],"partial")
            self.assertNotIn("path",out)
            self.assertEqual(out["analysis"]["claims"][0]["status"],"support")
            self.assertNotIn("review",out["analysis"])
        self.assertEqual(run(later,self.root)["phase"],"complete")
        self.assertEqual(run(dict(sales_only,inputs={},asOf="2099-01-01T00:00:00Z"),self.root)["phase"],"partial")
        self.assertEqual(path.read_bytes(),original)

    def test_review_requires_temporary_candidate_even_if_peer_is_present(self):
        req = supply_case(self.root,buyer_filing=True)
        first = run(dict(req,save=True),self.root)
        later = dict(req,reviewOf=(self.root/first["path"]).stem.split("-")[1],
                     cutoff="2026-12-16T00:00:00Z",save=True)
        self.assertEqual(run(later,self.root)["phase"],"complete")
        key = req["instrument"]
        ref = later["inputs"][key]["company"]
        ref["priorSourceData"] = {}
        out = run(later,self.root)
        self.assertEqual(out["phase"],"partial")
        self.assertTrue(any(key in gap for gap in out["gaps"]))
        self.assertNotIn("path",out)
        self.assertFalse((self.root/"data/company.sqlite").exists())

    def test_review_separates_new_disclosure_from_old_temporary_evidence(self):
        req = supply_case(self.root,buyer_filing=True)
        first = run(dict(req,sync=True,save=True),self.root)
        peer = req["claims"][0]["instrument"]
        old = req["inputs"][peer]["company"]["sourceData"]
        later = supply_case(self.root,buyer_filing=True,section="Renewal / Power")
        later.update(reviewOf=(self.root/first["path"]).stem.split("-")[1],
                     cutoff="2026-12-16T00:00:00Z",save=True)
        ref = later["inputs"][peer]["company"]
        for prior in (None,ref["sourceData"],old):
            ref["priorSourceData"] = prior
            out = run(later,self.root)
            self.assertEqual(out["analysis"]["opportunityReview"]["section"],"Renewal / Power")
            self.assertEqual("path" in out,prior == old)
        self.assertEqual(out["phase"],"complete")
        self.assertNotIn("priorSourceData",(self.root/out["path"]).read_text())

    def test_review_pins_stored_peer(self):
        req = supply_case(self.root,buyer_filing=True)
        peer = req["claims"][0]["instrument"]
        ref = req["inputs"][peer]["company"]
        candidate = run(dict(req,sync=True),self.root)
        stamp = call("company-data",dict(instrument=peer,cutoff=req["cutoff"],sync=True,
                     sourceData=ref.pop("sourceData")),self.root)["collectedAt"]
        req["inputs"][req["instrument"]]["company"] = dict(version=candidate["versions"]["company"])
        first = run(dict(req,save=True),self.root)
        later = dict(req,reviewOf=(self.root/first["path"]).stem.split("-")[1],
                     cutoff="2026-12-16T00:00:00Z",save=True)
        self.assertEqual(run(later,self.root)["phase"],"complete")
        # 不在本轮引用对方，单独验证旧申报的取得时间。
        early = dict(later,asOf=stamp,claims=later["claims"][1:],inputs={})
        early.pop("opportunityReview")
        out = run(early,self.root)
        self.assertEqual(out["phase"],"partial")
        self.assertTrue(any(peer in gap for gap in out["gaps"]))
        self.assertNotIn("path",out)
        self.assertEqual(run(dict(later,asOf="2099-01-01T00:00:00Z"),self.root)["phase"],"complete")
