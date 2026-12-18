"""只读已收盘的合约小时线，按相同 UTC 时刻比较历史波动。"""
import json
import sys
from decimal import Decimal, localcontext

from perp import STEPS, amount, normalize, validate

HOUR = STEPS["1h"]
DAY = 24
ATR_PERIOD = 14


def span(rows):
    return max(amount(b["h"]) for b in rows), min(amount(b["l"]) for b in rows)


def atr(rows, width):
    # 只用完整 UTC 周期，前一根收盘用于计入跳空。
    end = len(rows) - (rows[-1]["T"] + 1) // HOUR % width
    start = end - width * ATR_PERIOD
    if start < 1:
        return None
    ranges = []
    for i in range(start, end, width):
        high, low = span(rows[i:i + width])
        previous = amount(rows[i - 1]["c"])
        ranges.append(max(high, previous) - min(low, previous))
    return sum(ranges) / ATR_PERIOD


def distribution(values):
    if not values:
        return None
    ordered = sorted(values)

    def percentile(q):
        index = (len(values) - 1) * Decimal(q) / 100
        left = int(index)
        right = min(left + 1, len(values) - 1)
        return ordered[left] + (ordered[right] - ordered[left]) * (index - left)

    return {f"p{q}": percentile(q) for q in (25, 50, 75)}


def amplitude(rows):
    high, low = span(rows)
    return (high - low) * 100 / amount(rows[0]["o"])


def measure(history, horizon, elapsed=None):
    if type(horizon) is not int or not 1 <= horizon <= DAY:
        raise ValueError("比较期限须为 1 至 24 整小时")
    if elapsed is not None and (type(elapsed) is not int or not 0 <= elapsed <= DAY):
        raise ValueError("已过时段须为 0 至 24 整小时")
    symbol, cutoff = history["symbol"], history["cutoff"]
    validate(symbol, 0, 1, False)
    rows, issues = normalize(history["bars"], symbol, "1h", cutoff)
    end = cutoff // HOUR * HOUR
    if (issues or history["missing"] or history["issues"] or not rows
            or rows[-1]["T"] + 1 != end):
        raise ValueError("小时行情不完整或异常，不能评估波动")
    with localcontext() as ctx:
        ctx.prec = 80
        samples = []
        for i in range(len(rows) - DAY, -1, -DAY):
            day = rows[i:i + DAY]
            high, low = span(day[:horizon])
            base = amount(day[0]["o"])
            samples.append(dict(start=day[0]["t"], range24Pct=amplitude(day),
                                upPct=(high-base)*100/base, downPct=(base-low)*100/base))
        stats = {key: distribution([s[key] for s in samples])
                 for key in ("range24Pct", "upPct", "downPct")}
        return dict(symbol=symbol, end=end, horizon=horizon, elapsed=elapsed,
                    elapsedRangePct=amplitude(rows[-elapsed:]) if elapsed and elapsed <= len(rows) else None,
                    atr1h=atr(rows, 1), atr4h=atr(rows, 4), count=len(samples),
                    stats=stats, samples=samples)


if __name__ == "__main__":
    print(json.dumps(measure(**json.load(sys.stdin)), default=lambda n: format(n, "f")))
