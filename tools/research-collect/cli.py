"""标准输入只传业务请求。目录、预算、许可由调用宿主独立提供。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from research_collect import Context, execute
from research_collect.contact import contact
from research_data.contracts import ROOT, encode, error, unique


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=ROOT)
    parser.add_argument("--directory",type=Path)
    parser.add_argument("--grant",default="")
    parser.add_argument("--binding",default="")
    parser.add_argument("--allow",choices=["local","paid","save","public"],action="append",default=[])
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
