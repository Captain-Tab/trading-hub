"""仅按业务资料选择待核问题。财务信号不替代产品进度证明。"""
from math import isfinite

INDUSTRIES = ("upstream_material", "component_supplier", "equipment_test", "foundry_osat",
              "fabless_designer", "system_integrator", "infrastructure_power",
              "hyperscaler_platform", "software_application", "value_cyclical", "other")
BUSINESSES = INDUSTRIES + ("memory", "equipment", "manufacturing", "royalty", "diversified", "unknown")
PHASES = ("rnd", "sampling", "qualification", "volume_ramp", "steady_state", "decline")
STAGE_NAMES = {"certification": "qualification", "ramp": "volume_ramp", "mature": "steady_state"}
STAGES = PHASES + tuple(STAGE_NAMES) + ("unknown",)
FINANCIALS = ("general", "bank", "insurer", "broker", "financial_other", "real_estate", "reit", "utility")
REGULATED = {"bank", "insurer", "broker", "financial_other"}
SIC_GROUPS = ((6000, 6199, "bank"), (6200, 6299, "broker"), (6300, 6419, "insurer"),
              (6500, 6599, "real_estate"), (6798, 6798, "reit"), (6700, 6799, "financial_other"),
              (4900, 4999, "utility"))
BOTTLENECKS = ("now", "filling", "coming", "monopoly_not_bottleneck", "diluted_exposure",
               "resolving", "not_bottleneck", "unknown")
EARLY = {"rnd", "sampling", "qualification"}
SIGNALS = {"profit_ttm", "growth_pct", "pe_ttm", "profit_growth_pct"}
ROLES = ("chokepoint", "price_setter_anchor", "downstream_platform", "integrator_or_commodity",
         "diluter_or_story", "non_ai_compounder")
RISKS = ("moonshot", "rerating", "western_twin", "binary_restructuring", "steady_compounder", "anchor", "avoid")
RAMP_GROWTH = 25
LOW_GROWTH = 10
PE_CYCLE_LIMIT = 12
PROFIT_SPIKE = 100


def financial_type(sic, financial):
    if financial not in FINANCIALS + ("auto",):
        raise ValueError("未知财务类型")
    if sic is None:
        return "general" if financial == "auto" else financial
    if not str(sic).isascii() or not str(sic).isdigit() or len(str(sic)) != 4:
        raise ValueError("SIC 须为四位数字")
    inferred = next((name for low, high, name in SIC_GROUPS if low <= int(sic) <= high), "general")
    if financial not in ("auto", inferred):
        raise ValueError("财务类型与 SIC 不一致，先核对发行人")
    return inferred


def screen(indicators):
    if not isinstance(indicators, dict) or indicators.keys() - SIGNALS:
        raise ValueError("财务信号字段不支持")
    for value in indicators.values():
        if value is not None and (type(value) not in (int, float) or not isfinite(value)):
            raise ValueError("财务信号须为有限数值")
    profit, growth = indicators.get("profit_ttm"), indicators.get("growth_pct")
    pe, change = indicators.get("pe_ttm"), indicators.get("profit_growth_pct")
    if profit is None or growth is None:
        return "unknown"
    if profit <= 0:
        if growth >= RAMP_GROWTH:
            return "ramp"
        return "loss_no_growth" if growth < LOW_GROWTH else "loss_transition"
    if pe is not None and 0 < pe <= PE_CYCLE_LIMIT and change is not None and change >= PROFIT_SPIKE:
        return "cyclical_high"
    return "operating"


def select(subject, business, stage, financial, sic, indicators, bottleneck, role, risk):
    if subject in ("account", "etf", "industry"):
        if (business, stage, financial, sic, indicators, bottleneck, role, risk) != (
                "unknown", "unknown", "auto", None, None, "unknown", None, None):
            raise ValueError("只有公司接受业务、阶段和财务条件")
        return ([subject] if subject != "industry" else ["industry", "supply", "challenge"]), {}
    if subject != "company" or business not in BUSINESSES or stage not in STAGES or bottleneck not in BOTTLENECKS:
        raise ValueError("未知对象、业务、阶段或瓶颈状态")
    if role not in (*ROLES, None) or risk not in (*RISKS, None):
        raise ValueError("未知角色或风险类型")
    kind = financial_type(sic, financial)
    phase = STAGE_NAMES.get(stage, stage)
    signal = screen(indicators) if indicators is not None else "unknown"
    route = dict(financial=kind, financialBasis="sic" if sic is not None else "explicit" if financial != "auto" else "default",
                 productStage=phase, screen=signal, bottleneck=bottleneck, role=role, risk=risk)
    follow_up = (["role_" + role] if role else []) + (["risk_" + risk] if risk else []) + ["challenge"]
    if kind in REGULATED:
        if business not in ("other", "unknown") or phase != "unknown" or bottleneck != "unknown" or role:
            raise ValueError("金融主体与实业产品请分开核对")
        route["screen"] = "not_applicable"
        return ["identity", "financial", kind] + follow_up, route

    cards = ["identity", "company", "funding", kind]
    if business not in ("unknown", "other"):
        if business not in ("software_application", "value_cyclical", "royalty", "diversified"):
            cards.append("supply")
        if business == "manufacturing":
            cards.append("capacity")
        elif business in ("equipment", "equipment_test"):
            cards.append("equipment_test")
        elif business == "memory" and phase in EARLY | {"unknown"}:
            cards.append("component_supplier")
        else:
            cards.append(business)
    if phase != "unknown":
        cards.append(phase)
    if signal != "unknown":
        cards.append("screen_" + signal)
    if bottleneck != "unknown":
        cards.append("constraint_" + bottleneck)
    return cards + follow_up, route
