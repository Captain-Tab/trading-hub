"""迁移只在独立候选目录内构建。切换须另行显式调用。"""
import json
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from ..contracts import ROOT, digest, encode, instant, now, require, unique, Rejected
from ..events import append
from ..sources import bind
from ..sync import scope_key
from ..versions import ingest, evidence, purge, impact, clean_files
from ..safety import verify
from . import COLLECT_TABLES, install_collection, version, advance, current, database, local, save, has_search

TABLES=("accounts","directories","posts","fingerprints","events","pages","membership","omissions","spending")


def timestamp(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def window(row):
    return scope_key(dict(author=row["author"],mode=row["mode"],start=timestamp(row["start"]),end=timestamp(row["stop"])))


def validate_db(db):
    require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","integrity_error")
    require(not db.execute("PRAGMA foreign_key_check").fetchall(),"foreign_key_error")
    for row in db.execute("SELECT raw,digest FROM acquisitions"):
        require(digest(row["raw"])==row["digest"],"digest_mismatch")


def convert_post(db,root,row,directory,restricted):
    key="x:"+row["id"]
    sha=row["digest"]
    path=local(root,"study","account",directory,"origin","x",sha+".json")
    if restricted or not path.exists():
        db.execute("INSERT INTO gaps VALUES(?,?,?,1)",("legacy",key,"restricted" if restricted else "missing"))
        if restricted:
            db.execute("INSERT INTO objects(kind,id,revision,restricted) VALUES('content',?,1,1)",(key,))
        return False
    require(path.is_file(),"restricted")
    raw=path.read_bytes()
    require(digest(raw)==sha,"digest_mismatch")
    item=json.loads(raw,object_pairs_hook=unique)
    post=item["post"]
    require(item["source"]=="x-api" and item["postId"]==post["id"]==row["id"] and
            item["url"]=="https://x.com/i/status/"+post["id"] and post["author_id"]==row["author"]
            and instant(post["created_at"])==timestamp(row["published"]),"identity_conflict")
    text=(post.get("article") or {}).get("plain_text") or (post.get("note_tweet") or {}).get("text") or post["text"]
    require(item["text"]==text and digest(text.encode())==row["body"],"digest_mismatch")
    data=dict(text=text,sourceId=row["author"],platform="x",category="post",
              published=post["created_at"],url=item["url"],capture="legacy")
    at=timestamp(row["obtained"]) if row["obtained"] else now()
    ingest(db,key,data,at,raw=raw,channel="x-api",locator=sha)
    return True


def build(root,candidate):
    index=local(root,"data","social.sqlite")
    require(index.is_file() and not (candidate/"data/research.sqlite").exists(),"invalid_candidate")
    with closing(sqlite3.connect(index.as_uri()+"?mode=ro",uri=True)) as old,database(candidate,True) as db:
        old.row_factory=sqlite3.Row
        require(old.execute("PRAGMA user_version").fetchone()[0]==2,"unsupported_schema")
        old.execute("BEGIN")
        validate_db(db)
        advance(db)
        at=now()
        rows={t:[dict(r) for r in old.execute("SELECT * FROM "+t)] for t in TABLES}
        directories={x["author"]:x["directory"] for x in rows["directories"]}
        for author,directory in directories.items():
            handles=[x["handle"] for x in rows["accounts"] if x["author"]==author]
            require(handles,"identity_conflict")
            data=dict(platform="x",externalId=author,directory=directory,handle=handles[0],aliases=handles,enabled=True)
            bind(db,author,data)
            save(db,"source",author,data,at)
        require(all(r["author"] in directories for r in rows["accounts"]))
        for job in rows["spending"]:
            db.execute("INSERT INTO jobs VALUES(?,?,?,1)",(job["job"],job["usd"],job["posts"]))
        for page in rows["pages"]:
            db.execute("INSERT INTO windows VALUES(?,?,?,?,?,?,?)",(window(page),page["author"],page["mode"],
                       timestamp(page["start"]),timestamp(page["stop"]),page["cursor"],page["history"]))
        for m in rows["membership"]:
            db.execute("INSERT INTO members VALUES(?,?)",(window(m),"x:"+m["id"]))
        blocked=set()
        for gap in rows["omissions"]:
            db.execute("INSERT INTO gaps VALUES(?,?,?,?)",(window(gap),"x:"+gap["id"] if gap["id"] else None,
                       gap["reason"],gap["amount"]))
            if gap["reason"] in ("BLOCK","REVIEW","conflict"):
                blocked.add(gap["id"])
        fp={x["id"]:x for x in rows["fingerprints"]}
        blocked.update(x["id"] for x in fp.values() if x["conflict"])
        available=set()
        for row in rows["posts"]:
            if row["id"] not in blocked:
                require(fp[row["id"]]["body"]==row["body"],"digest_mismatch")
            if convert_post(db,root,row,directories[row["author"]],row["conflict"] or row["id"] in blocked):
                available.add(row["id"])
        for record in sorted(rows["events"],key=lambda r:(r["id"],r["version"])):
            data=json.loads(record["payload"],object_pairs_hook=unique)
            require(data["version"]==record["version"] and data["id"]==record["id"]
                    and instant(data["knownAt"])==timestamp(record["knownAt"]),"identity_conflict")
            verify(record["payload"].encode())
            if not set(data["evidenceIds"])<=available:
                save(db,"event",data["id"],{"unavailable":True},at)
                db.execute("UPDATE objects SET restricted=1 WHERE kind='event' AND id=?",(data["id"],))
                continue
            append(db,dict(data,evidenceIds=["x:"+i for i in data["evidenceIds"]]),at)
        for name,items in rows.items():
            if name!="events":
                db.executemany("INSERT INTO legacy VALUES(?,?)",[(name,encode(v)) for v in items])
        for key in blocked:
            if key is not None:
                db.execute("INSERT OR IGNORE INTO objects(kind,id,revision,restricted) VALUES('content',?,1,1)",
                           ("x:"+key,))
        restricted={r[0] for r in db.execute("SELECT id FROM objects WHERE kind='content' AND restricted")}
        require(all("x:"+k in restricted for k in blocked if k),"missing_restriction")
        validate_db(db)
        for table,source in (("windows","pages"),("members","membership"),("jobs","spending"),("bindings","directories")):
            require(db.execute("SELECT count(*) FROM "+table).fetchone()[0]==len(rows[source]),"count_mismatch")
        return dict(counts={k:len(v) for k,v in rows.items()},verified=len(available),
                    checksum=digest(rows),generation=db.execute("SELECT generation FROM state").fetchone()[0])


@contextmanager
def frozen(root):
    flag=local(root,"data","research.switching")
    with flag.open("x") as file:
        file.write(now())
    try:
        with closing(sqlite3.connect(local(root,"data","social.sqlite").as_uri()+"?mode=rw",uri=True,timeout=0)) as guard:
            guard.execute("BEGIN IMMEDIATE")
            yield
    finally:
        flag.unlink()


def make_backup(root,dest):
    dest.mkdir(mode=0o700)
    (dest/"data").mkdir()
    index=local(root,"data","social.sqlite")
    with closing(sqlite3.connect(index.as_uri()+"?mode=ro",uri=True)) as db,closing(
            sqlite3.connect(dest/"data/social.sqlite")) as copy:
        db.backup(copy)
        ver=copy.execute("PRAGMA user_version").fetchone()[0]
        require(ver in (1,2),"unsupported_schema")
        dirs=dict(copy.execute("SELECT * FROM directories")) if ver==2 else {}
        originals={}
        for author,sha in copy.execute("SELECT author,digest FROM posts"):
            directory=dirs.get(author,author)
            file=local(root,"study","account",directory,"origin","x",sha+".json")
            relative=file.relative_to(root.resolve())
            if file.is_file():
                (dest/relative).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(file,dest/relative)
                originals[str(relative)]=digest((dest/relative).read_bytes())
            else:
                originals[str(relative)]=None
    for directory in dirs.values():
        folder=local(root,"study","account",directory)
        for report in folder.glob("*.md"):
            require(not report.is_symlink())
            originals[str(report.relative_to(root.resolve()))]=digest(report.read_bytes())
    (dest/"manifest.json").write_text(encode(dict(files=originals,db=digest((dest/"data/social.sqlite").read_bytes()))))
    return ver


def migrate(root,backup,*,confirm=False,mapping=None):
    require(confirm and not backup.exists(),"approval_required")
    marker=local(root,"data","research.active")
    target=local(root,"data","research.sqlite")
    require(not marker.exists() and not target.exists(),"already_initialized")
    with frozen(root), TemporaryDirectory(dir=target.parent) as tmp:
        stage=Path(tmp)
        ver=make_backup(root,backup)
        source=backup
        if ver==1:
            require(mapping,"mapping_required")
            source=stage/"upgraded"
            shutil.copytree(backup,source)
            code="""import {migrateArchive} from './tools/x-post/migrate.mjs';
            import {readFileSync} from 'node:fs';
            const m=JSON.parse(readFileSync(0,'utf8'));
            migrateArchive(process.argv[1],m.accounts,m.memberships);"""
            result=subprocess.run(["node","--input-type=module","-e",code,str(source)],cwd=ROOT,
                                  input=encode(mapping),text=True,capture_output=True)
            require(result.returncode==0,"invalid_mapping")
        report=build(source,stage)
        with database(stage) as db:
            validate_db(db)
        pending=stage/"marker"
        pending.write_text(report["generation"])
        os.link(stage/"data/research.sqlite",target)
        try:
            os.link(pending,marker)
        except OSError:
            target.unlink()
            raise
    return report


def verify_ledger(db):
    history=set(db.execute("SELECT kind,id,rev FROM history WHERE action='purge'"))
    tombstones=set(db.execute("SELECT kind,id,rev FROM tombstones"))
    total=db.execute("SELECT total FROM purge_state").fetchone()
    require(total and history==tombstones and len(history)==total[0],"missing_ledger")


def snapshot(root,dest):
    require(not dest.exists())
    dest.mkdir(mode=0o700)
    (dest/"data").mkdir()
    with database(root) as db,closing(sqlite3.connect(dest/"data/research.sqlite")) as copy:
        verify_ledger(db)
        db.backup(copy)
        for row in db.execute("SELECT * FROM files WHERE pending=0"):
            path=local(root,"archive",row["digest"])
            (dest/"archive").mkdir(exist_ok=True)
            shutil.copyfile(path,dest/"archive"/row["digest"])
            require(digest((dest/"archive"/row["digest"]).read_bytes())==row["digest"],"digest_mismatch")
        report=dict(rev=db.execute("SELECT rev FROM state").fetchone()[0],
                    generation=db.execute("SELECT generation FROM state").fetchone()[0])
    report["digest"]=digest((dest/"data/research.sqlite").read_bytes())
    (dest/"manifest.json").write_text(encode(report))
    return report


def restore_snapshot(backup,destination,live):
    # 只允许恢复到全新的隔离目录，绝不覆盖活动库。
    require(not destination.exists() and live and (live/"data/research.sqlite").is_file(),"missing_ledger")
    require(live.resolve()!=backup.resolve() and not local(live,"manifest.json").exists(),"missing_ledger")
    report=json.loads(local(backup,"manifest.json").read_bytes())
    path=local(backup,"data","research.sqlite")
    require(digest(path.read_bytes())==report["digest"],"digest_mismatch")
    with database(live) as source, TemporaryDirectory(dir=destination.parent) as tmp:
        verify_ledger(source)
        state=source.execute("SELECT * FROM state").fetchone()
        require(state["generation"]==report["generation"] and state["rev"]>=report["rev"],"missing_ledger")
        stage=Path(tmp)/"restore"
        (stage/"data").mkdir(parents=True)
        shutil.copyfile(path,stage/"data/research.sqlite")
        (stage/"data/research.active").write_text(report["generation"])
        with database(stage,True) as db:
            verify_ledger(db)
            if version(db)==1:
                install_collection(db)
            check=db.execute("SELECT * FROM state").fetchone()
            require(check["rev"]==report["rev"] and check["generation"]==report["generation"],"digest_mismatch")
            for kind,key,rev in source.execute("SELECT * FROM tombstones WHERE rev>? ORDER BY rev",(report["rev"],)):
                db.execute("UPDATE state SET rev=?",(rev,))
                if current(db,kind,key):
                    purge(db,impact(db,kind,key))
                else:
                    db.execute("INSERT OR IGNORE INTO tombstones VALUES(?,?,?)",(kind,key,rev))
                    db.execute("UPDATE purge_state SET total=total+1")
                db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(rev,kind,key,"purge",now()))
            verify_ledger(db)
            clean_files(db,stage)
            for sha, in db.execute("SELECT digest FROM files"):
                data=local(backup,"archive",sha).read_bytes()
                require(digest(data)==sha,"digest_mismatch")
                (stage/"archive").mkdir(exist_ok=True)
                (stage/"archive"/sha).write_bytes(data)
            if has_search(db):
                db.execute("DELETE FROM search")
                db.execute("""INSERT INTO search SELECT kind,id,version,body FROM versions JOIN objects USING(kind,id)
                              WHERE body IS NOT NULL AND NOT hidden AND NOT conflict AND NOT restricted""")
            validate_db(db)
        stage.rename(destination)


def verify_collection(db):
    present = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    require(COLLECT_TABLES <= present and version(db)==2,"unsupported_schema")
    validate_db(db)
    verify_ledger(db)


def compare_snapshot(db, original):
    # v2 只增表。按旧库 rowid 顺序逐字段比较，保留无主键表中的重复项。
    from itertools import zip_longest
    tables = original.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'search%'")
    for name, in tables:
        require(name.isidentifier(), "invalid_table")
        sql = f'SELECT * FROM "{name}" ORDER BY rowid'
        for before, after in zip_longest(original.execute(sql), db.execute(sql)):
            if before is None or after is None or tuple(before)!=tuple(after):
                item = before if before is not None else after
                raise Rejected("upgrade_mismatch:"+name+":"+str(item[0]))


def upgrade(root, backup, *, confirm=False):
    require(confirm and not backup.exists() and not backup.is_symlink(),"approval_required")
    path=local(root,"data","research.sqlite")
    require(path.is_file(),"storage_unavailable")
    with database(root,True) as db:
        if version(db)==2:
            verify_collection(db)
            return {"upgraded":False,"version":2}
        manifest=snapshot(root,backup)
        marker=local(root,"data","research.active")
        require(marker.read_text()==manifest["generation"],"storage_unavailable")
        saved=local(backup,"data","research.sqlite")
        require(digest(saved.read_bytes())==manifest["digest"],"digest_mismatch")
        with closing(sqlite3.connect(saved.as_uri()+"?mode=ro",uri=True)) as original:
            install_collection(db)
            compare_snapshot(db,original)
            verify_collection(db)
            require(marker.read_text()==manifest["generation"],"storage_unavailable")
        return {"upgraded":True,"version":2,"backup":manifest}
