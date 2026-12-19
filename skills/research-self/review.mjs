import Decimal from "decimal.js";
import { requireValue } from "../../service/lib/trading-data/records.mjs";
import { blocked, preview, publish, scan } from "./archive.mjs";
import { at, applies, conflicts, matchesTrigger, ruleConstraint } from "./system.mjs";
import { match } from "./plans.mjs";
export { query, revisit } from "./history.mjs";
import { actionKey, readTradeNotes, fingerprint, frozen, select, verify } from "./evidence.mjs";

function quantityCheck(action,limit) {
  const before=new Decimal(action.before).abs(), after=new Decimal(action.after).abs();
  return {result:after.lte(limit) ? "符合" : "违反", breach:before.lte(limit) && after.gt(limit)};
}

function checksFor(rows,action,target,trigger) {
  const applicable=rows.filter(r=>applies(r.data,target)==="适用");
  const conflict=conflicts(applicable,action.role,trigger);
  return rows.map(({ref,data})=>{
    const scope=applies(data,target);
    if (scope!=="适用") return {ref,result:scope};
    if (data.nature==="hypothesis") return {ref,result:"不适用",reason:"观察假设"};
    if (conflict.has(ref.id)) return {ref,result:"证据不足",reason:"规则冲突"};
    if (data.action && data.action!==action.role) return {ref,result:"不适用"};
    if (!matchesTrigger(data,trigger)) return {ref,result:"证据不足",reason:"触发条件未核实"};
    const constraint=ruleConstraint(data);
    if (constraint==="quantity") return {ref,...quantityCheck(action,data.limit)};
    if (constraint==="forbid") return {ref,result:"违反",breach:true,perOrder:true};
    return {ref,result:"证据不足",reason:"需核实语义与例外"};
  });
}

function analyze(ctx,trade,action,options,catalog) {
  const decision=options.decisions?.[action.tid ?? actionKey(action)];
  const time=decision?.time ?? action.time;
  requireValue(Number.isSafeInteger(time) && time>=0 && time<=action.time,"invalid_decision_time");
  const target={account:ctx.owner,market:trade.market,direction:trade.direction,
    time,asOf:ctx.scope.asOf,planId:options.planId};
  const plan=options.planId===null ? preview(null) : match(ctx,target,catalog.plans);
  if (plan.phase!=="preview") return plan;
  const strategyId=options.strategyId ?? plan.value?.data.strategyId;
  const strategies=at(ctx,target,"strategies",catalog.strategies);
  if (strategies.phase==="blocked") return strategies;
  const strategy=strategies.value.find(s=>s.id===strategyId && applies(s.data,target)==="适用");
  const rules=at(ctx,target,"rules",catalog.rules);
  if (rules.phase==="blocked") return rules;
  const gaps=[...rules.gaps,...plan.gaps,...strategies.gaps];
  if (strategyId && !strategy) gaps.push("strategy_unconfirmed");
  const checks=checksFor(rules.value,action,{...target,strategyId:strategy?.id},decision?.trigger);
  const bound=plan.value;
  if (decision?.time==null) gaps.push("decision_time_unknown");
  const check=decision?.time!=null && bound?.data.limit ? quantityCheck(action,bound.data.limit) : {result:"证据不足"};
  return preview({...action,decisionTime:decision?.time ?? null,trigger:decision?.trigger,
    strategy:strategy?.ref,plan:bound && {ref:bound.ref,thesis:bound.data.thesis,
      recordedAt:bound.recordedAt,originalAt:bound.data.originalAt,...check},notes:plan.notes,checks},gaps);
}

export function evaluate(ctx,value,options={}) {
  try {
    verify(ctx,value);
    const choice=select(value,options);
    if (choice.phase!=="preview") return choice;
    const trade=choice.value;
    const {actionKeys}=options;
    const chosen=trade.actions.filter(a=>!actionKeys || actionKeys.includes(actionKey(a)));
    requireValue(chosen.length && (!actionKeys || Array.isArray(actionKeys) && chosen.length===actionKeys.length),"unknown_action");
    const catalog={};
    for(const kind of ["plans","strategies","rules"]) {
      catalog[kind]=scan(ctx,kind,{history:true,asOf:ctx.scope.asOf});
    }
    const actions=[],violations=[];
    const countedOrders=new Set();
    const gaps=new Set([...trade.gaps,...value.result.gaps]);
    for(const action of chosen) {
      const result=analyze(ctx,trade,action,options,catalog);
      if (result.phase!=="preview") return result;
      actions.push(result.value);
      for (const g of result.gaps) gaps.add(g);
      for (const check of result.value.checks) {
        if (!check.breach) continue;
        // 禁止动作按委托计，数量上限按每次从限内进入超限计。
        if (check.perOrder && action.oid!=null) {
          const key=JSON.stringify([check.ref.digest,action.oid]);
          if (countedOrders.has(key)) continue;
          countedOrders.add(key);
        }
        violations.push({rule:check.ref,oid:action.oid,tid:action.tid,batch:action.batch,row:action.row,role:action.role});
      }
    }
    const full=trade.status==="closed" && chosen.length===trade.actions.length;
    const motive=actions.find(a=>a.role==="open" && a.decisionTime!=null)?.plan?.thesis ?? "未知";
    const assessment=options.assessment;
    const complete=["judgment","plan","execution","result"].every(k=>
      typeof assessment?.[k]==="string" && assessment[k].trim());
    const extra={};
    if (options.includeNotes===true) {
      const notes=readTradeNotes(ctx,value,{caseKey:trade.key,actionKeys:chosen.map(actionKey)});
      if (notes.value) extra.tradeNotes=notes.value;
      else gaps.add("trade_notes:"+notes.reason);
    }
    return preview({...extra,assessment,complete,market:trade.market,direction:trade.direction,key:trade.key,full,actions,violations,motive,
      orders:new Set(actions.map(a=>a.oid).filter(id=>id!=null)).size,
      net:full ? trade.net : null,settlement:trade.settlement ?? null},[...gaps]);
  } catch(e) { return blocked(e.message); }
}

// 报告只冻结选中动作的证据引用。原件独立保存，不复制成交原文。
function summarize(trade) {
  const actions=trade.actions.map(a=>({
    key:actionKey(a),px:a.px,tid:a.tid,oid:a.oid,batch:a.batch,row:a.row,role:a.role,time:a.time,
    before:a.before,after:a.after,quantity:a.quantity,decisionTime:a.decisionTime,trigger:a.trigger,
    notes:a.notes,strategy:a.strategy,plan:a.plan?.ref,planCheck:a.plan?.result,checks:a.checks,
  }));
  const {tradeNotes,...rest}=trade;
  const refs=tradeNotes?.map(({noteId,revision,actionKeys})=>({noteId,revision,actionKeys}));
  return {...rest,...(refs?.length ? {tradeNoteRefs:refs} : {}),full:trade.full && trade.complete,actions};
}

export function saveReview(ctx,value,input) {
  try {
    verify(ctx,value);
    const {result}=value;
    const {id,operationId,previous,reason,body,reportOnly=false,selections=[{}]}=input;
    requireValue(typeof reportOnly==="boolean" && typeof body==="string" && body.trim() &&
      Array.isArray(selections) && selections.length,"missing_review");
    const cases=[],gaps=new Set();
    for(const options of selections) {
      const evaluated=evaluate(ctx,value,options);
      if (evaluated.phase!=="preview") return evaluated;
      if (options.includeNotes && !evaluated.value.tradeNotes) return blocked("trade_notes_unavailable");
      cases.push(summarize(evaluated.value));
      for(const g of evaluated.gaps) gaps.add(g);
    }
    const data={scope:result.scope,method:result.version,refs:result.refs,
      calculation:fingerprint(result),replayable:!reportOnly,cases,gaps:[...gaps]};
    if (!reportOnly) frozen(ctx,data);
    return publish(ctx,"reviews",{id,operationId,previous,reason,body,data});
  } catch(e) { return blocked(e.code ? "unavailable" : e.message); }
}
