"""按版本、原获取记录与当前可见性复核覆盖。"""
import json
from .contracts import Rejected, instant, require, encode
from .storage import database, version, revision, current
from .storage.selection import version_clause
from .visibility import visible, render
from .versions import active


def indexed(db,scope,at):
    for row in db.execute("SELECT * FROM news_index ORDER BY endpoint,item"):
        info=json.loads(row["metadata"])
        if not active(db,"source",info["sourceId"]) or not active(db,"channel",info["channelId"]):
            continue
        if not active(db,"content",row["item"]):
            continue
        if scope.get("endpointIds") and row["endpoint"] not in scope["endpointIds"]:
            continue
        if "asOf" in scope and info["acquired"]>=instant(scope["asOf"]):
            continue
        yield dict(info,firstSeen=row["first_seen"],expires=row["expires"],
                   expired=bool(row["expires"] and row["expires"]<=instant(at)))


def window_covered(db,scope,route,endpoint,rev):
    return missing_windows(db,scope,route,endpoint,rev)==[]


def missing_windows(db,scope,route,endpoint,rev):
    """只用同一入口修订已结清的扫描区间证明覆盖，不看调用方筛选条件的写法。"""
    left,right=instant(scope["start"]),instant(scope["end"])
    if route["method"]=="x":
        unresolved=db.execute("""SELECT 1 FROM windows w WHERE author=? AND mode='all'
            AND start<? AND stop>? AND (cursor<>'' OR EXISTS
            (SELECT 1 FROM gaps g WHERE g.scope=w.scope AND g.amount>0)) LIMIT 1""",
            (route["locator"],right,left)).fetchone()
        if unresolved:
            return None
    latest={}
    for row in db.execute("""SELECT json_extract(status,'$.scope.start'),json_extract(status,'$.scope.end'),
               json_extract(status,'$.phase'),id FROM collection_steps
               WHERE endpoint=? AND revision=? ORDER BY rowid DESC""",(endpoint,rev)):
        if not row[0] or not row[1]:
            continue
        interval=instant(row[0]),instant(row[1])
        if interval[0]>=right or interval[1]<=left or interval in latest:
            continue
        if row[2]!="complete":
            return None
        if "asOf" in scope and not db.execute("""SELECT 1 FROM collection_state
                WHERE endpoint=? AND json_extract(progress,'$.step')=? AND checked<?""",
                (endpoint,row[3],instant(scope["asOf"]))).fetchone():
            continue
        latest[interval]=row[3]
    missing=[]
    for start,end in sorted(latest):
        if start>left:
            missing.append(dict(start=left,end=start))
        left=max(left,end)
    if left<right:
        missing.append(dict(start=left,end=right))
    return missing


def matches_material(scope,item):
    for field in ("category","authority","documentType","documentId"):
        if scope.get(field) and scope[field]!=item.get(field):
            return False
    return "periods" not in scope or item.get("period") in scope["periods"]


def relevant(s,d):
    if "entityId" in s and s["entityId"] not in d.get("entityIds",[]):
        return False
    if not matches_material(s,d):
        return False
    if any(k+"s" in s and d.get(k) not in s[k+"s"] for k in ("sourceId","endpointId")):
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


def coverage(db,q,ctx):
    scope=q["scope"]
    stats=q.get("mode")=="stats"
    # 统计仍需可见性与范围元数据，跳过摘要和正文。
    projection_options={"mode":"brief","maxChars":0} if stats else {
        "mode":q.get("mode","brief"),"maxChars":q.get("maxChars",20000)}
    snap=revision(db)
    where,args=version_clause("content",scope,snap)
    where.append("coalesce(c.category,json_extract(v.payload,'$.category'))=?")
    args.append(scope["category"])
    if "start" in scope:
        where.append("v.published>=? AND v.published<?")
        args.extend((instant(scope["start"]),instant(scope["end"])))
    sql="""SELECT DISTINCT v.id, v.version,c.acquisition,c.endpoint,c.revision,c.period,c.document_type
             FROM versions v LEFT JOIN acquisitions a ON a.kind=v.kind AND a.item=v.id AND a.version=v.version
             LEFT JOIN collection_evidence c ON c.acquisition=a.id WHERE """+" AND ".join(where)
    items=[]
    rejected=0
    windows={}
    for record in db.execute(sql,args):
        if scope.get("endpointIds") and record["endpoint"] not in scope["endpointIds"]:
            continue
        row=current(db,"content",record["id"],record["version"])
        if scope.get("sourceIds") and row["source"] not in scope["sourceIds"]:
            continue
        data=json.loads(row["payload"])
        route={}
        if record["endpoint"]:
            old=db.execute("""SELECT payload FROM versions WHERE kind='endpoint' AND id=?
                              AND since<=? ORDER BY since DESC LIMIT 1""",(record["endpoint"],record["revision"])).fetchone()
            route=json.loads(old[0]) if old else {}
            data.update(entityIds=route.get("entityIds",[]))
        if "entityId" in scope and scope["entityId"] not in data.get("entityIds",[]):
            continue
        # 以获取当时的入口修订为准，先排除无关材料，再读取原件。
        extra={k:data.get(k) for k in ("authority","period","documentType","locator","publishedRevision","category")}
        if record["endpoint"]:
            extra.update(period=record["period"],documentType=record["document_type"],
                         documentId=route.get("documentId"),category=route["category"],authority=route["authority"])
        if not matches_material(scope,extra):
            continue
        request={k:scope[k] for k in ("asOf","cutoff") if k in scope}
        if record["acquisition"]:
            request["acquisitionId"]=record["acquisition"]
        try:
            info,entry=visible(db,row,request,snap)
        except Rejected:
            rejected+=1
            continue
        if route:
            info.update(entityIds=[e for e in route["entityIds"] if active(db,"entity",e)])
        projection=render(row,info,entry,projection_options)
        key=projection.pop("id")
        if "start" in scope and route.get("method")=="x":
            window=(record["endpoint"],record["revision"])
            if window not in windows:
                windows[window]=window_covered(db,scope,route,*window)
            if not windows[window]:
                extra["incomplete"]=True
        elif "start" in scope and not record["endpoint"] and data.get("platform")=="x":
            # 未绑定采集入口的原帖只能证明单条可读，不能证明整段时间已查完。
            extra["incomplete"]=True
        items.append(dict(projection,**extra,contentId=key,endpointId=record["endpoint"],
                          item=key,entityId=scope.get("entityId"),endpointRevision=record["revision"],
                          storedAs="archive",available=info.get("available","full")))
    for key in scope.get("endpointIds",[]):
        if db.execute("""SELECT 1 FROM collection_evidence c JOIN acquisitions a ON a.id=c.acquisition
                         JOIN objects o ON o.kind='channel' AND o.id=a.channel
                         WHERE c.endpoint=? AND c.category=? AND (o.hidden OR o.restricted)""",
                      (key,scope["category"])).fetchone():
            rejected+=1
    items.extend(indexed(db,scope,ctx.clock()))
    # 同一窗口有未结页或受限项目时，已有命中不能证明扫描结束。
    progress={}
    for step in db.execute("""SELECT endpoint,status FROM collection_steps
        WHERE json_extract(status,'$.scope')=? ORDER BY rowid DESC""",(encode(scope),)):
        if step["endpoint"] not in progress:
            progress[step["endpoint"]]=json.loads(step["status"])["phase"]
    for item in items:
        if progress.get(item.get("endpointId"),"complete")!="complete":
            item["incomplete"]=True
    if stats:
        # 索引升级为归档后仍可能同时命中两者，沿用采集交付的去重口径。
        matches={}
        for item in items:
            if relevant(scope,item):
                key=(item.get("endpointId"),item["item"],item.get("period"))
                matches[key]=matches.get(key,False) or bool(item.get("incomplete"))
        return dict(phase="complete",revision=snap,items=[],restricted=rejected,
                    count=len(matches),incompleteCount=sum(matches.values()))
    return dict(phase="complete",revision=snap,items=items,restricted=rejected)


def run(q,ctx):
    if q["action"]!="query":
        from .ledger import dispatch
        return dispatch(q,ctx)
    require(set(q)<={"resource","action","scope","mode","maxChars"})
    require(q.get("mode","brief") in {"brief","full","stats"})
    with database(ctx.root) as db:
        require(version(db)==2,"upgrade_required")
        if q["resource"]=="news_index":
            items=list(indexed(db,q.get("scope",{}),ctx.clock()))
            return dict(phase="complete",count=len(items),items=items)
        return coverage(db,q,ctx)


def incremental_windows(ctx,scope,route,expected):
    with database(ctx.root) as db:
        require(revision(db)==expected,"stale_preview")
        return missing_windows(db,scope,route,route["id"],route["revision"])
