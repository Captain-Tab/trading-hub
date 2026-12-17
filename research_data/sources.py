"""独立管理发布者、获取渠道和研究对象。"""
import json
import re
from .contracts import require
from .storage import current, save


def x_source(db,author):
    binding=db.execute("SELECT source FROM bindings WHERE platform='x' AND external=?",(author,)).fetchone()
    if binding:
        return binding["source"]
    require(not current(db,"source",author),"identity_conflict")
    return author


def bind(db,key,data):
    platform = data["platform"]
    external = data["externalId"]
    require(isinstance(external,str) and external)
    if platform == "x":
        require(re.fullmatch("[0-9]{1,20}", external))
    existing = db.execute("SELECT * FROM bindings WHERE source=?", (key,)).fetchone()
    directory = data.get("directory") or data["handle"].lower()
    require(re.fullmatch(r"[a-z0-9_\-\u4e00-\u9fff]{1,64}",directory) and directory!=external)
    if existing:
        require((platform,external,directory)==(existing["platform"],existing["external"],existing["directory"]),
                "identity_conflict")
    else:
        db.execute("INSERT INTO bindings VALUES(?,?,?,?)",(platform,external,key,directory))
    data["directory"] = directory
    for alias in [data["handle"], *data.get("aliases",[])]:
        require(isinstance(alias,str) and alias.strip())
        db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?,?)",(alias,platform,key))
        require(db.execute("SELECT source FROM aliases WHERE alias=? AND platform=?",
                           (alias,platform)).fetchone()[0]==key,"identity_conflict")


def manage(db,q,old,at):
    kind,key,action = q["resource"],q["id"],q["action"]
    data = (json.loads(old["payload"]) if old else {}) | q.get("data",{})
    links = []
    if kind=="source":
        require(not set(q.get("data",{})).intersection({"enabled","deleted","hidden","restricted"}))
        if data.get("sourceType"):
            require(data["sourceType"] in {"company","regulator","publisher","organization"})
            require(isinstance(data["name"],str) and data["name"].strip())
            require(not set(data).intersection({"handle","platform","directory","externalId"}))
            require(not old or json.loads(old["payload"]).get("sourceType")==data["sourceType"],"identity_conflict")
            require(not key.isdecimal(),"identity_conflict")
            if "archiveHandle" in data:
                require(data["sourceType"]=="publisher" and re.fullmatch(r"[A-Za-z0-9_]{1,15}",data["archiveHandle"]))
                if old and json.loads(old["payload"]).get("archiveHandle")!=data["archiveHandle"]:
                    data["verification"]="pending"
        else:
            require(not old or not json.loads(old["payload"]).get("sourceType"),"identity_conflict")
            bind(db,key,data)
        if data.get("verification")=="verified":
            require(data.get("basis") and data.get("verifiedAt"))
            from .contracts import instant
            require(instant(data["verifiedAt"])<=instant(at))
        data.setdefault("enabled",True)
        if action in ("enable","disable"):
            data["enabled"] = action=="enable"
    if kind=="entity":
        require(data["type"] in ("account","company","industry","currency","product"))
        require(data["name"])
    if kind=="relation":
        for side in ["from","to"]:
            target = data[side]
            row = current(db,"entity",target) or current(db,"content",target)
            require(row and not row["hidden"] and not private_identity(json.loads(row["payload"])),"missing_target")
            links.append((target,side))
        require(data["type"] and data["basis"])
    return save(db,kind,key,data,at,links=links)


def private_identity(data):
    return data.get("type")=="trading_account" or "tradingEndpoint" in data


def private_target(db, key):
    if not isinstance(key, str) or not key.startswith("trader-"):
        return False
    row = current(db, "entity", key)
    return bool(row and private_identity(json.loads(row["payload"])))


def private_relation(db, data):
    return private_identity(data) or any(private_target(db, data.get(k)) for k in ("from", "to"))


def candidates(db,name):
    return [r["id"] for r in db.execute("""SELECT id,payload FROM versions JOIN objects USING(kind,id)
                 WHERE kind='entity' AND until IS NULL AND NOT hidden""")
            if not private_identity(json.loads(r["payload"])) and name.casefold() in names(json.loads(r["payload"]))]


def names(data):
    return {v.casefold() for v in [data["name"], *data.get("aliases",[])]}


def describe(db,key):
    from .versions import evidence
    from .contracts import Rejected
    counts={"readable":0,"acquisitions":0,"annotations":0,"missing":0}
    for row in db.execute("""SELECT v.*,o.hidden,o.conflict,o.restricted FROM versions v
                             JOIN objects o USING(kind,id) WHERE v.source=? AND v.kind='content'
                             AND v.until IS NULL AND NOT o.hidden""",(key,)):
        try:
            evidence(db,row)
        except Rejected:
            counts["missing"]+=1
            continue
        counts["readable"]+=1
    counts["acquisitions"]=db.execute("""SELECT count(DISTINCT coalesce(d.origin,a.id))
        FROM acquisitions a JOIN versions v ON a.kind=v.kind AND a.item=v.id AND a.version=v.version
        LEFT JOIN acquisition_details d ON d.id=a.id WHERE v.kind='content' AND v.source=?""",(key,)).fetchone()[0]
    counts["annotations"]=db.execute("""SELECT count(DISTINCT l.owner) FROM links l JOIN versions v
        ON v.id=l.target AND v.kind='content' AND v.until IS NULL
        JOIN versions n ON n.kind=l.kind AND n.id=l.owner AND n.version=l.version AND n.until IS NULL
        JOIN objects o ON o.id=n.id AND o.kind=n.kind
        WHERE v.source=? AND l.kind='annotation' AND l.relation='reference'
        AND NOT o.hidden AND NOT o.restricted""",(key,)).fetchone()[0]
    counts["unfinished"]=db.execute("""SELECT count(*) FROM windows w JOIN bindings b
        ON w.author=b.external AND b.platform='x' WHERE b.source=? AND cursor<>''""",(key,)).fetchone()[0]
    counts["lastCommit"]=db.execute("SELECT max(effective) FROM versions WHERE source=? OR (kind='source' AND id=?)",(key,key)).fetchone()[0]
    return counts


def list_objects(db,q):
    from .storage.selection import values
    kind=q["resource"]
    filters=q.get("filters",{})
    result=[]
    for row in db.execute("""SELECT v.id,v.payload,v.version,o.revision FROM versions v JOIN objects o USING(kind,id)
                          WHERE v.kind=? AND v.until IS NULL AND NOT o.hidden AND NOT o.restricted ORDER BY v.id""",(kind,)):
        data=json.loads(row["payload"])
        if (kind=="entity" and private_identity(data)) or (kind=="relation" and private_relation(db, data)):
            continue
        if "platform" in filters and data.get("platform") not in values(filters["platform"]):
            continue
        if "sourceId" in filters and row["id"] not in values(filters["sourceId"]):
            continue
        if "tag" in filters and not set(data.get("tags",[])).intersection(values(filters["tag"])):
            continue
        if "text" in filters:
            labels=[data.get(k,"") for k in ("name","handle","externalId")]+data.get("aliases",[])
            if kind=="source":
                labels.extend(alias[0] for alias in db.execute("SELECT alias FROM aliases WHERE source=?",(row["id"],)))
            terms=values(filters["text"])
            if kind=="entity":
                if not names(data).intersection(term.casefold() for term in terms):
                    continue
            elif not any(term.casefold() in name.casefold() for term in terms for name in labels):
                continue
        if kind=="source":
            data["stats"]=describe(db,row["id"])
        result.append(dict(data,id=row["id"],revision=row["revision"],version=row["version"]))
    response={"items":result[:q.get("limit",50)],"count":len(result)}
    if kind=="entity" and "text" in filters:
        response["ambiguous"]=len(result)>1
    return response
