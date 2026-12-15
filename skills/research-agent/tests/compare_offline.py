"""仅验收使用。先冻结 Hub 结果，再用同一组离线样例核对。"""
import argparse
import hashlib
import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from research_core import call, instant

BASELINE = ROOT / "docs/trading-hub/2026-12-15-trading-hub-method-validation.json"
REFERENCE = ROOT.parent / "suoha-serenity-skill"
CUTOFF = "2026-10-20T00:00:00Z"
SNAPSHOTS = {
    "MU": "examples/live/mu-pack-2026-10-18/snapshots/MU.json",
    "AMD": "examples/live/amd-snapshot-2026-10-19.json",
}
REFERENCE_CODE = ("scripts/company_check.py", "scripts/serenity_lens.py",
                  "scripts/validate_research_output.py", "schemas/serenity-lens.schema.json")


def checked_bytes(root, name, hashes):
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"缺少可信本地材料 {name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != hashes[name]:
        raise ValueError(f"指纹不符 {name}")
    return data


def quarterly_rows(snapshot):
    series = snapshot["fundamentals"]["series"]
    sales = series["revenue"]
    rows = []
    for index in (-5, -1):
        revenue = sales[index]
        end = revenue["end"]
        start = date.fromisoformat(sales[index - 1]["end"]) + timedelta(days=1)
        gross, = [row for row in series["gross_profit"] if row["end"] == end]
        values = {name: dict(item, start=start.isoformat())
                  for name, item in (("revenue", revenue), ("grossProfit", gross))}
        # 仅借用季度时长校验，派生季度保留 derived 与样例定位。
        rows.append(dict(period=end, form="10-Q", accession="series-" + end,
                         knownAt=snapshot["retrieved_at"], values=values))
    return rows


def inputs(symbol, snapshot, lens, baseline):
    current = lens["valuation"]["current"]
    retrieved = snapshot["retrieved_at"]
    if (snapshot["subject"]["symbol"] != symbol or lens["subject"]["ticker"] != symbol
            or current["currency"] != "USD" or retrieved != lens["research_cutoff"]
            or instant(retrieved) >= instant(CUTOFF)):
        raise ValueError(f"{symbol} 对象、币种或时点不一致")
    cases = lens["valuation"]["scenarios"]
    method, = {item["assumptions"]["multiple_basis"] for item in cases}
    years, = {item["horizon_years"] for item in cases}
    params = {}
    for item in cases:
        source = item["assumptions"]
        case = dict(revenue=source["revenue"], multiple=source["multiple"], dilution=source["dilution_pct"])
        if method == "pe":
            case["margin"] = source["net_margin"]
        params[item["name"]] = case
    valuation = dict(shares=current["shares_outstanding"], currency=current["currency"],
                     method=method.upper(), period=f"{years}y", cases=params)
    rows = quarterly_rows(snapshot)
    latest = rows[-1]["values"]
    raw = [latest["revenue"], rows[0]["values"]["revenue"], latest["grossProfit"]]
    if ([item["value"] for item in raw] != [v * 1_000_000 for v in baseline["officialInputs"]]
            or any(item["unit"] != "USD" for item in raw)):
        raise ValueError(f"{symbol} 原值与披露行不同")
    return dict(cutoff=CUTOFF, retrievedAt=retrieved, sharesAsOf=current["shares_as_of"],
                quarters=rows, valuation=valuation)


def hub_result(data, version):
    company = dict(version=version, reports=data["quarters"])
    financial = call("financial-metrics", dict(company=company, cutoff=data["cutoff"]))
    metrics = financial["metrics"]
    prices = call("valuation", data["valuation"])["results"]
    return dict(phase=financial["phase"],
                growth=format(Decimal(metrics["revenueGrowth"]["value"]) * 100, ".2f"),
                margin=format(Decimal(metrics["grossMargin"]["value"]) * 100, ".2f"),
                prices={name: format(Decimal(row["perShare"]), ".4f") for name, row in prices.items()})


def compare(root, sources, frozen, hashes):
    for path in REFERENCE_CODE:
        checked_bytes(root, path, hashes)
    sys.path.insert(0, str(root / "scripts"))
    import company_check
    import serenity_lens

    differences = []
    for symbol, (snapshot, lens) in sources.items():
        ref = company_check.extract(snapshot)
        computed = serenity_lens.compute(lens)
        errors = serenity_lens.validate(computed, base=root / "examples")
        data = frozen[symbol]["inputs"]
        if errors or ref["period_end"] != data["quarters"][-1]["period"] or ref["currency"] != "USD":
            raise ValueError(f"{symbol} 参考校验或口径不符 {errors}")
        prices = {row["name"]: format(row["implied_per_share"], ".4f")
                  for row in computed["valuation"]["scenarios"]}
        expected = dict(growth=format(ref["revenue_yoy_pct"], ".2f"),
                        margin=format(ref["gross_margin_pct"], ".2f"), **prices)
        result = frozen[symbol]["hub"]
        actual = dict(growth=result["growth"], margin=result["margin"], **result["prices"])
        for key, value in expected.items():
            print(symbol, key, actual[key], value)
            if actual[key] != value:
                differences.append(f"{symbol}.{key}")
    if differences:
        raise ValueError("数值差异，回查原值和口径 " + ", ".join(differences))
    print("4/4 metrics, 6/6 prices")


def first_difference(expected, actual, path=""):
    if type(expected) is not type(actual):
        return path
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return path + "." + sorted(expected.keys() ^ actual.keys())[0]
        pairs = expected.items()
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            return path
        pairs = enumerate(expected)
    else:
        return path if expected != actual else None
    for key, value in pairs:
        difference = first_difference(value, actual[key], f"{path}.{key}")
        if difference is not None:
            return difference
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    hub = commands.add_parser("hub")
    check = commands.add_parser("compare")
    for command in (hub, check):
        command.add_argument("--reference-root", type=Path, default=REFERENCE)
    hub.add_argument("--output", type=Path, required=True)
    check.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    root = args.reference_root.resolve()
    baseline = json.loads(BASELINE.read_bytes())
    hashes = baseline["referenceFiles"]
    sources, records = {}, {}
    for symbol, path in SNAPSHOTS.items():
        example = f"examples/{symbol.lower()}-serenity-lens.json"
        snap = json.loads(checked_bytes(root, path, hashes))
        lens = json.loads(checked_bytes(root, example, hashes))
        data = inputs(symbol, snap, lens, baseline["companies"][symbol.lower()])
        sources[symbol] = (snap, lens)
        records[symbol] = dict(inputs=data, files={p: hashes[p] for p in (path, example)},
                               hub=hub_result(data, hashes[path]))
    if args.command == "hub":
        if args.output.resolve().is_relative_to(root):
            raise ValueError("不能向参考目录写入")
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(records, stream, indent=2, sort_keys=True, allow_nan=False)
        for symbol, item in records.items():
            print(symbol, item["hub"])
        return
    frozen = json.loads(args.input.read_bytes())
    difference = first_difference(records, frozen, "hub")
    if difference:
        raise ValueError(f"{difference} 与本轮输入或复算不一致，请恢复原始版本")
    compare(root, sources, frozen, hashes)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
        sys.exit(f"对照未通过，核实本地版本后重试：{error}")
