"""目标材料与入口分开计数，避免同季转载填满不同季度。"""
from datetime import datetime
from itertools import product
from research_data.catalog import CATEGORIES, AUTHORITY
from research_data.safety import security_profile
from research_data.contracts import require, instant, digest, Rejected
from .registry import read, endpoints
from .contracts import POLICIES

LEVELS=("link","summary","full")
FIELDS=set("""entityId sourceIds endpointIds category required periods latestDisclosed start end
authority documentType cutoff asOf documentId""".split())


def check_scope(s):
    require(isinstance(s,dict) and set(s)<=FIELDS)
    require(s.get("entityId") or s.get("sourceIds") or s.get("endpointIds"))
    require(s["category"] in CATEGORIES and s["required"] in LEVELS)
    if "authority" in s:
        require(s["authority"] in AUTHORITY)
    for field in ("sourceIds","endpointIds","periods"):
        if field in s:
            values=s[field]
            require(isinstance(values,list) and values and len(set(values))==len(values))
            require(all(isinstance(x,str) and x.strip() for x in values))
    for field in ("entityId","documentId","documentType"):
        if field in s:
            require(isinstance(s[field],str) and s[field].strip())
    require(sum(k in s for k in ("periods","latestDisclosed","start","documentId"))<=1)
    require(("start" in s)==("end" in s))
    if "latestDisclosed" in s:
        require(type(s["latestDisclosed"]) is int and s["latestDisclosed"]>0)
    if "start" in s:
        require(instant(s["start"])<instant(s["end"]))
    for k in ("asOf","cutoff"):
        if k in s:
            instant(s[k])


def resolve(scope,ctx):
    if "entityId" not in scope:
        return scope,[]
    key=scope["entityId"]
    try:
        read(dict(resource="entity",action="get",id=key),ctx)
        return scope,[]
    except Rejected as exc:
        if str(exc)!="not_found":
            raise
    options=read(dict(resource="entity",action="query",filters={"text":key},limit=10000),ctx)
    ids=[d["id"] for d in options["items"]]
    if options["count"]==1:
        return dict(scope,entityId=ids[0]),[]
    return scope,ids or [None]


def relevant(s,d):
    if "entityId" in s and s["entityId"] not in d.get("entityIds",[]):
        return False
    if any(s.get(k) and s[k]!=d.get(k) for k in ("category","authority","documentType","documentId")):
        return False
    if any(k+"s" in s and d.get(k) not in s[k+"s"] for k in ("sourceId","endpointId")):
        return False
    if "periods" in s and d.get("period") not in s["periods"]:
        return False
    if "cutoff" in s or "start" in s:
        if not d.get("published"):
            return False
        pub=instant(d["published"])
        if "start" in s and not instant(s["start"])<=pub<instant(s["end"]):
            return False
        if "cutoff" in s and max(pub,instant(d.get("publishedRevision") or pub))>=instant(s["cutoff"]):
            return False
    return "asOf" not in s or instant(d["acquired"])<instant(s["asOf"])


def policy(q,ctx,d):
    preferred=q.get("storagePolicy",d["storagePolicy"])
    cap=min(POLICIES.index(preferred),POLICIES.index(d["storagePolicy"]))
    if not ctx.allows(q,"save"):
        return "temporary"
    return POLICIES[cap]


def deny(q,ctx,d,src):
    if not d["enabled"] or not src.get("enabled"):
        return "disabled"
    if d["verification"]!="verified" or src.get("verification")!="verified":
        return "unverified"
    if d["access"]!="public" and not ctx.allows(q,d["access"]):
        return "approval_required"
    if d["access"]=="paid" and (not ctx.budget or d["method"]!="x"):
        return "budget_required"
    if d["access"]=="login" and not ctx.transport:
        return "login_required"
    if d["access"]=="local" and not ctx.directory:
        return "missing_directory"
    if d["format"]=="trader_archives" or d["method"]=="x":
        if policy(q,ctx,d)!="archive":
            return "read_only_unsupported"
    if d["method"]=="sec" and not ctx.agent:
        return "contact_required"


def fresh(s,d,item,clock):
    if "periods" in s or "documentId" in s or "asOf" in s or "cutoff" in s:
        return True
    if not d:
        return False
    last=max(item["acquired"],d.get("lastSuccess") or "")
    age=datetime.fromisoformat(clock)-datetime.fromisoformat(last)
    return 0<=age.total_seconds()<d["freshSeconds"]


def evaluate(q,s,items,entries,clock):
    if "latestDisclosed" in s:
        return dict(required=None,matched=0),[dict(reason="range_unknown",retry=False)]
    periods=s.get("periods",[None])
    targets=list(product(periods,s.get("endpointIds",[None])))
    unknown="cutoff" in s and not any(k in s for k in ("periods","documentId","start"))
    entries={d["id"]:d for d in entries}
    gaps=[]
    for period,key in targets:
        reason="missing"
        for item in items:
            if period and item.get("period")!=period or key and item.get("endpointId")!=key:
                continue
            if item.get("incomplete"):
                reason="incomplete_batch"
            elif LEVELS.index(item["available"])<LEVELS.index(s["required"]):
                reason="reading_level"
            elif POLICIES.index(item["storedAs"])<POLICIES.index(q.get("storagePolicy","temporary")):
                reason="storage_required"
            elif not fresh(s,entries.get(item.get("endpointId")),item,clock):
                reason="expired"
            else:
                break
        else:
            gaps.append(dict(period=period,endpointId=key,reason=reason,retry=True))
    matched=len(targets)-len(gaps)
    if unknown:
        gaps.append(dict(reason="range_unknown",retry=True))
    return dict(required=None if unknown else len(targets),matched=matched),gaps


def parameters(q):
    return {k:v for k,v in q.items() if k not in {"operationId","manifest","action"}}


def prepare(q,ctx):
    require(set(q)<=set("resource action scope mode maxChars storagePolicy fetchMode manifest operationId runId includeImages checkDetails".split()))
    require(type(q.get("maxChars",1)) is int and q.get("maxChars",1)>0)
    for flag in ("includeImages","checkDetails"):
        require(type(q.get(flag,False)) is bool)
    check_scope(q["scope"])
    s,candidates=resolve(q["scope"],ctx)
    mode=q.get("fetchMode","auto")
    if "latestDisclosed" in s:
        # 财季清单由公司研究端确定。未明确前不选择正文或访问渠道。
        coverage,gaps=evaluate(q,s,[],[],ctx.clock())
        plan=dict(scope=s,candidates=candidates,coverage=coverage,gaps=gaps,endpoints=[],
                  requests=0,budget=None,fetchMode=mode,needed=False)
        return plan,[],[],digest([plan,parameters(q)])
    if "start" in s and "cutoff" in s:
        s=dict(s,end=min(instant(s["end"]),instant(s["cutoff"])))
    filters={k:s[k] for k in ("entityId","category","authority","sourceId") if k in s}
    for field,name in (("sourceIds","sourceId"),("endpointIds","id")):
        if field in s:
            filters[name]=s[field]
    entries,rev=endpoints(filters,ctx)
    local=read(dict(resource="collection",action="query",scope=s,
                    mode="full" if q.get("mode")=="full" else "brief",maxChars=q.get("maxChars",20000)),ctx)
    require(rev==local["revision"],"stale_preview")
    items=[] if candidates else [d for d in local["items"] if relevant(s,d)]
    coverage,gaps=evaluate(q,s,items,entries,ctx.clock())
    choices=[]
    for d in entries:
        if candidates or s.get("documentType") and d.get("documentType")!=s["documentType"]:
            continue
        if s.get("documentId") and d.get("documentId")!=s["documentId"]:
            continue
        if "periods" in s and d.get("period") and d["period"] not in s["periods"]:
            continue
        try:
            src=read(dict(resource="source",action="get",id=d["sourceId"]),ctx)
            reason=deny(q,ctx,d,src)
        except Rejected:
            src={}
            reason="source_unavailable"
        if reason=="disabled" and "endpointIds" not in s:
            continue
        choices.append(dict(d,sourceRevision=src.get("revision"),reason=reason,save=policy(q,ctx,d),
                            securityProfile=security_profile(d,src)))
    if candidates or local["restricted"]:
        for gap in gaps:
            gap["reason"]="identity_unresolved" if candidates else "restricted"
    if q.get("includeImages"):
        require(choices and all(d["format"]=="trader_archives" for d in choices))
        require(mode!="local_only")
        if mode=="auto" and not gaps:
            gaps.append(dict(reason="images_requested",retry=True))
    historical="asOf" in s and instant(s["asOf"])<=instant(ctx.clock())
    empty="start" in s and instant(s["start"])>=instant(s["end"])
    needed=mode!="local_only" and not historical and not empty and (mode=="refresh" or bool(gaps))
    routes=[{k:d[k] for k in ("id","revision","sourceRevision","reason","save","access","securityProfile")} for d in choices]
    plan=dict(scope=s,candidates=candidates,coverage=coverage,gaps=gaps,endpoints=routes,revision=rev,
              requests=sum(3 if d["method"]=="sec" else int(d["method"]!="local")
                           for d in choices if not d["reason"]) if needed else 0,
              budget=ctx.budget,fetchMode=mode,needed=needed)
    return plan,items,choices,digest([parameters(q),plan])
