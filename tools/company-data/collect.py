"""按 CIK 读取 SEC 公开 JSON，也可显式使用已下载的两个文件。"""
import argparse
import json
import time
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from run import sec_source
from research_core import ROOT, encode, verified

sys.path.insert(0, str(ROOT))
from research_data import AccessContext, execute
from research_data.contracts import digest, unique
from research_data.storage import local


def archived_pair(pin, cik, context):
    key, version, acquisition = pin
    if not cik or not context:
        raise ValueError("归档读取需要 CIK 和原件授权")
    request = dict(resource="content", action="get", mode="original", id=key,
                   version=int(version), acquisitionId=acquisition)
    result = execute(request, context=context)
    if "error" in result:
        raise ValueError(result["error"]["code"])
    records = []
    for route in ("api/xbrl/companyfacts", "submissions"):
        url = f"https://data.sec.gov/{route}/CIK{cik:010d}.json"
        matches = [item for item in result["attachments"] if item.get("locator") == url
                   and item.get("format") == "json"]
        if len(matches) != 1:
            raise ValueError("缺少唯一的 SEC 原始附件")
        sha = matches[0]["digest"]
        raw = local(context.root, "archive", sha).read_bytes()
        if digest(raw) != sha:
            raise ValueError("SEC 附件摘要不符")
        record = json.loads(raw, object_pairs_hook=unique)
        if int(record["cik"]) != cik:
            raise ValueError("CIK 不匹配")
        records.append(record)
    return records


def collect(args, context=None):
    if getattr(args, "archive", None):
        facts, submissions = archived_pair(args.archive, args.cik, context)
    elif args.files:
        facts,submissions = [json.loads(Path(p).read_bytes()) for p in args.files]
    else:
        if not args.agent or "@" not in args.agent or not args.cik:
            raise ValueError("在线请求须提供 --cik 和包含联系邮箱的 --agent")
        def get(route):
            target = f"https://data.sec.gov/{route}/CIK{args.cik:010d}.json"
            with urlopen(Request(target,headers={"User-Agent":args.agent}),timeout=25) as response:
                return json.loads(response.read(32*1024*1024))
        submissions = get("submissions")
        time.sleep(.25)
        facts = get("api/xbrl/companyfacts")
        if int(submissions["cik"])!=args.cik:
            raise ValueError("CIK 不匹配")
    data = sec_source(submissions,facts,args.instrument,args.since,args.until)
    return verified(data,"https://data.sec.gov")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instrument")
    parser.add_argument("since")
    parser.add_argument("until")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--files",nargs=2,metavar=("FACTS","SUBMISSIONS"))
    inputs.add_argument("--archive", nargs=3, metavar=("CONTENT_ID", "VERSION", "ACQUISITION_ID"))
    parser.add_argument("--grant", default="")
    parser.add_argument("--binding", default="")
    parser.add_argument("--cik",type=int)
    parser.add_argument("--agent")
    args = parser.parse_args()
    try:
        print(encode(collect(args, AccessContext(grant=args.grant, binding=args.binding))).decode())
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))
