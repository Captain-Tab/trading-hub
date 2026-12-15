"""只有经宿主逐请求确认的操作才可建立任务并提交子批次。"""
from research_data.contracts import digest, require, Rejected
from .native import child
from .registry import read, submit
from .normalization import receipt
from .planner import relevant


def lookup(q,ctx):
    require(set(q)<={"resource","action","operationId","runId"})
    require(("operationId" in q)!=("runId" in q))
    return read(q,ctx)


def replay(q,ctx):
    try:
        return read(dict(resource="collection",action="get",operationId=q["operationId"],fingerprint=digest(q)),ctx)
    except Rejected as exc:
        if str(exc)!="not_found":
            raise


def start(q,ctx,plan,d,run):
    require(ctx.allows(q,"save"),"approval_required")
    run=run or q.get("runId") or "run:"+digest([q["operationId"],q["manifest"]])
    submit(dict(resource="collection",action="start",operationId=q["operationId"],runId=run,
                step=child(run,q,d),scope=plan["scope"],resume=q["action"]=="resume",revision=plan["revision"],
                endpoint=d["id"],endpointRevision=d["revision"],sourceRevision=d["sourceRevision"],
                policy=d["save"],fingerprint=digest(q)),ctx)
    return run


def results(ctx,op,stats,d,q):
    r=read(dict(resource="collection",action="get",step=op),ctx)
    stats["counts"][d["id"]]=r["counts"]
    rows=[]
    for i in r["items"]:
        item=dict(i,entityId=q["scope"].get("entityId"))
        if q.get("mode")=="full" and i["storedAs"]=="archive":
            data=read(dict(resource="content",action="get",id=i["contentId"],version=i["version"],
                           acquisitionId=i["acquisitionId"],mode="full",maxChars=q.get("maxChars",20000)),ctx)
            item.update(text=data["text"],truncated=data["truncated"])
        rows.append(item)
    return rows,r["failures"]


def persist(q,ctx,d,run,batch,missing,stats):
    require(ctx.allows(q,"save"),"approval_required")
    op=child(run,q,d)
    submit(dict(resource="collection",action="commit",operationId=op,step=op,items=batch,failures=missing),ctx)
    rows,issues=results(ctx,op,stats,d,q)
    if d["save"]=="index":
        rows=[dict(i,storedAs="index") for i in batch]
    return rows,issues


def finish(q,ctx,answer):
    require(ctx.allows(q,"save"),"approval_required")
    submit(dict(resource="collection",action="finish",operationId=q["operationId"],
                runId=answer["result"]["runId"],fingerprint=digest(q),answer=receipt(answer)),ctx)
    return answer
