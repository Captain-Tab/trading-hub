"""不完整原件单独留存，验证通过的正文仍使用公共版本和撤销规则。"""
import json
import time
from .contracts import instant, require, digest, encode, Rejected
from .storage import revision, save, current, database, advance, remember, previous
from .storage.selection import selector
from .sources import x_source
from .versions import active, ingest, acquisition_key
from .visibility import visible
from .safety import DEFAULT_RULE, verify, verify_archived




def local_post(db,key,scope):
    item="x:"+key
    require(active(db,"content",item),"restricted")
    q=dict(resource="content",filters={},**{k:scope[k] for k in ("asOf","cutoff") if k in scope})
    sql,args=selector(q,revision(db),ids=[item])
    row=db.execute("SELECT * FROM ("+sql+") WHERE id=? ORDER BY since DESC",args+[item]).fetchone()
    if not row:
        return None
    try:
        data,entry=visible(db,row,q,revision(db))
    except Rejected as exc:
        if str(exc)=="late_evidence":
            return None
        raise
    source=row["source"]
    owner=current(db,"source",source)
    require(not owner or json.loads(owner["payload"]).get("enabled",True),"restricted")
    binding=db.execute("SELECT external FROM bindings WHERE platform='x' AND source=?",(source,)).fetchone()
    fields=[]
    for other in db.execute("""SELECT * FROM acquisitions WHERE kind='content' AND item=? AND version=?
                               ORDER BY acquired,id""",(item,row["version"])):
        if "asOf" in scope and other["acquired"]>=instant(scope["asOf"]):
            continue
        if not active(db,"channel",other["channel"]) or digest(other["raw"])!=other["digest"]:
            continue
        verify_archived(other,row["body"],row["body_hash"])
        fields.append(dict(source=other["channel"],rawHash=other["digest"],acquired=other["acquired"],
                           acquisitionId=other["id"],selected=entry["id"]==other["id"],
                           paths=["text","published","authorId"]))
    for obs in db.execute("""SELECT a.channel,a.digest,a.acquired,v.source,v.payload
                             FROM acquisitions a JOIN versions v
                             ON a.kind=v.kind AND a.item=v.id AND a.version=v.version
                             WHERE a.kind='observation' AND a.item=? ORDER BY a.acquired""",(item,)):
        if "asOf" in scope and obs["acquired"]>=instant(scope["asOf"]):
            continue
        if active(db,"channel",obs["channel"]) and obs["source"]==source:
            fields.append(dict(source=obs["channel"],rawHash=obs["digest"],
                               status=json.loads(obs["payload"])["quality"],
                               acquired=obs["acquired"],selected=False))
    return dict(postId=key,text=row["body"],quality="full",source=entry["channel"],
                post=data,url="https://x.com/i/status/"+key,authorId=binding[0] if binding else source,
                published=data.get("published",row["published"]),precision=data.get("precision","exact"),media=data.get("media",[]),errors=[],version=row["version"],
                acquisitionId=entry["id"],fields=fields,**{k:data.get(k) for k in ("parent","quote","articleId","handle")})


def keep_observation(db,key,channel,source,published,quality,raw,at):
    # 同一帖子沿用 observation 的清除级联，不产生可被全文检索的正文。
    identity=acquisition_key("observation",key,channel,raw)
    if db.execute("SELECT 1 FROM acquisitions WHERE id=?",(identity,)).fetchone():
        return
    verify(raw)
    version=save(db,"observation",key,dict(quality=quality),at,source=source,published=published)
    db.execute("""INSERT INTO acquisitions(id,kind,item,version,channel,locator,acquired,rev,rule,format,raw,digest)
                  VALUES(?,'observation',?,?,?,'',?,?,?,'json',?,?)""",
               (identity,key,version,channel,at,revision(db),DEFAULT_RULE,raw,digest(raw)))


def ingest_official(db,key,data,at,*,raw,batch=None,rule=DEFAULT_RULE):
    old=current(db,"content",key)
    if old and old["source"]==data["sourceId"] and json.loads(old["payload"]).get("precision")=="second":
        pub=instant(data["published"])
        official=db.execute("""SELECT raw FROM acquisitions WHERE item=? AND kind='content'
                              AND version=? AND channel='x-api'""",(key,old["version"])).fetchone()
        if official:
            prior=json.loads(official[0])
            stamp=prior.get("post",{}).get("created_at") or prior.get("created_at")
            require(stamp and instant(stamp)==pub,"identity_conflict")
        if old["published"][:19]!=pub[:19]:
            keep_observation(db,key,"x-api",old["source"],pub,"time_mismatch",raw,at)
            return old["version"],"time_mismatch"
        # 不改首版时间，官方精度由带获取时间的独立原件提供。
        data=dict(data,published=old["published"])
    return ingest(db,key,data,at,raw=raw,channel="x-api",batch=batch,rule=rule)


def store_one(db,v,at):
    channel=v["source"]
    key="x:"+v["postId"]
    require(active(db,"content",key) and active(db,"channel",channel),"restricted")
    raw=encode(v["post"]).encode()
    source=x_source(db,v["authorId"]) if v["authorId"] else None
    require(not source or active(db,"source",source),"restricted")
    old=current(db,"content",key)
    quality=v.get("observedStatus",v["quality"])
    if not source:
        quality="unverified"
    elif old and (old["source"]!=source or old["published"][:19]!=v["published"][:19]):
        quality="identity_mismatch"
    if quality=="full":
        data={k:v[k] for k in ("text","articleId","parent","quote","precision","handle")}
        data.update(platform="x",published=v["published"],sourceId=source,
                    url="https://x.com/i/status/"+v["postId"],
                    verification="official" if channel=="x-api" else "public")
        if channel=="x-api":
            _,status=ingest_official(db,key,data,at,raw=raw)
        else:
            if old:
                data["published"]=old["published"]
            _,status=ingest(db,key,data,at,raw=raw,channel=channel)
        if status=="conflict" or old and old["conflict"]:
            quality="conflict"
    else:
        keep_observation(db,key,channel,source,v["published"],quality,raw,at)
        if old and quality=="conflict":
            db.execute("UPDATE objects SET conflict=1,revision=? WHERE kind='content' AND id=?",
                       (revision(db),key))
    return quality


def archive(ctx,q,rows,rev,answer):
    ctx.check(q,"collection.commit")
    require(ctx.allows(q,"save"),"approval_required")
    at=instant(ctx.clock())
    with database(ctx.root,True) as db:
        require(revision(db)==rev,"stale_preview")
        require(not previous(db,q),"operation_conflict")
        advance(db)
        rejected=set()
        for v in rows:
            status=store_one(db,v,at)
            if status in ("conflict","identity_mismatch"):
                rejected.add(v["postId"])
                answer["gaps"].append(status)
        for item in answer["items"]:
            if item["postId"] in rejected:
                item.update(text=None,quality="conflict")
                answer["phase"]="partial"
            elif item["quality"]=="full":
                saved=local_post(db,item["postId"],q["scope"])
                require(saved and saved["text"]==item["text"],"missing_evidence")
                item.update(version=saved["version"],acquisitionId=saved["acquisitionId"])
        attempt=answer.get("cost",{}).get("attemptId")
        if attempt and answer["phase"]!="unknown":
            status="not_committed" if answer["cost"].get("sent") is False else "committed"
            db.execute("UPDATE attempts SET status=? WHERE id=? AND status='reserved'",(status,attempt))
        receipt=remember(db,q,dict(phase=answer["phase"],cost=answer.get("cost"),xRead=True,
                                  gaps=answer["gaps"],requests=answer["requests"]))
    answer.update(operationId=receipt["operationId"],revision=receipt["revision"])
    return answer


def preview_post(ctx,q,key):
    save=q.get("storagePolicy")=="archive"
    if save:
        require(ctx.allows(q,"save"),"approval_required")
    with database(ctx.root) as db:
        if save:
            if q["action"]=="commit" and q.get("operationId"):
                ctx.check(q,"collection.commit")
                prior=previous(db,q)
                if prior:
                    return None,revision(db),dict(prior,requests=0,replayed=True,items=[])
        return local_post(db,key,q["scope"]) if key else None,revision(db),None


def check_post(ctx,v):
    from .sync import check_source
    with database(ctx.root) as db:
        require(active(db,"content","x:"+v["postId"]) and active(db,"channel",v["source"]),"restricted")
        if v["authorId"]:
            check_source(db,v["authorId"])


def reserve_post(ctx,q,key,rev,deadline):
    from .sync import reserve
    ctx.check(q,"collection.commit")
    require(ctx.allows(q,"save") and ctx.allows(q,"paid"),"approval_required")
    attempt="x-read:"+digest(q["operationId"])
    budget=ctx.budget
    require(budget["postId"]==key,"approval_required")
    with database(ctx.root,True) as db:
        require(revision(db)==rev,"stale_preview")
        pending=db.execute("""SELECT id FROM attempts WHERE (scope=? OR job=?)
                              AND status IN ('unknown','reserved')""",("read:"+key,budget["job"])).fetchone()
        if pending:
            return pending[0],None,rev
        total=reserve(db,budget["job"],attempt,"read:"+key,budget["caps"],budget["price"],1,deadline=deadline)
        require(time.monotonic()<deadline,"limit")
        return attempt,total,revision(db)


def mark_unknown(ctx,q,attempt):
    ctx.check(q,"collection.commit")
    require(ctx.allows(q,"save") and attempt=="x-read:"+digest(q["operationId"]),"approval_required")
    with database(ctx.root,True) as db:
        db.execute("UPDATE attempts SET status='unknown' WHERE id=? AND status='reserved'",(attempt,))


def local_matches(ctx,scope,term):
    from .query import query
    filters={k:scope[k] for k in ("start","end") if k in scope}
    filters.update(platform="x",text=term)
    request=dict(resource="content",action="query",mode="brief",limit=50,filters=filters,
                 **{k:scope[k] for k in ("asOf","cutoff") if k in scope})
    with database(ctx.root) as db:
        result=query(db,request)
        return [local_post(db,r["id"][2:],scope) for r in result["items"] if r["id"].startswith("x:")]


def cached_candidate(ctx,key,scope):
    with database(ctx.root) as db:
        return local_post(db,key,scope)


def local_thread(ctx,item,scope):
    """只沿本地核实过的父子关系复查，逐条重新检查时间与可见性。"""
    with database(ctx.root) as db:
        rows={item["postId"]:item}
        pending=[item]
        while pending and len(rows)<100:
            node=pending.pop()
            ids=[node["parent"]] if node.get("parent") else []
            ids.extend(r[0][2:] for r in db.execute("""SELECT DISTINCT id FROM versions
                       WHERE kind='content' AND platform='x' AND json_extract(payload,'$.parent')=?
                       ORDER BY id LIMIT 100""",(node["postId"],)))
            for key in ids:
                if key in rows or len(rows)>=100:
                    continue
                try:
                    v=local_post(db,key,scope)
                except Rejected:
                    continue
                if v and (node.get("parent")==key or v.get("parent")==node["postId"]):
                    rows[key]=v
                    pending.append(v)
        return list(rows.values())
