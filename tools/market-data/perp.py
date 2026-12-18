"""Hyperliquid 公开合约行情。调用方按本次授权设置预算及保存范围。"""
import json
import math
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from research_core import MissingSnapshot, snapshots

STEPS = {"1m":60000, "5m":300000, "15m":900000, "1h":3600000, "4h":14400000, "1d":86400000}
SOURCE = "https://api.hyperliquid.xyz/info"


def validate(coin, budget, seconds, save):
    if (type(budget) != int or budget < 0 or not math.isfinite(seconds)
            or seconds <= 0 or type(save) != bool):
        raise ValueError("请求预算或保存标记无效")
    if not re.fullmatch(r"(?:xyz:)?[A-Za-z0-9_.-]{1,32}", coin):
        raise ValueError("合约标识无效")
    return "xyz" if ":" in coin else ""


def public(body, timeout):
    request = dict(body=body, deadline=int((time.time()+timeout)*1000))
    result = subprocess.run(["node", HERE/"public.mjs"], input=json.dumps(request), text=True,
                            capture_output=True, timeout=timeout, check=True)
    return json.loads(result.stdout, parse_float=str)


def amount(x):
    if not isinstance(x, str) or not re.fullmatch(r"-?\d{1,32}(?:\.\d{1,32})?", x):
        raise ValueError("数值格式异常")
    return Decimal(x)


def normalize(rows, coin, interval, cutoff):
    step = STEPS[interval]
    found, issues = {}, set()
    for row in rows:
        t = row["t"]
        if (row["s"] != coin or row["i"] != interval or type(t) != int or t % step
                or row["T"] != t+step-1):
            raise ValueError("行情身份或时间错误")
        if t in found:
            if found[t] != row:
                raise ValueError("同刻行情冲突")
            issues.add("duplicate")
        if found and t < next(reversed(found)):
            issues.add("unordered")
        o, h, low, c, v = (amount(row[k]) for k in "ohlcv")
        if not (0 < low <= min(o,c) <= max(o,c) <= h and v >= 0):
            raise ValueError("行情范围异常")
        found[t] = row
    times = sorted(found)
    if any(b-a != step for a,b in zip(times,times[1:])):
        issues.add("gap")
    return [found[t] for t in times if t+step <= cutoff], sorted(issues)


def history(root, coin, interval, cutoff, count, *, budget=0, seconds=10, fetch=public,
            save=False, refresh=False, as_of=None, versions=None):
    dex = validate(coin, budget, seconds, save)
    step = STEPS[interval]
    if not 0 < count <= 5000 or type(cutoff) != int or cutoff > time.time()*1000:
        raise ValueError("窗口无效")
    if versions is not None and as_of is None:
        raise ValueError("指定版本需给出回放截止")
    if as_of is not None and (refresh or budget or save or cutoff > as_of):
        raise ValueError("历史回放禁止外取、写入或使用未来数据")
    before = datetime.fromtimestamp(as_of/1000, timezone.utc).isoformat() if as_of is not None else None
    start = time.monotonic()
    deadline = start+seconds
    end = cutoff//step*step
    window = range(end-count*step, end, step)
    rows, refs, issues, obtained, collected = {}, {}, [], [], {}
    def snapshot(t, value=None):
        key = f"hyperliquid:mainnet:{coin}:{interval}:{t}"
        version = versions.get(str(t)) if versions is not None else None
        if versions is not None and not version:
            raise MissingSnapshot("缺少原版本")
        result = snapshots(root,"market","perp",key,value,version=version,as_of=before,track_changes=True)
        collected[str(t)] = result["collectedAt"]
        return result
    if not refresh:
        for t in window:
            if time.monotonic() >= deadline:
                break
            try:
                hit = snapshot(t)
            except MissingSnapshot:
                continue
            if hit["data"]["t"] != t:
                raise ValueError("快照时间错误")
            rows[t], refs[str(t)] = hit["data"], hit["version"]
    missing = [t for t in window if t not in rows]
    calls = 0
    while missing and calls < budget:
        remaining = seconds-(time.monotonic()-start)
        if remaining <= 0:
            issues.append("timeout")
            break
        first = last = missing.pop(0)
        while missing and missing[0] == last+step:
            last = missing.pop(0)
        req = dict(coin=coin, interval=interval, startTime=first, endTime=last+step-1)
        calls += 1
        try:
            raw = fetch(dict(type="candleSnapshot", req=req), remaining)
        except (subprocess.TimeoutExpired, TimeoutError):
            issues.append("timeout")
            break
        except (subprocess.CalledProcessError, OSError):
            issues.append("unavailable")
            break
        obtained.append(int(time.time()*1000))
        bars, anomalies = normalize(raw, coin, interval, cutoff)
        issues.extend(anomalies if raw else ["empty"])
        for bar in bars:
            if time.monotonic() >= deadline:
                break
            t = bar["t"]
            if first <= t <= last:
                rows[t] = bar
                if save:
                    refs[str(t)] = snapshot(t,bar)["version"]
    bars, anomalies = normalize([rows[t] for t in sorted(rows)],coin,interval,cutoff)
    gaps = [t for t in window if t not in rows]
    with localcontext() as ctx:
        ctx.prec = 80
        sma = str(sum(amount(b["c"]) for b in bars[-5:])/5) if len(bars)>=5 and not gaps else None
    elapsed = time.monotonic()-start
    if elapsed >= seconds:
        issues.append("timeout")
        sma = None
    return dict(exchange="hyperliquid",network="mainnet",dex=dex,symbol=coin,source=SOURCE,
                cutoff=cutoff,bars=bars,refs=refs,observedAt=obtained,firstCollected=collected,missing=gaps,sma=sma,
                issues=sorted(set(issues+anomalies)),calls=calls,elapsed=elapsed)


def quote(root, coin, *, budget=0, seconds=10, fetch=public, save=False, max_age_ms=10000):
    dex = validate(coin, budget, seconds, save)
    start = time.monotonic()
    result = dict(symbol=coin, source=SOURCE, calls=0, issues=[], observedAt={}, refs={})
    for kind, body in [("book",dict(type="l2Book",coin=coin)),
                       ("context",dict(type="metaAndAssetCtxs",dex=dex))]:
        remaining = seconds-(time.monotonic()-start)
        if result["calls"] >= budget or remaining <= 0:
            result["issues"].append(kind+(":timeout" if remaining<=0 else ":budget"))
            break
        result["calls"] += 1
        try:
            raw = fetch(body,remaining)
        except (TimeoutError,subprocess.TimeoutExpired):
            result["issues"].append(kind+":timeout")
            continue
        except (OSError,subprocess.CalledProcessError):
            result["issues"].append(kind+":unavailable")
            continue
        now = int(time.time()*1000)
        result["observedAt"][kind] = now
        if kind == "book":
            if raw["coin"] != coin or not 0 <= now-raw["time"] <= max_age_ms:
                result["issues"].append("book:stale_or_wrong")
                continue
            bids, asks = raw["levels"]
            if not bids or not asks:
                result["issues"].append("book:empty")
                continue
            bid, ask = amount(bids[0]["px"]), amount(asks[0]["px"])
            if not 0 < bid <= ask:
                raise ValueError("盘口异常")
            result.update(book=raw,spread=str(ask-bid))
        else:
            meta, contexts = raw
            pairs = [(a,c) for a,c in zip(meta["universe"],contexts,strict=True) if a["name"]==coin]
            if len(pairs)!=1 or pairs[0][0].get("isDelisted"):
                result["issues"].append("context:unknown_market")
                continue
            asset, context = pairs[0]
            raw = dict(asset=asset, context=context)
            result.update(raw)
        if save:
            key = f"hyperliquid:mainnet:{coin}:{kind}"
            result["refs"][kind] = snapshots(root,"market","perp",key,raw,track_changes=True)["version"]
    # 上下文请求或快照写入期间盘口可能已过期。
    if "book" in result and not 0 <= int(time.time()*1000)-result["book"]["time"] <= max_age_ms:
        result.pop("book")
        result.pop("spread")
        result["issues"].append("book:stale_or_wrong")
    return dict(result,elapsed=time.monotonic()-start)


if __name__ == "__main__":
    request = json.load(sys.stdin)
    method = {"history":history, "quote":quote}[request.pop("action")]
    print(json.dumps(method(HERE.parents[1], **request)))
