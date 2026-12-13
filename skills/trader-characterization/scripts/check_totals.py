"""从本次核验的逐笔记录复算同口径收益。"""
import json
import re
import sys
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path

from report_body import body_lines

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools/source-check"))
from check import inspect_local
from read import deliver, unique_object

TOTAL = re.compile(
    r"(?:样本合计|^合计)[ \t]*(?:盈利|净收益|已实现收益)?[ \t]*[：:]?[ \t]*"
    r"([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)[ \t]*(USDT|U(?![A-Za-z])|美元|USD\b)", re.M)


def sample_claims(text, scope=None):
    # 明确的样本标签优先。旧稿只在收益来源章正文中使用无前缀的合计。
    explicit = []
    legacy = []
    in_returns = False
    for number, line in enumerate(body_lines(text), 1):
        if line.startswith("#"):
            in_returns = bool(re.fullmatch(r"##\s+\d+｜收益来源(?:：.*)?", line.strip()))
        if scope is not None and number not in scope:
            continue
        for match in TOTAL.finditer(line):
            if match[0].startswith("样本合计"):
                explicit.append((number, match[1]))
            elif in_returns:
                legacy.append((number, match[1]))
    return explicit or legacy


def read_data(root, path):
    text = deliver(inspect_local(root, path))["text"]
    if not text:
        raise ValueError("资料未放行")
    return json.loads(text, parse_float=Decimal, parse_int=Decimal, object_pairs_hook=unique_object)


def amount(value):
    if isinstance(value, bool) or not isinstance(value, (str, Decimal)):
        raise ValueError("金额类型错误")
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("无效金额")
    return number


def calculate(data):
    if not isinstance(data, dict) or not data:
        raise ValueError("缺少逐笔数据")
    if "trades" not in data:
        return sum(amount(value) for value in data.values()), len(data)
    rows = data["trades"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("缺少成交")
    ids = [row["id"] for row in rows]
    if any(not isinstance(i, (Decimal, str)) or not str(i).strip() for i in ids):
        raise ValueError("交易编号无效")
    if len(set(map(str, ids))) != len(rows):
        raise ValueError("交易编号重复")
    total = sum(amount(row["realized"]) for row in rows)
    meta = data.get("meta", {})
    if "total_realized" in meta and amount(meta["total_realized"]) != total:
        raise ValueError("逐笔与元数据合计不符")
    return total, len(rows)


def check_totals(text, root, relative, scope=None):
    try:
        with localcontext() as context:
            context.traps[Inexact] = True
            total, count = calculate(read_data(root, relative))
            summary = relative.with_name(relative.name.removesuffix("trades.json") + "summary.json")
            if relative.name.endswith("trades.json") and (root/summary).exists():
                stats = read_data(root, summary)
                if (stats["source"] != relative.name or stats["trade_count"] != count
                        or amount(stats["sample_realized_pnl_usd"]) != total):
                    return [f"{summary} 与逐笔来源、笔数或已实现收益不符"]
            claims = sample_claims(text, scope)
            if not claims:
                return ["缺少可核对的逐笔样本合计及单位"]
            issues = []
            for line, claim in claims:
                if amount(claim.replace(",", "")) != total:
                    issues.append(f"{relative} 对应第 {line} 行合计与 {count} 笔复算值 {total} 不符")
            return issues
    except (ValueError, TypeError, KeyError, DecimalException, OSError, RecursionError):
        return [f"{relative} 未能核实，请检查放行状态、交易编号、金额与元数据"]
