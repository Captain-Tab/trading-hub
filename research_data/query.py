import base64
import hmac
import json
from collections import Counter
from .contracts import digest, encode, instant, require, Rejected
from .storage import current, revision, has_search
from .sources import candidates, private_identity, private_relation, private_target
from .storage.selection import selector, values, version_clause
from .visibility import visible, render
from .versions import active


def token(db,q,values):
    secret=db.execute("SELECT generation FROM state").fetchone()[0].encode()
    request={k:v for k,v in q.items() if k!="cursor"}
    raw=encode([digest(request),values]).encode()
    return base64.urlsafe_b64encode(raw+hmac.digest(secret,raw,"sha256")).decode()


def position(db,q):
    if "cursor" not in q:
        return revision(db),None,None
    try:
        cursor=q["cursor"]
        values=json.loads(base64.urlsafe_b64decode(cursor)[:-32])[1]
        require(hmac.compare_digest(token(db,q,values),cursor),"cursor_invalid")
        return values
    except (ValueError,TypeError,IndexError):
        raise Rejected("cursor_invalid")


def targets(db,q,snap):
    f=q.get("filters",{})
    ids=set()
    if "entityId" in f:
        for label in values(f["entityId"]):
            options=[] if current(db,"entity",label) else candidates(db,label)
            require(len(options)<2,"ambiguous")
            key=options[0] if options else label
            if active(db,"entity",key) and not private_target(db, key):
                ids.add(key)
    if "entityType" in f:
        allowed={r[0] for r in db.execute("""SELECT id,payload FROM versions JOIN objects USING(kind,id)
                    WHERE kind='entity' AND until IS NULL AND NOT hidden""")
                    if not private_identity(json.loads(r[1])) and json.loads(r[1])["type"] in values(f["entityType"])}
        ids=ids & allowed if "entityId" in f else allowed
    if not ("entityId" in f or "entityType" in f):
        return None
    related=set(ids)
    conditions,args=version_clause("relation",q,snap)
    for row in db.execute("""SELECT v.payload FROM versions v JOIN objects USING(kind,id)
                 WHERE NOT hidden AND NOT restricted AND """+" AND ".join(conditions),args):
        d=json.loads(row["payload"])
        if d["to"] in ids and not private_relation(db, d) and (d["type"]=="mentions" or (f.get("expand")=="members" and d.get("verified"))):
            related.add(d["from"])
    return related


def matches(db,row,info,entry,q,snap,ids):
    f=q.get("filters",{})
    entities=set(info.get("entityIds",[]))
    if ids is not None and not (entities & ids or row["id"] in ids):
        return False
    if "channelId" in f and entry["channel"] not in values(f["channelId"]):
        return False
    if "tag" in f and not set(info.get("tags",[])).intersection(values(f["tag"])):
        return False
    if "verification" in f and info.get("verification") not in values(f["verification"]):
        return False
    predicates={k:values(f[k]) for k in ("stance","eventType") if k in f}
    if not predicates:
        return True
    if row["kind"]=="annotation":
        return all(info.get(k) in v for k,v in predicates.items())
    conditions,args=version_clause("annotation",q,snap)
    history={k:q[k] for k in ("asOf","cutoff") if k in q}
    for note in db.execute("""SELECT v.*,o.revision,o.hidden,o.restricted,o.conflict
           FROM links l JOIN versions v ON v.kind=l.kind AND v.id=l.owner AND v.version=l.version
           JOIN objects o ON o.kind=v.kind AND o.id=v.id WHERE l.target=? AND l.relation='reference'
           AND """+" AND ".join(conditions),[row["id"],*args]):
        try:
            meta,_=visible(db,note,history,snap)
        except Rejected:
            continue
        if ids is not None and not set(meta.get("entityIds",[])) & ids:
            continue
        if all(meta.get(k) in v for k,v in predicates.items()):
            return True
    return False


def pending_count(db,q,snap,ids):
    filters=q.get("filters",{})
    notes=dict(q,resource="annotation")
    if q["resource"]!="annotation":
        # 没有作者或时间依据的缺失引用不归到某位作者或窗口。
        if set(filters)-{"entityId","entityType","expand","stance","eventType"}:
            return 0
    sql,args=selector(notes,snap,fts=has_search(db),ids=ids)
    pending=set()
    for row in db.execute(sql,args):
        try:
            info,entry=visible(db,row,notes,snap)
            if matches(db,row,info,entry,notes,snap,ids):
                pending.update(info.get("references",[]))
        except Rejected:
            continue
    if not filters and q["resource"]!="annotation":
        conditions,args=version_clause("lead",q,snap)
        pending.update(r[0] for r in db.execute("""SELECT v.id FROM versions v JOIN objects USING(kind,id)
                       WHERE NOT hidden AND NOT restricted AND """+" AND ".join(conditions),args))
    lookup={k:q[k] for k in ("asOf","cutoff") if k in q}
    conditions,args=version_clause("content",lookup,snap)
    missing=0
    for key in pending:
        row=db.execute("""SELECT v.*,o.hidden,o.restricted,o.conflict FROM versions v JOIN objects o USING(kind,id)
                        WHERE v.id=? AND """+" AND ".join(conditions),[key,*args]).fetchone()
        try:
            visible(db,row,lookup,snap)
        except Rejected:
            missing+=1
    return missing


def query(db,q):
    snap,pub,last=position(db,q)
    if q["action"]=="get":
        if "version" not in q and ("asOf" in q or "cutoff" in q):
            sql,args=selector(q,snap)
            sql=sql.split(" ORDER BY v.published")[0]+" AND v.id=? ORDER BY v.since DESC LIMIT 1"
            row=db.execute(sql,[*args,q["id"]]).fetchone()
        else:
            row=current(db,q["resource"],q["id"],q.get("version"))
        data,entry=visible(db,row,q,snap)
        return dict(render(row,data,entry,q),phase="complete")
    ids=targets(db,q,snap)
    sql,args=selector(q,snap,(pub,last) if last else None,has_search(db),ids)
    stats=q.get("mode")=="stats"
    limit=q.get("limit",50)
    issues=Counter()
    out=[]
    after=None
    total=0
    for row in db.execute(sql,args):
        try:
            info,entry=visible(db,row,q,snap)
            if not matches(db,row,info,entry,q,snap,ids):
                continue
        except Rejected as exc:
            issues[str(exc)]+=1
            continue
        if not stats and len(out)==limit:
            # 游标沿用 SQL 排序键，展示时间可由同秒的官方原件细化。
            after=token(db,q,[snap,last_published,out[-1]["id"]])
            break
        total+=1
        if not stats:
            last_published=row["published"] or ""
            out.append(render(row,info,entry,q))
    filters=q.get("filters",{})
    windows=list(db.execute("SELECT * FROM windows"))
    if "sourceId" in filters:
        authors=set()
        for source in values(filters["sourceId"]):
            binding=db.execute("SELECT external FROM bindings WHERE platform='x' AND source=?",(source,)).fetchone()
            authors.add(binding[0] if binding else source)
        windows=[w for w in windows if w["author"] in authors]
    if "start" in filters:
        windows=[w for w in windows if w["stop"]>instant(filters["start"])]
    if "end" in filters:
        windows=[w for w in windows if w["start"]<instant(filters["end"])]
    incomplete=sum(bool(w["cursor"]) for w in windows)
    names={w["scope"] for w in windows}
    missing=sum(r["amount"] for r in db.execute("SELECT scope,sum(amount) AS amount FROM gaps GROUP BY scope")
                if r["scope"] in names or not filters)
    pending=pending_count(db,q,snap,ids)
    for reason,count in [("window_incomplete",incomplete),("omissions",missing),("pending",pending)]:
        if count:
            issues[reason]+=count
    return dict(phase="partial" if issues else "complete",count=total,items=out,hasMore=bool(after),nextCursor=after,
                searchMode=("indexed" if has_search(db) and all(len(t)>=3 for t in values(q["filters"]["text"]))
                            else "substring") if "text" in q.get("filters",{}) else None,
                coverage=dict(scope="local",complete=False,windows=len(windows),unfinished=incomplete),
                gaps=[dict(reason=k,count=v) for k,v in issues.items()])
