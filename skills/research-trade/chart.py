"""从本次研究快照输出行情与条件路径文本，不取数。"""
import json
import sys
from datetime import datetime, timezone
from decimal import localcontext
from pathlib import Path
from unicodedata import east_asian_width

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/market-data"))
from perp import STEPS, amount, normalize, validate


def price(raw):
    value = amount(raw)
    if value <= 0:
        raise ValueError("价格须为正数")
    return value


def change(value, ref):
    return f"{(value / ref - 1) * 100:+.2f}%"


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")


def cell(value):
    return " ".join(value.split()).replace("`", "｀").replace("<", "＜").replace(">", "＞")


def market(bars, ref, levels):
    lines = ["**B · 关键价位**"]
    if bars:
        last = bars[-1]
        lines.append(f"已收盘 {len(bars)} 根 · 上根开 {last['o']} 高 {last['h']} "
                     f"低 {last['l']} 收 {last['c']} · 量 {last['v']}")
    else:
        lines.append("完整 K 线不足，无法核验收盘条件。")
    lines.extend(["", "```text"])
    rows = [("现价", ref, "参考")]
    for kind, raw, origin in levels:
        if origin not in ("历史", "外推") or kind not in ("压力", "支撑"):
            raise ValueError("关键位类型或依据错误")
        rows.append((kind, price(raw), origin))
    width = max(len(str(v)) for _, v, _ in rows)
    span = max(abs(v - ref) for _, v, _ in rows) or 1
    for kind, value, origin in sorted(rows, key=lambda row: row[1], reverse=True):
        if kind == "现价":
            lines.append(f"现价  {value:>{width}} ━━━╋━━━━ ◀")
            continue
        length = round(12 * abs(value - ref) / span)
        bar = "─" * length
        lines.append(f"{kind}  {value:>{width}} ───┤ {change(value, ref):>7}  {origin}  {bar}●")
    lines.append("```")
    return "\n".join(lines)


STAGES = ("触发", "第一目标", "第二目标", "第三目标")


def plan_price(raw):
    try:
        return price(raw)
    except ValueError:
        return None


def checked_plan(plan, side, *, strict=True):
    targets = plan.get("targets", [])
    if not isinstance(targets, list) or len(targets) >= len(STAGES):
        error = "目标须为列表" if not isinstance(targets, list) else "目标数量异常"
        if strict:
            raise ValueError(error)
        return dict(entry=None, stop=None, targets=[], errors=[error])
    entry, stop = plan.get("entry"), plan.get("stop")
    previous = plan_price(entry)
    boundary = plan_price(stop)
    errors = []

    def advances(start, end):
        return end > start if side == "long" else end < start

    if entry is not None and previous is None:
        errors.append("入场价无效，方案不可执行")
        entry = None
    if stop is not None and (boundary is None or
                             (previous is not None and not advances(boundary, previous))):
        errors.append("止损无效，方案不可执行")
        stop = None

    # 保留原编号，下一目标只与上一个有效价比较。观察路径不以触发价代替入场。
    checked = []
    for index, raw in enumerate(targets, 1):
        value = plan_price(raw)
        if value is None or (previous is not None and not advances(previous, value)):
            errors.append(f"TP{index} 价格、方向或顺序无效")
            checked.append(None)
            continue
        checked.append(raw)
        previous = value
    result = dict(entry=entry, stop=stop, targets=checked, errors=errors)
    if "weights" in plan:
        result["weights"] = plan["weights"]
    return result


def plans(data, *, strict=False):
    return {side: checked_plan(data[side], side, strict=strict)
            for side in ("short", "long") if data.get(side)}


def route(plan, close, ref, checked):
    if not plan:
        return "无确认条件", [None] * 3
    trigger = price(plan["trigger"])
    condition = plan["condition"]
    targets = checked["targets"]
    if not 0 < len(condition) <= 12:
        raise ValueError("确认条件或目标数量异常")

    def meets(value):
        return ((condition == "收盘高于" and value > trigger) or
                (condition == "收盘低于" and value < trigger))

    status = "等待" if close is not None else "缺收盘数据"
    if close is not None and meets(close):
        status = "上根已确认" if meets(ref) else "上根满足，现价未满足"
    if checked["errors"]:
        status += " · " + "，".join(checked["errors"])
    values = [trigger, *(price(t) if t else None for t in targets)]
    if len(values) == len(STAGES) and values[-1] is None:
        values.pop()
    return f"{status} · {cell(condition)} {trigger}", values + [None] * (3 - len(values))


def columns(text):
    return sum(2 if east_asian_width(c) in "WF" else 1 for c in text)


def paths(data, ref, bars):
    if not bars:
        return "**B10 · 多空路径**\n\n缺收盘数据，暂不展示路径。"
    close = price(bars[-1]["c"])
    checked = plans(data, strict=True)
    sides = ("short", "long")
    routes = [route(data.get(side), close, ref, checked.get(side)) for side in sides]
    symbol = data["history"]["symbol"].split(":")[-1]
    values = [v for _, points in routes for v in points if v is not None]
    if not values:
        return "**B10 · 多空路径**\n\n无确认条件，暂不展示路径。"

    # 每层预留斜线间距，两侧使用相同的百分比比例尺。
    span = max(abs(v - ref) for v in values) or 1
    margin = max(10, *(max(len(str(v)), len(change(v, ref))) + 2 for v in values))
    mid = margin + 18

    def centered(text):
        return " " * max(0, mid - columns(text) // 2) + text

    def pair(left, right, x, y):
        return (" " * max(0, mid - x - columns(left)) + left +
                " " * (x + y - 1) + right).rstrip()

    lines = ["**B10 · 阶梯式多空路径**", "", "```text", centered(f"{symbol} · {ref}")]
    if data.get("state"):
        lines.append(centered("当前状态：" + cell(data["state"])))
    lines.extend(["", pair("🔴 空头路径", "🟢 多头路径", 10, 10), "",
                  centered(str(ref)), centered("◉")])
    previous = [0, 0]
    depth = max(len(points) for _, points in routes)
    for stage in range(depth):
        points = [row[stage] if stage < len(row) else None for _, row in routes]
        offsets = [3 * (stage + 1) + round(9 * abs(v - ref) / span)
                   if v else previous[i] + 3 for i, v in enumerate(points)]
        if not any(points):
            name = STAGES[stage]
            lines.append(centered(f"{name} · 证据不足"))
            continue
        for step in (1, 2):
            positions = [round(a + (b - a) * step / 3) for a, b in zip(previous, offsets)]
            lines.append(pair("╱" if points[0] else "", "╲" if points[1] else "", *positions))
        left, right = points
        lines.append(pair(f"{left}  ●" if left else "证据不足",
                          f"●  {right}" if right else "证据不足", *offsets))
        stems = ["│" if stage + 1 < len(row) else " " for _, row in routes]
        lines.append(pair(f"{change(left, ref)}  {stems[0]}" if left else "",
                          f"{stems[1]}  {change(right, ref)}" if right else "", *offsets))
        labels = []
        for side, point in zip(sides, points):
            if not point:
                labels.append("")
            elif stage:
                labels.append(STAGES[stage])
            else:
                labels.append({"收盘低于": "跌破确认", "收盘高于": "突破确认"}.get(
                    data[side]["condition"], "条件确认"))
        lines.append(pair(*labels, *offsets))
        previous = offsets
    lines.extend(["```", f"做空 · {routes[0][0]}  ", f"做多 · {routes[1][0]}"])
    return "\n".join(lines)


def render(data):
    history = data["history"]
    symbol, interval, cutoff = history["symbol"], data["interval"], data["cutoff"]
    validate(symbol, 0, 1, False)
    ref = price(data["reference"])
    step = STEPS[interval]
    if history["cutoff"] > cutoff or history["cutoff"] // step != cutoff // step:
        raise ValueError("行情与判断截止不一致")
    bars, issues = normalize(history["bars"], symbol, interval, history["cutoff"])
    if issues or history["missing"] or history["issues"] or (bars and bars[-1]["T"] + 1 != cutoff // step * step):
        bars = []
    header = f"{symbol} · {interval} · {cell(data['basis'])} {ref} · {stamp(cutoff)} UTC"
    with localcontext() as ctx:
        ctx.prec = 80
        return "\n\n".join((header, market(bars, ref, data.get("levels", [])),
                            paths(data, ref, bars), "涨跌幅相对现价，触发不代表成交。"))


if __name__ == "__main__":
    data = json.load(sys.stdin)
    print(json.dumps(plans(data), ensure_ascii=False) if sys.argv[1:] == ["--plans"] else render(data))
