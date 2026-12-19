import Decimal from "decimal.js";
import { accountKey, authorize, digest, marketKey, requireValue } from "../../service/lib/trading-data/records.mjs";
import { blocked, preview, read, scan } from "./archive.mjs";
import { actionKey, readTradeNotes, frozen, load, verify } from "./evidence.mjs";

const Money = Decimal.clone({precision:100});

function contains(scope,old) {
  return accountKey(scope.account)===accountKey(old.account) &&
    digest(scope.markets)===digest(old.markets) && digest(scope.kinds)===digest(old.kinds) &&
    scope.start<=old.start && scope.T>=old.T && scope.asOf>=old.asOf;
}

function restore(ctx,data) {
  const scope=authorize(ctx.scope,ctx,"read");
  requireValue(contains(scope,data.scope),"restricted");
  let denied=false;
  const permitted=(ref,source)=>{
    const visible=ctx.permitted===undefined || ctx.permitted(ref,source)===true;
    if (!visible) denied=true;
    return visible;
  };
  try { return frozen({...ctx,scope:data.scope,permitted},data); }
  catch(e) {
    throw new Error(denied?"restricted":e.code?"unavailable":e.message);
  }
}

// 原报告先按精确批次核验。扩大观察窗只影响其余三份视图。
export async function revisit(ctx,id,ref) {
  const item=read(ctx,"reviews",id,ref);
  if (item.phase!=="preview") return item;
  try {
    const {data}=item.value;
    const original=restore(ctx,data);
    const {scope}=ctx, old=data.scope;
    const extras={};
    const notes=[];
    for (const saved of data.cases) {
      if (!saved.tradeNoteRefs?.length) continue;
      const result=readTradeNotes({...ctx,scope:old},original,{caseKey:saved.key,
        actionKeys:saved.actions.map(a=>a.key),versions:saved.tradeNoteRefs});
      if (!result.value) return blocked(result.reason ?? "missing_revision");
      notes.push(...result.value);
    }
    if (notes.length) extras.tradeNotes=[...new Map(notes.map(n=>[n.noteId,n])).values()];
    requireValue(scope.start===old.start,"different_start");
    if (scope.T===old.T && scope.asOf===old.asOf) return preview({...extras,original},item.gaps);
    requireValue(scope.asOf>old.asOf,"later_cutoff_required");
    const corrected=await load({...ctx,scope:{...old,asOf:scope.asOf}});
    if (!corrected.value) return corrected;
    if (scope.T===old.T) return preview({...extras,original,corrected:corrected.value},[...item.gaps,...corrected.gaps]);
    const added=await load({...ctx,scope:{...scope,start:old.T}});
    if (!added.value) return added;
    const cumulative=await load(ctx);
    if (!cumulative.value) return cumulative;
    return preview({...extras,original,corrected:corrected.value,added:added.value,cumulative:cumulative.value},
      [...new Set([...item.gaps,...corrected.gaps,...added.gaps,...cumulative.gaps])]);
  } catch (e) { return blocked(e.code?"unavailable":e.message); }
}

function matches(action,filter) {
  return (filter.tid==null || action.tid===filter.tid) &&
    (!filter.batch || action.sources.some(s=>s.batch===filter.batch && s.row===filter.row)) &&
    (!filter.role || action.role===filter.role) &&
    (!filter.strategyId || action.strategy?.id===filter.strategyId) &&
    (!filter.planId || action.plan?.id===filter.planId) &&
    (!filter.ruleId || action.checks.some(c=>c.ref.id===filter.ruleId));
}

function locate(value,ctx) {
  const {value:rows,gaps}=scan(ctx,"reviews",{history:true});
  // 是否能断言未复盘取决于宿主确认的查阅范围，不能根据隐藏档案的数量推断。
  if (ctx.access?.("reviews","*","read")!==true) gaps.push("coverage_unconfirmed");
  const found=new Map(), uncertain=new Set(), verified=new Map();
  const index=new Map();
  for(const trade of value.cases) {
    for (const a of trade.actions) {
      index.set(JSON.stringify([marketKey(trade.market),trade.direction,actionKey(a)]),{trade,a});
    }
  }
  for (const {ref,current,data} of rows) {
    if (accountKey(value.result.scope.account)!==accountKey(data.scope.account)) continue;
    for (const saved of data.cases) {
      const grouped=new Map();
      for(const action of saved.actions) {
        const entry=index.get(JSON.stringify([marketKey(saved.market),saved.direction,action.key]));
        if (!entry) continue;
        const {trade,a}=entry;
        if (data.replayable && !verified.has(data.calculation)) {
          try {
            restore(ctx,data);
            verified.set(data.calculation,true);
          } catch { verified.set(data.calculation,false); }
        }
        if (!data.replayable || !verified.get(data.calculation) || a.time!==action.time || a.px!==action.px || a.oid!==action.oid ||
          a.before!==action.before || a.after!==action.after || a.quantity!==action.quantity) {
          if(current) uncertain.add(trade.key);
          continue;
        }
        if (!grouped.has(trade)) grouped.set(trade,[]);
        const sources=a.evidence.map(({batch,row})=>({batch,row}));
        grouped.get(trade).push({...action,sources});
      }
      for (const [trade,actions] of grouped) {
        if (!found.has(trade.key)) found.set(trade.key,[]);
        const full=saved.full && saved.key===trade.key && actions.length===trade.actions.length;
        found.get(trade.key).push({ref,current,full,actions,key:trade.key,market:trade.market,direction:trade.direction});
      }
    }
  }
  return {found,uncertain,gaps};
}

function classify(trade,hits,uncertain) {
  const active=hits.filter(h=>h.current);
  const complete=active.filter(h=>h.full);
  let coverage=active.length?"部分复盘":"未复盘";
  if (uncertain || trade.status==="partial") coverage="待核";
  if (complete.length) coverage="完整复盘";
  if (trade.status==="open") coverage="未平仓";
  const actions=complete.flatMap(h=>h.actions);
  // 每份报告须独立证明整个周期的归属，不能用平仓时才出现的策略补齐开仓。
  const refs=complete.filter(h=>h.actions.every(a=>a.strategy)).flatMap(h=>h.actions.map(a=>a.strategy));
  const strategies=[...new Map(refs.map(ref=>[ref.digest,ref])).values()];
  const checks=actions.flatMap(a=>a.checks).filter(c=>c.result!=="不适用");
  const discipline=checks.some(c=>c.result==="违反")?"违反":
    checks.length && checks.every(c=>c.result==="符合")?"符合":"证据不足";
  return {key:trade.key,status:trade.status,coverage,strategies,discipline,net:trade.net,settlement:trade.settlement};
}

function statistics(unit,cases) {
  const values=cases.map(c=>new Money(c.net));
  const wins=values.filter(v=>v.gt(0)), flat=values.filter(v=>v.isZero()).length;
  const sum=rows=>rows.reduce((a,b)=>a.plus(b),new Money(0));
  const total=sum(values), largest=wins.reduce((a,b)=>a.gt(b)?a:b,new Money(0));
  return {unit,count:values.length,total:total.toFixed(),wins:wins.length,flat,losses:values.length-wins.length-flat,
    concentration:wins.length?largest.div(sum(wins)).toSignificantDigits(16).toFixed():null,
    withoutLargest:wins.length && values.length>1?total.minus(largest).toFixed():null};
}

function summarize(cases,strategyId) {
  const closed=cases.filter(c=>c.status==="closed");
  const assigned=closed.filter(c=>c.strategies.length===1 && (!strategyId || c.strategies[0].id===strategyId));
  const groups=[];
  for(const rows of Map.groupBy(assigned,c=>c.strategies[0].digest).values()) {
    const known=rows.filter(c=>c.net!=null && c.settlement);
    const units=Array.from(Map.groupBy(known,c=>c.settlement),([unit,list])=>statistics(unit,list));
    groups.push({strategy:rows[0].strategies[0],count:rows.length,defined:known.length,
      excluded:rows.length-known.length,units,cases:rows.map(c=>c.key)});
  }
  return {closed:closed.length,ambiguous:closed.filter(c=>c.strategies.length>1).length,
    unassigned:closed.filter(c=>!c.strategies.length).length,groups};
}

export function query(ctx,value,filter={}) {
  try {
    verify(ctx,value);
    requireValue(filter.tid==null || filter.market,"market_required");
    requireValue((filter.batch==null && filter.row==null) || (filter.batch && Number.isInteger(filter.row)));
    const {found,uncertain,gaps}=locate(value,ctx);
    const hits=[],cases=[];
    const incomplete=gaps.length || !value.result.coverage.fills?.complete;
    for(const trade of value.cases) {
      const linked=found.get(trade.key) ?? [];
      cases.push(classify(trade,linked,incomplete || uncertain.has(trade.key)));
      if (filter.market && marketKey(filter.market)!==marketKey(trade.market)) continue;
      for (const hit of linked) {
        if (filter.reviewId && hit.ref.id!==filter.reviewId) continue;
        if (hit.actions.some(a=>matches(a,filter))) hits.push(hit);
      }
    }
    const disputed=value.result.disputed.length;
    if (disputed || uncertain.size) gaps.push("unverified");
    return preview({cases,hits,disputed,...summarize(cases,filter.strategyId)},[...new Set([...gaps,...value.result.gaps])]);
  } catch(e) { return blocked(e.code?"unavailable":e.message); }
}
