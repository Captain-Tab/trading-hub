"""原始资料决定可见范围，逐条核对决定证据方向。"""
from datetime import date

from tools.research_core import instant
from .company import compatible_period
from .conditions import compare, validate

KEY = ("accession", "version", "location")
CONTENT_KEY = ("resource", "id", "version", "acquisitionId")
DIRECTIONS = ("support", "oppose", "unknown")


def reference_key(row):
    if row.get("resource") == "content":
        if type(row.get("version")) is not int or not all(
                isinstance(row.get(k), str) for k in ("id", "acquisitionId")):
            return ()
        return tuple(row.get(name) for name in CONTENT_KEY)
    if "resource" in row:
        return ()
    key = tuple(row.get(name) for name in KEY)
    return key if all(isinstance(v, str) for v in key) else ()


def visible_sources(sources, cutoff, as_of=None):
    end = instant(cutoff)
    replay = instant(as_of) if as_of else None
    selected = {}
    for source in sources:
        if instant(source["knownAt"]) >= end:
            continue
        if replay and (not source.get("collectedAt") or instant(source["collectedAt"]) >= replay):
            continue
        key = reference_key(source)
        if not key or not all(key) or (key in selected and selected[key] != source):
            raise ValueError("原始资料定位缺失或不唯一")
        selected[key] = source
    return selected


def matched_source(ref, selected):
    source = selected.get(reference_key(ref))
    if not source or not compatible_period(source):
        return None
    if "value" in ref and ("value" not in source or isinstance(ref["value"], bool) or ref["value"] != source["value"]):
        return None
    return source


def reviewed_source(ref, selected):
    if not isinstance(ref, dict) or ref.get("direction") not in DIRECTIONS:
        return None
    if not isinstance(ref.get("reason"), str) or not ref["reason"].strip():
        return None
    return matched_source(ref, selected)


def valid_review_time(review, source, cutoff, as_of, due=None):
    if not isinstance(review.get("checkedAt"), str):
        return False
    try:
        checked = instant(review["checkedAt"])
    except ValueError:
        return False
    return ((due is None or checked.date() >= due) and instant(source["knownAt"]) <= checked
            and (cutoff is None or checked < instant(cutoff))
            and (as_of is None or checked < instant(as_of)))


def supported_review(review, selected, cutoff, as_of=None, due=None):
    source = reviewed_source(review, selected)
    if not source or review["direction"] != "support" or not review.get("checkedAt"):
        return False
    return valid_review_time(review, source, cutoff, as_of, due)


def pending_review(rule, cutoff, selected, as_of=None, refs=None):
    due = date.fromisoformat(rule["date"])
    if cutoff is None or due > instant(cutoff).date():
        return False
    review = rule.get("review")
    if isinstance(review, dict) and review.get("metric", rule.get("metric")) != rule.get("metric"):
        return True
    if refs is None:
        return not supported_review(review, selected, cutoff, as_of, due)
    source = reviewed_source(review, selected)
    if not source or not review.get("checkedAt") or not valid_review_time(review, source, cutoff, as_of, due):
        return True
    # 已核实的反证也完成了复查，不能把反对误写成尚未核对。
    return not any(reference_key(r) == reference_key(review) and r["direction"] == review["direction"] for r in refs)


def evaluate_claims(claims, sources, cutoff, as_of=None, *, origins=None):
    selected = visible_sources(sources, cutoff, as_of)
    seen, results = set(), []
    for claim in claims:
        scope = ("subject",) if "subject" in claim else ("instrument", "period")
        if (not all(isinstance(claim.get(k), str) and claim[k].strip() for k in ("id", "text", *scope))
                or claim["id"] in seen or ("subject" in claim and "instrument" in claim)
                or claim.get("kind") not in ("fact", "hypothesis", "prediction")):
            raise ValueError("主张编号重复或缺少研究范围")
        if "condition" in claim:
            validate(claim["condition"])
        if claim["kind"] == "prediction" and "condition" not in claim:
            raise ValueError("预测须指定数值条件")
        seen.add(claim["id"])
        origin = (origins or {}).get(claim["id"])
        results.append(evaluate_claim(claim, selected, cutoff, as_of, origin))
    return results


def check_reference(claim, ref, selected, cutoff, as_of, origin):
    if not isinstance(ref, dict):
        return None, "引用无效"
    condition = claim.get("condition")
    source = matched_source(ref, selected) if condition else reviewed_source(ref, selected)
    if not source:
        return None, "引用不可见、版本、位置、期间或原值不符，或缺少核对理由"
    if "checkedAt" in ref and not valid_review_time(ref, source, cutoff, as_of):
        return None, "核对时间越界"
    content = source.get("resource") == "content"
    if content:
        if condition or claim.get("subject") not in source["subjects"]:
            return None, "资料对象不符或缺少结构化数值"
        if origin and any(source["id"] == b["id"] or source["digest"] == b["digest"]
                          for b in origin.get("bindings", [origin])):
            return None, "原始观点不能自证"
    elif ("instrument" not in claim or any(source[k] != claim[k] for k in ("instrument", "period"))
          or source.get("unit") != claim.get("unit")):
        return None, "对象、期间或单位不可比"
    keys = CONTENT_KEY if content else KEY
    checked = {k: ref[k] for k in (*keys, "checkedAt") if k in ref}
    if condition:
        issued = instant(origin["knownAt"]) if claim["kind"] == "prediction" and origin else None
        result = compare(condition, source, issued)
        if not result:
            return None, "指标、数值或完整观察期不符"
        checked.update(result)
    else:
        checked.update({k: ref[k] for k in ("direction", "reason", "value") if k in ref})
    if content:
        checked["digest"] = source["digest"]
    return checked, None


def source_directions(refs):
    # 同一编号可有多版，某一版又可能以其他编号转载。合并两种关联，避免引用顺序影响计数。
    groups = []
    for ref in refs:
        keys = ({"accession": ref["accession"]} if "accession" in ref
                else {"id": ref["id"], "digest": ref["digest"]})
        identity = set(keys.items())
        sides = {ref["direction"]}
        remaining = []
        for known, directions in groups:
            if identity.isdisjoint(known):
                remaining.append((known, directions))
            else:
                identity.update(known)
                sides.update(directions)
        groups = [*remaining, (identity, sides)]
    return [sides for _, sides in groups]


def evaluate_claim(claim, selected, cutoff, as_of, origin):
    gaps = claim.get("gaps", [])
    if not isinstance(gaps, list) or any(not isinstance(g, str) for g in gaps):
        raise ValueError("主张缺口须为文字列表")
    refs, gaps = [], list(gaps)
    missing_origin = (claim["kind"] == "prediction" or "origin" in claim) and not origin
    if missing_origin:
        gaps.append("主张出处不可见或对象不匹配")
    for ref in ([] if missing_origin else claim.get("refs", [])):
        checked, gap = check_reference(claim, ref, selected, cutoff, as_of, origin)
        if gap:
            gaps.append(gap)
            continue
        if checked not in refs:
            refs.append(checked)
    directions = source_directions(refs)
    if not refs and not gaps:
        gaps.append("缺少已核对的引用")
    if any({"support", "oppose"} <= group for group in directions):
        gaps.append("同源核对结果矛盾")
    # 复查只能引用本项已核实的依据，不能用另一主张的结论解除到期。
    tests = claim.get("tests", [])
    if any(pending_review(rule, cutoff, selected, as_of, refs) for rule in tests):
        gaps.append("到期未核，待复查")
    sides = set().union(*directions) - {"unknown"}
    status = "unknown"
    if not gaps and sides:
        status = "conflict" if len(sides) > 1 else next(iter(sides))
    fields = ("id", "subject", "condition", "kind", "text", "instrument", "period", "unit", "alternative", "tests")
    result = {k: claim[k] for k in fields if k in claim}
    if origin:
        result["origin"] = origin
    return dict(result, refs=refs, sourceCount=len(directions), status=status, gaps=gaps)
