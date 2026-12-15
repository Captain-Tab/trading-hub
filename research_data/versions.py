import json
from .contracts import digest, encode, instant, require, Rejected
from .safety import verify, DEFAULT_RULE
from .storage import current, save, revision, has_search, local


def active(db,kind,key):
    flag=db.execute("SELECT hidden,restricted FROM objects WHERE kind=? AND id=?",(kind,key)).fetchone()
    return (not flag or not any(flag)) and not removed(db,kind,key)


def removed(db,kind,key):
    return db.execute("SELECT 1 FROM tombstones WHERE kind=? AND id=?",(kind,key)).fetchone()


def evidence(db,row,as_of=None,acquisition=None,snapshot=None,channels=None):
    require(row and not any(row[k] for k in ("hidden","restricted","conflict")), "restricted")
    require(row["since"] != row["until"],"restricted")
    require(active(db,"source",row["source"]), "restricted")
    require(row["body"] and digest(row["body"].encode())==row["body_hash"],"restricted")
    for entry in db.execute("""SELECT * FROM acquisitions WHERE kind=? AND item=? AND version=?
                               ORDER BY acquired,id""",(row["kind"],row["id"],row["version"])):
        if channels and entry["channel"] not in channels:
            continue
        if acquisition and entry["id"] != acquisition:
            continue
        if (as_of and entry["acquired"] >= as_of) or (snapshot is not None and entry["rev"]>snapshot):
            continue
        if not active(db,"channel",entry["channel"]):
            continue
        if digest(entry["raw"]) != entry["digest"]:
            continue
        projection=verify(entry["raw"],entry["format"],rule=entry["rule"])
        require(not isinstance(projection,tuple) or projection[1]==row["body"],"restricted")
        verify(row["body"].encode(),"txt",rule=entry["rule"])
        return entry
    raise Rejected("missing_evidence")


def acquisition_key(kind,key,channel,raw,attachments=(),edit_revision=None):
    parts=[kind,key,channel,digest(raw)]
    # 附件按需补取时保留原先仅核对正文的证据。
    images=[file for file in attachments if file.get("format") in {"jpg","jpeg","png"}]
    if images or any(file.get("missing") for file in attachments):
        parts.append(digest(attachments))
    if edit_revision is not None:
        parts.append(edit_revision)
    return digest(parts)


def ingest(db,key,data,at,*,kind="content",raw=None,fmt="json",channel="manual",locator="",
           batch=None,edit=False,acquired=None,rule=DEFAULT_RULE):
    require(active(db,kind,key),"restricted")
    if kind=="content" and data.get("platform")=="x":
        import re
        require(isinstance(key,str) and re.fullmatch(r"x:[0-9]{1,20}",key))
    raw = raw if raw is not None else encode(data).encode()
    projection=verify(raw,fmt,rule=rule)
    body = data["summary" if kind=="annotation" else "text"]
    require(isinstance(body,str) and body.strip())
    require(not isinstance(projection,tuple) or projection[1]==body,"restricted")
    verify(body.encode(),"txt",rule=rule)
    source = data["provider" if kind=="annotation" else "sourceId"]
    require(isinstance(source,str) and source and active(db,"source",source),"restricted")
    require(active(db,"channel",channel),"restricted")
    pub = instant(data["published"]) if data.get("published") else None
    if "publishedRevision" in data:
        data=dict(data,publishedRevision=instant(data["publishedRevision"]))
    old = current(db,kind,key)
    identity=acquisition_key(kind,key,channel,raw,data.get("attachments",[]),revision(db) if edit else None)
    repeat = db.execute("SELECT version FROM acquisitions WHERE id=?",(identity,)).fetchone()
    if repeat:
        return repeat[0],"duplicate"
    if old:
        require(old["source"]==source and not old["restricted"],"identity_conflict")
        if edit:
            require(not old["conflict"],"restricted")
        if kind=="content" and old["published"] and pub:
            require(old["published"]==pub,"identity_conflict")
    info = {k:v for k,v in data.items() if k not in ("text","summary","metrics","channel")}
    links = [(e,"entity") for e in info.get("entityIds",[])]
    links += [(p,"reference") for p in info.get("references",[])]
    links += [(a["digest"],"file") for a in info.get("attachments",[]) if a.get("digest")]
    conflict = False
    if old and old["body"]==body and kind=="content" and not edit:
        version = old["version"]
        db.executemany("INSERT OR IGNORE INTO links VALUES(?,?,?,?,?)",
                       [(kind,key,version,target,rel) for target,rel in links if rel=="file"])
    else:
        conflict = bool(old and kind=="content" and not edit)
        version = save(db,kind,key,info,at,body=body,source=source,published=pub,
                       links=links,candidate=conflict)
        if conflict:
            db.execute("UPDATE objects SET conflict=1 WHERE kind=? AND id=?",(kind,key))
    if edit and old and body==old["body"]:
        # 修改标签不产生新证据，继承所有渠道的来源和撤销约束。
        entries=db.execute("SELECT * FROM acquisitions WHERE kind=? AND item=? AND version=?",
                           (kind,key,old["version"])).fetchall()
        for entry in entries:
            inherited=digest([entry["id"],version])
            db.execute("""INSERT INTO acquisitions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (inherited,kind,key,version,entry["channel"],entry["locator"],
                        entry["acquired"],revision(db),entry["batch"],entry["rule"],entry["format"],
                        entry["raw"],entry["digest"]))
            detail=db.execute("SELECT origin,attachments FROM acquisition_details WHERE id=?",(entry["id"],)).fetchone()
            origin,files=detail or (entry["id"],"[]")
            db.execute("INSERT INTO acquisition_details VALUES(?,?,?)",(inherited,origin,files))
            db.executemany("INSERT OR IGNORE INTO links VALUES(?,?,?,?,?)",
                           [(kind,key,version,f["digest"],"file") for f in json.loads(files) if f.get("digest")])
        return version,"updated"
    db.execute("INSERT INTO acquisitions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (identity,kind,key,version,channel,locator,acquired or at,revision(db),batch,rule,fmt,raw,digest(raw)))
    db.execute("INSERT INTO acquisition_details VALUES(?,?,?)",
               (identity,identity,encode(data.get("attachments",[]))))
    return version,"conflict" if conflict else "updated" if old else "created"


def resolve(db,old,q,at):
    data=q["data"]
    chosen=current(db,"content",old["id"],data["version"])
    require(chosen and old["conflict"] and data["basis"].strip() and chosen["source"]==old["source"])
    require(chosen["until"] is None or chosen["since"]==chosen["until"],"restricted")
    evidence(db,dict(chosen,conflict=0,until=None))
    key=old["id"]
    if chosen["version"]!=old["version"]:
        db.execute("UPDATE versions SET until=? WHERE kind='content' AND id=? AND until IS NULL",(revision(db),key))
        db.execute("UPDATE versions SET until=NULL,since=?,effective=? WHERE kind='content' AND id=? AND version=?",
                   (revision(db),at,key,chosen["version"]))
    db.execute("UPDATE objects SET conflict=0,revision=? WHERE kind='content' AND id=?",(revision(db),key))
    db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(revision(db),"content",key,
               encode({"previous":old["version"],"chosen":chosen["version"],"basis":data["basis"]}),at))
    return chosen["version"]


def linked_reports(root,key,refs):
    import re
    if not root:
        return []
    needles=[re.escape(key)]+[re.escape(r[1]) for r in refs if r[0]=="event"]
    if key.startswith("x:"):
        needles.append(r"/status/"+re.escape(key[2:]))
    pattern=re.compile("(?:"+ "|".join(needles)+r")(?![\w-])")
    reports=[]
    for area in ("account","company"):
        folder=local(root,"study",area)
        for path in sorted(folder.glob("*/*")):
            if path.suffix not in {".md",".json"} or path.is_dir():
                continue
            require(not path.parent.is_symlink() and not path.is_symlink(),"restricted")
            raw=path.read_bytes()
            if pattern.search(raw.decode("utf8")):
                reports.append(dict(path=str(path.relative_to(root.resolve())),sha256=digest(raw)))
    return reports


def impact(db,kind,key,root=None):
    row = current(db,kind,key)
    require(row,"not_found")
    refs = [list(x) for x in db.execute("""SELECT kind,owner,version,relation FROM links
              WHERE target=? ORDER BY kind,owner,version""",(key,))]
    files = [x[0] for x in db.execute("SELECT DISTINCT target FROM links WHERE kind=? AND owner=? AND relation='file' ORDER BY target",(kind,key))]
    acquisitions=[dict(r) for r in db.execute("SELECT id,channel,digest FROM acquisitions WHERE kind=? AND item=? ORDER BY id",(kind,key))]
    shared=[sha for sha in files if db.execute("""SELECT 1 FROM links WHERE target=? AND relation='file'
                                           AND NOT (kind=? AND owner=?)""",(sha,kind,key)).fetchone()]
    affected = {"reports":linked_reports(root,key,refs),"acquisitions":acquisitions,"sharedFiles":shared,"kind":kind,"id":key,"revision":row["revision"],"references":refs,"files":files,
                "versions":[x[0] for x in db.execute("SELECT version FROM versions WHERE kind=? AND id=? ORDER BY version",(kind,key))],
                "outside":["external_inputs","independent_backups","published_reports"]}
    return dict(affected,manifest=digest([affected,revision(db)]))


def purge(db,plan):
    kind,key=plan["kind"],plan["id"]
    db.execute("INSERT INTO tombstones VALUES(?,?,?)",(kind,key,revision(db)))
    db.execute("UPDATE purge_state SET total=total+1")
    for other,owner,version,relation in plan["references"]:
        if relation in ("reference","from","to","evidence"):
            db.execute("UPDATE objects SET restricted=1 WHERE kind=? AND id=?",(other,owner))
            if other=="annotation":
                db.execute("""DELETE FROM acquisitions WHERE kind='annotation' AND item=?
                              AND digest IN (SELECT digest FROM acquisitions WHERE kind=? AND item=?)""",
                           (owner,kind,key))
            if has_search(db):
                db.execute("DELETE FROM search WHERE kind=? AND id=?",(other,owner))
    if has_search(db):
        db.execute("DELETE FROM search WHERE kind=? AND id=?",(kind,key))
    if kind=="content":
        if db.execute("PRAGMA user_version").fetchone()[0]>=2:
            db.execute("DELETE FROM news_index WHERE item=?",(key,))
        db.execute("DELETE FROM objects WHERE kind='observation' AND id=?",(key,))
        db.execute("DELETE FROM members WHERE id=?",(key,))
        db.execute("DELETE FROM objects WHERE kind='lead' AND id=?",(key,))
    db.execute("DELETE FROM objects WHERE kind=? AND id=?",(kind,key))
    for sha in plan["files"]:
        db.execute("""UPDATE files SET pending=1 WHERE digest=? AND NOT EXISTS
                   (SELECT 1 FROM links WHERE target=? AND relation='file')""",(sha,sha))


def clean_files(db,root):
    for sha, in db.execute("SELECT digest FROM files WHERE pending=1"):
        require(len(sha)==64 and sha.isalnum())
        local(root,"archive",sha).unlink(missing_ok=True)
        db.execute("DELETE FROM files WHERE digest=?",(sha,))
