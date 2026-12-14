"""可选研究方法。交易指令不属于本入口。"""
from datetime import date
from decimal import Decimal
from math import isfinite
from urllib.parse import urlsplit

from research_core import digest, instant, verified


def resource_key(uri):
    parsed = urlsplit(uri)
    return parsed.hostname, parsed.port or 443, parsed.path.rstrip("/"), parsed.query


def consensus_record(request, root_evidence):
    method = request["method"]
    record = method.get("consensusEvidence")
    if not record or request.get("asOf"):
        return None
    source = verified(record, "consensus")
    fields = {"kind","instrument","publisher","uri","knownAt","metric","period","unit","value"}
    if not isinstance(source,dict) or set(source) != fields or not numeric(source["value"]):
        return None
    uri = urlsplit(source.get("uri",""))
    if (source.get("kind") != "consensus" or source.get("instrument") != request["instrument"]
            or uri.scheme != "https" or not uri.hostname or uri.username or not uri.path.strip("/")
            or not isinstance(source["publisher"],str) or not source["publisher"].strip()
            or resource_key(source["uri"]) in {resource_key(link) for link in root_evidence} or not source.get("knownAt")
            or instant(source["knownAt"]) >= instant(request["cutoff"])):
        return None
    return source


def numeric(value):
    return type(value) in (int,float) and isfinite(value)


def expectation(forecast,consensus,evidence,record):
    if not forecast or not consensus or not record or consensus.get("source") != digest(record):
        return {"missing":"共识未知"}
    if (consensus["source"] in evidence or not numeric(forecast.get("value"))
            or not numeric(consensus.get("value")) or any(record.get(k) != consensus.get(k)
                for k in ("metric","period","unit","value"))):
        return {"missing":"共识未知"}
    for field in ("period","metric","unit"):
        if not forecast.get(field) or forecast[field]!=consensus.get(field):
            return {"missing":"共识不可比"}
    if not forecast.get("firstIndicator") or not forecast.get("source") in evidence:
        return {"missing":"预测缺少依据或观察指标"}
    return dict(difference=str(Decimal(str(forecast["value"]))-Decimal(str(consensus["value"]))),
                forecast=forecast,consensus=consensus)


def assess(case,evidence,record=None):
    reasons = []
    veto = case.get("veto",[])
    gap = expectation(case.get("forecast"),case.get("consensus"),evidence,record)
    if veto:
        return dict(level="red",reasons=veto,expectation=gap)
    gates = case.get("gates",{})
    for name in ("bottleneck","awareness","valuation"):
        gate = gates.get(name,{})
        if gate.get("status") not in ("pass","partial") or gate.get("source") not in evidence:
            reasons.append(name+" 未通过或无证据")
    if case.get("active") is not True:
        reasons.append("瓶颈有效性未知")
    if case.get("stage") not in ("ramp","mature","certification") or case.get("dilutionCovered") is not True:
        reasons.append("发展阶段或持续稀释风险")
    if "missing" in gap or case.get("missing"):
        reasons.append("关键证据缺失")
    signals = {s["metric"] for s in case.get("signals",[]) if s.get("metric") and s.get("source") in evidence}
    if len(signals)<2:
        reasons.append("领先信号不足")
    checks = set()
    quantitative = False
    for rule in case.get("tests",[]):
        if not all(rule.get(k) for k in ("metric","date","action","operator")) or rule.get("threshold") is None:
            continue
        if rule["operator"] not in ("<",">","<=",">=","==","!="):
            continue
        number = numeric(rule["threshold"])
        if not number and (rule["operator"] not in ("==","!=") or not isinstance(rule["threshold"],str)
                           or not rule["threshold"].strip()):
            continue
        try:
            date.fromisoformat(rule["date"])
        except (TypeError,ValueError):
            continue
        checks.add((rule["metric"],rule["operator"],str(rule["threshold"])))
        if number:
            quantitative = True
    if len(checks)<2 or not quantitative:
        reasons.append("证伪条件不足")
    if len(set(case.get("chain",[])))<3 or not all(case.get(k) for k in
            ("alternative","counterexample","capture","pricedIn","bottleneckRisk")):
        reasons.append("产业链或反方论据不足")
    return dict(level="yellow" if reasons else "green",reasons=reasons,expectation=gap)
