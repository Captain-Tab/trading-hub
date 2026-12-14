from datetime import date
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_core import cli, instant, valid_duration


def run(request,root):
    company = request["company"]
    reports = [r for r in company["reports"] if instant(r["knownAt"]) < instant(request["cutoff"])]
    if not reports:
        raise ValueError("缺少截止前财报")
    current = max(reports,key=lambda r:r["period"])
    def comparable(r):
        days = (date.fromisoformat(current["period"])-date.fromisoformat(r["period"])).days
        return 350 <= days <= 380 and r["form"].split("/")[0] == current["form"].split("/")[0]
    previous = next((r for r in reversed(reports) if comparable(r)),None)
    gaps,metrics = {},{}
    def value(name,report=current):
        item = report["values"].get(name) if report else None
        if not item or item["unit"] != ("shares" if name=="shares" else "USD"):
            return None
        if name in ("revenue","grossProfit","netIncome","operatingIncome"):
            if not valid_duration(report["form"],item.get("start"),report["period"]):
                return None
        return Decimal(str(item["value"]))

    def ratio(name,a,b,growth=False):
        denominator = value(b,previous if growth else current)
        numerator = value(a)
        if numerator is None or denominator is None or denominator == 0:
            gaps[name] = "分母为零" if denominator == 0 else "缺少可比数据或单位不一致"
            return
        if not growth and current["values"][a].get("start") != current["values"][b].get("start"):
            gaps[name] = "科目期间不一致"
            return
        metrics[name] = dict(value=str(numerator/denominator-int(growth)),
                             formula=f"{a}/{b}"+(" (prior year) - 1" if growth else ""),
                             inputs=[str(numerator),str(denominator)])

    ratio("revenueGrowth","revenue","revenue",True)
    ratio("shareGrowth","shares","shares",True)
    ratio("grossMargin","grossProfit","revenue")
    ratio("netMargin","netIncome","revenue")
    ratio("operatingMargin","operatingIncome","revenue")
    ratio("currentRatio","assetsCurrent","liabilitiesCurrent")
    for name,a,b in [("netDebt","debt","cash"),("freeCashFlowYtd","cashFlowYtd","capexYtd")]:
        if value(a) is None or value(b) is None or current["values"][a].get("start") != current["values"][b].get("start") or (
                name == "freeCashFlowYtd" and not current["values"][a].get("start")):
            gaps[name]="科目缺失或期间不一致"
        else:
            metrics[name]=dict(value=str(value(a)-value(b)),formula=a+"-"+b,unit="USD",
                               inputs=[str(value(a)),str(value(b))])
    return dict(version=company["version"],current=current["accession"],
                previous=previous["accession"] if previous else None,metrics=metrics,gaps=gaps)


if __name__ == "__main__":
    cli(run)
