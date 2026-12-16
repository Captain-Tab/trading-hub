"""定位可见材料中的候选，并按授权补一次只读 SEC 财务快照。"""
import json
from dataclasses import replace
from importlib import import_module
from importlib.util import find_spec
from uuid import uuid4

from research_core import call, instant, symbol, verified, valid_metric_period
from research_analysis.financial import health
from research_analysis.company import text_lead_occurrences
from research_data import AccessContext, execute
from research_data.contracts import digest, unique
from research_data.sources import names

LOCAL_READ_CHARS = 20000
LOCAL_CANDIDATE_LIMIT = 5
LOCAL_ITEM_LIMIT = 20
TEXT_QUESTION = "正文提到该名称，先核对身份、上下文和关系方向，再查采购份额、替代路线及利润归属"


def resolve_company(root, instrument):
    result = execute(dict(resource="entity", action="query", filters=dict(text=symbol(instrument))),
                     context=AccessContext(root=root))
    if result.get("count") == 1 and result["items"][0]["type"] == "company":
        return result["items"][0]["id"]


def disclosed_companies(company, facts):
    questions = {
        "supplier":"核实供应份额、订单期限、议价权和增量毛利",
        "customer":"核实预算、回款及自研替代",
        "technology":"核实部署比例、替代路线和单位成本",
        "alternative":"核实性能、价格、切换成本及可替代份额",
        "competitor":"核实份额迁移、降价和竞争对手毛利",
        "investor":"投资关系不能证明采购，另查合同和收入确认",
        "partner":"核实具体分工、付费方和利润分配",
        "textLead":TEXT_QUESTION,
    }
    candidates = []
    for row in facts:
        if "relation" not in row:
            continue
        if row["name"].casefold() in (symbol(company["instrument"]).casefold(),company["name"].casefold()):
            continue
        ref = {k:row[k] for k in ("accession","source","knownAt","period","version","location","section")}
        if row["relation"] != "textLead":
            # 旧版 location 保留原表位置，程序引用使用唯一的事实键。
            ref.update(factLocation=row["location"],location=row["section"])
        candidates.append(dict(name=row["name"],relation=row["relation"],ref=ref,
                               question=questions[row["relation"]]))
    return candidates


def local_leads(item, ctx, cutoff, key):
    binding = {k:item[k] for k in ("id","version","acquisitionId")}
    full = execute(dict(resource="content",action="get",mode="full",cutoff=cutoff,
                        maxChars=LOCAL_READ_CHARS,**binding),context=ctx)
    if full.get("phase") != "complete":
        return (), dict(binding,reason="unavailable")
    if key not in full.get("entityIds",[]) or full.get("sha256") != item["sha256"]:
        return (), dict(binding,reason="binding_changed")
    if full.get("truncated"):
        return (), dict(binding,reason="truncated")
    ref = dict(binding,resource="content",published=item["published"],digest=item["sha256"])
    leads = [dict(name=name,relation="textLead",ref=dict(ref,offset=pos),question=TEXT_QUESTION)
             for name,pos in text_lead_occurrences(full["text"])]
    return leads, None


def company_ids(leads, ctx):
    terms = {lead["name"].casefold() for lead in leads}
    if not terms:
        return {}
    result = execute(dict(resource="entity",action="query",filters=dict(text=sorted(terms))),context=ctx)
    # 部分结果不能证明同名企业唯一。
    if result.get("phase") != "complete" or result.get("count") != len(result.get("items",[])):
        return {}
    matches = {}
    for entity in result["items"]:
        if entity["type"] == "company":
            for term in terms & names(entity):
                matches.setdefault(term,[]).append(entity["id"])
    return {term:ids[0] for term,ids in matches.items() if len(ids)==1}


def add_candidate(candidates, lead):
    identity = lead.get("id") or ("text",lead["name"].casefold())
    if identity in candidates:
        candidates[identity].setdefault("additionalEvidence",[]).append(lead)
    elif len(candidates) < LOCAL_CANDIDATE_LIMIT:
        candidates[identity] = lead


def related_companies(req, root):
    read_text = req.get("readLocalText") is True

    def blocked(reason):
        return [], dict(phase="blocked",reason=reason) if read_text else None

    # 旧时点回放不能使用当前实体映射。
    if req.get("asOf"):
        return blocked("historical_replay")
    key = resolve_company(root, req["instrument"])
    if not key:
        return blocked("issuer_unresolved")
    ctx = AccessContext(root=root)
    if read_text:
        issuer = execute(dict(resource="entity",action="get",id=key),context=ctx)
        if issuer.get("type") != "company":
            return blocked("issuer_unresolved")
    cutoff = instant(req["cutoff"]).isoformat().replace("+00:00","Z")
    found = execute(dict(resource="content", action="query", filters=dict(entityId=key),
                         cutoff=cutoff,mode="brief",limit=LOCAL_ITEM_LIMIT), context=ctx)
    if found.get("phase") not in ("complete","partial"):
        return blocked("query_unavailable")
    items = [item for item in found["items"] if key in item["entityIds"]]
    candidates, skipped = {}, []
    read = 0
    for item in items:
        if len(candidates) == LOCAL_CANDIDATE_LIMIT:
            break
        if read_text:
            leads, issue = local_leads(item,ctx,cutoff,key)
            if issue:
                skipped.append(issue)
            else:
                read += 1
            resolved = company_ids(leads,ctx)
            for lead in leads:
                identity = resolved.get(lead["name"].casefold())
                if identity != key:
                    add_candidate(candidates,dict(lead,id=identity) if identity else lead)
        # 满额后只补齐当前材料中已选企业的依据。
        for other in item["entityIds"]:
            if other == key or (len(candidates) == LOCAL_CANDIDATE_LIMIT and other not in candidates):
                continue
            entity = execute(dict(resource="entity",action="get",id=other),context=ctx)
            if entity.get("type") != "company":
                continue
            ref = {k:item[k] for k in ("id","version","acquisitionId","published")}
            add_candidate(candidates,dict(id=other,name=entity["name"],ref=ref,relation="coMention",
                                          question="是否竞争同一笔预算？核实份额、利润留存和相对定价"))
    coverage = None
    if read_text:
        # 局部读取缺口单独交付，避免覆盖已完成的经营主张。
        limited = len(candidates) == LOCAL_CANDIDATE_LIMIT
        partial = skipped or limited or found["hasMore"] or found["phase"] == "partial"
        coverage = dict(phase="partial" if partial else "complete",listed=len(items),read=read,
                        skipped=skipped,limitReached=limited,hasMore=found["hasMore"],gaps=found["gaps"])
    return list(candidates.values()), coverage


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
