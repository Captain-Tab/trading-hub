import json
from .storage import current, save
from .versions import evidence
from .contracts import instant, require


def event_get(db,key,version,as_of=None):
    row=current(db,"event",key,version)
    require(row and not row["restricted"],"missing_evidence")
    event=json.loads(row["payload"])
    require(event["id"]==key and event["version"]==version)
    if as_of:
        require(max(row["effective"],instant(event["knownAt"]))<as_of,"late_evidence")
    bindings=event.get("bindings")
    require(bindings and [part["id"] for part in bindings]==event["evidenceIds"]
            and event.get("previousVersion")==((version-1) or None)
            and event["author"]==row["source"],"missing_evidence")
    for part in bindings:
        post=current(db,"content",part["id"],part["version"])
        entry=evidence(db,post,as_of,part["acquisitionId"])
        require(entry["digest"]==part["digest"] and post["source"]==event["author"]
                and post["published"]<=instant(event["knownAt"]),"restricted")
    return event


def append(db,data,at):
    key=data["id"]
    known=instant(data["knownAt"])
    require(instant(data["occurredAt"])<=known and data["evidenceIds"])
    require(all(data[x] for x in ("type","claim","subject")))
    old=current(db,"event",key)
    last=old["version"] if old else 0
    require(type(data["version"]) is int and data["version"]==last+1,"revision_conflict")
    require(data.get("previousVersion",last or None)==(last or None),"revision_conflict")
    author=data.get("author")
    if last:
        prev=event_get(db,key,last)
        require(instant(prev["knownAt"])<=known)
        require(author in (None,prev["author"]))
        author=prev["author"]
    bindings=[]
    for ref in data["evidenceIds"]:
        post=current(db,"content",ref)
        entry=evidence(db,post)
        require(post["published"] and post["published"]<=known)
        author=author or post["source"]
        require(post["source"]==author,"identity_conflict")
        bindings.append(dict(id=ref,version=post["version"],acquisitionId=entry["id"],digest=entry["digest"]))
    payload=dict(data,author=author,bindings=bindings,previousVersion=last or None)
    return save(db,"event",key,payload,at,source=author,links=[(p["id"],"evidence") for p in bindings])
