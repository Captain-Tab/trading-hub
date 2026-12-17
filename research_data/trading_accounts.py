"""仅通过研究库入口确认、解除或核对直接归属。"""

import json
import re
from collections import defaultdict

from .contracts import digest, instant, require
from .storage import advance, current, revision, save
from .storage.selection import version_clause


def account_key(account):
    require(set(account) == {"exchange", "network", "address"})
    require(account["exchange"] == "hyperliquid" and account["network"] in ("mainnet", "testnet"))
    require(re.fullmatch(r"0x[0-9a-fA-F]{40}", account["address"]))
    return {**account, "address": account["address"].lower()}


def social_key(social):
    require(set(social) == {"platform", "externalId"})
    require(all(isinstance(v, str) and v.strip() for v in social.values()))
    return social


def visible(row):
    return row and not any(row[k] for k in ("hidden", "restricted", "conflict"))


def source_id(db, social):
    row = db.execute("SELECT source FROM bindings WHERE platform=? AND external=?",
                     (social["platform"], social["externalId"])).fetchone()
    if not row:
        return None
    obj = current(db, "source", row["source"])
    if visible(obj) and json.loads(obj["payload"]).get("enabled"):
        return row["source"]
    return None


def endpoint(value):
    return "trader-" + digest(value)


def ensure_endpoint(db, value, at):
    key = endpoint(value)
    old = current(db, "entity", key)
    if old:
        require(visible(old) and json.loads(old["payload"]).get("tradingEndpoint") == value,
                "identity_conflict")
    else:
        save(db, "entity", key, dict(type="account", name=key, tradingEndpoint=value), at)


def change_link(db, q, at):
    data = q["data"]
    account, social = account_key(data["account"]), social_key(data["social"])
    basis = data["basis"]
    require(isinstance(basis, str) and basis.strip())
    require(source_id(db, social), "missing_target")
    left, right = endpoint(account), endpoint(social)
    key = "ownership-" + digest([left, right])
    row = current(db, "relation", key)
    old = json.loads(row["payload"]) if row else None
    require(not row or (visible(row) and old["type"] == "trading_account"), "identity_conflict")
    if "expectedRevision" in q:
        require(row and q["expectedRevision"] == row["revision"], "revision_conflict")
    base = {"account", "social", "basis"}
    if q["action"] == "revoke":
        require(set(data) == base and old and old["status"] == "confirmed")
        require("expectedRevision" in q, "revision_conflict")
        link = dict(old, status="revoked", revokedAt=at, revokeBasis=basis)
    else:
        require(set(data) <= base | {"validFrom", "validUntil", "shared"})
        shared = data.get("shared", False)
        require(type(shared) is bool)
        start = instant(data["validFrom"]) if "validFrom" in data else at
        end = instant(data["validUntil"]) if data.get("validUntil") is not None else None
        require(not end or start < end)
        link = {"type": "trading_account", "from": left, "to": right, "basis": basis,
                "status": "confirmed", "confirmedAt": at, "revokedAt": None,
                "validFrom": start, "validUntil": end, "shared": shared}
        if old:
            same = all(old[k] == link[k] for k in ("basis", "shared", "validUntil", "status"))
            if same and old["validFrom"] == (start if "validFrom" in data else old["confirmedAt"]):
                return dict(phase="complete", id=key, version=row["version"], linkRevision=row["revision"])
            require("expectedRevision" in q, "revision_conflict")
    rev = advance(db)
    ensure_endpoint(db, account, at)
    ensure_endpoint(db, social, at)
    version = save(db, "relation", key, link, at, links=[(left, "from"), (right, "to")])
    db.execute("INSERT INTO history VALUES(?,?,?,?,?)", (rev, "relation", key, q["action"], at))
    return dict(phase="complete", id=key, version=version, linkRevision=rev)


def read_endpoint(db, key):
    obj = current(db, "entity", key)
    if visible(obj):
        value = json.loads(obj["payload"]).get("tradingEndpoint")
        if value and endpoint(value) == key:
            return value
    return None


def lookup(db, q):
    data = q["data"]
    require(set(data) in ({"account", "eventTime"}, {"social", "eventTime"}))
    target = endpoint(account_key(data["account"]) if "account" in data else social_key(data["social"]))
    when = instant(data["eventTime"])
    require(when < instant(q["asOf"]))
    # 不向隐藏端披露争议状态，但保留其声明以阻断另一端错误归因。
    if not read_endpoint(db, target) or ("social" in data and not source_id(db, data["social"])):
        return {"items": [], "gaps": []}
    conditions, args = version_clause("relation", q, revision(db))
    groups = defaultdict(list)
    # 先按当时可知版本取全量直接声明，再按账户排除交叠与共管，最后才筛查询端。
    for row in db.execute("""SELECT v.id,v.version,v.payload,o.revision FROM versions v
        JOIN objects o USING(kind,id) WHERE NOT o.hidden AND NOT o.restricted AND NOT o.conflict
        AND json_extract(v.payload,'$.type')='trading_account' AND """ + " AND ".join(conditions), args):
        link = json.loads(row["payload"])
        if link.get("status") != "confirmed" or not link.get("basis"):
            continue
        if link["validFrom"] <= when and (not link["validUntil"] or when < link["validUntil"]):
            groups[link["from"]].append((row, link))
    items, gaps = [], []
    for left, pairs in groups.items():
        if not any(target in (left, link["to"]) for _, link in pairs):
            continue
        row, link = pairs[0]
        account = read_endpoint(db, left)
        if not account:
            continue
        if len(pairs) != 1 or link["shared"]:
            gaps.append("disputed_ownership")
            continue
        social = read_endpoint(db, link["to"])
        source = source_id(db, social) if social else None
        if not source:
            continue
        latest = current(db, "relation", row["id"])
        items.append(dict(link, account=account, social=social, sourceId=source, id=row["id"],
                          version=row["version"], linkRevision=row["revision"],
                          superseded=latest["version"] != row["version"]))
    return {"items": sorted(items, key=lambda item: item["id"]), "gaps": gaps}
