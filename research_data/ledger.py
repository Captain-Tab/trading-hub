"""任务、原生子操作和证据映射共用资料事务。"""
import base64
import json
from datetime import datetime,timedelta
from .contracts import encode, digest, instant, require, Rejected
from .storage import current, database, version, advance, revision, previous, remember
from .catalog import available
from .versions import ingest, active, evidence, acquisition_key
from .imports import batch_transaction, store_file
from .safety import verify, security_profile, DEFAULT_RULE

INDEX=set("""item sourceId entityIds entityId endpointId endpointRevision period documentId documentType
category authority channelId format locator title published publishedRevision acquired sha256 itemDigest""".split())


def safe(row):
    return {k:v for k,v in row.items() if k in INDEX|{"available","storedAs","contentId","version","acquisitionId"}}


def check(db,step):
    row=db.execute("SELECT * FROM collection_steps WHERE id=?",(step,)).fetchone()
    require(row,"missing_target")
    state=json.loads(row["status"])
    endpoint=available(db,"endpoint",row["endpoint"])
    source=available(db,"source",endpoint["sourceId"])
    require(state["phase"]=="running" and row["revision"]==endpoint["revision"]
            and source["revision"]==state["sourceRevision"],"stale_preview")
    require(all(d.get("enabled") and d.get("verification")=="verified" for d in [source,endpoint]),"restricted")
    return row,endpoint,state


def native_profile(db,ctx,source_id,method):
    if not getattr(ctx,"step",""):
        return DEFAULT_RULE,None
    _,endpoint,_=check(db,ctx.step)
    require(endpoint["sourceId"]==source_id and endpoint["method"]==method,"identity_conflict")
    source=available(db,"source",source_id)
    return security_profile(endpoint,source),source.get("handle") or source.get("archiveHandle")


def recovered(db,state):
    if state["phase"]!="running":
        return state
    steps=[json.loads(r[0]) for r in db.execute(
        "SELECT status FROM collection_steps WHERE parent=?",(state["operationId"],))]
    if not steps or any(s["phase"]=="running" for s in steps):
        return state
    return dict(phase="partial",result=dict(runId=state["runId"],operationId=state["operationId"],
        items=[i for s in steps for i in s["items"]],gaps=[dict(reason="parent_pending")],
        checks=[c for s in steps for c in s.get("checks",[])],
        requests=0,failures=[e for s in steps for e in s["failures"]],cost=dict(actualUsd=None,reservedUsd=None)))


def start(db,q,ctx):
    run,op=q["runId"],q["operationId"]
    prior=db.execute("SELECT * FROM collection_runs WHERE id=?",(run,)).fetchone()
    record=dict(phase="running",runId=run,operationId=op,scope=q["scope"])
    if prior:
        state=json.loads(prior["state"])
        require(json.loads(prior["scope"])==q["scope"],"scope_changed")
        if q["resume"] and state.get("operationId")!=op and state["phase"]=="running":
            state=recovered(db,state)
            if state["phase"]=="partial":
                # 在同一事务固定旧键回执，避免迟到的父提交覆盖续办进度。
                db.execute("UPDATE operations SET result=? WHERE id=?",
                           (encode(state),state["result"]["operationId"]))
        require(state.get("operationId")==op and state["phase"]=="running" or
                state["phase"]=="partial" and state["result"]["operationId"]!=op and q["resume"],"operation_conflict")
    else:
        require(not q["resume"] and q["revision"]==revision(db),"stale_preview")
    rev=advance(db)
    db.execute("""INSERT INTO collection_runs VALUES(?,?,?,?) ON CONFLICT(id)
        DO UPDATE SET state=excluded.state,revision=excluded.revision""",(run,encode(q["scope"]),encode(record),rev))
    status=dict(phase="running",sourceRevision=q["sourceRevision"],policy=q["policy"],scope=q["scope"],
                items=[],failures=[],counts=dict(created=0,duplicate=0))
    db.execute("INSERT INTO collection_steps VALUES(?,?,?,?,?,?)",
               (q["step"],run,op,q["endpoint"],q["endpointRevision"],encode(status)))
    check(db,q["step"])
    return record


def progress(db,step,row,state,at):
    db.execute("UPDATE collection_steps SET status=? WHERE id=?",(encode(state),step))
    if state["phase"]=="complete":
        db.execute("INSERT OR REPLACE INTO collection_state VALUES(?,?,?,?)",
                   (row["endpoint"],digest(state["scope"]),instant(at),encode(dict(step=step))))


def associate(db,row,d,key,aid):
    db.execute("INSERT OR IGNORE INTO collection_evidence VALUES(?,?,?,?,?,?,?)",
               (aid,row["endpoint"],row["revision"],row["run"],d.get("period",""),d["category"],d.get("documentType","")))
    a=db.execute("SELECT * FROM acquisitions WHERE id=?",(aid,)).fetchone()
    v=current(db,"content",key,a["version"])
    require(v["source"]==d["sourceId"],"identity_conflict")
    evidence(db,v,acquisition=aid)
    info=json.loads(v["payload"])
    return dict(contentId=key,item=key,version=v["version"],acquisitionId=aid,storedAs="archive",
                endpointId=row["endpoint"],endpointRevision=row["revision"],sourceId=d["sourceId"],
                channelId=a["channel"],sha256=a["digest"],acquired=a["acquired"],published=v["published"] or None,
                format=a["format"],category=d["category"],authority=d["authority"],documentType=d.get("documentType",""),
                entityIds=d["entityIds"],period=d.get("period",""),available=info.get("available","full"),
                documentId=d.get("documentId"),publishedRevision=info.get("publishedRevision"))


def native_item(db,ctx,key,raw,channel,status,attachments=()):
    if not getattr(ctx,"step",""):
        return
    row,d,state=check(db,ctx.step)
    require(state["policy"]=="archive")
    if status=="conflict":
        state["failures"].append(dict(item=key,reason=status,unresolved=True))
    else:
        aid=acquisition_key("content",key,channel,raw,attachments)
        state["items"].append(associate(db,row,d,key,aid))
        state["counts"]["duplicate" if status=="duplicate" else "created"]+=1
    progress(db,ctx.step,row,state,ctx.clock())


def native_finish(db,ctx,result):
    if getattr(ctx,"step",""):
        row,d,state=check(db,ctx.step)
        if "scannedWindow" in result:
            state["scope"].update(result["scannedWindow"])
        state["phase"]=result["phase"]
        state["checks"]=result.get("issues",[])
        if result["phase"]!="complete":
            state["failures"].append(dict(endpointId=d["id"],reason="incomplete_batch",
                                          unresolved=True,retry=True,details=result.get("gaps"),
                                          hasNext=bool(result.get("cursor")),missingFiles=result.get("counts",{}).get("missingFiles",0)))
        progress(db,ctx.step,row,state,ctx.clock())


def index(db,d,i,at):
    key=(d["id"],i["item"])
    old=db.execute("SELECT * FROM news_index WHERE endpoint=? AND item=?",key).fetchone()
    days=d["retentionDays"]
    first=old["first_seen"] if old else instant(at)
    expiry=instant((datetime.fromisoformat(first)+timedelta(days=days)).isoformat().replace("+00:00","Z")) if days else None
    if old:
        known=json.loads(old["metadata"])
        if known["itemDigest"]==i["itemDigest"]:
            return known,"duplicate"
    metadata=dict({k:v for k,v in i.items() if k in INDEX},available="link",storedAs="index")
    db.execute("INSERT OR REPLACE INTO news_index VALUES(?,?,?,?,?)",(*key,encode(metadata),first,expiry))
    return metadata,"created"


def store(db,ctx,row,d,state,i,created):
    key=i["item"]
    require(active(db,"content",key) and active(db,"channel",i["channelId"]),"restricted")
    require(i["sourceId"]==d["sourceId"] and i["endpointId"]==d["id"] and i["entityIds"]==d["entityIds"]
            and i["category"]==d["category"] and i["endpointRevision"]==row["revision"],"identity_conflict")
    require(i["available"] in {"link","full","summary"})
    verify(encode(safe(i)).encode())
    if state["policy"]=="index":
        return index(db,d,i,ctx.clock())
    require(state["policy"]=="archive" and i["available"]!="link","missing_body")
    raw=base64.b64decode(i["raw"],validate=True)
    require(digest(raw)==i["sha256"],"digest_mismatch")
    old=current(db,"content",key)
    edit=bool(old and old["body"]!=i["text"] and i.get("publishedRevision"))
    if edit:
        prior=json.loads(old["payload"])
        require(instant(i["publishedRevision"])>(prior.get("publishedRevision") or old["published"]),"identity_conflict")
    payload={k:v for k,v in i.items() if k in INDEX|{"text","available"} and v is not None}
    payload["attachments"]=[]
    for file in i.get("attachments",[]):
        blob=base64.b64decode(file["raw"],validate=True)
        require(digest(blob)==file["digest"],"digest_mismatch")
        verify(blob,file["format"])
        meta={k:v for k,v in file.items() if k in {"digest","format","locator"}}
        store_file(db,ctx,meta,blob,created)
        payload["attachments"].append(meta)
    rule=security_profile(d,available(db,"source",d["sourceId"])) if i["format"]=="html" else DEFAULT_RULE
    _,status=ingest(db,key,payload,ctx.clock(),raw=raw,channel=i["channelId"],fmt=i["format"],
                    locator=i["locator"],batch=row["id"],edit=edit,rule=rule)
    if status=="conflict":
        return None,status
    aid=acquisition_key("content",key,i["channelId"],raw,payload["attachments"],revision(db) if edit else None)
    return associate(db,row,d,key,aid),status


def commit(db,q,ctx,created):
    row,d,state=check(db,q["step"])
    require(q["operationId"]==row["id"])
    state["failures"]=q["failures"]
    advance(db)
    for i in q["items"]:
        item,status=store(db,ctx,row,d,state,i,created)
        if item:
            state["items"].append(item)
            state["counts"]["duplicate" if status=="duplicate" else "created"]+=1
        else:
            state["failures"].append(dict(endpointId=d["id"],item=i["item"],reason=status,retry=False))
    state["phase"]="partial" if state["failures"] else "complete"
    progress(db,q["step"],row,state,ctx.clock())
    return state


def allowed(db,i):
    if not active(db,"source",i["sourceId"]) or not active(db,"channel",i["channelId"]):
        return False
    if i["storedAs"]=="index":
        return active(db,"content",i["item"])
    try:
        evidence(db,current(db,"content",i["contentId"],i["version"]),acquisition=i["acquisitionId"])
        return True
    except Rejected:
        return False


def lookup(db,q):
    if "step" in q:
        row=db.execute("SELECT status FROM collection_steps WHERE id=?",(q["step"],)).fetchone()
        require(row,"not_found")
        state=json.loads(row[0])
        state["items"]=[i for i in state["items"] if allowed(db,i)]
        return state
    if "operationId" in q:
        row=db.execute("SELECT result,fingerprint FROM operations WHERE id=?",(q["operationId"],)).fetchone()
        require(row,"not_found")
        if "fingerprint" in q:
            require(row["fingerprint"]==q["fingerprint"],"operation_conflict")
    else:
        row=db.execute("SELECT state FROM collection_runs WHERE id=?",(q["runId"],)).fetchone()
        require(row,"not_found")
    answer=json.loads(row[0])
    if answer.get("xRead") and "operationId" in q:
        return dict(answer,requests=0,replayed=True,items=[])
    require("runId" in answer or "runId" in answer.get("result",{}),"operation_conflict")
    answer=recovered(db,answer)
    if "result" in answer:
        data=answer["result"]
        kept=[i for i in data["items"] if allowed(db,i)]
        if len(kept)!=len(data["items"]):
            data.update(items=kept,coverage=dict(required=None,matched=0))
            data["gaps"].append(dict(reason="restricted"))
            if answer["phase"]=="complete":
                answer["phase"]="partial"
        data["requests"]=0
    return answer


def dispatch(q,ctx):
    require(q["resource"]=="collection")
    a=q["action"]
    if a=="get":
        with database(ctx.root) as db:
            require(version(db)==2,"upgrade_required")
            return lookup(db,q)
    require(a in {"start","commit","finish"})
    ctx.check(q,"collection."+a)
    op=q["operationId"]
    require(isinstance(op,str) and op.strip())
    with batch_transaction(ctx.root) as (db,created):
        require(version(db)==2,"upgrade_required")
        if a=="commit":
            return previous(db,q) or remember(db,q,commit(db,q,ctx,created))
        recorded=db.execute("SELECT fingerprint,result FROM operations WHERE id=?",(op,)).fetchone()
        if recorded:
            require(recorded[0]==q["fingerprint"] and json.loads(recorded[1])["phase"]=="running","operation_conflict")
        if a=="start":
            if not recorded:
                require(not previous(db,q),"operation_conflict")
            status=start(db,q,ctx)
            if not recorded:
                db.execute("INSERT INTO operations VALUES(?,?,?)",(op,q["fingerprint"],encode(status)))
            return status
        require(recorded and json.loads(recorded[1])["runId"]==q["runId"],"operation_conflict")
        answer=q["answer"]
        require(answer["result"]["runId"]==q["runId"] and answer["result"]["operationId"]==op)
        for i in answer["result"]["items"]:
            require(set(i)<=INDEX|{"available","storedAs","contentId","version","acquisitionId"})
        db.execute("UPDATE operations SET result=? WHERE id=?",(encode(answer),op))
        db.execute("UPDATE collection_runs SET state=?,revision=? WHERE id=?",(encode(answer),advance(db),q["runId"]))
        return answer
