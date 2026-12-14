"""按 CIK 读取 SEC 公开 JSON，也可显式使用已下载的两个文件。"""
import argparse
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen

from run import sec_source
from research_core import encode, verified


def collect(args):
    if args.files:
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
    parser.add_argument("--files",nargs=2,metavar=("FACTS","SUBMISSIONS"))
    parser.add_argument("--cik",type=int)
    parser.add_argument("--agent")
    print(encode(collect(parser.parse_args())).decode())
