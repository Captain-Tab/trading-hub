from itertools import islice
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market_sessions import MAX_SESSIONS, sessions
from research_core import cli, instant, symbol


def run(request,root):
    quote = request["market"]
    symbol(request["instrument"])
    period = request["period"]
    if quote["instrument"] != request["instrument"] or quote["period"] != "1d":
        raise ValueError("证券或周期不符")
    if type(period) is not int or not 1 <= period <= MAX_SESSIONS:
        raise ValueError("无效周期")
    cutoff = instant(request["cutoff"])
    bars = [b for b in quote["bars"] if instant(b["closedAt"]) < cutoff]
    if any(a["day"] >= b["day"] for a,b in zip(bars,bars[1:])):
        raise ValueError("时间序列重复或乱序")
    expected = dict(islice(sessions(request, cutoff), period))
    bars = [b for b in bars if b["day"] in expected and instant(b["closedAt"]) == expected[b["day"]]]
    result = dict(period=period,formula="sum(close)/period",samples=len(bars),missing=period-len(bars),
                  cutoff=request["cutoff"],version=quote["version"],observations=bars)
    if len(bars) < period:
        return result
    values = [Decimal(str(b["close"])) for b in bars]
    mean = sum(values)/period
    return {**result,"sma":str(mean),"position":"above" if values[-1]>mean else
            "below" if values[-1]<mean else "equal"}


if __name__ == "__main__":
    cli(run)
