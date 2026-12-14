from datetime import date
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_core import valid_duration, cli, dataset, instant, symbol

TAGS = {
    "revenue":"RevenueFromContractWithCustomerExcludingAssessedTax",
    "grossProfit":"GrossProfit", "netIncome":"NetIncomeLoss", "operatingIncome":"OperatingIncomeLoss",
    "cash":"CashAndCashEquivalentsAtCarryingValue", "debt":"LongTermDebtAndCapitalLeaseObligations",
    "assetsCurrent":"AssetsCurrent", "liabilitiesCurrent":"LiabilitiesCurrent",
    "shares":"CommonStockSharesOutstanding", "cashFlowYtd":"NetCashProvidedByUsedInOperatingActivities",
    "capexYtd":"PaymentsToAcquirePropertyPlantAndEquipment",
}
FLOW = {"revenue","grossProfit","netIncome","operatingIncome"}


def sec_source(submissions, facts, instrument, since, until):
    ticker = symbol(instrument)
    cik = int(submissions["cik"])
    if cik != int(facts["cik"]) or (ticker,"Nasdaq") not in zip(submissions["tickers"],submissions["exchanges"]):
        raise ValueError("SEC 发行人或交易所不符")
    recent = submissions["filings"]["recent"]
    filings = []
    for i, form in enumerate(recent["form"]):
        if form not in ("10-Q","10-Q/A","10-K","10-K/A","8-K","8-K/A"):
            continue
        known = recent["acceptanceDateTime"][i]
        if not instant(since) <= instant(known) < instant(until):
            continue
        accession = recent["accessionNumber"][i]
        period = recent["reportDate"][i]
        doc = recent["primaryDocument"][i]
        if not re.fullmatch(r"[\w.-]+",doc) or not period:
            continue
        values = {}
        if not form.startswith("8-K"):
            for name, tag in TAGS.items():
                unit = "shares" if name=="shares" else "USD"
                candidates = []
                for fact in facts["facts"]["us-gaap"].get(tag,{}).get("units",{}).get(unit,[]):
                    if fact["accn"] != accession or fact["end"] != period or fact["form"] != form:
                        continue
                    if name in FLOW:
                        if not valid_duration(form, fact.get("start"), period):
                            continue
                    candidates.append(dict(tag=tag,value=fact["val"],unit=unit,start=fact.get("start")))
                if len(candidates)==1:
                    values[name]=candidates[0]
        filings.append(dict(form=form,accession=accession,period=period,knownAt=known,
                            items=recent["items"][i],values=values,
                            source=f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-','')}/{doc}"))
    return dict(instrument=instrument,cik=cik,name=submissions["name"],filings=filings)


def normalize(data,key):
    if data["instrument"] != key or not key.endswith(":STOCK:USD") or not data["cik"] or not data["name"]:
        raise ValueError("公司身份错误")
    seen = set()
    for filing in data["filings"]:
        accession = filing["accession"]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",accession) or accession in seen:
            raise ValueError("披露版本无效或重复")
        seen.add(accession)
        prefix = f"https://www.sec.gov/Archives/edgar/data/{int(data['cik'])}/{accession.replace('-','')}/"
        if not filing["source"].startswith(prefix) or date.fromisoformat(filing["period"]) > instant(filing["knownAt"]).date():
            raise ValueError("披露来源或公开时间无效")
        if filing["form"] not in ("10-Q","10-K","10-Q/A","10-K/A","8-K","8-K/A"):
            raise ValueError("不支持该披露类型")
        for name, value in filing["values"].items():
            if type(value["value"]) not in (float,int):
                raise ValueError("XBRL 数值无效")
            if value["unit"] != ("shares" if name=="shares" else "USD") or value["tag"] != TAGS[name]:
                raise ValueError("XBRL 单位或科目不符")
    if not seen:
        raise ValueError("缺少披露")
    return data


def run(request,root):
    cutoff = instant(request["cutoff"])
    saved = dataset(root,"company",request,normalize)
    data = saved["data"]
    reports,news = {},[]
    for filing in sorted(data["filings"],key=lambda f:instant(f["knownAt"])):
        if instant(filing["knownAt"]) >= cutoff:
            continue
        if filing["form"].startswith("8-K"):
            news.append(filing)
        else:
            reports[(filing["period"],filing["form"].split("/")[0])] = filing
    return dict(instrument=data["instrument"],name=data["name"],cik=data["cik"],cutoff=request["cutoff"],
                reports=[reports[k] for k in sorted(reports)],announcements=news,partial=not reports,
                version=saved["version"],collectedAt=saved["collectedAt"])


if __name__ == "__main__":
    cli(run)
