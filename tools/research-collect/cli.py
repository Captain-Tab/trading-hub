"""标准输入只传业务请求。目录、预算、许可由调用宿主独立提供。"""
import argparse
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from research_collect import Context, execute
from research_data.contracts import ROOT, encode, error, unique


def contact():
    value=os.getenv("SEC_CONTACT_EMAIL","").strip()
    config=ROOT/".env"
    if not value and config.is_file() and not config.is_symlink():
        with config.open(encoding="utf-8") as file:
            for line in file:
                if line.startswith("SEC_CONTACT_EMAIL="):
                    value=line.split("=",1)[1].strip().strip("'\"")
                    break
    if re.fullmatch(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",value):
        return "trading-hub "+value
    return ""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=ROOT)
    parser.add_argument("--directory",type=Path)
    parser.add_argument("--grant",default="")
    parser.add_argument("--binding",default="")
    parser.add_argument("--allow",choices=["local","paid","save"],action="append",default=[])
    parser.add_argument("--budget")
    args=parser.parse_args()
    try:
        req=json.load(sys.stdin,object_pairs_hook=unique)
        ctx=Context(root=args.root,grant=args.grant,binding=args.binding,directory=args.directory,
                    permissions=frozenset(args.allow),agent=contact(),
                    budget=json.loads(args.budget,object_pairs_hook=unique) if args.budget else None)
        answer=execute(req,context=ctx)
    except (ValueError,RecursionError,OSError):
        answer=error("validation_failed")
    print(encode(answer))
    return int("error" in answer)


if __name__=="__main__":
    raise SystemExit(main())
