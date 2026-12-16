"""独立公司快照与历史对照使用不同输入，默认只预览。"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"tools"))
from research_core import ROOT, MissingSnapshot, call, cli, digest, encode, instant, snapshots, symbol
sys.path.insert(0, str(ROOT))
from supplement import disclosed_companies, related_companies, supplement
from judgment import assess, consensus_record
import expectations
from report_archive import archive_path, load_prior
from research_analysis.company import check_opportunity, company_method, filing_sources, investigation
from research_analysis.financial import health
from research_knowledge import MethodUnavailable
from research_analysis.evidence import visible_sources
from research_analysis.library import review, resolve_origin


def publish(root, key, kind, report):
    path = archive_path(root, key, kind, digest(report), create=True)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
            temp.write(encode(report))
            temp.flush()
            os.fsync(temp.fileno())
        try:
            os.link(temp.name,path)
        finally:
            Path(temp.name).unlink()
    if path.read_bytes()!=encode(report):
        raise ValueError("报告版本冲突")
    return str(path.relative_to(root))


def inputs(req,root,key,store):
    options = {k:req[k] for k in ("cutoff","sync","asOf") if k in req}
    options["instrument"] = key
    ref = req.get("inputs",{}).get(key,{}).get(store,{})
    for name in ("sourceData","version"):
        if name in ref:
            options[name]=ref[name]
    return call(store+"-data",options,root)


def compare_revision(root, report, version, prior):
    previous = prior["analysis"].get("expectations")
    if previous:
        current_part = report["analysis"].get("expectations")
        if not current_part or current_part.get("target") != previous["target"]:
            raise MissingSnapshot("须重核原预期目标")
        if not expectations.comparison_keys(previous) <= expectations.comparison_keys(current_part):
            raise MissingSnapshot("须重核原比较项目和原始版本，临时依据需重新提供")
    if report["asOf"]:
        if "references" in prior:
            raise MissingSnapshot("临时资料摘要不可用于系统回放")
        snapshots(root, "company", "source", report["instrument"],
                  version=prior["versions"]["company"], as_of=report["asOf"])
    current = {item["id"]: item for item in report["analysis"]["claims"]}
    for item in prior["analysis"]["claims"]:
        origin = item.get("origin")
        if origin and resolve_origin(origin, symbol(report["instrument"]), prior["cutoff"], report["asOf"], root) != origin:
            raise MissingSnapshot("原观点依据已不可用")
        updated = current.get(item["id"])
        if updated and (item.get("condition") or updated.get("condition")):
            if any(item.get(k) != updated.get(k) for k in ("condition", "origin", "period", "unit", "kind")):
                raise MissingSnapshot("原条件或出处已变化，请使用新的主张编号")
    old = {item["id"]: item["status"] for item in prior["analysis"]["claims"]}
    new = {key: item["status"] for key, item in current.items()}
    changes = [dict(id=key, before=old.get(key), after=new.get(key))
               for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)]
    old_alerts = set((prior["analysis"].get("health") or {}).get("alerts",{}))
    alerts = set((report["analysis"].get("health") or {}).get("alerts",{}))
    revision = dict(previous=version, changes=changes, newAlerts=sorted(alerts-old_alerts),
                    noLongerFlagged=sorted(old_alerts-alerts),
                    addedFilings=sorted(set(report["filings"]) - set(prior["filings"])))
    if previous:
        revision["expectationsChanged"] = (
            expectations.comparison_digest(previous) != expectations.comparison_digest(current_part)
        )
    return revision


def operating_archive(req, report):
    if "expectations" in report["analysis"]:
        if report["gaps"]:
            raise ValueError("预期比较有缺口，仅预览")
        report = dict(report, expectationsVerifiedAt=datetime.now(timezone.utc).isoformat())
    source = req.get("inputs", {}).get(req["instrument"], {}).get("company", {}).get("sourceData")
    if not source or req.get("sync") is True:
        return report
    links = [f["source"] for f in source["filings"] if f["accession"] in report["filings"]]
    reference = dict(uris=links, digest=report["versions"]["company"], reusable=False,
                     verifiedAt=datetime.now(timezone.utc).isoformat())
    summary = {k: report[k] for k in ("instrument", "question", "cutoff", "asOf", "versions", "filings", "metrics")}
    if "expectationsVerifiedAt" in report:
        summary["expectationsVerifiedAt"] = report["expectationsVerifiedAt"]
    claims = []
    for claim in report["analysis"]["claims"]:
        keys = ("id", "status", "origin", "condition", "kind", "period", "unit")
        summary_claim = {k: claim[k] for k in keys if k in claim}
        summary_claim["refs"] = [{k: ref[k] for k in ("accession", "version", "location")} for ref in claim["refs"]]
        claims.append(summary_claim)
    return dict(summary, references=[reference], analysis={**report["analysis"], "claims": claims})


def operating_report(req, root, sec_context=None):
    key, cutoff, question = req["instrument"], req["cutoff"], req["question"]
    if not isinstance(question, str) or not question.strip():
        raise ValueError("需要经营问题")
    if "expectations" in req and not (key.startswith("NASDAQ:") and key.endswith(":STOCK:USD")):
        raise ValueError("预期比较仅支持 Nasdaq 美元股票")
    if "valuation" in req or "method" in req:
        raise ValueError("估值或显式评级请使用完整报告")
    required = req.get("requiredMetrics", [])
    if not isinstance(required,list) or not all(isinstance(k,str) and k.strip() for k in required):
        raise ValueError("必需指标须为名称列表")
    as_of = req.get("asOf")
    ref = req.get("inputs", {}).get(key, {}).get("company", {})
    if "sourceData" in ref and "version" in ref and digest(ref["sourceData"]) != ref["version"]:
        raise ValueError("临时材料与指定版本不一致")
    report = dict(instrument=key, question=question, cutoff=cutoff, asOf=as_of, gaps=[])
    try:
        company = inputs(req, root, key, "company")
    except MissingSnapshot as error:
        report["gaps"].append(str(error))
        company = dict(reports=[], announcements=[], version=None, name=None)
    if "supplement" in req:
        progress = supplement(req, root, sec_context, company)
        report["supplement"] = progress
        if "sourceData" in progress:
            company = call("company-data", dict(instrument=key, cutoff=cutoff, sourceData=progress["sourceData"]),root)
            report["gaps"].clear()
        if progress["phase"] in ("blocked","partial","unknown"):
            report["gaps"].append("补缺未完成：" + (progress.get("reason") or ",".join(progress["missing"])))
    facts = filing_sources(company,include_links=req.get("discover") is True)
    filings = [f["accession"] for f in company["reports"] + company["announcements"]]
    metrics, growth, checks = None, None, None
    if company["reports"]:
        metrics = call("financial-metrics", dict(company=company, cutoff=cutoff), root)
        checks = health(company["reports"],metrics)
        growth = metrics["metrics"].get("revenueGrowth", {}).get("value")
    else:
        report["gaps"].append("缺少截止前财报")
    available = set(metrics["metrics"]) | set(checks["values"]) if checks else set()
    report["gaps"].extend("缺少必需指标：" + k for k in sorted(set(required) - available))
    try:
        method = company_method(cutoff, growth=growth, unit="ratio", profit_ttm=checks and checks["values"].get("netIncomeTtm"),
                                business=req.get("business","unknown"),
                                historical=req.get("historicalMethod") is True)
    except MethodUnavailable:
        method = None
        report["gaps"].append("当时没有可用的方法版本")
    claims = review(req.get("claims", []), facts, cutoff, as_of, root=root, instrument=key)
    if not claims:
        report["gaps"].append("缺少逐项核对，当前仅提供事实与待核问题")
    for claim in claims:
        report["gaps"].extend(claim["id"] + " " + gap for gap in claim["gaps"])
    report.update(name=company["name"], filings=filings, facts=facts, metrics=metrics,
                  versions={"company": company["version"]}, analysis=dict(method=method, claims=claims, health=checks))
    if req.get("discover") is True:
        local, coverage = related_companies(req,root)
        candidates = disclosed_companies(company,facts) + local
        report["analysis"].update(candidates=candidates,followUp=investigation(checks,candidates,method))
        if coverage is not None:
            report["analysis"]["localText"] = coverage
        if "opportunityReview" in req:
            note = req["opportunityReview"]
            gaps = check_opportunity(note,report["analysis"])
            checked = dict(gaps=gaps,phase="partial" if gaps else "complete")
            if not gaps:
                checked.update({k:note[k] for k in ("candidate","driver","link")})
            report["analysis"]["opportunityReview"] = checked
            report["gaps"].extend("机会复核："+gap for gap in gaps)
    prior = load_prior(root, report, req["reviewOf"]) if "reviewOf" in req else None
    if "expectations" in req:
        part = expectations.compare(req, root, prior)
        report["analysis"]["expectations"] = part
        report["gaps"].extend(item["kind"] + " " + item["reason"]
                              for item in part["comparisons"] if item["status"] != "compared")
        report["gaps"].extend(r["changeMissing"] for r in part.get("revisions", []) if "changeMissing" in r)
    if prior:
        try:
            report["analysis"]["review"] = compare_revision(root, report, req["reviewOf"], prior)
        except MissingSnapshot as error:
            report["gaps"].append(f"无法回放原研究依据，{error}")
    return report


def company_report(req,root):
    key,cutoff = req["instrument"],req["cutoff"]
    company = inputs(req,root,key,"company")
    quote = inputs(req,root,key,"market")
    metrics = call("financial-metrics",dict(company=company,cutoff=cutoff),root)
    technical = call("market-analysis",dict(instrument=key,market=quote,period=req["period"],cutoff=cutoff,
                     holidays=req.get("holidays",[]),earlyCloses=req.get("earlyCloses",[])),root)
    current = company["reports"][-1]
    shares = current["values"].get("shares")
    assumptions = dict(req["valuation"])
    if "referencePrice" in assumptions:
        raise ValueError("完整报告的基准价由行情快照提供")
    if not technical["missing"] and quote["adjustment"] == "close":
        last = technical["observations"][-1]
        assumptions.update(cutoff=cutoff,referencePrice=dict(value=last["close"],currency="USD",
                           asOf=last["closedAt"],source=quote["source"]))
    if not shares or assumptions["currency"]!="USD":
        raise ValueError("缺少股本或估值币种不匹配")
    assumptions["shares"] = shares["value"]
    assumptions["netDebt"] = metrics["metrics"].get("netDebt",{}).get("value")
    valuation = call("valuation",assumptions,root)
    gaps = list(metrics["gaps"])
    if technical["missing"]:
        gaps.append("行情样本不足")
    if not metrics["previous"]:
        gaps.append("缺少同比财报")
    if not company["announcements"]:
        gaps.append("缺少公告")
    if any("missing" in row for row in valuation["results"].values()):
        gaps.append("估值条件不足")
    evidence = [f["accession"] for f in company["reports"]+company["announcements"]]
    result = dict(instrument=key,name=company["name"],cutoff=cutoff,metrics=metrics,valuation=valuation,
                  technical=technical,filings=evidence,quoteSource=quote["source"],gaps=gaps,
                  current=current,previous=metrics["previous"],announcements=company["announcements"],
                  versions={"market":quote["version"],"company":company["version"]})
    result["health"] = health(company["reports"],metrics)
    if "method" in req:
        method = req["method"]
        sources = {f["source"] for f in company["reports"]+company["announcements"]}
        record = consensus_record(req,sources | {quote["source"]})
        selected = visible_sources(filing_sources(company), cutoff, req.get("asOf"))
        decision = assess({**method,"missing":gaps or method.get("missing")}, set(evidence), record,
                          cutoff=cutoff, selected=selected, as_of=req.get("asOf"))
        if "missing" in decision["expectation"]:
            gaps.append(decision["expectation"]["missing"])
        result.update(judgment=decision,method=method)
    return result


def social_event(root,event_id,version,as_of=None):
    sys.path.insert(0,str(ROOT))
    try:
        from research_data.compat import selected, social_event as read_event
        if selected(root):
            return read_event(root,event_id,version,as_of)
    finally:
        sys.path.pop(0)
    db_path = root/"data/social.sqlite"
    if db_path.is_symlink() or db_path.parent.is_symlink():
        raise ValueError("无效索引")
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        row = db.execute("SELECT payload FROM events WHERE id=? AND version=?",(event_id,version)).fetchone()
        if not row:
            raise ValueError("缺少原事件")
        event = json.loads(row[0])
        author = event.get("author")
        limit = instant(as_of).timestamp()*1000 if as_of else None
        if not event.get("evidenceIds"):
            raise ValueError("缺少事件证据")
        for post in event["evidenceIds"]:
            found = db.execute("SELECT author,published,obtained FROM posts WHERE id=? AND conflict=0",(post,)).fetchone()
            if not found or found[1]>instant(event["knownAt"]).timestamp()*1000:
                raise ValueError("事件引用无效")
            if limit is not None and (found[2] is None or found[2] >= limit):
                raise ValueError("回放时尚未采集原帖")
            if author is None:
                author = found[0]
            if author != found[0]:
                raise ValueError("事件作者不一致")
        handle = db.execute("SELECT handle FROM accounts WHERE author=?",(author,)).fetchone()
        if not handle or event["id"]!=event_id or event["version"]!=version:
            raise ValueError("事件映射不符")
        event = {**event,"author":author}
    # 不传 --write；复用一期原件、摘要与最新隔离检查，不读取 API 配置。
    args = ["node",str(root/"tools/x-post/sync.mjs"),"--mode","ids","--handle",handle[0],
            "--ids",",".join(event["evidenceIds"]),"--from","2006-01-01T00:00:00Z","--to","2100-01-01T00:00:00Z"]
    result = subprocess.run(args,capture_output=True,timeout=60)
    if result.returncode or json.loads(result.stdout)["requests"]:
        raise ValueError("原帖无法离线复核")
    return event


def compare(req,root):
    event = social_event(root,req["eventId"],req["eventVersion"],req.get("asOf"))
    key = req["instrument"]
    company = inputs(req,root,key,"company")
    later = [r for r in company["reports"] if instant(event["knownAt"]) < instant(r["knownAt"])]
    if not later:
        raise ValueError("缺少后续公开财报")
    options = {k:req[k] for k in ("sessions","cutoff","holidays","earlyCloses","sync") if k in req}
    performance = call("event-performance",dict(**options,instrument=key,event=event,
                       market=inputs(req,root,key,"market"),benchmark=inputs(req,root,req["benchmark"],"market")),root)
    return dict(instrument=key,cutoff=req["cutoff"],event=event,performance=performance,
                later=later,companyVersion=company["version"],gaps=[])


def run(request,root=ROOT,*,sec_context=None):
    kind = request.get("kind","company")
    if ("opportunityReview" in request or "readLocalText" in request) and (
            kind != "operating" or request.get("discover") is not True):
        raise ValueError("正文查找与机会复核需要经营研究 discover=true")
    if "expectations" in request and kind != "operating":
        raise ValueError("预期比较只适用于经营查询")
    if kind == "operating":
        report = operating_report(request, root, sec_context)
        if request.get("save") is True and not report["gaps"]:
            report["path"] = publish(root, request["instrument"], kind, operating_archive(request, report))
        return {**report, "phase": "partial" if report["gaps"] else "complete"}
    if kind not in ("company","comparison"):
        raise ValueError("请求类型无效")
    report = (compare if kind=="comparison" else company_report)(request,root)
    if request.get("save") is True and not report["gaps"]:
        selected = [(request["instrument"],"company"),(request["instrument"],"market")]
        if kind == "comparison":
            selected.append((request["benchmark"],"market"))
        sources = [request.get("inputs",{}).get(key,{}).get(store,{}) for key,store in selected]
        external = [ref["sourceData"] for ref in sources if "sourceData" in ref]
        saved = report
        consensus = report.get("method",{}).get("consensusEvidence")
        if (external or consensus) and request.get("sync") is not True:
            # 仅保存时不落原始行情、财报或外部正文。
            references = []
            for source in external:
                links = ([f["source"] for f in source["filings"]
                          if instant(f["knownAt"]) < instant(request["cutoff"])]
                         if "filings" in source else [source["source"]])
                references.append(dict(uris=links,digest=digest(source),reusable=False,
                                       verifiedAt=datetime.now(timezone.utc).isoformat()))
            saved = dict(instrument=request["instrument"],cutoff=request["cutoff"],references=references)
            if kind=="company":
                if "judgment" in report:
                    saved["judgment"] = report["judgment"]
                    references.append(dict(uris=[consensus["uri"]],digest=digest(consensus),
                                           reusable=False,verifiedAt=datetime.now(timezone.utc).isoformat()))
                saved.update(metrics=report["metrics"],valuation=report["valuation"],
                             technical={k:v for k,v in report["technical"].items() if k!="observations"})
            else:
                saved.update(eventId=request["eventId"],performance={k:v for k,v in
                             report["performance"].items() if k not in ("prices","baseline")})
        report["path"] = publish(root,request["instrument"],kind,saved)
    return {**report,"phase":"partial" if report["gaps"] else "complete"}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-public-sec",action="store_true")
    args = parser.parse_args()
    context = None
    if args.allow_public_sec:
        from research_collect import Context
        from research_collect.contact import contact
        context = Context(ROOT,agent=contact())
    cli(lambda request,root: run(request,root,sec_context=context))
