"""单写入事务和按修订读取的存储层。"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..contracts import Rejected, digest, encode, require

SCHEMA = Path(__file__).with_name("migrations") / "001_research.sql"


COLLECT_SCHEMA = SCHEMA.with_name("002_collect.sql")
COLLECT_TABLES = {"collection_runs", "collection_steps", "news_index",
                  "collection_state", "collection_evidence"}


def version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def install_collection(db):
    # executescript 会隐式提交旧事务，升级需保留外层事务。
    sql = ""
    for line in COLLECT_SCHEMA.read_text().splitlines(True):
        sql += line
        if sqlite3.complete_statement(sql):
            db.execute(sql)
            sql = ""
    require(not sql.strip() and version(db)==2, "unsupported_schema")


def local(root, *parts):
    path = Path(root).resolve()
    for part in parts:
        require(part not in {"", ".", ".."} and Path(part).name == part)
        path = path / part
        require(not path.is_symlink(), "restricted")
    return path


@contextmanager
def database(root, write=False):
    path = local(root, "data", "research.sqlite")
    marker = local(root, "data", "research.active")
    require(not local(root,"data","research.switching").exists(),"storage_unavailable")
    if local(root,"data","social.sqlite").exists():
        require(marker.exists(),"migration_required")
    if marker.exists():
        require(path.is_file(), "storage_unavailable")
    if write:
        path.parent.mkdir(exist_ok=True)
    empty = not path.exists()
    require(empty or path.is_file(), "restricted")
    require(empty or marker.is_file(), "storage_unavailable")
    target = ":memory:" if empty and not write else path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
    db = sqlite3.connect(target, uri=True, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if empty and db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.executescript(SCHEMA.read_text())
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(kind UNINDEXED,id UNINDEXED,version UNINDEXED,body,tokenize='trigram')")
            except sqlite3.OperationalError:
                pass
        require(version(db) in (1,2), "unsupported_schema")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if empty and version(db)==1:
            install_collection(db)
        state = db.execute("SELECT * FROM state").fetchone()
        if empty and write:
            with marker.open("x") as generation:
                generation.write(state["generation"])
        require(state and state["enabled"] and (empty and not write or marker.read_text() == state["generation"]),
                "storage_unavailable")
        yield db
        db.commit()
    finally:
        db.close()


def revision(db):
    return db.execute("SELECT rev FROM state").fetchone()[0]


def advance(db):
    db.execute("UPDATE state SET rev=rev+1")
    return revision(db)


def previous(db, q):
    row = db.execute("SELECT * FROM operations WHERE id=?", (q["operationId"],)).fetchone()
    if row:
        require(row["fingerprint"] == digest(q), "operation_conflict")
        return json.loads(row["result"])
    if q["resource"]!="sync":
        require(not db.execute("SELECT 1 FROM attempts WHERE id=?",(q["operationId"],)).fetchone(),
                "operation_conflict")
    if q["resource"]!="import":
        require(not db.execute("SELECT 1 FROM batches WHERE id=?",(q["operationId"],)).fetchone(),
                "operation_conflict")


def remember(db, q, result):
    answer = dict(result, operationId=q["operationId"], revision=revision(db))
    db.execute("INSERT INTO operations VALUES(?,?,?)", (q["operationId"], digest(q), encode(answer)))
    return answer


def current(db, kind, key, version=None):
    sql = """SELECT v.*,o.revision,o.hidden,o.conflict,o.restricted FROM versions v
             JOIN objects o USING(kind,id) WHERE kind=? AND id=? AND """
    if version is None:
        return db.execute(sql+"until IS NULL", (kind,key)).fetchone()
    return db.execute(sql+"version=?", (kind,key,version)).fetchone()


def has_search(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='search'").fetchone())


def save(db, kind, key, data, at, *, body=None, published=None, source=None, links=(), candidate=False):
    rev = revision(db)
    db.execute("""INSERT INTO objects(kind,id,revision) VALUES(?,?,?)
                  ON CONFLICT(kind,id) DO UPDATE SET revision=excluded.revision""",(kind,key,rev))
    version = db.execute("SELECT coalesce(max(version),0)+1 FROM versions WHERE kind=? AND id=?",
                         (kind,key)).fetchone()[0]
    if not candidate:
        db.execute("UPDATE versions SET until=? WHERE kind=? AND id=? AND until IS NULL",(rev,kind,key))
    db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (kind,key,version,rev,rev if candidate else None,at,published or "",source,data.get("platform"),
                body,digest(body.encode()) if body else None,encode(data)))
    db.executemany("INSERT OR IGNORE INTO links VALUES(?,?,?,?,?)",
                   [(kind,key,version,target,relation) for target,relation in links])
    if body and has_search(db):
        db.execute("INSERT INTO search VALUES(?,?,?,?)",(kind,key,version,body))
    return version
