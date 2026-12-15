"""从本地版本化方法文档选择研究问题。无网络、存储和判断副作用。"""
from datetime import date
from pathlib import Path

from .routing import BUSINESSES, STAGES, select

VERSION = "v2"
EFFECTIVE = date(2026, 12, 15)
V1_BUSINESSES = ("unknown", "other", "manufacturing", "equipment", "memory")
V1_STAGES = ("unknown", "certification", "ramp", "mature")
COLUMNS = ("question", "evidence", "counterexample", "missing")


class MethodUnavailable(ValueError):
    """所选日期没有适用的方法版本。"""


def _v1_select(subject, business, stage):
    if business not in V1_BUSINESSES or stage not in V1_STAGES:
        raise ValueError("业务类型或阶段不在方法目录中")
    if subject == "account":
        if business != "unknown" or stage != "unknown":
            raise ValueError("账号方法不接受公司参数")
        return ["account"]
    if subject != "company":
        raise ValueError("研究对象须为 company 或 account")
    cards = ["company"]
    if business in ("unknown", "other"):
        return cards
    cards.append("supply")
    if stage == "unknown":
        return cards
    cards.append(stage)
    if stage != "certification" and business in ("equipment", "memory"):
        cards.append(business)
    return cards


ROOT = Path(__file__).parent
INHERITED = {"company":"company", "account":"account", "qualification":"certification",
             "steady_state":"mature", "volume_ramp":"ramp", "memory":"memory", "equipment_test":"equipment"}


def _card(key, title, lines):
    checks = []
    for line in lines:
        if not line.startswith("|") or line.startswith(("| 问题 |", "|---")):
            continue
        fields = [field.strip() for field in line.split("|")[1:-1]]
        if len(fields) != len(COLUMNS) or not all(fields):
            raise ValueError(f"方法条目缺列或包含空值 {key}")
        checks.append(dict(zip(COLUMNS, fields)))
    if not checks:
        raise ValueError(f"方法无核查问题 {key}")
    return dict(id=key, title=title, checks=checks)


def _catalog(version):
    names = INHERITED if version == "v2" else {p.stem:p.stem for p in (ROOT/"v1").glob("*.md")}
    cards = {}
    for key, name in names.items():
        lines = (ROOT/"v1"/(name + ".md")).read_text(encoding="utf-8").splitlines()
        cards[key] = _card(key, lines[0].removeprefix("# "), lines[1:])
    if version == "v2":
        for path in sorted((ROOT/"v2").glob("*.md")):
            for section in path.read_text(encoding="utf-8").split("\n## ")[1:]:
                title, *lines = section.splitlines()
                key, label = title.split(" ", 1)
                if key in cards:
                    raise ValueError(f"方法重复 {key}")
                cards[key] = _card(key, label, lines)
    return cards


def checklist(subject, *, business="unknown", stage="unknown", as_of=None, version=VERSION,
              financial="auto", sic=None, indicators=None, bottleneck="unknown", role=None, risk=None):
    """返回问题与选择依据，as_of 仅限制方法日期，不改变证据可见性。"""
    if version not in ("v1", "v2") or (as_of is not None and (type(as_of) is not date or as_of < EFFECTIVE)):
        raise MethodUnavailable("指定日期没有可用的方法版本")
    if version == "v1":
        if (financial, sic, indicators, bottleneck, role, risk) != ("auto", None, None, "unknown", None, None):
            raise ValueError("v1 不支持附加筛选参数")
        ids, route = _v1_select(subject, business, stage), {}
    else:
        ids, route = select(subject, business, stage, financial, sic, indicators, bottleneck, role, risk)
    cards = _catalog(version)
    return dict(subject=subject, business=business, stage=stage, version=version,
                effective=EFFECTIVE.isoformat(), cards=[cards[key] for key in ids], **route)
