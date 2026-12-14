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
from research_core import ROOT, call, cli, digest, encode, instant, snapshots, symbol
from judgment import assess, consensus_record


def publish(root, key, kind, report):
    symbol(key)
    folder = root
    for part in ("study","company",key.replace(":","-")):
        folder = folder/part
        if folder.is_symlink():
            raise ValueError("档案目录不可信")
        folder.mkdir(exist_ok=True,mode=0o700)
    path = folder/f"{kind}-{digest(report)}.json"
    if path.is_symlink():
        raise ValueError("版本路径无效")
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as temp:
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
        decision = assess({**method,"missing":gaps or method.get("missing")},set(evidence),record)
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
