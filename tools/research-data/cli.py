"""从标准输入读取单个请求，授权只接受宿主独立参数。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research_data import AccessContext, execute
from research_data.contracts import ROOT, encode, error, unique


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--grant", default="")
    parser.add_argument("--binding", default="")
    ctx = AccessContext(**vars(parser.parse_args()))
    try:
        request = json.load(sys.stdin, object_pairs_hook=unique)
        result = execute(request, context=ctx)
    except (ValueError, RecursionError):
        result = error("validation_failed")
    print(encode(result))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
