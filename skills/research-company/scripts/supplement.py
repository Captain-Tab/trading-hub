"""针对已确定的 SEC 入口，补一次只读财务快照。"""
import json
from dataclasses import replace
from importlib import import_module
from importlib.util import find_spec
from uuid import uuid4

from research_core import call, instant, symbol, verified, valid_metric_period
from research_analysis.financial import health
from research_data import AccessContext, execute
from research_data.contracts import digest, unique


def resolve_company(root, instrument):
    result = execute(dict(resource="entity", action="query", filters=dict(text=symbol(instrument))),
                     context=AccessContext(root=root))
    if result.get("count") == 1 and result["items"][0]["type"] == "company":
        return result["items"][0]["id"]


def disclosed_companies(company):
    questions = {
        "supplier":"核实供应份额、订单期限、议价权和增量毛利",
        "customer":"核实预算、回款及自研替代",
        "technology":"核实部署比例、替代路线和单位成本",
        "alternative":"核实性能、价格、切换成本及可替代份额",
        "competitor":"核实份额迁移、降价和竞争对手毛利",
        "investor":"投资关系不能证明采购，另查合同和收入确认",
        "partner":"核实具体分工、付费方和利润分配",
    }
    candidates = []
    for filing in company["reports"] + company["announcements"]:
        for link in filing.get("relationships",[]):
            if link["name"].casefold() in (symbol(company["instrument"]).casefold(),company["name"].casefold()):
                continue
            ref = {k:filing[k] for k in ("accession","source","knownAt","period")}
            ref.update(location=link["location"],version=company["version"])
            candidates.append(dict(name=link["name"],relation=link["role"],ref=ref,
                                   question=questions[link["role"]]))
    return candidates


def related_companies(req, root):
    # 只取有明确双向标注的可见资料，简称子串及单纯同名不产生候选。
    if req.get("asOf"):
        return []
    key = resolve_company(root, req["instrument"])
    if not key:
        return []
    ctx = AccessContext(root=root)
    found = execute(dict(resource="content", action="query", filters=dict(entityId=key),
                         cutoff=instant(req["cutoff"]).isoformat().replace("+00:00","Z"), mode="brief", limit=20), context=ctx)
    candidates = {}
    for item in found.get("items", []):
        if key not in item["entityIds"]:
            continue
        for other in item["entityIds"]:
            if other == key or other in candidates:
                continue
            entity = execute(dict(resource="entity",action="get",id=other),context=ctx)
            if entity.get("type") != "company":
                continue
            ref = {k:item[k] for k in ("id","version","acquisitionId","published")}
            candidates[other] = dict(id=other,name=entity["name"],ref=ref,relation="coMention",
                                     question="是否竞争同一笔预算？核实份额、利润留存和相对定价")
            if len(candidates) == 5:
                return list(candidates.values())
    return list(candidates.values())


def choose_endpoint(options, entity, ctx):
    from research_collect import execute as collect
    if not entity:
        return None
    if "endpointId" in options:
        return collect(dict(resource="endpoint",action="get",id=options["endpointId"]),context=ctx)
    filters = dict(entityId=entity,method="sec",access="public",verification="verified",enabled=True)
    page = collect(dict(resource="endpoint",action="query",filters=filters,mode="full",limit=500),context=ctx)
    rows = [r for r in page.get("items",[]) if r["period"] == options["period"]
            and r["documentType"] == options["documentType"]]
    return rows[0] if len(rows) == 1 and not page.get("cursor") else None


def missing_fields(company, fields):
    row = company["reports"][-1]
    available = {name for name,item in row["values"].items()
                 if valid_metric_period(name,row["form"],item.get("start"),row["period"])}
    metrics = call("financial-metrics",dict(company=company,cutoff=company["cutoff"]))
    available.update(metrics["metrics"])
    available.update(health(company["reports"],metrics)["values"])
    return sorted(fields - available)


def supplement(req, root, ctx, company):
    from research_collect import execute as collect

    def stop(reason):
        return dict(phase="blocked",reason=reason,requests=0)

    key = req["instrument"]
    if req.get("fetchMode","auto") != "auto" or req.get("asOf"):
        return stop("local_only")
    if not ctx or ctx.root != root:
        return stop("host_authorization_required")
    if req.get("save") or req.get("sync") or req.get("reviewOf") or req.get("claims"):
        return stop("preview_only")
    if req.get("inputs",{}).get(key,{}).get("company"):
        return stop("pinned_input")
    options = req["supplement"]
    if not isinstance(options,dict) or set(options)-{"fields"} not in (
            {"endpointId","since"}, {"period","documentType","since"}):
        raise ValueError("补缺需指定公开窗口起点及唯一 SEC 入口或财季和文种")
    wanted = options.get("fields",req.get("requiredMetrics") or ["revenue","netIncome"])
    if not isinstance(wanted,list) or not wanted or not all(isinstance(k,str) and k.strip() for k in wanted):
        raise ValueError("补缺须给出明确字段")
    wanted = set(wanted).union(req.get("requiredMetrics",[]))
    since, cutoff = options["since"], req["cutoff"]
    if options.get("documentType","10-Q") not in ("10-Q","10-K","10-Q/A","10-K/A"):
        return stop("unsupported_document_type")
    if not find_spec("yaml") or not find_spec("defusedxml"):
        return stop("collection_dependencies_missing")
    entity = resolve_company(root,key)
    if not entity:
        return stop("issuer_unresolved")
    entry = choose_endpoint(options,entity,ctx)
    if (not entry or entry.get("method") != "sec" or entry.get("access") != "public" or
            entry.get("verification") != "verified" or not entry.get("enabled") or
            entity not in entry.get("entityIds",[]) or entry.get("documentType") not in ("10-Q","10-K","10-Q/A","10-K/A")):
        return stop("no_matching_sec_endpoint")
    endpoint = entry["id"]
    if (not entry.get("published") or not instant(since) <= instant(entry["published"]) < instant(cutoff)
            or instant(entry.get("publishedRevision") or entry["published"]) >= instant(cutoff)):
        return stop("outside_window")
    if company["reports"] and company["reports"][-1]["period"] > entry["reportDate"]:
        return stop("older_endpoint")
    if company.get("cik") and int(company["cik"]) != int(entry["cik"]):
        return stop("issuer_changed")
    same = company["reports"] and company["reports"][-1]["accession"] == entry["accession"]
    pending = missing_fields(company,wanted) if same else sorted(wanted)
    if not pending:
        return dict(phase="local",requests=0,missing=[])

    def project(responses):
        records = [json.loads(raw,object_pairs_hook=unique) for _,raw in responses]
        data = import_module("company-data.run").sec_source(*records,key,since,cutoff)
        return verified(data,"https://data.sec.gov")

    scope = dict(entityId=entity,endpointIds=[endpoint],category=entry["category"],required="link",
                 documentType=entry["documentType"],periods=[entry["period"]],
                 cutoff=instant(cutoff).isoformat().replace("+00:00","Z"))
    query = dict(resource="collection",scope=scope,storagePolicy="temporary",fetchMode="refresh")
    ctx = replace(ctx,permissions=frozenset(),budget=None,sec_projection=project)
    preview = collect(dict(query,action="preview"),context=ctx)
    routes = preview.get("plan",{}).get("endpoints",[])
    if len(routes) != 1 or routes[0]["revision"] != entry["revision"]:
        return stop("stale_preview")
    if routes[0]["reason"]:
        return stop(routes[0]["reason"])
    commit = dict(query,action="commit",manifest=preview["manifest"],operationId=uuid4().hex)
    outcome = collect(commit,context=replace(ctx,binding=digest(commit)))
    result = outcome.get("result",{})
    progress = dict(phase=outcome.get("phase","blocked"),requests=result.get("requests",0),
                    operationId=commit["operationId"],endpointId=endpoint,missing=pending,
                    failures=result.get("failures",[]))
    if progress["phase"] != "complete":
        return dict(progress,reason=outcome.get("error",{}).get("code","collection_incomplete"))
    for item in result.get("items",[]):
        data = item.get("company")
        if not data:
            continue
        fresh = call("company-data",dict(instrument=key,cutoff=cutoff,sourceData=data),root)
        if not fresh["reports"] or fresh["reports"][-1]["accession"] != entry["accession"]:
            continue
        remaining = missing_fields(fresh,wanted)
        if set(remaining) < set(pending):
            return dict(progress,phase="partial" if remaining else "complete",sourceData=data,missing=remaining)
    return dict(progress,phase="partial",reason="no_usable_increment")
