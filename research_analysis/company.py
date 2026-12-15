"""公司快照、指标及方法库的适配。"""
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite

from research_knowledge import checklist
from tools.research_core import instant, valid_metric_period, symbol, valid_duration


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


def filing_sources(company):
    rows = []
    for filing in company["reports"] + company["announcements"]:
        meta = dict(instrument=company["instrument"], version=company["version"],
                    collectedAt=company["collectedAt"], accession=filing["accession"], form=filing["form"],
                    knownAt=filing["knownAt"], period=filing["period"], source=filing["source"])
        for name, item in filing["values"].items():
            row = dict(meta, location=name, value=item["value"], unit=item["unit"], start=item.get("start"))
            if name in ("cash", "debt", "assetsCurrent", "liabilitiesCurrent", "shares"):
                row["pointInTime"] = True
            rows.append(row)
        if filing.get("items"):
            rows.append(dict(meta, location="items", value=filing["items"]))
    return rows


def annual_profit(report):
    # 年报覆盖最近完整年度，单季和年初至今数值不能充当滚动净利润。
    if not report or not report["form"].startswith("10-K"):
        return None
    profit = report["values"].get("netIncome")
    if profit and valid_duration(report["form"], profit.get("start"), report["period"]):
        return profit["value"]
    return None


def compatible_period(source):
    return "form" not in source or valid_metric_period(
        source["location"], source["form"], source.get("start"), source["period"])


def issuer(instrument):
    return symbol(instrument) if ":" in instrument else instrument
