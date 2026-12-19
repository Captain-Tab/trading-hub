import { actionKey, marketCases } from "../../service/lib/trading-data/trade-cases.mjs";
export { actionKey };
import Decimal from "decimal.js";
import { syncChecks } from "../../service/lib/trading-data/store.mjs";
import { getNotes, saveNote, updateNote, collect, prepareBatch, readWindow, saveBatch } from "../../service/lib/trading-data/index.mjs";
import { authorize, digest, marketKey, permitted, requireValue } from "../../service/lib/trading-data/records.mjs";
import { owns } from "./accounts.mjs";
import { syncSelected } from "./sync.mjs";
import { replay } from "../../service/lib/trading-analysis/replay.mjs";
import { blocked, preview } from "./archive.mjs";

const loaded = new WeakMap();
function build(view,ctx) {
  const result = replay(view);
  const cases = result.markets.flatMap(marketCases);
  const value = {result,cases};
  loaded.set(value,{root:ctx.root,hash:digest(value)});
  return preview(value,[...result.gaps,...result.markets.flatMap(m=>m.gaps.map(g=>g.reason))]);
}

function ownerScope(ctx) {
  const scope=authorize(ctx.scope,ctx,"read");
  requireValue(owns(ctx,scope.account),"restricted");
  return scope;
}

export function verify(ctx,value) {
  const proof=loaded.get(value);
  requireValue(proof && proof.root===ctx.root && proof.hash===digest(value),"invalid_evidence");
  const scope=ownerScope(ctx);
  requireValue(digest(scope)===digest(value.result.scope),"scope_mismatch");
  for (const c of Object.values(value.result.coverage)) {
    for (const s of c.sources) requireValue(permitted(ctx,s.ref,s.source),"restricted");
  }
}

export function fingerprint({scope,version,refs,markets,window,cycles,fills,orders,positions,equity}) {
  return digest({scope,version,refs,markets,window,cycles,fills,orders,positions,equity});
}

export function frozen(ctx,manifest) {
  const scope=ownerScope(ctx);
  requireValue(digest(scope)===digest(manifest.scope),"scope_mismatch");
  requireValue(manifest.replayable && manifest.refs.length,"report_only");
  const result=build(readWindow(scope,ctx,{refs:manifest.refs}),ctx);
  requireValue(manifest.calculation===fingerprint(result.value.result),"cannot_replay");
  return result.value;
}

export async function load(ctx,{sources=[],save=false,network=false,includeNotes=false,selection}={}) {
  const writes=[];
  try {
    const scope=ownerScope(ctx);
    requireValue(typeof save==="boolean" && typeof network==="boolean");
    // 每次等待后按原请求范围核验全部所需权限。拒绝时让采集器带回已提交回执。
    const canContinue=()=>{
      try {
        authorize(scope,ctx,"read");
        if (save) authorize(scope,ctx,"save");
        if (network) authorize(scope,ctx,"network");
        return owns(ctx,scope.account);
      } catch { return false; }
    };
    requireValue(canContinue(),"restricted");
    const extra=sources.map(({kind,raw,meta})=>prepareBatch(scope,kind,raw,meta));
    if (save) for (const batch of extra) {
      requireValue(canContinue(),"restricted");
      const receipt=saveBatch(batch,digest(batch),ctx);
      writes.push(receipt);
      if (receipt.phase!=="committed") return {...receipt,writes};
    }
    const view=network ? await collect(scope,ctx,{save,extra:save ? [] : extra,canContinue}) :
      readWindow(scope,ctx,{extra:save ? [] : extra});
    writes.push(...(view.writes ?? []));
    const pending=writes.find(w=>w.phase!=="committed");
    if (pending) return {...pending,writes};
    if (view.phase==="blocked" || !canContinue()) return {...blocked("restricted"),writes};
    if (view.gaps.some(g=>g.endsWith(":receipt_unknown") || g.endsWith(":fetch_or_storage_failed"))) {
      return {...blocked("collection_failed"),writes};
    }
    const result=build(view,ctx);
    if (includeNotes===true) result.tradeNotes=readTradeNotes(ctx,result.value,selection ?? {});
    return {...result,phase:writes.length ? "committed" : "preview",writes};
  } catch (e) {
    return {...blocked(e.code ? "unavailable" : e.message),writes};
  }
}

// 仅用于明确请求最新证据的研究。历史重放继续使用固定 asOf 的 load。
export async function loadLatest(ctx,{includeNotes=false,selection}={}) {
  try {
    const scope=ownerScope(ctx);
    const clock=()=>ctx.now?.() ?? Date.now();
    requireValue(scope.T<=clock(),"future_window");
    const sync=await syncSelected(ctx,{ifNeeded:true});
    if (!sync.ok) return {...blocked(sync.reason ?? "sync_failed"),sync};
    authorize(scope,ctx,"read");
    requireValue(owns(ctx,scope.account),"restricted");
    const current={...ctx,scope:{...scope,asOf:clock()+1}};
    const result=await load(current,{includeNotes,selection});
    return {...result,sync};
  } catch(e) { return blocked(e.code ? "unavailable" : e.message); }
}

export function select(value,{caseKey,market,direction:side}={}) {
  const candidates=value.cases.filter(c=>(!caseKey || c.key===caseKey) &&
    (!market || marketKey(c.market)===marketKey(market)) && (!side || side===c.direction));
  if (!candidates.length) return blocked("unavailable");
  if (candidates.length>1) return {phase:"select",choices:candidates.map(c=>({
    caseKey:c.key,market:c.market,direction:c.direction,start:c.actions[0].time,end:c.actions.at(-1).time,
  }))};
  return preview(candidates[0]);
}

// 只从本人已核实的周期构造绑定，不接受对话直接提供的账户或批次。
function noteContext(ctx,value,trade) {
  const noteAccess=mode=>{
    verify(ctx,value);
    return Boolean(ctx.accountId && ctx.access?.("trade_notes",ctx.accountId,mode)===true &&
      trade.actions.every(a=>ctx.notePermitted?.(actionKey(a),trade.market,trade.direction,mode) !== false));
  };
  return {...ctx,noteAccess};
}

export function recordTradeNote(ctx,value,input) {
  if (input.refused || input.speaker!=="owner" || !input.content?.trim()) return {phase:"skipped"};
  try {
    verify(ctx,value);
    const pending={phase:"pending",reason:"missing_evidence"};
    const choice=select(value,input);
    if (choice.phase==="select") return {phase:"pending",reason:"ambiguous",choices:choice.choices};
    if (!choice.value) return pending;
    const trade=choice.value;
    if (trade.status==="partial" || trade.actions[0].before!=="0") return pending;
    const whole=input.kind==="reflection" && input.actionKeys==null;
    const keys=whole ? trade.actions.map(actionKey) : input.actionKeys;
    if (!Array.isArray(keys) || !keys.length) return pending;
    const actions=trade.actions.filter(a=>keys.includes(actionKey(a)));
    if (actions.length!==new Set(keys).size) return pending;
    const host=noteContext(ctx,value,trade);
    requireValue(host.noteAccess("write"),"restricted");
    host.tradeProof=digest(trade.actions);
    const {operationId,noteId,previous,kind,content,event}=input;
    const write=noteId==null ? saveNote : updateNote;
    return write(host,{operationId,noteId,previous,kind,content,event,market:trade.market,
      direction:trade.direction,actionKeys:keys});
  } catch(e) { return blocked(e.code?"unavailable":e.message); }
}

export function readTradeNotes(ctx,value,selection) {
  try {
    verify(ctx,value);
    const {position}=selection;
    if (position) {
      const {observedAt,szi,coin}=position;
      const pending={phase:"pending",reason:"missing_evidence"};
      const market=selection.market;
      if (!ctx.scope.kinds.includes("fills") || !market || coin!==(market.dex ? market.dex+":" : "")+market.coin ||
          !Number.isSafeInteger(observedAt) || observedAt>=ctx.scope.T ||
          !(syncChecks(ctx,[],{current:true}).fills>=ctx.scope.T)) return pending;
      const open=value.cases.filter(c=>c.status==="open" && marketKey(c.market)===marketKey(market));
      const last=open[0]?.actions.at(-1);
      if (open.length!==1 || open[0].actions[0].before!=="0" || last.time>observedAt ||
          !new Decimal(last.after).eq(szi) || (selection.caseKey && selection.caseKey!==open[0].key)) return pending;
      // 同方向同数量重开时，旧回放也能匹配快照，须核对当前落库动作。
      // 只核对成交。受限的成交批次可能隐藏平仓和重开，资金费权限不决定持仓归属。
      const scope={...ctx.scope,kinds:["fills"]};
      const view=readWindow(scope,{...ctx,scope});
      if (view.gaps.includes("restricted")) return pending;
      const stored=build(view,ctx).value;
      const active=stored.cases.find(c=>c.status==="open" && c.key===open[0].key);
      if (!active || digest(active.actions)!==digest(open[0].actions)) return pending;
      selection={...selection,caseKey:open[0].key};
    }
    const choice=select(value,selection);
    if (!choice.value) return choice;
    const trade=choice.value;
    const keys=trade.actions.map(actionKey);
    const {actionKeys=keys,versions}=selection;
    requireValue(actionKeys.every(k=>keys.includes(k)),"unknown_action");
    return getNotes(noteContext(ctx,value,trade),{market:trade.market,direction:trade.direction,actionKeys,versions});
  } catch(e) { return blocked(e.code?"unavailable":e.message); }
}
