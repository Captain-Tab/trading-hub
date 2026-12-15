from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_core import cli, instant


def number(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("估值参数必须有限")
    return result


def reference_price(request):
    quote = request["referencePrice"]
    if (not isinstance(quote,dict) or quote.get("currency") != request["currency"]
            or not isinstance(quote.get("source"),str) or not quote["source"].strip()
            or not all(isinstance(x,str) for x in (quote.get("asOf"), request.get("cutoff")))
            or instant(quote["asOf"]) >= instant(request["cutoff"])):
        raise ValueError("反推需要截止前同币种且有来源的基准价")
    price = number(quote["value"])
    if price <= 0:
        raise ValueError("基准价必须为正")
    return price


def run(request,root):
    if not request["period"] or not request["currency"] or set(request["cases"]) != {"bear","base","bull"}:
        raise ValueError("须提供同期间同币种三情景")
    price = reference_price(request) if "referencePrice" in request else None
    shares = number(request["shares"])
    results = {}
    for name,case in request["cases"].items():
        if any(k in case and case[k]!=request[k] for k in ("currency","period")):
            raise ValueError("估值口径不一致")
        diluted = shares*(1+number(case["dilution"]))
        sales,multiple = number(case["revenue"]),number(case["multiple"])
        if shares<=0 or diluted<=0 or sales<0 or multiple<=0:
            raise ValueError("股本、营收或倍数无效")
        if request["method"]=="PE":
            margin = number(case["margin"])
            if margin<=0:
                results[name]={"missing":"非正盈利不适用市盈率"}
                continue
            equity = sales*margin*multiple
        elif request["method"] in ("PS","P/S"):
            if sales==0:
                results[name]={"missing":"零收入不适用市销率"}
                continue
            # 市销率的分子已经是股权价值，不再扣净债务。
            equity = sales*multiple
        elif request["method"]=="EV/Sales":
            if request.get("netDebt") is None:
                results[name]={"missing":"净债务未知"}
                continue
            equity = sales*multiple-number(request["netDebt"])
        else:
            raise ValueError("估值方法不支持")
        results[name]=dict(equity=str(equity),dilutedShares=str(diluted),perShare=str(equity/diluted))
        if price is not None:
            # 逐个反解变量，其余假设保持不变。负稀释余量表示原股本下也未覆盖价格。
            target = price*diluted
            if request["method"] == "EV/Sales":
                target += number(request["netDebt"])
            factor = margin if request["method"] == "PE" else Decimal(1)
            implied = dict(revenue=str(target/multiple/factor)) if target>0 else dict(missing="隐含企业价值非正")
            if sales>0 and request["method"] == "PE":
                implied["netMargin"] = str(target/multiple/sales)
            if equity>0:
                implied["dilutionLimit"] = str(equity/price/shares-1)
            results[name].update(implied=implied,returnRatio=str(equity/diluted/price-1))
    return {"assumptions":request,"results":results}


if __name__ == "__main__":
    cli(run)
