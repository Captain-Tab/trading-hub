"""快照确定候选版本，交付时仍检查当前限制。"""
import base64
import json
from .contracts import instant, require
from .storage import current
from .versions import active, evidence


def visible(db,row,q,snapshot):
    as_of=instant(q["asOf"]) if "asOf" in q else None
    cutoff=instant(q["cutoff"]) if "cutoff" in q else None
    require(row and row["since"]<=snapshot,"not_found")
    if as_of:
        require(row["effective"]<as_of,"late_evidence")
    info=json.loads(row["payload"])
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
