"""本地内容缓存。来源清单与内容结果分开维护。"""
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from contract import Result, digest

DEFAULT = Path(__file__).resolve().parents[2] / ".cache/source-check/results.sqlite3"


class Cache:
    def __init__(self, path=DEFAULT):
        self.path = Path(path)
        self.failed = False
        self.execute([
            ("CREATE TABLE IF NOT EXISTS content (key TEXT PRIMARY KEY, result TEXT, size INTEGER, checked_at INTEGER)", ()),
            ("CREATE TABLE IF NOT EXISTS sources (scope TEXT, item TEXT, digest TEXT, PRIMARY KEY(scope,item))", ())
        ])

    def execute(self, statements):
        if self.failed or not statements:
            return None
        try:
            if self.path.resolve() != self.path.absolute():
                raise ValueError("cache-path")
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
                db.execute("PRAGMA trusted_schema=OFF")
                for sql, params in statements:
                    row = db.execute(sql, params).fetchone()
                return row
        except (OSError, ValueError, sqlite3.Error):
            self.failed = True
            return None

    def get(self, key, expected):
        row = self.execute([("SELECT result FROM content WHERE key=?", (key,))])
        if not row:
            return None
        try:
            data = json.loads(row[0])
            if data["status"] not in ("PASS", "BLOCK", "REVIEW") or data["missing"]:
                raise ValueError
            for field in ("coverage","locations","missing"):
                data[field] = tuple(data[field])
            if not expected or data["coverage"] != expected:
                return None
            return Result(**data)
        except (ValueError, TypeError, KeyError, RecursionError):
            self.failed = True
            return None

    def put(self, key, result, size):
        if not result.missing and result.status != "UNVERIFIED":
            self.execute([("INSERT OR REPLACE INTO content VALUES(?,?,?,unixepoch())",
                           (key, json.dumps(asdict(result)), size))])

    def associate(self, root, scope, records, *, directory=False):
        if not directory:
            # 单项与历史目录清单分开，即使来源 ID 和路径完全相同。
            self.execute([("INSERT OR REPLACE INTO sources VALUES(?,?,?)",
                           (digest(json.dumps([root, scope, "item-v1"]).encode()), r["item"], r["sha256"]))
                          for r in records if r["sha256"] and not r["missing"]])
            return
        group = digest(json.dumps([root, scope, "ordinary-v1"]).encode())
        updates = [("DELETE FROM sources WHERE scope=?", (group,))]
        updates.extend(("INSERT INTO sources VALUES(?,?,?)", (group, r["item"], r["sha256"]))
                       for r in records)
        self.execute(updates)
