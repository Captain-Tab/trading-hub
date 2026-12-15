"""输出调查清单。财务筛选只用于选题。"""
import argparse
import json
from datetime import date

from . import BUSINESSES, STAGES, VERSION, checklist
from .routing import FINANCIALS, BOTTLENECKS, ROLES, RISKS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("subject", choices=("company", "account", "industry", "etf"))
    parser.add_argument("--version", choices=("v1", "v2"), default=VERSION)
    parser.add_argument("--business", choices=BUSINESSES, default="unknown")
    parser.add_argument("--stage", choices=STAGES, default="unknown")
    parser.add_argument("--financial", choices=("auto", *FINANCIALS), default="auto")
    parser.add_argument("--sic", help="四位 SEC 行业代码")
    parser.add_argument("--bottleneck", choices=BOTTLENECKS, default="unknown")
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--risk", choices=RISKS)
    parser.add_argument("--indicators", type=json.loads, help="财务筛选 JSON，增长率用百分数")
    parser.add_argument("--as-of", type=date.fromisoformat, help="方法版本日期 YYYY-MM-DD")
    try:
        result = checklist(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
