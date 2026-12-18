"""以独立子操作键调用资料库原有的收费同步与本地导入。"""
from dataclasses import replace
from research_data.contracts import require, Rejected, digest
from .registry import read, submit, source_identity


def child(run,q,d):
    return "collect:"+digest([run,q["operationId"],d["id"],d["revision"]])


def command(ctx,d,s,q):
    scope={k:s[k] for k in ("start","end") if k in s}
    if d["method"]=="x":
        require("start" in scope and "end" in scope)
        if d.get("windows"):
            scope.update(d["windows"][0])
        source=source_identity(d["sourceId"],ctx)
        scope.update(author=source["externalId"],handle=source["handle"],mode="all")
        return dict(resource="sync",action="preview",scope=scope,data=ctx.budget)
    scope["includeImages"]=q.get("includeImages",False)
    scope.update(sourceId=d["sourceId"],channel=d.get("channelId","trader-archives"))
    return dict(resource="import",action="preview",scope=scope)


def channel(q,ctx,d,s,run,stats):
    from .receipts import results
    op=child(run,q,d)
    # 未结页沿用原游标，只有显式刷新或经预览裁剪的缺口才发起新扫描。
    refresh=q.get("fetchMode")=="refresh" or bool(d.get("windows")) or d["method"]!="x"
    host=replace(ctx,step=op,refresh=refresh and q["action"]!="resume")
    cmd=command(host,d,s,q)
    preview=read(cmd,host)
    if preview.get("pendingAttempt"):
        stats["cost"].update(actualUsd=None,reservedUsd=None,attemptId=preview["pendingAttempt"])
        raise Rejected("commit_unknown")
    if cmd["resource"]=="sync" and not preview["scope"]:
        if q["action"]!="resume" or not preview["gaps"]:
            raise Rejected("refresh_incomplete")
        # 扫描已到末页，受限记录仍是缺口。仅结算本地进度，不重发收费请求。
        submit(dict(cmd,action="commit",manifest=preview["manifest"],operationId=op),host)
        return results(ctx,op,stats,d,q)
    try:
        r=submit(dict(cmd,action="commit",manifest=preview["manifest"],operationId=op),host)
    except Rejected as exc:
        if str(exc)=="commit_unknown":
            stats["requests"]+=1
            stats["cost"].update(actualUsd=None,reservedUsd=None,attemptId=op)
        raise
    stats["requests"]+=r.get("requests",0)
    if cmd["resource"]=="sync":
        stats["cost"].update(actualUsd=None,reservedUsd=r["reserved"]["usd"],attemptId=op)
    stats["checks"].extend(dict(issue,endpointId=d["id"]) for issue in r.get("issues",[]))
    if r.get("deferredImages"):
        stats.setdefault("deferredImages",{})[d["id"]]=r["deferredImages"]
    batch,missing=results(ctx,op,stats,d,q)
    if len(d.get("windows",[]))>1:
        missing.append(dict(endpointId=d["id"],reason="remaining_windows",unresolved=True,retry=True))
    return batch,missing
