import Decimal from "decimal.js";
import { accountKey, marketKey, normalizeAccount, requireValue } from "../../service/lib/trading-data/records.mjs";
import { owns } from "./accounts.mjs";
import { blocked, preview, publish, scan } from "./archive.mjs";

export function validateLimit(value) {
  if (value !== undefined) requireValue(typeof value === "string" &&
    /^\d{1,32}(\.\d{1,32})?$/.test(value) && new Decimal(value).gte(0), "invalid_limit");
}

export function change(ctx,kind,input) {
  const {data} = input;
  if (!["rules","strategies"].includes(kind)) return blocked("invalid_kind");
  if (data?.account && ctx.accountId !== undefined && !owns(ctx,data.account)) return blocked("restricted");
  return publish(ctx,kind,input,()=>{
    requireValue(typeof data.title === "string" && data.title.trim(), "missing_title");
    if (data.account != null) normalizeAccount(data.account);
    validateLimit(data.limit);
    if (data.limit !== undefined) requireValue(data.market?.coin,"limit_requires_market");
    if (data.status === "candidate" && data.source) requireValue(data.counter && input.reason,"missing_counter");
  });
}

export function applies(data,{market,strategyId,direction}) {
  if (data.market && market && marketKey(data.market)!==marketKey(market)) return "不适用";
  if (data.direction && direction && data.direction!==direction) return "不适用";
  if (data.strategyId && strategyId && data.strategyId!==strategyId) return "不适用";
  if ((data.strategyId && !strategyId) || (data.market && !market) || (data.direction && !direction)) return "证据不足";
  return "适用";
}

// 同刻修订没有可靠先后关系，不继续套用上版。
export function at(ctx,target,kind="rules",catalog) {
  const {time=ctx.now?.() ?? Date.now(),asOf=Infinity,account} = target;
  if (account && ctx.accountId !== undefined && !owns(ctx,account)) return blocked("restricted");
  const {value,gaps:issues} = catalog ?? scan(ctx,kind,{history:true,asOf});
  const gaps = [...issues];
  const selected = new Map();
  for (const row of value) {
    const effective = row.data.effectiveAt ?? row.recordedAt;
    if (effective <= time && effective < asOf) selected.set(row.id,row);
  }
  const rows = [];
  for (const row of selected.values()) {
    const {data} = row;
    if (data.account) {
      if (!account) continue;
      try { if (accountKey(account)!==accountKey(data.account)) continue; }
      catch { gaps.push("invalid_account"); continue; }
    }
    if (target.time!=null && (data.effectiveAt ?? row.recordedAt) === time) {
      gaps.push("time_uncertain");
      continue;
    }
    if (data.status === "active") rows.push(row);
  }
  return preview(rows,gaps);
}

export function matchesTrigger(data,trigger) {
  return !data.trigger || data.trigger === trigger;
}

export function conflicts(rules,action,trigger) {
  const matching = rules.filter(({data})=>data.action === action && matchesTrigger(data,trigger) &&
    data.nature !== "hypothesis" && ["forbid","require"].includes(data.instruction));
  return new Set(new Set(matching.map(r=>r.data.instruction)).size>1 ? matching.map(r=>r.id) : []);
}
