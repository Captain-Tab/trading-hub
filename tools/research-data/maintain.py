"""显式管理操作。恢复只能写入新建的隔离目录。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from research_data.storage.migration import migrate, snapshot, restore_snapshot, upgrade


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["migrate","backup","restore","upgrade"])
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--backup",type=Path,required=True)
    parser.add_argument("--destination",type=Path)
    parser.add_argument("--mapping",type=Path)
    parser.add_argument("--confirm",action="store_true",required=True)
    args=parser.parse_args()
    if args.action=="upgrade":
        return upgrade(args.root,args.backup,confirm=args.confirm)
    if args.action=="migrate":
        mapping=json.loads(args.mapping.read_bytes()) if args.mapping else None
        return migrate(args.root,args.backup,confirm=args.confirm,mapping=mapping)
    if args.action=="backup":
        return snapshot(args.root,args.backup)
    if not args.destination:
        parser.error("缺少独立恢复目录")
    restore_snapshot(args.backup,args.destination,args.root)
    return {"restored":True}


if __name__=="__main__":
    print(json.dumps(main()))
