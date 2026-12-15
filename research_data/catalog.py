"""目录修订、身份检查与原子批量提交。"""
import json
import re
from urllib.parse import urlsplit
from .contracts import CRUD, READ, digest, encode, instant, require
from .storage import database, current, version, revision, advance, save, previous, remember
from .safety import verify

FORMATS={"web":{"html","pdf"},"feed":{"rss","atom"},"sec":{"json"},"x":{"json"},
         "local":{"md","pdf","trader_archives"}}
CATEGORIES={"news","earnings","filing","report","post","industry","announcement","research"}
AUTHORITY={"official","regulator","media","account","third_party"}
ACCESS={"public","login","paid","local"}
PORTABLE=set("""sourceId entityIds name aliases purpose locator category authority method format access
storagePolicy retentionDays freshSeconds documentType period published publishedRevision cik accession
reportDate documentId channelId""".split())
PROOF={"verification","basis","verifiedAt"}
FILTERS={"sourceId","entityId","category","authority","method","access","enabled","text","verification","id"}
BRIEF=set("id sourceId name purpose category method enabled verification revision".split())


def available(db,kind,key):
    row=current(db,kind,key)
    require(row and not row["hidden"] and not row["restricted"],"missing_target")
    return dict(json.loads(row["payload"]),revision=row["revision"],id=key)


def identifier(value):
    require(isinstance(value,str) and re.fullmatch(r"[\w.:@-]{1,160}",value) and value not in {".",".."})
    return value


def normalize(db,data,at):
    require(isinstance(data,dict) and set(data)<=PORTABLE|PROOF|{"enabled"})
    verify(encode(data).encode())
    for k,v in data.items():
        if k in {"aliases","entityIds"}:
            require(isinstance(v,list) and all(isinstance(s,str) and s.strip() for s in v) and len(v)==len(set(v)))
        elif k in {"retentionDays","freshSeconds"}:
            require(type(v) is int and 0<v<=31536000 or k=="retentionDays" and v is None)
        elif k=="enabled":
            require(type(v) is bool)
        else:
            require(isinstance(v,str) and v.strip()==v and v)
    source=available(db,"source",identifier(data["sourceId"]))
    for entity in data["entityIds"]:
        available(db,"entity",identifier(entity))
    method,fmt,loc=data["method"],data["format"],data["locator"]
    require(data["name"] and data["purpose"] and fmt in FORMATS[method])
    require(data["authority"] in AUTHORITY and data["category"] in CATEGORIES and data["access"] in ACCESS)
    require((method=="local")==(data["access"]=="local"))
    if method=="local":
        identifier(loc)
    elif method=="x":
        require(source["platform"]=="x" and source["externalId"]==loc and data["access"]=="paid")
    elif method=="sec":
        require(re.fullmatch("[0-9]{10}",loc) and data["cik"]==loc)
        require(re.fullmatch(r"\d{10}-\d{2}-\d{6}",data["accession"]))
        require(re.fullmatch(r"[\w-]+\.html?",data["documentId"]))
        require(data["period"] and data["reportDate"] and data["documentType"])
    else:
        url=urlsplit(loc)
        require(url.scheme=="https" and url.hostname and url.port in (443,None) and url.username is None)
        require(not url.fragment and not url.query and not re.search(r"[\s\\]",loc))
    if "channelId" in data:
        identifier(data["channelId"])
    for field in ("published","publishedRevision"):
        if field in data:
            instant(data[field])
    policy="index" if data["category"]=="news" else "temporary"
    result={"enabled":True,"verification":"pending","aliases":[],"retentionDays":90,
            "storagePolicy":policy,"freshSeconds":3600,**data}
    require(result["storagePolicy"] in {"index","archive","temporary"})
    require(result["verification"] in {"pending","verified"})
    if result["verification"]=="verified":
        require(result["basis"] and instant(result["verifiedAt"])<=instant(at))
    return result


def change(db,q,ctx):
    key=identifier(q["id"])
    action=q["action"]
    row=current(db,"endpoint",key)
    if action=="create":
        require(not row,"identity_conflict")
    else:
        require(row and row["revision"]==q["expectedRevision"],"revision_conflict")
        require(bool(row["hidden"])==(action=="restore"),"restricted")
    at=ctx.clock()
    rev=advance(db)
    if action in {"remove","restore"}:
        db.execute("UPDATE objects SET hidden=?, revision=? WHERE kind='endpoint' AND id=?",
                   (action=="remove",rev,key))
        number=row["version"]
    else:
        old=json.loads(row["payload"]) if row else {}
        patch=q.get("data",{})
        require("enabled" not in patch)
        values=old|patch
        if row and any(old.get(k)!=values.get(k) for k in PORTABLE-{"name","aliases","freshSeconds","retentionDays"}):
            values={k:v for k,v in values.items() if k not in PROOF}
        if action in {"enable","disable"}:
            values["enabled"]=action=="enable"
        data=normalize(db,values,at)
        links=[(k,"entity") for k in data["entityIds"]]+[(data["sourceId"],"publisher")]
        number=save(db,"endpoint",key,data,at,links=links)
    db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(rev,"endpoint",key,action,at))
    return dict(phase="complete",version=number,id=key,revision=rev)


def matches(data,filters):
    for k,v in filters.items():
        options=v if isinstance(v,list) else [v]
        require(options and all(type(s) is bool if k=="enabled" else isinstance(s,str) and s for s in options))
        if k=="text":
            names=[data["name"],*data["aliases"]]
            if not {s.casefold() for s in names}.intersection(s.casefold() for s in options):
                return False
        elif k=="entityId":
            if not set(options).intersection(data["entityIds"]):
                return False
        elif data[k] not in options:
            return False
    return True


def query(db,q):
    filters=q.get("filters",{})
    require(isinstance(filters,dict) and set(filters)<=FILTERS)
    rev=revision(db)
    mode=q.get("mode","full" if "id" in q else "brief")
    rows=db.execute("""SELECT id,payload,revision,version FROM versions JOIN objects USING(kind,id)
        WHERE kind='endpoint' AND NOT hidden AND until IS NULL ORDER BY id""")
    items=[]
    for row in rows:
        if "id" in q and row["id"]!=q["id"]:
            continue
        data=dict(json.loads(row["payload"]),id=row["id"],revision=row["revision"],version=row["version"])
        if matches(data,filters):
            items.append(data)
    def token(pos):
        return str(pos)+"."+digest([rev,filters,mode,pos])
    start=int(q["cursor"].split(".")[0]) if "cursor" in q else 0
    require(0<=start<=len(items) and q.get("cursor",token(start))==token(start),"cursor_invalid")
    end=start+q.get("limit",50)
    page=[] if mode=="stats" else items[start:end]
    if mode=="brief":
        page=[{k:d[k] for k in BRIEF} for d in page]
    for d in page if mode=="full" else []:
        d["lastSuccess"]=db.execute("SELECT max(checked) FROM collection_state WHERE endpoint=?",(d["id"],)).fetchone()[0]
        d["collected"]=db.execute("SELECT count(DISTINCT acquisition) FROM collection_evidence WHERE endpoint=?",(d["id"],)).fetchone()[0]
        d["indexed"]=db.execute("SELECT count(*) FROM news_index WHERE endpoint=?",(d["id"],)).fetchone()[0]
        status=db.execute("SELECT status FROM collection_steps WHERE endpoint=? ORDER BY rowid DESC LIMIT 1",(d["id"],)).fetchone()
        d["unfinished"]=json.loads(status[0]).get("failures",[]) if status else []
    if "id" in q:
        require(page,"not_found")
        return dict(phase="complete",**page[0])
    return dict(phase="complete",items=page,revision=rev,count=len(items),
                enabled=sum(d["enabled"] for d in items),cursor=token(end) if end<len(items) and page else None)


def portable(row):
    return {k:v for k,v in row.items() if k in PORTABLE|{"id"}}


def batch(db,q,ctx):
    items=q["data"]
    require(isinstance(items,list) and items)
    seen=set()
    changes=[]
    counts=dict(duplicate=0,conflict=0,create=0,update=0)
    for entry in items:
        require(set(entry)<=PORTABLE|PROOF|{"id","enabled"})
        key=identifier(entry["id"])
        row=current(db,"endpoint",key)
        old=json.loads(row["payload"]) if row else {}
        patch={k:v for k,v in entry.items() if k in PORTABLE}
        if key in seen or row and (row["hidden"] or old["sourceId"]!=patch.get("sourceId")):
            kind="conflict"
        else:
            data=normalize(db,patch,ctx.clock())
            kind="create" if not row else "duplicate" if portable(data)==portable(old) else "update"
        counts[kind]+=1
        changes.append(dict(id=key,action=kind))
        seen.add(key)
    manifest=digest([items,revision(db),changes])
    if q["action"]=="preview":
        return dict(phase="preview",manifest=manifest,counts=counts,items=changes)
    require(manifest==q["manifest"],"stale_preview")
    require(not counts["conflict"],"identity_conflict")
    for entry,change_set in zip(items,changes):
        if change_set["action"]!="duplicate":
            row=current(db,"endpoint",entry["id"])
            change(db,dict(change_set,data={k:v for k,v in entry.items() if k in PORTABLE},
                           expectedRevision=row["revision"] if row else None),ctx)
    return dict(phase="complete",counts=counts)


def dispatch(q,ctx):
    r,a=q["resource"],q["action"]
    encode(q)
    if r in {"news_index","collection"}:
        from .collection import run
        return run(q,ctx)
    allowed={"resource","action"}
    if r=="catalog":
        require(a in {"preview","commit"})
        allowed|={"data"}
        if a=="commit":
            allowed.add("manifest")
    else:
        require(a in CRUD|{"enable","disable"})
        if a=="query":
            allowed|={"filters","limit","cursor","mode"}
        else:
            allowed.add("id")
            identifier(q["id"])
            if a in {"create","update"}:
                allowed.add("data")
            if a not in {"get","create"}:
                allowed.add("expectedRevision")
    write=a not in READ
    if write:
        allowed.add("operationId")
        ctx.check(q,r+"."+a)
        require(isinstance(q["operationId"],str) and q["operationId"].strip())
    require(set(q)<=allowed and q.get("mode","brief") in {"brief","full","stats"})
    for k in ("limit","expectedRevision"):
        require(type(q.get(k,1)) is int and q.get(k,1)>0)
    with database(ctx.root,write) as db:
        require(version(db)==2,"upgrade_required")
        if write:
            prior=previous(db,q)
            if prior:
                return prior
        if r=="catalog":
            answer=batch(db,q,ctx)
        else:
            answer=change(db,q,ctx) if write else query(db,q)
        return remember(db,q,answer) if write else answer
