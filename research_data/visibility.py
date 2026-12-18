"""快照确定候选版本，交付时仍检查当前限制。"""
import base64
import json
from .contracts import instant, require
from .storage import current
from .versions import active, evidence


def publication_window(stamp,precision):
    first=instant(stamp)
    return first,first[:19]+".999999Z" if precision=="second" else first


def x_publication(db,row,info,as_of,snapshot,q):
    # 保留版本的原始排序时间，只用当前快照可见的官方原件细化这一秒。
    stamp=row["published"]
    precision="second"
    if active(db,"channel","x-api"):
        for record in db.execute("""SELECT * FROM acquisitions WHERE kind='content' AND item=?
                                   AND version=? AND channel='x-api' AND rev<=? ORDER BY acquired,id""",
                                 (row["id"],row["version"],snapshot)):
            if as_of and record["acquired"]>=as_of:
                continue
            evidence(db,row,as_of,record["id"],snapshot)
            raw=json.loads(record["raw"])
            exact=raw.get("post",{}).get("created_at") or raw.get("created_at")
            if exact and instant(exact)[:19]==stamp[:19]:
                stamp,precision=instant(exact),"exact"
                break
    first,last=publication_window(stamp,precision)
    filters=q.get("filters",{})
    require("start" not in filters or first>=instant(filters["start"]),"late_evidence")
    require("end" not in filters or last<instant(filters["end"]),"late_evidence")
    require("cutoff" not in q or last<instant(q["cutoff"]),"late_evidence")
    return dict(info,published=stamp,precision=precision)


def visible(db,row,q,snapshot):
    as_of=instant(q["asOf"]) if "asOf" in q else None
    cutoff=instant(q["cutoff"]) if "cutoff" in q else None
    require(row and row["since"]<=snapshot,"not_found")
    if as_of:
        require(row["effective"]<as_of,"late_evidence")
    info=json.loads(row["payload"])
    if info.get("platform")=="x" and info.get("precision")=="second":
        info=x_publication(db,row,info,as_of,snapshot,q)
    if cutoff:
        require(row["published"] and row["published"]<cutoff,"late_evidence")
        if row["version"]>1:
            require(instant(info.get("publishedRevision",row["effective"]))<cutoff,"late_evidence")
    channel=q.get("filters",{}).get("channelId")
    channels=[channel] if isinstance(channel,str) else channel
    entry=evidence(db,row,as_of,q.get("acquisitionId"),snapshot,channels)
    info["entityIds"]=[key for key in info.get("entityIds",[]) if active(db,"entity",key)]
    if q.get("mode")=="original":
        detail=db.execute("SELECT attachments FROM acquisition_details WHERE id=?",(entry["id"],)).fetchone()
        info["attachments"]=json.loads(detail[0]) if detail else []
    return info,entry


def render(row,info,entry,q):
    mode=q.get("mode","brief")
    out=dict(id=row["id"],version=row["version"],revision=row["revision"],sourceId=row["source"],
             published=row["published"] or None,acquisitionId=entry["id"],channelId=entry["channel"],
             sha256=entry["digest"],acquired=entry["acquired"],
             entityIds=info.get("entityIds",[]),summary=None)
    if info.get("platform")=="x" and info.get("precision"):
        out.update(published=info.get("published",row["published"]),precision=info["precision"])
    if row["version"] > 1 or info.get("publishedRevision"):
        out["publishedRevision"]=info.get("publishedRevision") or row["effective"]
    if mode=="stats":
        return {}
    if row["kind"]=="annotation":
        out.update({k:info[k] for k in ("stance","eventType","references","incidental","verification") if k in info})
        out["summary"]=row["body"][:q.get("maxChars",200)]
        out["truncated"]=len(out["summary"])<len(row["body"])
        out["provider"]=row["source"]
    else:
        out["summary"]=(info.get("title") or "")[:q.get("maxChars",200)] or None
    if mode=="full":
        length=q.get("maxChars",len(row["body"]))
        out.update(text=row["body"][:length],truncated=len(row["body"])>length,
                   readChars=min(length,len(row["body"])),format=info.get("format","text"))
    if mode=="original":
        out.update(raw=base64.b64encode(entry["raw"]).decode(),sha256=entry["digest"],
                   format=entry["format"],attachments=info.get("attachments",[]))
    return out
