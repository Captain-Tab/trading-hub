"""隔离目录样本，记录新进程与同进程反复查询的端到端延迟。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from research_collect import Context,execute
from research_data.contracts import digest,encode,now

RUNS=20


def measure(root):
    def invoke(q):
        ctx=Context(root,grant=q["resource"]+"."+q["action"],binding=digest(q))
        answer=execute(q,context=ctx)
        assert "error" not in answer
        return answer
    invoke(dict(resource="source",action="create",operationId="s",id="issuer",
                data=dict(name="Issuer",sourceType="company",verification="verified",verifiedAt=now(),basis="fixture")))
    for i in range(100):
        data=dict(sourceId="issuer",entityIds=[],name=f"Report {i}",purpose="query",method="web",
                  locator=f"https://example.org/{i}",category="earnings" if i<3 else "report",
                  aliases=["quarterly statement"],authority="official",access="public",format="html")
        invoke(dict(resource="endpoint",action="create",operationId=str(i),id=str(i),data=data))
    report={}
    for mode in ("brief","full"):
        q=dict(resource="endpoint",action="query",mode=mode,filters={"category":"earnings"},limit=2)
        with patch("research_data.versions.evidence",side_effect=AssertionError("unexpected original")) as probe:
            reference=invoke(q)
            assert reference["count"]==3 and [d["id"] for d in reference["items"]]==["0","1"]
            metrics=dict(bytes=len(encode(reference).encode()))
            for group in ["process","inProcess"]:
                times=[]
                for _ in range(RUNS):
                    start=time.perf_counter()
                    if group=="process":
                        cmd=[sys.executable,"-B",Path(__file__).with_name("cli.py"),"--root",root]
                        result=json.loads(subprocess.check_output(cmd,input=encode(q).encode()))
                    else:
                        result=invoke(q)
                    times.append((time.perf_counter()-start)*1000)
                    assert result==reference
                metrics[group+"P95Ms"]=round(sorted(times)[18],3)
            metrics["evidenceCalls"]=probe.call_count
            report[mode]=metrics
    assert report["brief"]["bytes"]<report["full"]["bytes"]
    return report


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as directory:
        print(encode(measure(Path(directory))))
