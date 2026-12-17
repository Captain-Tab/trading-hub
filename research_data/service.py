import json
import sqlite3
from .contracts import READ, Rejected, require, encode, instant
from .storage import database, current, previous, advance, revision, remember
from .sources import manage, list_objects, describe, private_identity, private_relation
from .versions import evidence, ingest, resolve, impact, purge, clean_files, active
from .events import append, event_get
from .safety import verify


def inspect_row(db,row):
    require(row and not row["hidden"] and not row["restricted"],"not_found")
    result=dict(json.loads(row["payload"]),id=row["id"],version=row["version"],revision=row["revision"])
    if row["kind"]=="relation":
        require(not private_relation(db, result),"not_found")
    if row["kind"]=="entity":
        require(not private_identity(result),"not_found")
    if row["kind"] in {"content","annotation"}:
        entry=evidence(db,row)
        result.update(text=row["body"],acquisitionId=entry["id"])
    return result


def read(db,q,root):
    kind,key=q["resource"],q.get("id")
    if kind=="trading_account":
        from .trading_accounts import lookup
        return lookup(db,q)
    if q["action"]=="preview":
        require(q["operation"]=="purge")
        plan=impact(db,kind,key,root)
        require(q.get("expectedRevision",plan["revision"])==plan["revision"],"revision_conflict")
        return plan
    if kind in {"content","annotation","timeline"}:
        from .query import query
        return query(db,q)
    if kind=="event":
        event=event_get(db,key,q["version"],instant(q["asOf"]) if "asOf" in q else None)
        if "cutoff" in q:
            require(instant(event["knownAt"])<instant(q["cutoff"]),"late_evidence")
        return event
    if q["action"]=="get":
        result=inspect_row(db,current(db,kind,key,q.get("version")))
        if kind=="source" and q.get("mode")!="brief":
            result["stats"]=describe(db,key)
        return result
    return list_objects(db,q)


def change(db,q,ctx):
    kind,action,key=q["resource"],q["action"],q.get("id")
    data=q.get("data",{})
    require(isinstance(data,dict))
    verify(encode(data).encode())
    at=ctx.clock()
    old=current(db,kind,key)
    if kind=="trading_account":
        from .trading_accounts import change_link
        return change_link(db,q,instant(at))
    if kind in ("entity","relation"):
        require(not private_identity(data) and not (old and private_identity(json.loads(old["payload"]))),"restricted")
    if kind=="relation" and old:
        require(not private_relation(db, json.loads(old["payload"])), "restricted")
    if kind=="source" and action=="create" and not data.get("sourceType"):
        from .storage import local
        directory=data.get("directory") or data["handle"].lower()
        require(not local(ctx.root,"study","account",directory).exists(),"identity_conflict")
    if action=="create":
        require(not old and key,"identity_conflict")
    elif action!="append":
        require(old and old["revision"]==q["expectedRevision"],"revision_conflict")
    if action=="purge":
        plan=impact(db,kind,key,ctx.root)
        require(plan["manifest"]==q["manifest"],"stale_preview")
    rev=advance(db)
    if action in ("remove","restore"):
        db.execute("UPDATE objects SET hidden=?,revision=? WHERE kind=? AND id=?",
                   (action=="remove",rev,kind,key))
        if action=="restore":
            inspect_row(db,current(db,kind,key))
        version=old["version"]
    elif action=="purge":
        purge(db,plan)
        version=None
    elif action=="resolve":
        version=resolve(db,old,q,at)
    elif kind=="event":
        version=append(db,data,at)
        key=data["id"]
    elif kind in ("content","annotation"):
        if old:
            require(not old["hidden"] and not old["restricted"] and not old["conflict"],"restricted")
        merged=(json.loads(old["payload"]) if old else {}) | data
        if old:
            evidence(db,old)
            merged.setdefault("summary" if kind=="annotation" else "text",old["body"])
        version,_=ingest(db,key,merged,at,kind=kind,edit=True,channel=data.get("channel","manual"))
    else:
        version=manage(db,q,old,at)
    db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(rev,kind,key,action,at))
    return {"phase":"complete","id":key,"version":version}


def dispatch(q,ctx):
    if q["resource"] == "import":
        from .imports import run
        return run(q,ctx)
    if q["resource"]=="sync":
        from .sync import run
        return run(q,ctx)
    if q["resource"] == "export":
        from .export import run
        return run(q,ctx)
    write=q["action"] not in READ
    try:
        with database(ctx.root,write) as db:
            if not write:
                result=read(db,q,ctx.root)
                if q.get("mode")=="stats" and "items" in result:
                    result.setdefault("count",len(result["items"]))
                    result["items"]=[]
                return {"phase":"complete",**result}
            saved=previous(db,q)
            if not saved:
                saved=remember(db,q,change(db,q,ctx))
        if q["action"]=="purge":
            try:
                with database(ctx.root,True) as db:
                    clean_files(db,ctx.root)
            except OSError:
                return dict(saved,phase="partial",gaps=["cleanup_pending"])
        return saved
    except sqlite3.IntegrityError:
        raise Rejected("identity_conflict")
