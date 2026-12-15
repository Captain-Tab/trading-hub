"""公司快照、指标及方法库的适配。"""
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite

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
    return result


def filing_sources(company):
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
    return rows


def compatible_period(source):
    return "form" not in source or valid_metric_period(
        source["location"], source["form"], source.get("start"), source["period"])


def issuer(instrument):
    return symbol(instrument) if ":" in instrument else instrument
