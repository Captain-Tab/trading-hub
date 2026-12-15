"""通过公共只读入口解析固定版本。原始观点和验证材料分别绑定。"""
from research_data import AccessContext, execute
from tools.research_core import ROOT, instant

from .company import issuer
from .evidence import evaluate_claims


def lookup(ref, cutoff, as_of, root):
    resource = ref.get("resource")
    request = dict(resource=resource, action="get", id=ref.get("id"), version=ref.get("version"),
                   cutoff=instant(cutoff).isoformat().replace("+00:00", "Z"))
    if as_of is not None:
        request["asOf"] = instant(as_of).isoformat().replace("+00:00", "Z")
    if resource == "content":
        request.update(acquisitionId=ref.get("acquisitionId"), mode="brief")
    elif resource != "event":
        return None
    result = execute(request, context=AccessContext(root=root))
    return result if result.get("phase") == "complete" else None


def material(ref, cutoff, as_of, root):
    if not isinstance(ref, dict) or ref.get("resource") != "content":
        return None
    item = lookup(ref, cutoff, as_of, root)
    if not item or not item.get("published"):
        return None
    known = max(item["published"], item.get("publishedRevision", item["published"]), key=instant)
    if instant(known) >= instant(cutoff):
        return None
    return dict(resource="content", id=item["id"], version=item["version"], acquisitionId=item["acquisitionId"],
                digest=item["sha256"], knownAt=known, collectedAt=item["acquired"],
                subjects=[item["sourceId"], *item["entityIds"]])


def resolve_origin(ref, subject, cutoff, as_of, root):
    if not isinstance(ref, dict):
        return None
    if ref.get("resource") == "content":
        row = material(ref, cutoff, as_of, root)
        if not row or subject not in row["subjects"]:
            return None
        return {k: row[k] for k in ("resource", "id", "version", "acquisitionId", "digest", "knownAt")}
    event = lookup(ref, cutoff, as_of, root)
    if not event or subject != event["subject"]:
        return None
    for binding in event["bindings"]:
        row = material(dict(binding, resource="content"), cutoff, as_of, root)
        if not row or instant(row["knownAt"]) > instant(event["knownAt"]):
            return None
    return dict(resource="event", id=event["id"], version=event["version"],
                knownAt=event["knownAt"], bindings=event["bindings"])


def review(claims, sources, cutoff, as_of=None, *, root=ROOT, instrument=None):
    origins, rows = {}, list(sources)
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("主张须为对象")
        if instrument is not None and "subject" in claim:
            raise ValueError("公司入口需要证券和期间")
        if instrument is not None and claim.get("instrument") != instrument:
            # 其他证券无法匹配本次快照，保留其余主张的核对结果。
            continue
        if "origin" in claim:
            subject = issuer(claim["instrument"]) if "instrument" in claim else claim.get("subject")
            origins[claim["id"]] = resolve_origin(claim["origin"], subject, cutoff, as_of, root)
        if "subject" in claim:
            for ref in claim.get("refs", []):
                row = material(ref, cutoff, as_of, root)
                if row:
                    rows.append(row)
    return evaluate_claims(claims, rows, cutoff, as_of, origins=origins)
