"""六个本地工具共用的 JSON 协议、来源检查与版本化快照。"""
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from importlib import import_module
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS/"source-check"))
from check import inspect_bytes, consume_checked

NAMES = ("market-data", "market-analysis", "event-performance", "company-data",
         "financial-metrics", "valuation")


class MissingSnapshot(ValueError):
    """本地没有符合版本和取得时点的资料。"""


def valid_duration(form, start, end):
    if not start:
        return False
    days = (date.fromisoformat(end)-date.fromisoformat(start)).days+1
    quarterly = form.startswith("10-Q") or form == "424B4"
    return 80 <= days <= 100 if quarterly else 350 <= days <= 380


def valid_metric_period(name, form, start, end):
    if name in ("cashFlowYtd", "capexYtd", "netIncomeYtd"):
        if not start:
            return False
        days = (date.fromisoformat(end)-date.fromisoformat(start)).days+1
        if form.startswith("10-K"):
            return 350 <= days <= 380
        if form == "424B4" and name == "cashFlowYtd" and 350 <= days <= 380:
            return True
        return any(low <= days <= high for low,high in ((80,100),(170,195),(260,290)))
    if name not in ("revenue", "grossProfit", "netIncome", "operatingIncome"):
        return True
    return valid_duration(form, start, end)


def comparison_rows(reports):
    """招股书季度只在同一张实绩表内比较，多个同比候选留空。"""
    current = reports[-1]
    if current["form"] == "424B4":
        rows = sorted([{**current, "expenses":{}, **q}
                       for q in current.get("comparatives", [])]+[current],
                      key=lambda row: row["period"])
    else:
        rows = [row for row in reports if row["form"] != "424B4"]
    end = date.fromisoformat(current["period"])
    prior = [r for r in rows if 350 <= (end-date.fromisoformat(r["period"])).days <= 380
             and r["form"].split("/")[0] == current["form"].split("/")[0]]
    return rows, prior[0] if len(prior) == 1 else None


def instant(value):
    time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if time.tzinfo is None:
        raise ValueError("时间必须带时区")
    return time.astimezone(timezone.utc)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def verified(value, source):
    snapshot = inspect_bytes(source, "input.json", encode(value))
    text = consume_checked(snapshot, snapshot.record())
    if not text:
        raise ValueError("来源未通过检查")
    return json.loads(text)


def symbol(value):
    if not re.fullmatch(r"NASDAQ:[A-Z][A-Z0-9.-]{0,14}:(STOCK|ETF):USD", value):
        raise ValueError("仅支持明确标识的 Nasdaq 美股现货或 ETF")
    return value.split(":")[1]


def terminal(result):
    if "phase" in result:
        return result
    partial = result.get("partial") or result.get("missing") or result.get("gaps")
    incomplete_case = any("missing" in case for case in result.get("results",{}).values())
    return {**result, "phase":"partial" if partial or incomplete_case else "complete"}


def call(name, request, root=ROOT):
    if name not in NAMES:
        raise ValueError("未知工具")
    return terminal(import_module(name+".run").run(request, root))


def cli(run):
    try:
        result = run(json.load(sys.stdin), ROOT)
        print(encode(terminal(result)).decode())
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, ArithmeticError, IndexError) as error:
        sys.exit(f"无法完成查询：{error}")


def snapshots(root, store, kind, key, value=None, version=None, as_of=None, *, track_changes=False):
    """单事务提交完整快照，读取不建库。版本是规范 JSON 的 SHA-256。"""
    if store not in ("market", "company"):
        raise ValueError("无效数据库")
    folder = Path(root)/"data"
    path = folder/(store+".sqlite")
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("拒绝符号链接")
    if value is None and not path.exists():
        raise MissingSnapshot("本地缺少快照")
    if value is not None:
        folder.mkdir(mode=0o700, exist_ok=True)
    mode = "ro" if value is None else "rwc"
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode="+mode, uri=True)) as db, db:
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        if schema == 0 and value is not None and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE snapshots(kind TEXT, subject TEXT, version TEXT,
                        collected TEXT, payload BLOB, PRIMARY KEY(kind,subject,version))""")
            db.execute("PRAGMA user_version=1")
        elif schema != 1:
            raise ValueError("未知库版本，保留原库")
        cutoff = instant(as_of).isoformat() if as_of else None
        if value is not None:
            version = digest(value)
            if track_changes and not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            collected = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?)",
                       (kind,key,version,collected,encode(value)))
        # 内容按摘要去重，另存变更顺序，避免 A→B→A 回读到 B。
        if track_changes and (value is not None or version is None):
            marker = kind+"-observation"
            last = db.execute("""SELECT version,payload FROM snapshots WHERE kind=? AND subject=?
                              AND (? IS NULL OR collected<?)
                              ORDER BY collected DESC,rowid DESC LIMIT 1""",
                              (marker,key,cutoff,cutoff)).fetchone()
            if last and hashlib.sha256(last[1]).hexdigest() != last[0]:
                raise ValueError("快照引用损坏")
            prior = json.loads(last[1])["content"] if last else None
            if value is None:
                version = prior
            elif prior != version:
                change = {"content":version, "previous":last[0] if last else None}
                db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?)",
                           (marker,key,digest(change),collected,encode(change)))
        row = db.execute("""SELECT version,collected,payload FROM snapshots WHERE kind=? AND subject=?
                          AND (? IS NULL OR version=?) AND (? IS NULL OR collected<?)
                          ORDER BY collected DESC,rowid DESC LIMIT 1""",
                         (kind,key,version,version,cutoff,cutoff)).fetchone()
        if not row:
            raise MissingSnapshot("缺少有效版本")
        if hashlib.sha256(row[2]).hexdigest() != row[0]:
            raise ValueError("缺少有效版本")
        return {"version":row[0], "collectedAt":row[1], "data":json.loads(row[2])}


def dataset(root, store, request, normalize):
    key = request["instrument"]
    symbol(key)
    if "sourceData" not in request:
        saved = snapshots(root,store,"source",key,version=request.get("version"),as_of=request.get("asOf"))
        saved["data"] = verified(saved["data"], key)
        return saved
    if request.get("asOf"):
        raise ValueError("系统回放只能使用当时已存版本")
    data = verified(normalize(request["sourceData"],key), key)
    if request.get("sync") is True:
        return snapshots(root,store,"source",key,data)
    return {"data":data,"version":digest(data),"collectedAt":None}
