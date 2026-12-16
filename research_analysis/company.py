"""公司快照、指标及方法库的适配。"""
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite
import re

from research_knowledge import checklist
from tools.research_core import instant, valid_metric_period, symbol


def growth_percent(value, unit):
    if value is None or unit not in ("ratio", "percent"):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("增速必须为有限数值") from error
    if not number.is_finite() or not isfinite(number):
        raise ValueError("增速必须为有限数值")
    return float(number * 100 if unit == "ratio" else number)


def company_method(cutoff, *, growth=None, unit=None, profit_ttm=None, stage="unknown",
                   business="unknown", sic=None, historical=False):
    day = instant(cutoff).date()
    percent = growth_percent(growth, unit)
    selected = checklist("company", business=business, stage=stage, sic=sic,
                         indicators=dict(growth_pct=percent, profit_ttm=profit_ttm),
                         as_of=day if historical else None)
    return {**selected, "growth_pct": percent, "cards": [card["id"] for card in selected["cards"]],
            "questions": [check["question"] for card in selected["cards"] for check in card["checks"]],
            "retrospective": day < date.fromisoformat(selected["effective"])}


# 仅定位原文中的名称线索，不推断证券代码、订单或供货份额。
# 保留词内点号，避免将企业名的前缀或后缀绑定给另一家公司。
SENTENCE = re.compile(r"(?:[^.!?;\n。！？；]|(?<=\w)\.(?=\w))+")
NAME_WORD = r"[A-Z](?:[A-Za-z0-9&-]|\.(?=[A-Za-z0-9])){1,50}"
NAME = re.compile(rf"{NAME_WORD}(?:[ \t]+{NAME_WORD}){{0,4}}\b(?!\.\w)")
SEPARATOR = re.compile(r",\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+")
PURCHASE = re.compile(r"\b(?:purchas(?:e|ed)|buy|bought|procur(?:e|ed)|sourc(?:e|ed))\b[^.;\n]{0,100}?\bfrom\s+"
                      r"|\b(?:suppliers|vendors) include\s+", re.I)
HARDWARE = re.compile(rf"(?<!\.)\b({NAME_WORD})\s+(?:GPU|CPU|TPU|ASIC)s?\b")
BRAND = re.compile(r"(?<!\.)\b([A-Z]{2,10})\s+[A-Z][a-z][A-Za-z0-9-]+(?=\s*,)")
CN_PURCHASE = re.compile(r"[从向]([\u4e00-\u9fffA-Za-z0-9]{2,32}?(?:公司|集团))采购")
UNCERTAIN = re.compile(r"\b(?:not|never|no|may|might|could|would|if|formerly|ceased|stopped|without)\b"
                       r"|n['’]t\b|没有|不再|并未|未向|未从|可能|计划|拟向|拟从|停止|假如|如果",re.I)


def text_lead_occurrences(text):
    for sentence in SENTENCE.finditer(text):
        part = sentence.group()
        if UNCERTAIN.search(part):
            continue
        names = {m.start(1):m.group(1) for pattern in (HARDWARE,CN_PURCHASE) for m in pattern.finditer(part)}
        # 混合设备清单也可能写成厂商缩写加产品名，只在邻项有明确设备类别时采纳。
        for brand in BRAND.finditer(part):
            separator = SEPARATOR.match(part,brand.end())
            if separator and HARDWARE.match(part,separator.end()):
                names[brand.start(1)] = brand.group(1)
        for cue in PURCHASE.finditer(part):
            pos = cue.end()
            while match := NAME.match(part,pos):
                names.setdefault(pos,match.group())
                separator = SEPARATOR.match(part,match.end())
                if not separator:
                    break
                pos = separator.end()
        for pos,name in sorted(names.items()):
            yield name, sentence.start()+pos


def text_leads(text):
    # 申报段落沿用每个名称的首次定位，本地材料按位置归并。
    seen = set()
    for name,pos in text_lead_occurrences(text):
        if name.casefold() not in seen:
            seen.add(name.casefold())
            yield name,pos


def investigation(checks, candidates, method):
    """只返回本轮需要区分的解释与取证要求，机会方向由研究者核实。"""
    if not method:
        return {}
    alerts = checks["alerts"] if checks else {}
    leads = checks["leads"] if checks else {}
    result = dict(questions=list(dict.fromkeys([*alerts.values(),*leads.values()])))
    if candidates or leads:
        cards = checklist("industry",version=method["version"])["cards"]
        result["chain"] = [card for card in cards if card["id"] == "industry"]
        result["routesToVerify"] = list(dict.fromkeys(
            entry["name"] for c in candidates for entry in (c,*c.get("additionalEvidence",[]))
            if entry["relation"] in ("technology","alternative","supplier","textLead")))
        result["alternative"] = "比较另一供应商、内部自研和不追加采购。核对份额、合同调价、交付和增量毛利。"
        result["counterexample"] = "采购额增长也可能由中间商留利或降价抵消。需求反转时检查替代路线及下游降本。"
    return result


def filing_sources(company, *, include_links=False):
    rows = []
    for filing in company["reports"] + company["announcements"]:
        meta = dict(instrument=company["instrument"], version=company["version"],
                    collectedAt=company["collectedAt"], accession=filing["accession"], form=filing["form"],
                    knownAt=filing["knownAt"], period=filing["period"], source=filing["source"])
        if filing["form"] == "424B4":
            meta.update(basis=filing["basis"], table=filing["location"])
            for quarter in filing.get("comparatives", []):
                for name, item in quarter["values"].items():
                    rows.append(dict(meta, period=quarter["period"], value=item["value"], unit=item["unit"],
                                     start=item.get("start"), location=f"comparatives/{quarter['period']}/{name}"))
        for name, item in filing["values"].items():
            row = dict(meta, location=name, value=item["value"], unit=item["unit"], start=item.get("start"))
            if name in ("cash", "debt", "assetsCurrent", "liabilitiesCurrent", "shares", "receivables", "inventory", "assets", "liabilities"):
                row["pointInTime"] = True
            rows.append(row)
        if filing.get("items"):
            rows.append(dict(meta, location="items", value=filing["items"]))
        if include_links:
            # 关系来自正文，不能沿用招股书实绩表的表名和列口径。
            source = {k:v for k,v in meta.items() if k not in ("basis","table")}
            for index,link in enumerate(filing.get("relationships",[])):
                rows.append(dict(source,location=f"relationships/{index}",section=link["location"],
                                 name=link["name"],relation=link["role"]))
            for section,text in filing.get("passages",{}).items():
                for name,pos in text_leads(text):
                    rows.append(dict(source,location=f"passages/{section}/{pos}",section=section,
                                     name=name,relation="textLead"))
    return rows


def compatible_period(source):
    return "form" not in source or valid_metric_period(
        source["location"], source["form"], source.get("start"), source["period"])


def issuer(instrument):
    return symbol(instrument) if ":" in instrument else instrument


def supply_evidence(note, company, disclosure, facts, claims):
    """从已复核的关系原表还原方向。产品及合约有效期仍须回读原文。"""
    def names(source):
        return {symbol(source["instrument"]).casefold(), source["name"].strip().casefold()}

    if not company.get("name") or not disclosure.get("name"):
        return None
    supply = note["supply"]
    own = names(company)
    other = supply["counterparty"].strip().casefold()
    if str(note.get("candidate","")).strip().casefold() not in own or other in own:
        return None
    role = supply["role"]
    if disclosure["instrument"] == company["instrument"]:
        expected = {"supplier":"customer", "customer":"supplier"}[role]
        peers = {other}
    else:
        if other not in names(disclosure) or int(company["cik"]) == int(disclosure["cik"]):
            return None
        expected, peers = role, own

    link = next((c for c in claims if c["id"] == note.get("link")), None)
    if (not link or link["kind"] != "fact" or link["status"] != "support"
            or link["instrument"] != disclosure["instrument"]):
        return None
    for fact in facts:
        if fact.get("relation") != expected or fact["name"].strip().casefold() not in peers:
            continue
        if any(ref.get("direction")=="support" and all(ref.get(k)==fact[k] for k in
               ("accession","version","location")) for ref in link["refs"]):
            return dict(disclosedBy=disclosure["instrument"], role=role,
                        counterparty=supply["counterparty"], **{k:fact[k] for k in
                        ("section","period","accession","version","location","knownAt","source")})
    return None


def check_opportunity(note, analysis, *, evidence=None):
    """检查调查优先级的依据和缺项，不评价语义、估值高低或交易方向。"""
    required = ("candidate","link","driver","transmission","alternative","pricing","counterexample","revisit")
    if not isinstance(note,dict) or set(note)-set(required)-{"supply"}:
        raise ValueError("机会复核字段无效")
    gaps = ["缺少 "+k for k in required if not isinstance(note.get(k),str) or not note[k].strip()]
    if gaps:
        return gaps
    name = note["candidate"].strip().casefold()
    if name == note["alternative"].strip().casefold():
        gaps.append("候选与替代方案相同")
    claims = {c["id"]:c for c in analysis["claims"] if c["status"]=="support" and c["kind"]=="fact"}
    link = claims.get(note["link"],{})
    driver = claims.get(note["driver"],{})
    matched = evidence is not None if "supply" in note else any(
        candidate["name"].strip().casefold()==name and candidate["relation"] not in ("investor","coMention")
        and ref.get("direction")=="support"
        and candidate["ref"].get("factLocation",candidate["ref"].get("location"))==ref["location"]
        and all(candidate["ref"].get(k)==ref[k] for k in ("accession","version"))
        for candidate in analysis["candidates"] for ref in link.get("refs",[])
    )
    if not matched or note["link"] == note["driver"]:
        gaps.append("需核实该候选的申报关系，投资或共同提及不足以证明业务联系")
    if not driver.get("condition") or not driver.get("unit"):
        gaps.append("需有单独核对且获支持的经营数值主张")
    return gaps


def relationship_counts(rows):
    """按本轮核实的身份、方向、产品与有效窗口计数，冲突先交回研究者核对。"""
    counts = dict(confirmed=0, rejected=0, insufficient=0, unchecked=0)
    states = {}
    for row in rows:
        key = tuple(row.get(k) for k in ("source", "target", "role", "product", "window"))
        status = row.get("status")
        if not all(isinstance(v,str) and v.strip() for v in key) or status not in counts:
            raise ValueError("关系段缺少身份、角色、产品、时间窗或核查状态")
        if states.setdefault(key,status) != status:
            raise ValueError("相同关系段须先核对最终状态")
    for status in states.values():
        counts[status] += 1
    checked = len(states) - counts["unchecked"]
    return dict(counts,total=len(states),checked=checked,
                rate=counts["confirmed"]/checked if checked else None)
