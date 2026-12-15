"""原始资料决定可见范围，逐条核对决定证据方向。"""
from collections import defaultdict
from datetime import date

from tools.research_core import instant, valid_metric_period

KEY = ("accession", "version", "location")
DIRECTIONS = ("support", "oppose", "unknown")


def reference_key(row):
    return tuple(row.get(name) for name in KEY)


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
        if not all(key) or (key in selected and selected[key] != source):
            raise ValueError("原始资料定位缺失或不唯一")
        selected[key] = source
    return selected


def reviewed_source(ref, selected):
    if not isinstance(ref, dict) or ref.get("direction") not in DIRECTIONS:
        return None
    if not isinstance(ref.get("reason"), str) or not ref["reason"].strip():
        return None
    source = selected.get(reference_key(ref))
    if source and "form" in source and not valid_metric_period(
            source["location"], source["form"], source.get("start"), source["period"]):
        return None
    if source and "value" in ref and (isinstance(ref["value"], bool) or ref["value"] != source["value"]):
        return None
    return source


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


def evaluate_claims(claims, sources, cutoff, as_of=None):
    selected = visible_sources(sources, cutoff, as_of)
    seen, results = set(), []
    for claim in claims:
        if (not all(isinstance(claim.get(k), str) and claim[k].strip()
                    for k in ("id", "instrument", "period", "text")) or claim["id"] in seen
                or claim.get("kind") not in ("fact", "hypothesis")):
            raise ValueError("主张编号重复或缺少研究范围")
        seen.add(claim["id"])
        results.append(evaluate_claim(claim, selected, cutoff, as_of))
    return results


def evaluate_claim(claim, selected, cutoff, as_of):
    gaps = claim.get("gaps", [])
    if not isinstance(gaps, list) or any(not isinstance(g, str) for g in gaps):
        raise ValueError("主张缺口须为文字列表")
    refs, gaps = [], list(gaps)
    directions = defaultdict(set)
    for ref in claim.get("refs", []):
        source = reviewed_source(ref, selected)
        if not source:
            gaps.append("引用不可见、版本、位置、期间或原值不符，或缺少核对理由")
            continue
        if (any(source[k] != claim[k] for k in ("instrument", "period"))
                or source.get("unit") != claim.get("unit")):
            gaps.append("对象、期间或单位不可比")
            continue
        if "checkedAt" in ref and not valid_review_time(ref, source, cutoff, as_of):
            gaps.append("核对时间越界")
            continue
        checked = {k: ref[k] for k in (*KEY, "direction", "reason", "checkedAt", "value") if k in ref}
        if checked not in refs:
            refs.append(checked)
        directions[source["accession"]].add(ref["direction"])
    if not refs and not gaps:
        gaps.append("缺少已核对的引用")
    if any({"support", "oppose"} <= group for group in directions.values()):
        gaps.append("同源核对结果矛盾")
    # 复查只能引用本项已核实的依据，不能用另一主张的结论解除到期。
    tests = claim.get("tests", [])
    if any(pending_review(rule, cutoff, selected, as_of, refs) for rule in tests):
        gaps.append("到期未核，待复查")
    sides = set().union(*directions.values()) - {"unknown"}
    status = "unknown"
    if not gaps and sides:
        status = "conflict" if len(sides) > 1 else next(iter(sides))
    fields = ("id", "kind", "text", "instrument", "period", "unit", "alternative", "tests")
    return dict({k: claim[k] for k in fields if k in claim}, refs=refs, sourceCount=len(directions),
                status=status, gaps=gaps)
