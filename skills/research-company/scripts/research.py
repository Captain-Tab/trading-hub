"""独立公司快照与历史对照使用不同输入，默认只预览。"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"tools"))
from research_core import ROOT, MissingSnapshot, call, cli, digest, encode, instant, snapshots, symbol, valid_duration
sys.path.insert(0, str(ROOT))
from judgment import assess, consensus_record
from research_analysis import company_method
from research_analysis.evidence import evaluate_claims, visible_sources


def archive_path(root, key, kind, version, create=False):
    symbol(key)
    folder = root
    for part in ("study","company",key.replace(":","-")):
        folder = folder/part
        if folder.is_symlink():
            raise ValueError("档案目录不可信")
        if create:
            folder.mkdir(exist_ok=True,mode=0o700)
    path = folder/f"{kind}-{version}.json"
    if path.is_symlink():
        raise ValueError("版本路径无效")
    return path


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


def filing_sources(company):
    rows = []
    for filing in company["reports"] + company["announcements"]:
        meta = dict(instrument=company["instrument"], version=company["version"],
                    collectedAt=company["collectedAt"], accession=filing["accession"], form=filing["form"],
                    knownAt=filing["knownAt"], period=filing["period"], source=filing["source"])
        for name, item in filing["values"].items():
            rows.append(dict(meta, location=name, value=item["value"], unit=item["unit"], start=item.get("start")))
        if filing.get("items"):
            rows.append(dict(meta, location="items", value=filing["items"]))
    return rows


def annual_profit(report):
    # 年报覆盖最近完整年度，单季和年初至今数值不能充当滚动净利润。
    if not report or not report["form"].startswith("10-K"):
        return None
    profit = report["values"].get("netIncome")
    if profit and valid_duration(report["form"], profit.get("start"), report["period"]):
        return profit["value"]
    return None


def compare_revision(root, report, version):
    if not re.fullmatch("[0-9a-f]{64}", version):
        raise ValueError("原研究版本无效")
    path = archive_path(root, report["instrument"], "operating", version)
    prior = json.loads(path.read_bytes())
    if digest(prior) != version or prior["instrument"] != report["instrument"]:
        raise ValueError("原研究版本不匹配")
    if prior["question"] != report["question"] or instant(prior["cutoff"]) >= instant(report["cutoff"]):
        raise ValueError("复查须使用原问题和更晚的研究时点")
    if report["asOf"]:
        if "references" in prior:
            raise MissingSnapshot("临时资料摘要不可用于系统回放")
        snapshots(root, "company", "source", report["instrument"],
                  version=prior["versions"]["company"], as_of=report["asOf"])
    old = {item["id"]: item["status"] for item in prior["analysis"]["claims"]}
    new = {item["id"]: item["status"] for item in report["analysis"]["claims"]}
    changes = [dict(id=key, before=old.get(key), after=new.get(key))
               for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)]
    return dict(previous=version, changes=changes,
                addedFilings=sorted(set(report["filings"]) - set(prior["filings"])))


def operating_archive(req, report):
    source = req.get("inputs", {}).get(req["instrument"], {}).get("company", {}).get("sourceData")
    if not source or req.get("sync") is True:
        return report
    links = [f["source"] for f in source["filings"] if f["accession"] in report["filings"]]
    reference = dict(uris=links, digest=report["versions"]["company"], reusable=False,
                     verifiedAt=datetime.now(timezone.utc).isoformat())
    summary = {k: report[k] for k in ("instrument", "question", "cutoff", "asOf", "versions", "filings", "metrics")}
    claims = [dict(id=c["id"], status=c["status"], refs=[{k: r[k] for k in ("accession", "version", "location")}
              for r in c["refs"]]) for c in report["analysis"]["claims"]]
    return dict(summary, references=[reference], analysis={**report["analysis"], "claims": claims})


def operating_report(req, root):
    key, cutoff, question = req["instrument"], req["cutoff"], req["question"]
    if not isinstance(question, str) or not question.strip():
        raise ValueError("需要经营问题")
    if "valuation" in req or "method" in req:
        raise ValueError("估值或显式评级请使用完整报告")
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
    facts = filing_sources(company)
    filings = [f["accession"] for f in company["reports"] + company["announcements"]]
    metrics, growth, current = None, None, None
    if company["reports"]:
        metrics = call("financial-metrics", dict(company=company, cutoff=cutoff), root)
        current = company["reports"][-1]
        growth = metrics["metrics"].get("revenueGrowth", {}).get("value")
    else:
        report["gaps"].append("缺少截止前财报")
    method = company_method(cutoff, growth=growth, unit="ratio", profit_ttm=annual_profit(current))
    if req.get("historicalMethod") is True and method["retrospective"]:
        method = None
        report["gaps"].append("当时没有可用的方法版本")
    claims = evaluate_claims(req.get("claims", []), facts, cutoff, as_of)
    if not claims:
        report["gaps"].append("缺少逐项核对，当前仅提供事实与待核问题")
    for claim in claims:
        report["gaps"].extend(claim["id"] + " " + gap for gap in claim["gaps"])
    report.update(name=company["name"], filings=filings, facts=facts, metrics=metrics,
                  versions={"company": company["version"]}, analysis=dict(method=method, claims=claims))
    if "reviewOf" in req:
        try:
            report["analysis"]["review"] = compare_revision(root, report, req["reviewOf"])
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


def run(request,root=ROOT):
    kind = request.get("kind","company")
    if kind == "operating":
        report = operating_report(request, root)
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
    cli(run)
