"""只在显式 commit 中访问入口，任务收据与临时交付分离。"""
from research_data.contracts import require, Rejected, instant
from .planner import prepare, evaluate, relevant, deny
from .registry import read


def project(items,q):
    if q.get("mode")=="stats":
        return []
    out={}
    for item in items:
        clean={k:v for k,v in item.items() if k not in {"raw","text","attachments","payload"}}
        body=item.get("text","") if q.get("mode")=="full" else ""
        text=body[:q.get("maxChars",20000)]
        if text:
            clean["text"]=text
        clean.update(readChars=len(text),truncated=item.get("truncated",False) or len(body)>len(text),
                     delivered=item["available"] if text else "brief",replayable=item["storedAs"]=="archive")
        out[(item.get("endpointId"),item.get("item") or item.get("contentId"),item.get("period"))]=clean
    return list(out.values())


def check_route(q,ctx,d):
    current=read(dict(resource="endpoint",action="get",id=d["id"]),ctx)
    src=read(dict(resource="source",action="get",id=d["sourceId"]),ctx)
    require((current["revision"],src["revision"])==(d["revision"],d["sourceRevision"]),"stale_preview")
    require(not deny(q,ctx,current,src),"approval_required")


def fetch(q,ctx,d,s,stats):
    from .adapters import acquire
    return acquire(q,ctx,d,s,stats)


def collect(q,ctx):
    action=q["action"]
    if action=="get":
        from .receipts import lookup
        return lookup(q,ctx)
    if action!="preview":
        require(q.get("operationId") and q.get("manifest"))
        require(("runId" in q)==(action=="resume"))
        if ctx.allows(q,"save") and q.get("fetchMode")!="local_only":
            from .receipts import replay
            prior=replay(q,ctx)
            if prior:
                return prior
    plan,items,routes,manifest=prepare(q,ctx)
    if action=="preview":
        return dict(phase="preview",manifest=manifest,plan=plan)
    require(manifest==q["manifest"],"stale_preview")
    s=plan["scope"]
    failures=[]
    stats=dict(requests=0,cost=dict(actualUsd="0",reservedUsd="0"),counts={},checks=[])
    run=None
    unknown=False
    refreshed=set()
    if plan["needed"]:
        for d in routes:
            key=d["id"]
            _,pending=evaluate(q,s,items,routes,ctx.clock())
            if (plan["fetchMode"]=="auto" and not q.get("includeImages")) or action=="resume":
                if not pending:
                    break
                if not any(g.get("endpointId") in (None,key) and
                           (not d.get("period") or g.get("period") in (None,d["period"])) for g in pending):
                    continue
            if d["reason"]:
                failures.append(dict(endpointId=key,reason=d["reason"],retry=True))
                continue
            stats["counts"][key]=dict(created=0,duplicate=0)
            try:
                check_route(q,ctx,d)
                if d["save"]!="temporary":
                    from .receipts import start, persist
                    run=start(q,ctx,plan,d,run)
                if d["method"]=="x" or d["format"]=="trader_archives":
                    from .native import channel
                    batch,missing=channel(q,ctx,d,s,run,stats)
                else:
                    batch,missing=fetch(q,ctx,d,s,stats)
                    batch=[i for i in batch if relevant(s,i)]
                    check_route(q,ctx,d)
                    if d["save"]!="temporary":
                        batch,missing=persist(q,ctx,d,run,batch,missing,stats)
                # 原生同步和通用适配的结果按同一交付范围复核。
                batch=[i for i in batch if relevant(s,i)]
                if any(f.get("unresolved") for f in missing):
                    batch=[dict(i,incomplete=True) for i in batch]
                if batch:
                    refreshed.add(key)
                items.extend(batch)
                failures.extend(missing)
            except (Rejected,OSError,ValueError,KeyError,TypeError,IndexError,OverflowError) as exc:
                reason=str(exc) if isinstance(exc,Rejected) else "request_failed"
                failures.append(dict(endpointId=key,reason=reason,retry=True))
                if reason=="commit_unknown":
                    unknown=True
                    break
    coverage,gaps=evaluate(q,s,items,routes,ctx.clock())
    if plan["candidates"] or any(g["reason"]=="restricted" for g in plan["gaps"]) and not items:
        gaps=plan["gaps"]
    if plan["fetchMode"]=="refresh" and "latestDisclosed" not in s:
        for k in s.get("endpointIds",[] if refreshed else [None]):
            if k not in refreshed and not any(g.get("endpointId")==k for g in gaps):
                gaps.append(dict(endpointId=k,reason="refresh_incomplete",retry=True))
    if q.get("includeImages") and not gaps:
        if not plan["needed"] or failures:
            gaps.append(dict(reason="images_incomplete",retry=True))
    for failure in failures:
        if failure.get("unresolved") and any(g.get("reason")=="incomplete_batch"
                and g.get("endpointId")==failure.get("endpointId") for g in gaps):
            continue
        if failure.get("item") or failure.get("unresolved"):
            gaps.append(failure)
    blocked=not items and (plan["candidates"] or routes and all(d["reason"] for d in routes))
    phase="unknown" if unknown else "blocked" if blocked else "partial" if gaps else "complete"
    if not q.get("checkDetails"):
        stats["checks"]=[c for c in stats["checks"] if c["checkStatus"]!="PASS" or c.get("rawStatus")=="REVIEW"]
    result=dict(runId=run,operationId=q["operationId"] if run else None,coverage=coverage,
                items=project(items,q),failures=failures,gaps=gaps,**stats)
    answer=dict(phase=phase,result=result)
    if blocked:
        answer["reasons"]=failures or gaps
    if unknown:
        answer["operationId"]=q["operationId"]
    if run:
        from .receipts import finish
        return finish(q,ctx,answer)
    return answer
