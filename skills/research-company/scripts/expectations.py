"""限定到一个合并收入财季。来源语义由研究者核实，程序只复查可观察条件。"""
import json
import re
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import NamedTuple
from urllib.parse import urlsplit

from judgment import resource_key
from report_archive import load_prior
from research_core import call, digest, instant, snapshots, symbol, verified
from research_data import AccessContext, execute


UNNAMED = {"unknown", "anonymous", "n/a", "na", "none", "null", "市场预期", "匿名", "未知", "未披露"}
EVENTS = ("actual", "preliminary", "restated")


class Mismatch(ValueError):
    """已有依据能确认口径不符。"""

    def __init__(self, message, observation=""):
        super().__init__(message)
        self.observation = observation


class Exclusion(NamedTuple):
    mismatch: bool
    reason: str
    observation: str = ""


def source_key(name):
    return name.strip().casefold()


def forecast_id(row):
    key = row.get("observation") if row["kind"] == "forecast" else None
    return key if isinstance(key, str) and key.strip() else ""


def require_text(mapping, *names):
    for name in names:
        if not isinstance(mapping.get(name), str) or not mapping[name].strip():
            raise ValueError("缺少 " + name)


def validate_target(target, instrument):
    symbol(instrument)
    if not instrument.endswith(":STOCK:USD"):
        raise Mismatch("仅支持 Nasdaq 美元股票")
    if not isinstance(target, dict) or set(target) != {
            "instrument", "year", "quarter", "start", "end", "metric", "currency", "scope"}:
        raise ValueError("须唯一指定财季和指标")
    require_text(target, "start", "end")
    if (target["instrument"] != instrument or target["currency"] != "USD"
            or target["metric"] != "revenue" or target["scope"] != "consolidated"):
        raise Mismatch("仅核对同一证券的美元合并收入")
    if (type(target["year"]) is not int or type(target["quarter"]) is not int
            or not 1 <= target["quarter"] <= 4):
        raise ValueError("缺少明确财年财季")
    end = date.fromisoformat(target["end"])
    days = (end - date.fromisoformat(target["start"])).days + 1
    if abs(target["year"] - end.year) > 1 or not (80 <= days <= 100 or days == 112):
        raise Mismatch("财年或单季起止日不符")
    return days


def library_record(ref, req, root):
    keys = ("id", "version", "acquisitionId", "sha256")
    if not isinstance(ref, dict) or set(ref) != set(keys):
        raise ValueError("需要资料版本及获取记录")
    require_text(ref, "id", "acquisitionId", "sha256")
    if type(ref["version"]) is not int or ref["version"] <= 0:
        raise ValueError("无效资料版本")
    query = dict(resource="content", action="get", mode="full", cutoff=req["cutoff"],
                 id=ref["id"], version=ref["version"], acquisitionId=ref["acquisitionId"])
    if req.get("asOf"):
        query["asOf"] = req["asOf"]
    item = execute(query, context=AccessContext(root=root))
    if (item.get("phase") != "complete" or item.get("truncated")
            or any(item.get(k) != ref[k] for k in keys)):
        raise ValueError("原版本受限或无法核实")
    # 回放只解读原件中已冻结的结构化记录，不能从当前请求补录数值。
    try:
        record = json.loads(item["text"])
    except (ValueError, TypeError):
        raise ValueError("原件缺少已冻结的季度记录") from None
    if not isinstance(record, dict):
        raise ValueError("记录格式无效")
    return dict(record, ref=ref, acquired=item["acquired"],
                available=item.get("publishedRevision") or item["published"])


def company_record(ref, req, root):
    require_text(ref, "companyVersion", "accession")
    key = req["instrument"]
    saved = snapshots(root, "company", "source", key, version=ref["companyVersion"], as_of=req.get("asOf"))
    data = verified(saved["data"], key)
    filing = next((row for row in data["filings"] if row["accession"] == ref["accession"]), None)
    if not filing or filing["form"] not in ("10-Q", "10-Q/A", "424B4"):
        raise ValueError("无对应单季原始申报")
    target = req["expectations"]["target"]
    metric = filing["values"]["revenue"]
    if (data["instrument"] != key or metric["unit"] != "USD" or filing["period"] != target["end"]
            or metric["start"] != target["start"]):
        raise Mismatch("申报与目标财期不符")
    value = str(metric["value"])
    return dict(kind="restated" if filing["form"].endswith("/A") else "actual", target=target,
                value=value, unit="USD", version=filing["accession"], uri=filing["source"],
                publisher=data["name"], location="values.revenue", excerpt="revenue " + value,
                published=filing["knownAt"], acquired=saved["collectedAt"], ref=ref)


def verified_input(record, kind):
    # 裸时差会被通用表格预检识别为公式，严格解析后用 UTC 前缀表示。
    offset = record.get("offset")
    if isinstance(offset, str) and re.fullmatch(r"[+-](?:[01]\d|2[0-3]):[0-5]\d", offset):
        record = dict(record, offset="UTC" + offset)
    return verified(record, kind)


def bind(item, req, root):
    if not isinstance(item, dict):
        raise ValueError("需要证据引用")
    if set(item) == {"companyVersion", "accession"}:
        record = company_record(item, req, root)
    elif set(item) == {"ref"}:
        record = library_record(item["ref"], req, root)
    elif set(item) == {"record", "digest"} and not req.get("asOf"):
        record = item["record"]
        if not isinstance(record, dict) or digest(record) != item["digest"]:
            raise ValueError("摘录版本不符")
        record = dict(verified_input(record, "expectations"), ref=None, available=None)
    else:
        raise ValueError("缺少可用原件或回放时传入外部材料")
    require_text(record, "publisher", "version", "uri", "location", "kind", "published", "excerpt")
    if source_key(record["publisher"]) in UNNAMED:
        raise ValueError("缺少具名发布方")
    uri = urlsplit(record["uri"])
    if uri.scheme != "https" or not uri.hostname or uri.username is not None or not uri.path.strip("/"):
        raise ValueError("缺少公开原文地址")
    target = req["expectations"]["target"]
    if record.get("target") != target:
        raise Mismatch("主体、期间或合并口径不符", forecast_id(record))
    days = validate_target(target, req["instrument"])
    if any(isinstance(v, (list, dict)) for k, v in record.items() if k not in ("ref", "target")):
        raise ValueError("证据字段须为单值")
    if record["kind"] in EVENTS:
        if bounds(record["published"], record.get("offset"))[1].date() < date.fromisoformat(target["end"]):
            raise ValueError("实绩不能早于季度结束")
        if days == 112 and record.get("weeks") != 16:
            raise Mismatch("需要单列的十六周财季")
        if record.get("weeks") is not None and (type(record["weeks"]) is not int or record["weeks"] * 7 != days):
            raise Mismatch("披露周数与财期不符")
    if record["kind"] == "consensus":
        require_text(record, "provider", "grade")
        provider = source_key(record["provider"])
        if (record["grade"] not in ("reported", "snapshot")
                or provider in UNNAMED
                or (record["grade"] == "snapshot" and provider != source_key(record["publisher"]))):
            raise ValueError("需要具名一致预期")
    for key in ("value", "low", "high", "tolerance"):
        if key in record:
            literal = str(record[key])
            if not re.search(r"(?<![0-9.+-])" + re.escape(literal) + r"(?![0-9.])",
                             record["excerpt"].replace(",", "")):
                raise ValueError("原文片段与数值不符")
    return record


def bounds(stamp, offset=None):
    if not isinstance(stamp, str):
        raise ValueError("缺少时点")
    if re.fullmatch(r"\d{4}-\d\d-\d\d", stamp):
        if isinstance(offset, str):
            offset = offset.removeprefix("UTC")
        if not isinstance(offset, str) or not re.fullmatch(r"Z|[+-](?:[01]\d|2[0-3]):[0-5]\d", offset):
            raise ValueError("日期缺少明确时区")
        start = instant(stamp + "T00:00:00" + offset)
        return start, start + timedelta(days=1) - timedelta(microseconds=1)
    if "T" not in stamp or not re.search(r"(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$", stamp):
        raise ValueError("时点缺少时区")
    point = instant(stamp)
    return point, point


def publication(row):
    return bounds(row["published"], row.get("offset"))


def window(row):
    start, end = publication(row)
    for field in ("revised", "available", "frozenAt"):
        if row.get(field) is not None:
            low, high = bounds(row[field], row.get("offset"))
            if field == "revised" and high < start:
                raise ValueError("修订早于发布")
            start, end = max(start, low), max(end, high)
    if row.get("sampledAt") is not None and bounds(row["sampledAt"], row.get("offset"))[1] > start:
        raise ValueError("无法证明采样不晚于当前版本")
    return start, end


def before(left, right):
    return left[1] < right[0]


def ordered(rows):
    return sorted(rows, key=lambda r: (window(r), digest(r)))


def first_release(rows, query):
    # 先按公开时间锁定事件，同刻再按版本可见时间找回原件。
    originals = sorted((r for r in rows if r["kind"] in ("preliminary", "actual")),
                       key=lambda r: (publication(r), window(r)))
    if not originals or query.get("missingEarlier"):
        raise ValueError("首次实绩缺失，须找回原版")
    first = originals[0]
    if window(first) != publication(first):
        raise ValueError("缺失首次发布对应的实绩原件")
    if query.get("event") is not None and first["version"] != query["event"]:
        raise ValueError("指定事件缺失或已有更早披露")
    if any(not before(window(first), window(r)) and
           (r["version"] != first["version"] or amount(r) != amount(first))
           for r in originals[1:]):
        raise ValueError("初次披露时序或数值有冲突")
    if any(r["kind"] == "restated" and not before(window(first), window(r)) for r in rows):
        raise ValueError("修订前的实绩缺失")
    return first


def version_groups(rows):
    # 转述同一版本以最早可证的披露为准，转载日期不能把旧版变成最新版本。
    versions = {}
    for row in ordered(rows):
        versions.setdefault(row["version"], []).append(row)
    return versions


def select_version(rows, version=None):
    versions = version_groups(rows)
    if not versions or (version is not None and version not in versions):
        raise ValueError("缺少指定事前版本")
    groups = list(versions.values())
    if version is None and any(not before(window(group[0]), window(groups[-1][0])) for group in groups[:-1]):
        raise ValueError("预期版本先后不明")
    group = versions[version] if version else groups[-1]
    if len({amount(r) for r in group}) != 1:
        raise ValueError("同一版本数值冲突")
    return group


SCALE = {"USD": 0, "thousand": 3, "million": 6, "billion": 9}


def amount(row, key="value"):
    raw = row.get(key)
    if type(raw) not in (int, str) or not re.fullmatch(r"-?[0-9]{1,36}(?:\.[0-9]{1,24})?", str(raw)):
        raise ValueError("缺少有限的十进制原值")
    if row.get("unit") not in SCALE:
        raise Mismatch("金额量级不明")
    with localcontext() as ctx:
        ctx.prec = 80
        return Decimal(raw).scaleb(SCALE[row["unit"]])


def plain(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def delta(actual, base):
    with localcontext() as ctx:
        ctx.prec = 80
        diff = actual - base
        out = dict(actual=plain(actual), baseline=plain(base), difference=plain(diff))
        if base > 0:
            out["ratio"] = plain(diff / base)
        else:
            out["missingRatio"] = "非正基准待核"
        return out


def millions(row, key="value"):
    with localcontext() as ctx:
        ctx.prec = 80
        return amount(row, key).scaleb(-6)


def reference(row):
    keys = ("kind", "publisher", "provider", "grade", "version", "uri", "timeSource",
            "location", "published", "offset", "sampledAt", "acquired", "revised", "available",
            "frozenAt", "unit", "value", "low", "high", "weeks", "tolerance", "withdrawn", "observation", "met", "ref")
    out = {k: row[k] for k in keys if row.get(k) is not None}
    if row["kind"] == "consensus" and "sampledAt" not in out:
        out["samplingStatus"] = "unknown"
    out.update(digest=digest(row), reusable=bool(row.get("ref")))
    return out


def unavailable(kind, reason, mismatch=False):
    result = dict(kind=kind, reason=reason)
    if mismatch:
        return dict(result, status="incomparable", refs=[])
    return dict(result, status="unknown", needed="核实对应期间的可见原始版本")


def evidence_key(row):
    if row["kind"] == "consensus":
        return "consensus", source_key(row["provider"])
    if row["kind"] == "forecast":
        return "forecast", row.get("observation")
    return row["kind"], None


def bound_rows(items, refs, req, root, prior):
    """以原截止及本次权限重读旧件。临时件只能由本次重新提供。"""
    rows, rejected, blocked = {}, [], set()
    if not isinstance(items, list):
        return [], [Exclusion(False, "证据必须为列表")], blocked
    for item in items:
        try:
            row = bind(item, req, root)
            rows[digest(row)] = row
        except Mismatch as exc:
            rejected.append(Exclusion(True, str(exc), exc.observation))
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            rejected.append(Exclusion(False, "证据缺失、受限或无法绑定"))
    for ref in refs:
        try:
            if ref["reusable"]:
                source = ref["ref"]
                item = source if "companyVersion" in source else {"ref": source}
                row = bind(item, dict(req, cutoff=prior["cutoff"]), root)
                if digest(row) != ref["digest"]:
                    raise ValueError("原版本已变化")
                rows[ref["digest"]] = row
            elif req.get("asOf") or ref["digest"] not in rows:
                raise ValueError("未重新提供临时原件")
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            blocked.add(evidence_key(ref))
    return rows.values(), rejected, blocked


def candidates(section, req, root, prior, history, actual=None):
    items = req["expectations"].get(section, [])
    rows, rejected, blocked = bound_rows(items, history.get(section, []), req, root, prior)
    kinds = EVENTS if section == "events" else (section,)
    limit = bounds(req["cutoff"]) if actual is None else window(actual)
    valid = []
    for row in rows:
        try:
            if row["kind"] not in kinds:
                raise Mismatch("证据类别不符")
            if evidence_key(row) in blocked:
                continue
            span = window(row)
            if row["kind"] == "guidance" and source_key(row["publisher"]) != source_key(actual["publisher"]):
                raise Mismatch("指引发布方与公司不符")
            if row["kind"] == "consensus":
                amount(row)
                if (resource_key(row["uri"]) == resource_key(actual["uri"])
                        or source_key(row["provider"]) == source_key(actual["publisher"])):
                    raise ValueError("共识来源不独立")
            if row["kind"] in ("preliminary", "actual"):
                # 原披露能约束事件上界，修订后的数值仍须另核截止时间。
                span = publication(row)
            if not before(span, limit):
                if span[0] >= limit[1]:
                    raise Mismatch("版本不早于比较上界")
                raise ValueError("时间范围重叠")
            valid.append(row)
        except Mismatch as exc:
            rejected.append(Exclusion(True, str(exc), forecast_id(row)))
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            rejected.append(Exclusion(False, "证据缺失、受限或版本与时间无法核验", forecast_id(row)))
    return ordered(valid), sorted(rejected), bool(blocked)


def consensus_results(actual, rows, query):
    selected = query.get("provider")
    if selected is not None:
        require_text(query, "provider")
        selected = source_key(selected)
    groups = {}
    for row in rows:
        key = source_key(row["provider"])
        if selected is None or key == selected:
            groups.setdefault(key, []).append(row)
    if not groups:
        raise ValueError("缺少指定提供方")
    for _, records in sorted(groups.items()):
        provider = min(r["provider"].strip() for r in records)
        try:
            group = select_version(records, query.get("version"))
            yield dict(kind="consensus", provider=provider, status="compared",
                       result=delta(millions(actual), millions(group[0])),
                       refs=[reference(r) for r in group],
                       history=[reference(r) for r in records if r not in group])
        except (ValueError, TypeError) as exc:
            yield dict(unavailable("consensus", "该提供方缺少无冲突的可比版本", isinstance(exc, Mismatch)),
                       provider=provider)


def guidance_delta(value, row):
    with localcontext() as ctx:
        ctx.prec = 120
        if "tolerance" in row:
            mid = millions(row)
            tolerance = amount(dict(value=row["tolerance"], unit="USD")) / 100
            if not 0 <= tolerance <= 1 or mid < 0 or "low" in row or "high" in row:
                raise ValueError("无效指引范围")
            low, high = mid * (1 - tolerance), mid * (1 + tolerance)
        elif "low" in row or "high" in row:
            low, high = millions(row, "low"), millions(row, "high")
            if low > high or "value" in row:
                raise ValueError("指引区间矛盾")
            mid = (low + high) / 2
        else:
            return delta(value, millions(row))
        position = "below" if value < low else "above" if value > high else "inside"
        return dict(delta(value, mid), low=plain(low), high=plain(high), position=position,
                    boundaryDifference=plain(value - min(high, max(low, value))))


def guidance_results(actual, rows):
    groups = list(version_groups(rows).values())
    if any(not before(window(a[0]), window(b[0])) for a, b in zip(groups, groups[1:])):
        raise ValueError("指引先后不明")
    for i, group in enumerate(groups):
        if i not in (0, len(groups)-1):
            continue
        info = dict(role="original" if i == 0 else "latest", refs=[reference(r) for r in group])
        if i:
            info["history"] = [reference(r) for middle in groups[1:-1] for r in middle]
        try:
            results = [None if r.get("withdrawn") else guidance_delta(millions(actual), r) for r in group]
        except ValueError:
            yield dict(unavailable("guidance", "指引数值或范围无法核实"), **info)
            continue
        if any(result != results[0] for result in results[1:]):
            yield dict(unavailable("guidance", "同版指引数值或撤回状态冲突"), **info)
        elif results[0] is None:
            yield dict(unavailable("guidance", "指引已撤回"), **info)
        else:
            yield dict(info, kind="guidance", status="compared", result=results[0])


def forecast_result(actual, row):
    require_text(row, "observation", "condition", "frozenAt")
    if row.get("met") is not True:
        return dict(unavailable("forecast", "原条件未满足或未核实"), refs=[reference(row)])
    return dict(kind="forecast", status="compared", refs=[reference(row)],
                result=delta(millions(actual), millions(row)))


def forecasts(actual, rows, previous, excluded):
    frozen = {ref["observation"]: ref["digest"] for item in (previous or {}).get("comparisons", [])
              if item["kind"] == "forecast" for ref in item.get("refs", [])}
    observations = {}
    for row in rows:
        key = forecast_id(row)
        if not key:
            yield unavailable("forecast", "原观察编号缺失")
            continue
        observations.setdefault(key, {})[digest(row)] = row
    # 同一观察有合格版本即可核算，另一观察的缺口不能被它抵消。
    missing = {}
    for item in excluded:
        if item.observation not in observations:
            missing.setdefault(item.observation, item)
    for key in sorted(observations.keys() | missing.keys()):
        if key in missing:
            item = missing[key]
            gap = unavailable("forecast", item.reason, item.mismatch)
            yield dict(gap, observation=key) if key else gap
            continue
        versions = observations[key]
        if len(versions) != 1:
            yield dict(unavailable("forecast", "相同观察编号的预测有冲突"), observation=key)
            continue
        if key in frozen and frozen[key] not in versions:
            yield dict(unavailable("forecast", "原预测版本或条件已变化，请另立观察编号"), observation=key)
            continue
        try:
            yield forecast_result(actual, next(iter(versions.values())))
        except (ValueError, KeyError, TypeError):
            yield dict(unavailable("forecast", "缺少事前冻结值、条件或依据"), observation=key)


def compare(req, root, prior=None):
    query = req["expectations"]
    out = dict(unit="million USD", comparisons=[], excluded=[])
    try:
        target = query["target"]
        validate_target(target, req["instrument"])
        out["target"] = target
        if prior is None and "reviewOf" in req:
            prior = load_prior(root, req, req["reviewOf"])
        previous = prior["analysis"].get("expectations") if prior else None
        history = {}
        if previous:
            if previous["target"] != target:
                raise Mismatch("复查须沿用原目标")
            for ref in evidence_refs(previous):
                section = "events" if ref["kind"] in EVENTS else ref["kind"]
                history.setdefault(section, []).append(ref)
        cutoff = bounds(req["cutoff"])
        events, excluded, blocked = candidates("events", req, root, prior, history)
        out["excluded"].extend(item.reason for item in excluded)
        if blocked:
            out["comparisons"].append(unavailable("actual", "须重核原披露版本及访问权限"))
            return out
        if not events and excluded and all(item.mismatch for item in excluded):
            raise Mismatch("没有可比的已公开实绩")
        if any(not item.mismatch for item in excluded):
            raise ValueError("存在不能排序的实绩候选")
        actual = first_release(events, query)
        out.update(actual=reference(actual), coverage="specified" if query.get("event") else "earliestVerified",
                   revisions=[reference(r) for r in events if r != actual and before(window(r), cutoff)])
        initial = millions(actual)
        for revision in out["revisions"]:
            try:
                revision["change"] = delta(millions(revision), initial)["difference"]
            except ValueError:
                revision["changeMissing"] = "修订值或单位无法核实"
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError) as exc:
        out["comparisons"].append(unavailable("actual", "请核实目标财季、初版实绩及事件先后", isinstance(exc, Mismatch)))
        return out

    requested = [kind for kind in ("consensus", "guidance", "forecast") if kind in query or kind in history]
    for kind in requested or ["consensus"]:
        rows, excluded, blocked = candidates(kind, req, root, prior, history, actual)
        out["excluded"].extend(item.reason for item in excluded)
        if blocked:
            out["comparisons"].append(unavailable(kind, "须重核原比较依据及访问权限"))
        if not rows and not (kind == "forecast" and excluded):
            if not blocked:
                mismatch = bool(excluded) and all(item.mismatch for item in excluded)
                out["comparisons"].append(unavailable(kind, "缺少可比事前依据", mismatch))
            continue
        try:
            if kind == "consensus":
                out["comparisons"].extend(consensus_results(actual, rows, query))
            elif kind == "guidance":
                out["comparisons"].extend(guidance_results(actual, rows))
            else:
                out["comparisons"].extend(forecasts(actual, rows, previous, excluded))
        except (ValueError, TypeError, KeyError) as exc:
            out["comparisons"].append(unavailable(kind, "核查指定的事前基准和条件", isinstance(exc, Mismatch)))
    return out


def evidence_refs(part):
    if "actual" in part:
        yield part["actual"]
    yield from part.get("revisions", [])
    for item in part["comparisons"]:
        yield from item.get("refs", [])
        yield from item.get("history", [])


def comparison_keys(part):
    return {evidence_key(ref) for item in part["comparisons"] if item["status"] == "compared"
            for ref in item["refs"]}


def comparison_digest(part):
    # 旧档缺少派生的采样状态，回查仍按原采样时间和证据摘要判断变化。
    content = deepcopy(part)
    for ref in evidence_refs(content):
        ref.pop("samplingStatus", None)
    return digest(content)


def pricing_requirements(req, inputs, root):
    """单独收紧估值上界，估值期间不替换为已披露季度。"""
    try:
        actual = compare(req, root)["actual"]
        if set(inputs) == {"ref"}:
            inputs = library_record(inputs["ref"], req, root)
        elif req.get("asOf"):
            return {"missing": "回放需要事前定价记录"}
        else:
            inputs = verified_input(inputs, "pricing")
        require_text(inputs, "sharesAt", "sharesSource", "assumptionSource")
        limit = window(actual)
        shares = bounds(inputs["sharesAt"], inputs.get("offset"))
        if (inputs["target"] != req["expectations"]["target"]
                or not before(window(inputs), limit) or not before(shares, limit)):
            return {"missing": "股本或假设不属于该标的的事前版本"}
        params = inputs["valuation"]
        if params["currency"] != "USD" or not params.get("referencePrice"):
            return {"missing": "需要同币种事前报价"}
        parts = (inputs, params, params["referencePrice"], *params["cases"].values())
        if any("instrument" in part and part["instrument"] != req["instrument"] for part in parts):
            return {"missing": "定价依据与研究证券不符"}
        result = call("valuation", dict(params, cutoff=limit[0].isoformat().replace("+00:00", "Z")), root)
        result["basis"] = {k: inputs[k] for k in ("sharesAt", "sharesSource", "published", "assumptionSource")}
        return result
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, AttributeError):
        return {"missing": "请核实事件、股本、情景参数及事前报价"}
