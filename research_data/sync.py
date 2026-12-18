"""按尝试预留，按查询页提交，远端请求不占写锁。"""
import json
import re
import subprocess
import time
from .contracts import ROOT, Rejected, digest, encode, instant, require, unique
from .storage import database, revision, advance, remember, previous, current
from .versions import active, evidence
from .x_observations import ingest_official
from .sources import x_source
from .safety import PrecheckRejected, issue

PAGE=10
BRIDGE=ROOT/"tools/x-post/research-bridge.mjs"


def bridge(action,*,deadline=None,**params):
    timeout=45
    if deadline is not None:
        timeout=min(timeout,deadline-time.monotonic())
        if timeout<=0:
            raise subprocess.TimeoutExpired("x-api",0)
        params["deadlineMs"]=int((time.time()+timeout)*1000)
    out=subprocess.run(["node",BRIDGE],input=encode(dict(action=action,**params)),
                       capture_output=True,text=True,timeout=timeout)
    require(out.returncode==0,"budget_exceeded" if action=="reserve" else "request_failed")
    return json.loads(out.stdout,object_pairs_hook=unique)


def reserve(db,job,attempt,scope,caps,price,posts,*,deadline=None):
    require(isinstance(job,str) and job and isinstance(price,str) and re.fullmatch(r"\d+(\.\d+)?",price)
            and price.strip("0."),"approval_required")
    require(not db.execute("SELECT 1 FROM attempts WHERE id=?",(attempt,)).fetchone(),"commit_unknown")
    row=db.execute("SELECT * FROM jobs WHERE job=?",(job,)).fetchone()
    prior=dict(row) if row else dict(usd="0",posts=0)
    total=bridge("reserve",deadline=deadline,previous=prior,caps=caps,price=price,posts=posts)
    rev=advance(db)
    db.execute("""INSERT INTO jobs VALUES(?,?,?,?) ON CONFLICT(job) DO UPDATE SET
                  usd=excluded.usd,posts=excluded.posts,rev=excluded.rev""",
               (job,total["usd"],total["posts"],rev))
    db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,'reserved')",(attempt,job,scope,price,posts))
    return total


def scope_key(s):
    return digest([s["author"],s["mode"],s["start"],s["end"],s.get("id")])


def check_source(db,author):
    from .adapters.x import valid_id
    require(valid_id(author))
    key=x_source(db,author)
    require(active(db,"source",key),"restricted")
    row=current(db,"source",key)
    if row:
        require(json.loads(row["payload"])["enabled"],"restricted")
    return row


def plan_page(db,scope,refresh=False):
    from .adapters.x import valid_id
    mode=scope["mode"]
    require(mode in ("all","recent","timeline","user","ids","counts"))
    require(re.fullmatch("[A-Za-z0-9_]{1,15}",scope["handle"]))
    if mode=="user":
        if "directory" in scope:
            require(re.fullmatch(r"[a-z0-9_一-鿿-]{1,64}",scope["directory"]))
        if "author" in scope:
            check_source(db,scope["author"])
        return scope
    author=scope["author"]
    source=check_source(db,author)
    if source:
        data=json.loads(source["payload"])
        require(data["enabled"] and data["handle"].lower()==scope["handle"].lower(),"restricted")
    left,right=instant(scope["start"]),instant(scope["end"])
    require(left<right)
    if mode=="ids":
        require(valid_id(scope["id"]))
        post="x:"+scope["id"]
        row=current(db,"content",post)
        require(active(db,"content",post) and (not row or not row["conflict"]),"restricted")
        return dict(scope,start=left,end=right)
    if refresh:
        exact=dict(scope,start=left,end=right)
        saved=db.execute("SELECT cursor FROM windows WHERE scope=?",(scope_key(exact),)).fetchone()
        if not saved or not saved["cursor"]:
            return exact
    for row in db.execute("""SELECT * FROM windows WHERE author=? AND mode=? AND start<? AND stop>?
                         ORDER BY start""",(author,mode,right,left)):
        if row["cursor"]:
            require(left<=row["start"] and right>=row["stop"],"window_mismatch")
        if row["start"]>left:
            right=row["start"]
            break
        if row["cursor"]:
            for obj in db.execute("SELECT id FROM members WHERE scope=?",(row["scope"],)):
                item=current(db,"content",obj[0])
                require(item,"missing_evidence")
                if not (item["conflict"] or item["restricted"]):
                    evidence(db,item)
            return dict(scope,start=row["start"],end=row["stop"],cursor=row["cursor"])
        left=max(left,row["stop"])
    return dict(scope,start=left,end=right) if left<right else None


def commit_page(db,scope,response,at,attempt,refresh=False,ctx=None):
    from .adapters.x import parse, valid_id
    from .sources import bind
    from .storage import save
    mode=scope["mode"]
    if mode=="counts":
        count=response["meta"]["total_tweet_count"]
        require(type(count) is int and count>=0 and not response.get("errors"),"invalid_page")
        from .query import query
        local=query(db,dict(resource="content",action="query",mode="stats",
                    filters=dict(platform="x",sourceId=x_source(db,scope["author"]),
                                 start=scope["start"],end=scope["end"])))
        partial=bool(response["meta"].get("next_token"))
        return dict(count=count,localCount=local["count"],phase="partial" if partial else "complete",
                    countComplete=not partial,gaps=["count_page_pending"] if partial else [])
    if mode=="user":
        user=response["data"]
        require(valid_id(user["id"]) and user["username"].lower()==scope["handle"].lower())
        author=user["id"]
        require(scope.get("author",author)==author,"identity_conflict")
        key=x_source(db,author)
        old=current(db,"source",key)
        require(active(db,"source",key),"restricted")
        data=json.loads(old["payload"]) if old else dict(platform="x",externalId=author,enabled=True)
        data["handle"]=user["username"]
        if scope.get("directory"):
            data["directory"]=scope["directory"]
        bind(db,key,data)
        if not old or json.loads(old["payload"])!=data:
            save(db,"source",key,data,at)
        return dict(author=author,phase="complete")
    records,issues,cursor=parse(scope,response)
    checks=[issue(key or digest([attempt,n]),Rejected(reason)) for n,(key,reason) in enumerate(issues)]
    name=scope_key(scope)
    old=db.execute("SELECT * FROM windows WHERE scope=?",(name,)).fetchone()
    history=json.loads(old["history"]) if old else []
    if refresh and old and not old["cursor"]:
        history=[]
    require(not old or old["cursor"]==scope.get("cursor",""),"stale_preview")
    require(not cursor or cursor not in history,"invalid_page")
    if mode!="ids":
        db.execute("""INSERT INTO windows VALUES(?,?,?,?,?,?,?)
                      ON CONFLICT(scope) DO UPDATE SET cursor=excluded.cursor,history=excluded.history""",
                   (name,scope["author"],mode,scope["start"],scope["end"],cursor,encode(history+[cursor])))
    source=x_source(db,scope["author"])
    from .ledger import native_profile
    rule,_=native_profile(db,ctx,source,"x")
    for key,data,raw in records:
        data=dict(data,sourceId=source)
        try:
            _,status=ingest_official(db,key,data,at,raw=raw,batch=attempt,rule=rule)
        except PrecheckRejected as exc:
            checks.append(issue(key,exc))
            issues.append((key,str(exc)))
            continue
        except Rejected as exc:
            if str(exc) in ("restricted","identity_conflict"):
                db.execute("""INSERT INTO objects(kind,id,revision,restricted) VALUES('content',?,?,1)
                              ON CONFLICT(kind,id) DO UPDATE SET restricted=1""",(key,revision(db)))
            checks.append(issue(key,exc))
            issues.append((key,str(exc)))
            continue
        if status=="time_mismatch":
            issues.append((key,status))
            continue
        if status=="conflict":
            issues.append((key,status))
        if getattr(ctx,"step",""):
            from .ledger import native_item
            native_item(db,ctx,key,raw,"x-api",status)
        if mode!="ids":
            db.execute("INSERT OR IGNORE INTO members VALUES(?,?)",(name,key))
        elif status!="conflict":
            args=(key,scope["author"],instant(data["published"]),instant(data["published"]))
            db.execute("""INSERT OR IGNORE INTO members SELECT g.scope,g.id FROM gaps g JOIN windows w USING(scope)
                        WHERE g.id=? AND w.author=? AND w.start<=? AND w.stop>? AND g.reason='UNVERIFIED'""",args)
            db.execute("""DELETE FROM gaps WHERE id=? AND reason='UNVERIFIED' AND scope IN
                         (SELECT scope FROM windows WHERE author=? AND start<=? AND stop>?)""",args)
    db.executemany("INSERT INTO gaps VALUES(?,?,?,1)",[(name,key,why) for key,why in issues])
    missing=db.execute("SELECT coalesce(sum(amount),0) FROM gaps WHERE scope=?",(name,)).fetchone()[0]
    result=dict(phase="partial" if missing or cursor else "complete",gaps=missing,cursor=cursor)
    if getattr(ctx,"step",""):
        result["issues"]=checks
    return result


def pending_key(page):
    if page["mode"]=="user":
        return encode(["user",page["handle"].lower()])
    return encode([scope_key(page),page.get("cursor")])


def unresolved(db,page,job):
    return db.execute("""SELECT id FROM attempts WHERE (scope=? OR job=?)
                      AND status IN ('reserved','unknown')""",(pending_key(page),job)).fetchone()


def reconcile(db,q):
    attempt=q["data"]["attemptId"]
    require(q["data"]["outcome"]=="not_committed" and q["data"].get("basis","").strip())
    changed=db.execute("""UPDATE attempts SET status='not_committed'
                          WHERE id=? AND status='unknown' AND job=?""",(attempt,q["data"]["job"]))
    require(changed.rowcount==1,"unknown_attempt")
    advance(db)
    return remember(db,q,dict(phase="complete",requests=0,attemptId=attempt))


def window_gaps(db,scope):
    if scope["mode"] not in {"all","recent","timeline"}:
        return 0
    return db.execute("""SELECT coalesce(sum(g.amount),0) FROM windows w JOIN gaps g USING(scope)
                       WHERE w.author=? AND w.mode=? AND w.start<? AND w.stop>?""",
                      (scope["author"],scope["mode"],instant(scope["end"]),instant(scope["start"]))).fetchone()[0]


def run(q,ctx):
    action=q["action"]
    write=action!="preview"
    if write:
        ctx.check(q,"sync."+action)
    cmd=dict(q,action="commit") if action=="resume" else q
    with database(ctx.root,write and action!="resume") as db:
        if write:
            prior=previous(db,cmd)
            if prior:
                return prior
            attempt=q["operationId"]
            if action=="reconcile":
                return reconcile(db,q)
            if db.execute("SELECT 1 FROM attempts WHERE id=?",(attempt,)).fetchone():
                raise Rejected("commit_unknown")
            require(action!="resume","unknown_attempt")
        scope=q["scope"]
        require(set(scope)<={"mode","author","handle","start","end","id","directory"})
        refresh=getattr(ctx,"refresh",False)
        page=plan_page(db,scope,refresh)
        options=q.get("data",{})
        manifest=digest([scope,page,options,revision(db)])
        if refresh:
            manifest=digest([manifest,"refresh"])
        pending=unresolved(db,page,options.get("job")) if page else None
        gaps=window_gaps(db,scope)
        if not write:
            return dict(phase="partial" if page or gaps else "complete",scope=page,manifest=manifest,gaps=gaps,
                        job=options.get("job"),caps=options.get("caps"),
                        revision=revision(db),requests=0,price=options.get("price"),
                        pendingAttempt=pending["id"] if pending else None)
        require(not pending,"commit_unknown")
        require(manifest==q["manifest"],"stale_preview")
        if not page:
            result=dict(phase="partial" if gaps else "complete",gaps=gaps,requests=0)
            if getattr(ctx,"step",""):
                from .ledger import native_finish
                native_finish(db,ctx,result)
            return remember(db,cmd,result)
        count={"ids":1,"user":0,"counts":0}.get(page["mode"],PAGE)
        require(type(options["caps"]["posts"]) is int and isinstance(options["caps"]["usd"],str))
        if not ctx.transport and page["mode"]!="user":
            require(check_source(db,page["author"]),"unknown_author")
        total=reserve(db,options["job"],attempt,pending_key(page),options["caps"],options["price"],count)
    try:
        response=ctx.transport(page) if ctx.transport else bridge("fetch",scope=page)
    except (OSError,subprocess.TimeoutExpired,Rejected,ValueError):
        with database(ctx.root,True) as db:
            db.execute("UPDATE attempts SET status='unknown' WHERE id=? AND status='reserved'",(attempt,))
        raise Rejected("commit_unknown")
    try:
        with database(ctx.root,True) as db:
            require(page==plan_page(db,scope,refresh),"stale_preview")
            advance(db)
            result=commit_page(db,page,response,ctx.clock(),attempt,refresh,ctx)
            if page["mode"] in {"all","recent","timeline"}:
                result["scannedWindow"]={k:page[k] for k in ("start","end")}
                result["gaps"]=window_gaps(db,scope)
                if result["gaps"] or plan_page(db,scope):
                    result["phase"]="partial"
            db.execute("UPDATE attempts SET status='committed' WHERE id=?",(attempt,))
            if getattr(ctx,"step",""):
                from .ledger import native_finish
                native_finish(db,ctx,result)
            return remember(db,cmd,dict(result,reserved=total,requests=1))
    except (ValueError,KeyError,TypeError,AttributeError,IndexError):
        with database(ctx.root,True) as db:
            db.execute("UPDATE attempts SET status='not_committed' WHERE id=? AND status='reserved'",(attempt,))
        raise
