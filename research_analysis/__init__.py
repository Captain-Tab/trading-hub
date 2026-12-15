"""在已选资料上核对研究判断，不取数、不保存。"""
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite

from research_knowledge import checklist
from tools.research_core import instant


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
