import { collect, prepareBatch, readWindow, saveBatch } from "../../service/lib/trading-data/index.mjs";
import { authorize, digest, marketKey, permitted, requireValue } from "../../service/lib/trading-data/records.mjs";
import { owns } from "./accounts.mjs";
import { syncSelected } from "./sync.mjs";
import { replay } from "../../service/lib/trading-analysis/replay.mjs";
import { blocked, preview } from "./archive.mjs";

const loaded = new WeakMap();
const direction = position => position.startsWith("-") ? "short" : "long";
const location = ref => [ref.evidence[0].batch,ref.evidence[0].row].join("/");

export function actionKey(action) {
  const {tid,role,original,row} = action;
  return JSON.stringify([role,tid == null ? [original,row] : tid]);
}

function roles(action) {
  const {batch,row,digest:original} = action.evidence[0];
  const base = {...action,batch,row,original};
  if (action.type === "reverse") return [
    {...base,role:"close",direction:direction(action.before),after:"0",quantity:action.closed},
    {...base,role:"open",direction:direction(action.after),before:"0",quantity:action.opened},
  ];
  return [{...base,role:action.type,direction:direction(action.after==="0" ? action.before : action.after)}];
}

// 直接按公共回放给出的周期引用取动作。未归入周期的片段不跨缺口拼接。
function marketCases({market,actions,cycles,gaps}) {
  const parts = actions.flatMap(roles);
  const lookup = new Map(parts.map(a=>[location(a)+a.direction,a]));
  const used = new Set();
  const cases = cycles.map(c=>{
    const selected = c.refs.map(ref=>lookup.get(location(ref)+c.direction));
    requireValue(selected.every(Boolean),"missing_action");
    selected.forEach(a=>used.add(a));
    return {market,direction:c.direction,status:"closed",actions:selected,gaps:c.reason ? [c.reason] : [],
      net:c.net,gross:c.gross,fees:c.fees,settlement:c.settlement};
  });
  const open = gaps.find(g=>g.reason==="open_end");
  let fragment;
  for (const a of parts) {
    if (used.has(a)) { fragment=null; continue; }
    if (!fragment || fragment.direction!==a.direction || fragment.actions.at(-1).after!==a.before ||
        gaps.some(g=>g.time>fragment.actions.at(-1).time && g.time<=a.time)) {
      fragment={market,direction:a.direction,status:"partial",actions:[],gaps:gaps.map(g=>g.reason),net:null};
      cases.push(fragment);
    }
    fragment.actions.push(a);
    if (open && location(open)===location(a) && a.after!=="0") fragment.status="open";
    if (a.after==="0") fragment=null;
  }
  return cases.map(c=>({...c,key:digest([marketKey(market),c.direction,c.actions.map(actionKey)])}));
}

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

export async function load(ctx,{sources=[],save=false,network=false}={}) {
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
    return {...result,phase:writes.length ? "committed" : "preview",writes};
  } catch (e) {
    return {...blocked(e.code ? "unavailable" : e.message),writes};
  }
}

// 仅用于明确请求最新证据的研究。历史重放继续使用固定 asOf 的 load。
export async function loadLatest(ctx) {
  try {
    const scope=ownerScope(ctx);
    const clock=()=>ctx.now?.() ?? Date.now();
    requireValue(scope.T<=clock(),"future_window");
    const sync=await syncSelected(ctx,{ifNeeded:true});
    if (!sync.ok) return {...blocked(sync.reason ?? "sync_failed"),sync};
    authorize(scope,ctx,"read");
    requireValue(owns(ctx,scope.account),"restricted");
    const current={...ctx,scope:{...scope,asOf:clock()+1}};
    const result=await load(current);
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
