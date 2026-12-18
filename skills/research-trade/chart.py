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


def route(plan, close, ref):
    if not plan:
        return "无确认条件", [None] * 3
    trigger = price(plan["trigger"])
    condition = plan["condition"]
    targets = plan.get("targets", [])
    if not isinstance(targets, list) or len(targets) > 2 or not 0 < len(condition) <= 12:
        raise ValueError("确认条件或目标数量异常")

    def meets(value):
        return ((condition == "收盘高于" and value > trigger) or
                (condition == "收盘低于" and value < trigger))

    status = "等待" if close is not None else "缺收盘数据"
    if close is not None and meets(close):
        status = "上根已确认" if meets(ref) else "上根满足，现价未满足"
    values = [trigger, *(price(t) for t in targets)]
    return f"{status} · {cell(condition)} {trigger}", values + [None] * (3 - len(values))


def columns(text):
    return sum(2 if east_asian_width(c) in "WF" else 1 for c in text)


def paths(data, ref, bars):
    if not bars:
        return "**B10 · 多空路径**\n\n缺收盘数据，暂不展示路径。"
    close = price(bars[-1]["c"])
    plans = [data.get(side) for side in ("short", "long")]
    routes = [route(plan, close, ref) for plan in plans]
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
    for stage, points in enumerate(zip(routes[0][1], routes[1][1])):
        offsets = [3 * (stage + 1) + round(9 * abs(v - ref) / span)
                   if v else previous[i] + 3 for i, v in enumerate(points)]
        if not any(points):
            name = ("触发", "第一目标", "第二目标")[stage]
            lines.append(centered(f"{name} · 证据不足"))
            continue
        for step in (1, 2):
            positions = [round(a + (b - a) * step / 3) for a, b in zip(previous, offsets)]
            lines.append(pair("╱" if points[0] else "", "╲" if points[1] else "", *positions))
        left, right = points
        lines.append(pair(f"{left}  ●" if left else "证据不足",
                          f"●  {right}" if right else "证据不足", *offsets))
        stem = "│" if stage < 2 else " "
        lines.append(pair(f"{change(left, ref)}  {stem}" if left else "",
                          f"{stem}  {change(right, ref)}" if right else "", *offsets))
        labels = []
        for plan, point in zip(plans, points):
            if not point:
                labels.append("")
            elif stage:
                labels.append(("第一目标", "第二目标")[stage - 1])
            else:
                labels.append({"收盘低于": "跌破确认", "收盘高于": "突破确认"}.get(
                    plan["condition"], "条件确认"))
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
    print(render(json.load(sys.stdin)))
