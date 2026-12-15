from datetime import date
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_core import valid_metric_period, cli, dataset, instant, symbol

TAGS = {
    "revenue":"RevenueFromContractWithCustomerExcludingAssessedTax",
    "grossProfit":"GrossProfit", "netIncome":"NetIncomeLoss", "operatingIncome":"OperatingIncomeLoss",
    "cash":"CashAndCashEquivalentsAtCarryingValue", "debt":"LongTermDebtAndCapitalLeaseObligations",
    "assetsCurrent":"AssetsCurrent", "liabilitiesCurrent":"LiabilitiesCurrent",
    "shares":"CommonStockSharesOutstanding", "cashFlowYtd":"NetCashProvidedByUsedInOperatingActivities",
    "receivables":"AccountsReceivableNetCurrent", "inventory":"InventoryNet",
    "assets":"Assets", "liabilities":"Liabilities", "netIncomeYtd":"NetIncomeLoss",
    "capexYtd":"PaymentsToAcquirePropertyPlantAndEquipment",
}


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
                    if not valid_metric_period(name, form, fact.get("start"), period):
                        continue
                    candidates.append(dict(tag=tag,value=fact["val"],unit=unit,start=fact.get("start")))
                # 同一申报可能同时列单季与累计，累计项取最长的唯一期间。
                if name.endswith("Ytd") and candidates:
                    first = min(item["start"] for item in candidates)
                    candidates = [item for item in candidates if item["start"] == first]
                if len(candidates)==1:
                    values[name]=candidates[0]
        filings.append(dict(form=form,accession=accession,period=period,knownAt=known,
                            items=recent["items"][i],values=values,
                            source=f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-','')}/{doc}"))
    return dict(instrument=instrument,cik=cik,name=submissions["name"],filings=filings)


def label(value):
    return isinstance(value,str) and bool(value.strip()) and len(value) <= 240


def validate_details(filing, row):
    # 关系由 Agent 在所读申报中定位，不能将推断的受益程度作为事实传入。
    passages = row.get("passages", {})
    if not isinstance(passages,dict) or any(not label(k) or not isinstance(v,str) or not v.strip()
                                            for k,v in passages.items()):
        raise ValueError("披露段落需标明原文位置并提供非空文本")
    roles = {"supplier","customer","competitor","technology","alternative","investor","partner"}
    links = row.get("relationships", [])
    if not isinstance(links,list):
        raise ValueError("披露关系须为列表")
    for link in links:
        if (not isinstance(link,dict) or set(link) != {"name","role","location"}
                or not all(label(v) for v in link.values()) or link["role"] not in roles):
            raise ValueError("披露关系缺少名称、角色或原文位置")
    expenses = row.get("expenses", {})
    if not isinstance(expenses,dict):
        raise ValueError("费用须按原科目列示")
    revenue = row["values"].get("revenue", {})
    for name,item in expenses.items():
        if (not label(name) or not isinstance(item,dict)
                or set(item) != {"kind","value","unit","start","location"}
                or item["kind"] not in ("operating","noncash","oneOff")
                or not label(item["location"]) or item["unit"] != "USD"
                or type(item["value"]) not in (int,float)
                or item["start"] != revenue.get("start")
                or not valid_metric_period("revenue",filing["form"],item["start"],row["period"])):
            raise ValueError("费用须有原表定位、性质及同期间美元实绩")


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
        if filing["form"] not in ("10-Q","10-K","10-Q/A","10-K/A","8-K","8-K/A","424B4"):
            raise ValueError("不支持该披露类型")
        prospectus = filing["form"] == "424B4"
        if filing.get("basis") not in (None,"actual") or (prospectus and (
                filing.get("basis") != "actual" or not isinstance(filing.get("location"),str) or not filing["location"].strip())):
            raise ValueError("实绩须与备考分开，招股书须标注实际列和表格位置")
        history = filing.get("comparatives", [])
        if not isinstance(history,list) or history and not prospectus:
            raise ValueError("仅支持同一招股书的可比季度")
        periods = set()
        for row in [filing,*history]:
            if not isinstance(row,dict) or row is not filing and set(row)-{"expenses"} != {"period","values"}:
                raise ValueError("比较列需沿用同一实绩口径")
            end = date.fromisoformat(row["period"])
            if end > date.fromisoformat(filing["period"]) or end in periods:
                raise ValueError("比较季度重复或越界")
            periods.add(end)
            validate_details(filing,row)
            for name, value in row["values"].items():
                if not isinstance(value,dict) or type(value.get("value")) not in (float,int):
                    raise ValueError("财务数值无效")
                if name not in TAGS or value["unit"] != ("shares" if name=="shares" else "USD") or value["tag"] != TAGS[name]:
                    raise ValueError("财务单位或科目不符")
                if prospectus and not valid_metric_period(name,filing["form"],value.get("start"),row["period"]):
                    raise ValueError("招股书季度期间不符")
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
    # 同期法定季报优先，避免将招股书的历史比较列与后续披露混用。
    for period,form in list(reports):
        if form == "424B4" and (period,"10-Q") in reports:
            del reports[(period,form)]
    return dict(instrument=data["instrument"],name=data["name"],cik=data["cik"],cutoff=request["cutoff"],
                reports=[reports[k] for k in sorted(reports)],announcements=news,partial=not reports,
                version=saved["version"],collectedAt=saved["collectedAt"])


if __name__ == "__main__":
    cli(run)
