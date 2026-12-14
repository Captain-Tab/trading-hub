from itertools import islice
from decimal import Decimal

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market_sessions import MAX_SESSIONS, sessions
from research_core import cli, digest, instant, snapshots, symbol


def window(quote, days, known, cutoff):
    bars = [bar for bar in quote["bars"] if known < instant(bar["closedAt"]) < cutoff]
    selected = bars[:len(days)]
    if [bar["day"] for bar in selected] != days:
        raise ValueError("窗口未满或交易日缺失")
    return selected


def run(request,root):
    event,market,benchmark = request["event"],request["market"],request["benchmark"]
    target = request["instrument"]
    if symbol(target) != event["subject"] or market["instrument"] != target or not event["evidenceIds"]:
        raise ValueError("缺少事件对应的现货或来源")
    symbol(benchmark["instrument"])
    if benchmark["instrument"] == target or any(market[k] != benchmark[k] for k in
                                                ("period","currency","calendar","adjustment")):
        raise ValueError("基准、日历或复权口径不匹配")
    known,cutoff = instant(event["knownAt"]),instant(request["cutoff"])
    count = request["sessions"]
    if type(count) is not int or not 1 <= count <= MAX_SESSIONS:
        raise ValueError("观察期无效")
    expected = list(islice(sessions(request, cutoff, known), count+1))
    days = [day for day, _ in expected]
    expected_closes = [close for _, close in expected]
    if len(days) != count+1:
        raise ValueError("观察窗口未到期")
    stocks,base = [window(q,days,known,cutoff) for q in (market,benchmark)]
    if any(instant(a["closedAt"]) != close or instant(b["closedAt"]) != close
           for a,b,close in zip(stocks,base,expected_closes)):
        raise ValueError("收盘时间不一致")
    def prices(rows):
        return [Decimal(str(row["close"])) for row in rows]
    values,indices = prices(stocks),prices(base)
    gain = values[-1]/values[0]-1
    reference = indices[-1]/indices[0]-1
    peak = values[0]
    drawdown = Decimal(0)
    for price in values:
        peak = max(peak,price)
        drawdown = max(drawdown,1-price/peak)
    result = dict(eventId=event["id"],eventVersion=event["version"],evidenceIds=event["evidenceIds"],
                  instrument=target,benchmark=benchmark["instrument"],knownAt=event["knownAt"],
                  sessions=count,days=days,prices=[str(p) for p in values],baseline=[str(p) for p in indices],
                  adjustment=market["adjustment"],algorithm="close-v1",versions=[market["version"],benchmark["version"]],
                  gain=str(gain),benchmarkGain=str(reference),excess=str(gain-reference),drawdown=str(drawdown))
    key = digest([target,benchmark["instrument"],sorted(set(event["evidenceIds"])),count,market["adjustment"]])
    if request.get("sync") is True:
        for quote in (market,benchmark):
            saved = snapshots(root,"market","source",quote["instrument"],version=quote["version"])
            for field in ("instrument","period","currency","calendar","timezone","adjustment","source"):
                if saved["data"][field] != quote[field]:
                    raise ValueError("行情版本与口径不符")
            if window(saved["data"],days,known,cutoff) != window(quote,days,known,cutoff):
                raise ValueError("行情版本与实际样本不符")
        result["version"] = snapshots(root,"market","performance",key,result)["version"]
    return {**result,"key":key}


if __name__ == "__main__":
    cli(run)
