from datetime import date
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_core import cli, dataset, instant
from market_sessions import close_at


def normalize(source, instrument):
    if source["instrument"] != instrument or not source["source"].startswith("https://"):
        raise ValueError("行情身份或来源不符")
    if source["adjustment"] not in ("close","adjusted"):
        raise ValueError("缺少可比复权口径")
    bars = {}
    for day, opening, high, low, close in source["rows"]:
        if day in bars or date.fromisoformat(day).weekday() >= 5:
            raise ValueError("重复或无效交易日")
        if not all(type(x) in (int,float) and isfinite(x) and x>0 for x in [opening,high,low,close]):
            raise ValueError("价格无效")
        if not low <= min(opening,close) <= max(opening,close) <= high:
            raise ValueError("OHLC 不一致")
        bars[day] = dict(day=day,open=opening,high=high,low=low,close=close,
                         closedAt=close_at(day,day in source.get("earlyCloses",[])))
    if not bars:
        raise ValueError("行情缺失")
    return dict(instrument=instrument,source=source["source"],adjustment=source["adjustment"],
                calendar="NASDAQ",timezone="America/New_York",period="1d",currency="USD",
                bars=[bars[day] for day in sorted(bars)])


def run(request,root):
    cutoff = instant(request["cutoff"])
    start = instant(request["from"]) if "from" in request else None
    saved = dataset(root,"market",request,normalize)
    data = saved["data"]
    bars = [bar for bar in data["bars"] if instant(bar["closedAt"]) < cutoff and
            (start is None or instant(bar["closedAt"]) >= start)]
    return {**data,"bars":bars,"version":saved["version"],"collectedAt":saved["collectedAt"],
            "cutoff":request["cutoff"],"partial":not bars}


if __name__ == "__main__":
    cli(run)
