"""从同一可见快照复算经营线索。只列待验证问题，不给交易评分。"""
from datetime import date, timedelta
from decimal import Decimal

from tools.research_core import comparison_rows, valid_metric_period

WORKING_CAPITAL_GAP_PP = 20
LEVERAGE_REVIEW = Decimal("0.85")
CASH_REVIEW = Decimal("0.7")
DAY = timedelta(days=1)


def amount(row, name):
    item = row["values"].get(name) if row else None
    if not item or item["unit"] != "USD" or not valid_metric_period(
            name, row["form"], item.get("start"), row["period"]):
        return None
    return Decimal(str(item["value"]))


def start(row, name):
    return date.fromisoformat(row["values"][name]["start"])


def end(row):
    return date.fromisoformat(row["period"])


def rolling(rows, current, prior, name):
    """滚动年度只接受全年、连续四季或同财年起点的年报加减累计。"""
    annual_key = "netIncome" if name == "netIncomeYtd" else name
    if current["form"].startswith("10-K"):
        return amount(current, annual_key)
    prospectus = current["form"] == "424B4"
    if prospectus and name != "cashFlowYtd":
        if len(rows) < 4:
            return None
        quarters = rows[-4:]
        amounts = [amount(q, annual_key) for q in quarters]
        if None in amounts or any(end(a)+DAY != start(b,annual_key) for a,b in zip(quarters,quarters[1:])):
            return None
        days = (end(current)-start(quarters[0],annual_key)).days+1
        return sum(amounts) if 350 <= days <= 380 else None
    now, old = amount(current,name), amount(prior,name)
    if now is None or old is None:
        return None
    year = next((q for q in rows if (prospectus or q["form"].startswith("10-K"))
                 and end(q)+DAY == start(current,name)), None)
    full = amount(year,annual_key)
    if full is None or start(year,annual_key) != start(prior,name) or end(prior) >= end(year):
        return None
    if not 350 <= (end(year)-start(year,annual_key)).days+1 <= 380:
        return None
    return full + now - old


def margin(row):
    income, revenue = amount(row,"operatingIncome"), amount(row,"revenue")
    if income is None or revenue is None or revenue <= 0 or start(row,"operatingIncome") != start(row,"revenue"):
        return None
    return income/revenue


def expense_changes(rows, prior):
    current = rows[-1]
    annual = current["form"].startswith("10-K")
    last = prior if annual else (rows[-2] if len(rows)>1 else None)
    sales, base = amount(current,"revenue"), amount(last,"revenue")
    if (not sales or sales<0 or not base or base<0 or last["form"].startswith("10-K") != annual
            or end(last)+DAY != start(current,"revenue")):
        return {}
    changes = {}
    for label,item in current.get("expenses",{}).items():
        old = last.get("expenses",{}).get(label)
        if not old or old["kind"] != item["kind"]:
            continue
        new_value,old_value = Decimal(str(item["value"])), Decimal(str(old["value"]))
        delta = new_value-old_value
        changes[label] = dict(kind=item["kind"],delta=float(delta),revenueDelta=float(sales-base),
                              ratio=float(new_value/sales),priorRatio=float(old_value/base),
                              refs=[dict(accession=r["accession"],period=r["period"],location=v["location"])
                                    for r,v in [(last,old),(current,item)]])
        if item["kind"] == "operating" and sales>base:
            changes[label]["shareOfIncrement"] = float(delta/(sales-base))
    return changes


def conversion_period_matches(rows, prior):
    # 两个滚动值均已算出。季报桥接共用上年同期末，招股书利润则来自四季相加。
    current = rows[-1]
    if current["form"] == "424B4":
        return end(prior)+DAY == start(rows[-4],"netIncome")
    if current["form"].startswith("10-K"):
        return start(current,"netIncome") == start(current,"cashFlowYtd")
    return True


def health(reports, metrics):
    current = reports[-1]
    rows, prior = comparison_rows(reports)
    profit = rolling(rows,current,prior,"netIncomeYtd")
    cash = rolling(rows,current,prior,"cashFlowYtd")
    values = dict(netIncomeTtm=profit, cashFlowTtm=cash, operatingMargin=margin(current),
                  priorOperatingMargin=margin(prior))
    if current["form"] == "424B4" and cash is not None:
        sales = rolling(rows,current,prior,"revenue")
        if sales and sales>0 and end(prior)+DAY == start(rows[-4],"revenue"):
            values["cashFlowMarginTtm"] = cash/sales
    alerts, leads = {}, {}
    values["cashConversion"] = None
    if cash is not None and profit is not None and profit > 0 and conversion_period_matches(rows,prior):
        values["cashConversion"] = cash/profit
        if cash/profit < CASH_REVIEW:
            alerts["cashConversion"] = "利润转成现金的比例偏低，查营运资本占用与非现金收益"
    assets, liabilities = amount(current,"assets"), amount(current,"liabilities")
    values["liabilitiesRatio"] = None
    if assets is not None and assets > 0 and liabilities is not None:
        values["liabilitiesRatio"] = liabilities/assets
        if liabilities/assets >= LEVERAGE_REVIEW:
            alerts["liabilitiesRatio"] = "核对可转债、到期结构和融资后备考列，不能据此断言偿债困难"
    growth = metrics["metrics"].get("revenueGrowth")
    rate = Decimal(growth["value"]) if growth and (amount(prior,"revenue") or 0) > 0 else None
    for field, question in (("receivables","查客户账期、逾期和回款"),("inventory","查备货、出货与跌价准备")):
        new, old = amount(current,field), amount(prior,field)
        key = field+"GapPp"
        values[key] = None
        if new is None or new < 0 or not old or old < 0 or rate is None:
            continue
        gap = (new/old-1-rate)*100
        values[key] = gap
        if gap >= WORKING_CAPITAL_GAP_PP:
            alerts[key] = question
    operating, base = values["operatingMargin"], values["priorOperatingMargin"]
    if rate is not None and rate > 0 and operating is not None and base is not None:
        if operating > max(0,base):
            leads["operatingLeverage"] = "收入与营业利润率同比上升，查提价、产品组合和一次性基数，再对照现金与定价"
        elif operating < base:
            alerts["marginPressure"] = "增长伴随利润率下降，分拆单位成本、一次性支出与客户议价"
            leads["upstream"] = "核对成本流向，查哪家供应商留住了增量利润及可替代性"
    if len(rows)>1 and not current["form"].startswith("10-K") and operating is not None:
        last = rows[-2]
        if end(last)+DAY == start(current,"revenue") and not last["form"].startswith("10-K"):
            previous = margin(last)
            if previous is not None:
                values["lastOperatingMargin"] = previous
            if previous is not None and previous > 0 >= operating:
                alerts["profitReversal"] = "上季盈利、本季转为非正，核对费用调节表与经营现金流"
                leads["costTransfer"] = "查新增开支流向哪些供应商，排除非现金费用后再核实受益方收入"
    changes = expense_changes(rows,prior)
    if any(c["kind"]=="operating" and c["delta"]>0 and c["ratio"]>c["priorRatio"]
           for c in changes.values()):
        alerts["costPressure"] = "逐项核对费用率上升，区分采购、研发、量价及低基数"
        leads["costTransfer"] = "沿披露核实供应商份额和利润留存，排除内部投入与替代路线"
    missing = [k for k,v in values.items() if v is None]
    return dict(phase="partial" if missing else "complete", missing=missing, alerts=alerts, leads=leads,
                expenseChanges=changes,
                values={k:int(v) if k.endswith("Ttm") and v == int(v) else float(v)
                        for k,v in values.items() if v is not None},
                periods=[dict(period=r["period"],accession=r["accession"]) for r in rows])
