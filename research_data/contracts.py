"""研究请求的信任边界。调用宿主独立提供权限。"""
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READ = {"get", "query", "preview"}
CRUD = {"create", "get", "query", "update", "remove", "restore"}
ACTIONS = {
    "source": CRUD | {"enable", "disable"}, "channel": CRUD, "entity": CRUD,
    "relation": CRUD, "content": CRUD | {"preview", "purge", "resolve"},
    "annotation": CRUD | {"preview", "purge"}, "event": {"append", "get"},
    "import": {"preview", "commit", "resume"}, "sync": {"preview", "commit", "resume", "reconcile"},
    "export": {"preview", "commit"}, "timeline": {"query"},
}
FIELDS = set("""resource action id version filters mode limit maxChars cursor cutoff asOf data
operation operationId expectedRevision scope manifest revision format target acquisitionId""".split())
FILTERS = set("""sourceId platform channelId entityId entityType tag stance eventType verification
start end text expand""".split())


class Rejected(ValueError):
    pass


def require(condition, code="validation_failed"):
    if not condition:
        raise Rejected(code)


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else encode(data).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def instant(value):
    require(isinstance(value, str) and value.endswith("Z") and "T" in value)
    return datetime.fromisoformat(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class AccessContext:
    root: Path = ROOT
    grant: str = ""
    binding: str = ""
    directory: Path | None = None
    transport: object = None
    clock: object = now

    def check(self, request, purpose):
        require(self.grant == purpose and self.binding == digest(request), "approval_required")


def validate(q, ctx):
    require(isinstance(q, dict) and set(q) <= FIELDS)
    r, a = q["resource"], q["action"]
    if r == "trading_account":
        require(a in ("confirm", "revoke", "query"))
        ctx.check(q, r + "." + a)
        allowed = {"resource", "action", "data"}
        if a == "query":
            allowed.add("asOf")
            instant(q["asOf"])
        else:
            allowed.update({"operationId", "expectedRevision"})
            require(isinstance(q["operationId"], str) and q["operationId"].strip())
            if "expectedRevision" in q:
                require(type(q["expectedRevision"]) is int and q["expectedRevision"] > 0)
        require(set(q) <= allowed and isinstance(q["data"], dict))
        encode(q)
        return
    require(a in ACTIONS[r])
    if r in {"sync","import"}:
        allowed={"data"} if a=="reconcile" else {"scope","data"}
    elif r=="export":
        allowed={"filters","mode","limit","maxChars","cursor","cutoff","asOf","target","format"}
    elif a=="query":
        allowed={"filters","mode","limit"}
        if r in {"timeline","content","annotation"}:
            allowed.update({"maxChars","cursor","cutoff","asOf"})
        else:
            require(q.get("mode","brief") in {"brief","stats"})
            require(set(q.get("filters",{})) <= {"platform","sourceId","tag","text"})
    elif a=="get":
        allowed={"id","version"}
        if r=="source":
            allowed.add("mode")
            require(q.get("mode","brief")=="brief")
        if r in {"content","annotation","event"}:
            allowed.update({"cutoff","asOf"})
        if r in {"content","annotation"}:
            allowed.update({"mode","maxChars","acquisitionId"})
            require(q.get("mode")!="stats")
    elif a=="preview":
        allowed={"id","operation","expectedRevision"}
    else:
        allowed={"id","expectedRevision"}
        if a in {"create","update","resolve","append"}:
            allowed.add("data")
    if a not in READ:
        allowed.add("operationId")
        if a in {"commit","resume","purge"}:
            allowed.add("manifest")
    require(set(q) <= allowed | {"resource","action"})
    require(q.get("mode", "brief") in {"brief", "stats", "full", "original"})
    for k in ("id", "operationId", "acquisitionId", "cursor"):
        if k in q:
            require(isinstance(q[k], str) and q[k].strip())
    for k in ("version", "expectedRevision", "limit", "maxChars"):
        if k in q:
            require(type(q[k]) is int and q[k] > 0)
    filters = q.get("filters", {})
    require(isinstance(filters, dict) and set(filters) <= FILTERS)
    for name,field in filters.items():
        values=field if isinstance(field,list) else [field]
        require(values and all(isinstance(item,str) and item for item in values))
        if name=="expand":
            require(field=="members")
    if "scope" in q:
        require(isinstance(q["scope"],dict))
    if r=="sync" and "data" in q:
        require(isinstance(q["data"],dict))
        fields={"attemptId","job","outcome","basis"} if a=="reconcile" else {"job","price","caps"}
        require(set(q["data"])<=fields)
    if a=="get":
        require("cursor" not in q and not filters)
    for k in ("asOf", "cutoff"):
        if k in q:
            instant(q[k])
    for key in ("start", "end"):
        if key in filters:
            instant(filters[key])
    if "start" in filters and "end" in filters:
        require(instant(filters["start"]) < instant(filters["end"]))
    if a in {"get", "update", "remove", "restore", "enable", "disable", "purge", "resolve"}:
        require("id" in q)
    if q.get("mode") == "original":
        require(r in {"content", "annotation"} and a == "get")
        ctx.check(q, "original")
        require("version" in q and "acquisitionId" in q and "maxChars" not in q)
    if a not in READ:
        ctx.check(q, r + "." + a)
        require("operationId" in q)
        if a in {"update", "remove", "restore", "enable", "disable", "purge", "resolve"}:
            require("expectedRevision" in q)
    encode(q)


def error(code):
    return {"error": {"code": code, "retry": {"cursor_invalid": "restart_query",
            "stale_preview": "preview", "commit_unknown": "reconcile"}.get(code, "stop")}}
