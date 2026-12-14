"""已切换资料库的旧入口适配。"""
import json
import re
from uuid import uuid4
from .contracts import AccessContext, digest, instant, require, Rejected
from .storage import current, database
from .versions import evidence
from .sync import plan_page
from . import execute
from .events import event_get


def selected(root):
    return any((root/"data"/name).exists() or (root/"data"/name).is_symlink()
               for name in ("research.switching","research.active","research.sqlite"))


def social_event(root,key,version,as_of=None):
    with database(root) as db:
        event=event_get(db,key,version,instant(as_of) if as_of else None)
        return dict(event,evidenceIds=[x.removeprefix("x:") for x in event["evidenceIds"]])


def resolve_link(root,directory,key):
    with database(root) as db:
        source=db.execute("SELECT source FROM bindings WHERE directory=?",(directory,)).fetchone()
        row=current(db,"content","x:"+key)
        entry=evidence(db,row)
        require(source and source[0]==row["source"],"identity_conflict")
        return dict(id=key,version=row["version"],digest=entry["digest"],historicalVersionVerified=False)


def old_sync(root,opts,transport=None,*,authorization=None):
    if opts.get("write"):
        require(authorization and authorization.root==root,"approval_required")
        authorization.check(opts,"legacy.sync")
    mode=opts.get("mode","all")
    require(mode in {"user", "ids", "all", "recent", "timeline", "counts"})
    if "directory" in opts:
        require(re.fullmatch(r"[a-z0-9_一-鿿-]{1,64}",opts["directory"]))
    handle=opts["handle"].lower()
    require(re.fullmatch("[a-z0-9_]{1,15}",handle))
    write=opts.get("write") is True
    result=dict(handle=handle,mode=mode,requests=0,posts=[],gaps=0,issues=[])
    pages=int(opts.get("pages",1))
    require(pages>=1)
    if mode!="user":
        start,end=instant(opts["from"]),instant(opts["to"])
        require(start<end)
    ids=list(dict.fromkeys(opts.get("ids","").split(","))) if mode=="ids" else []
    require(all(re.fullmatch("[0-9]{1,20}",i) for i in ids))

    def fetch(scope,price):
        require(write and opts.get("job") and opts.get("usd") and opts.get("limit"),"approval_required")
        context=AccessContext(root,transport=transport)
        q=dict(resource="sync",scope=scope,data=dict(job=opts["job"],price=price,
               caps=dict(usd=opts["usd"],posts=int(opts["limit"]))))
        info=execute(dict(q,action="preview"),context=context)
        if "error" in info:
            raise Rejected(info["error"]["code"])
        command=dict(q,action="commit",operationId=uuid4().hex,manifest=info["manifest"])
        grant=AccessContext(root,"sync.commit",digest(command),transport=transport)
        response=execute(command,context=grant)
        if "error" in response:
            raise Rejected(response["error"]["code"])
        result["requests"]+=response["requests"]
        if "reserved" in response:
            result["reserved"]=response["reserved"]
        return response

    with database(root) as db:
        saved=db.execute("""SELECT b.external,b.directory FROM aliases a JOIN bindings b USING(source)
                    WHERE a.alias=? AND a.platform='x'""",(handle,)).fetchone()
    if not saved or mode=="user":
        req=dict(mode="user",handle=handle)
        if saved:
            req["author"]=saved["external"]
        if opts.get("directory"):
            req["directory"]=opts["directory"]
        author=fetch(req,"0.010")["author"]
    else:
        author=saved["external"]
    with database(root) as db:
        directory,source=db.execute("SELECT directory,source FROM bindings WHERE platform='x' AND external=?",
                                    (author,)).fetchone()
    require(not opts.get("directory") or directory==opts["directory"],"identity_conflict")
    result.update(author=author,directory=directory)
    if mode=="user":
        return dict(result,phase="complete")
    scope=dict(mode=mode,author=author,handle=handle,start=start,end=end)
    if mode=="counts":
        info=fetch(scope,"0.010")
        return dict(result,count=info["count"],partial=info["phase"]=="partial",phase=info["phase"])
    if ids and write:
        for key in ids:
            with database(root) as db:
                row=current(db,"content","x:"+key)
                if row:
                    try:
                        evidence(db,row)
                        continue
                    except Rejected as exc:
                        if str(exc)!="missing_evidence":
                            continue
            fetch(dict(scope,id=key),"0.005")
    elif write:
        for _ in range(pages):
            if not fetch(scope,"0.050")["requests"]:
                break
    with database(root) as db:
        sql="""SELECT DISTINCT v.id FROM versions v WHERE v.kind='content' AND v.source=? AND v.until IS NULL
                AND v.published>=? AND v.published<? """
        args=[source,start,end]
        if ids:
            sql+="AND v.id IN ("+",".join("?"*len(ids))+")"
            args.extend(["x:"+i for i in ids])
        else:
            sql+="""AND EXISTS(SELECT 1 FROM members m JOIN windows w USING(scope)
                       WHERE m.id=v.id AND w.mode=? AND w.author=?)"""
            args.extend([mode,author])
            result["incomplete"]=bool(plan_page(db,scope))
            issues=db.execute("""SELECT g.id,g.reason,g.amount FROM gaps g JOIN windows w USING(scope)
                        WHERE w.author=? AND w.mode=? AND w.start<? AND w.stop>?""",(author,mode,end,start))
            result["issues"]=[dict(x) for x in issues]
            result["gaps"]=sum(i["amount"] for i in result["issues"])
        for key, in db.execute(sql+" ORDER BY v.published,v.id",args):
            row=current(db,"content",key)
            try:
                entry=evidence(db,row)
            except Rejected:
                result["gaps"]+=1
                continue
            item=dict(id=key[2:],at=json.loads(row["payload"])["published"],digest=entry["digest"])
            if opts.get("text"):
                item["text"]=row["body"]
            result["posts"].append(item)
    if ids:
        result["gaps"]=len(ids)-len(result["posts"])
    partial=bool(result["gaps"] or result.get("incomplete"))
    return dict(result,partial=partial,phase="partial" if partial else "complete")
