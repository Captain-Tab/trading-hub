import Decimal from "decimal.js";
import { accountKey, marketKey, requireValue } from "../../service/lib/trading-data/records.mjs";
import { blocked, preview, publish, scan } from "./archive.mjs";
import { owns } from "./accounts.mjs";
import { applies, at, validateLimit } from "./system.mjs";

const required = ["thesis","entry","sizing","risk","invalidates","exit"];
const subject = data => JSON.stringify([accountKey(data.account),marketKey(data.market),data.direction]);

export function record(ctx,input) {
  const {data} = input;
  if (!owns(ctx,data?.account)) return blocked("restricted");
  if (!data.market?.coin || !["long","short"].includes(data.direction)) return blocked("missing_subject");
  const output = publish(ctx,"plans",input,parent=>{
    requireValue(!parent || subject(parent.data) === subject(data),"subject_changed");
    validateLimit(data.limit);
    requireValue(!data.mode || ["plan","recall","original"].includes(data.mode),"invalid_mode");
  });
  if (output.phase !== "committed") return output;
  const gaps = required.filter(key=>!data[key]);
  // 交易研究已按决策时点核对过，计划写权不能扩大纪律读取范围。
  if (data.decision !== undefined) return {...output,gaps};
  const rules = at(ctx,data);
  if (rules.phase==="blocked") return {...output,gaps:[...gaps,rules.reason]};
  for (const {id,data:rule} of rules.value) {
    if (!rule.limit || !data.limit || rule.nature==="hypothesis" || new Decimal(data.limit).lte(rule.limit)) continue;
    const scope = applies(rule,data);
    if (scope==="不适用") continue;
    const uncertain = scope!=="适用" || rule.trigger || rule.action || rule.exception;
    gaps.push((uncertain ? "limit_unverified:" : "limit_conflict:")+id);
  }
  return {...output,gaps:[...gaps,...rules.gaps]};
}

// 取得时间限制本次可见材料。原件的可靠时点才可用于判断是否事前。
export function match(ctx,target,catalog) {
  if (!owns(ctx,target.account)) return blocked("restricted");
  const {value,gaps} = catalog ?? scan(ctx,"plans",{history:true,asOf:target.asOf});
  const candidates = new Map(), notes = [];
  for (const row of value) {
    if (target.planId && row.id !== target.planId) continue;
    if (subject(row.data)!==subject(target)) continue;
    if (["candidate","rejected"].includes(row.data.decision)) continue;
    const time = row.data.mode === "original" ? row.data.originalAt : row.recordedAt;
    if (row.data.mode === "recall" || time >= target.time) {
      notes.push({ref:row.ref,kind:row.data.mode==="recall" ? "recall" : time===target.time ? "uncertain" : "later"});
      continue;
    }
    const prior = candidates.get(row.id);
    if (!prior || prior.time<=time) candidates.set(row.id,{time,row});
  }
  // 取消先参与选版，再移除，避免恢复已失效的旧版。
  for (const [id,{row}] of candidates) {
    if (row.data.decision==="cancelled") candidates.delete(id);
  }
  // 同刻变更可能已经替代旧版，不能从旧版推断本次动机。
  const uncertain = notes.filter(note=>note.kind==="uncertain");
  for (const note of uncertain) candidates.delete(note.ref.id);
  if (!target.planId && candidates.size) {
    return {phase:"select",choices:[...candidates.keys()],notes};
  }
  const chosen = candidates.get(target.planId)?.row;
  const issues = uncertain.length ? [...gaps,"time_uncertain"] : [...gaps,"missing_plan"];
  return {...preview(chosen ?? null,chosen ? gaps : issues),notes};
}
