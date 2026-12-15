"""只比较已匹配的单一指标。文本不参与数值判定。"""
from datetime import date
from decimal import Decimal
from operator import eq, ge, gt, le, lt, ne

from tools.research_core import instant

OPERATORS = {">": gt, ">=": ge, "<": lt, "<=": le, "==": eq, "!=": ne}


def finite(value):
    return type(value) in (int, float) and Decimal(str(value)).is_finite()


def validate(condition):
    if (not isinstance(condition, dict) or set(condition) != {"metric", "operator", "threshold"}
            or not isinstance(condition["metric"], str) or not condition["metric"].strip()
            or not isinstance(condition["operator"], str) or condition["operator"] not in OPERATORS
            or not finite(condition["threshold"])):
        raise ValueError("指标、比较符或有限阈值无效")


def compare(condition, source, issued=None):
    metric, op, threshold = condition["metric"], condition["operator"], condition["threshold"]
    value = source.get("value")
    if metric != source["location"] or not source.get("unit") or not finite(value):
        return None
    if issued is not None:
        # 同日无法证明整个期间在发言后，保守留空。
        end = date.fromisoformat(source["period"])
        if not source.get("start") and not source.get("pointInTime"):
            return None
        start = date.fromisoformat(source.get("start") or source["period"])
        if not (issued.date() < start <= end <= instant(source["knownAt"]).date()):
            return None
    passed = OPERATORS[op](Decimal(str(value)), Decimal(str(threshold)))
    return dict(value=value, direction="support" if passed else "oppose",
                reason=f"{metric} {value} {op} {threshold}（{source['unit']}）" + ("成立" if passed else "不成立"))
