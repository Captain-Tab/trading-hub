import { randomUUID } from "node:crypto";
import { accountKey, authorize, digest, includesMarket, marketKey, requireValue } from "./records.mjs";
import { replay } from "../trading-analysis/replay.mjs";
import { actionKey, marketCases } from "./trade-cases.mjs";
import { noteTransaction } from "./store.mjs";

const text = value => typeof value==="string" && value.trim().length>0;
const failure = error => ({phase:"blocked",reason:error.code || error instanceof SyntaxError ? "unavailable" : error.message});

function check(ctx,mode,selection) {
  const scope=authorize(ctx.scope,ctx,"read");
  requireValue(ctx.accountId && scope.kinds.includes("fills") &&
    ctx.noteAccess?.(mode,selection)===true,"restricted");
  return accountKey(scope.account);
}

function keysOf(actionKeys) {
  requireValue(Array.isArray(actionKeys) && actionKeys.length && actionKeys.every(text),"missing_evidence");
  return [...new Set(actionKeys)].sort();
}

function eventData(event) {
  if (event==null) return null;
  if (event.pending===true) return {pending:true};
  requireValue(text(event.subject) && text(event.name),"missing_event");
  const keys=["subject","name","announcedAt","effectiveAt","window","timezone","reference"];
  requireValue(![event.announcedAt,event.effectiveAt,event.window].some(Boolean) || text(event.timezone),"missing_timezone");
  return Object.fromEntries(keys.filter(k=>event[k]!=null).map(k=>{
    requireValue(text(event[k]),"invalid_event");
    return [k,event[k].trim()];
  }));
}

// 本人已明确一次决定时，只有同单、连续且仓位变化方向一致的成交才能自动合并。
function sameDecision(actions,keys) {
  if (keys.length===1) return true;
  const selected=new Set(keys);
  const start=actions.findIndex(a=>selected.has(actionKey(a)));
  const first=actions[start];
  const adds=a=>a.role==="open" || a.role==="increase";
  return first.oid!=null && actions.slice(start,start+keys.length).every(a=>
    selected.has(actionKey(a)) && a.oid===first.oid && adds(a)===adds(first));
}

// 在事务内用本地原件验证整组动作，授权本身不能证明成交存在。
function matchesTrade(view,proof,market,direction,keys,kind) {
  const cases=replay(view).markets.filter(m=>marketKey(m.market)===marketKey(market)).flatMap(marketCases);
  const matching=cases.filter(c=>{
    if (c.direction!==direction || c.status==="partial" || c.actions[0].before!=="0") return false;
    const available=new Set(c.actions.map(actionKey));
    return keys.every(key=>available.has(key));
  });
  if (matching.length!==1 || (proof && proof!==digest(matching[0].actions))) return false;
  if (kind==="motive") requireValue(sameDecision(matching[0].actions,keys),"ambiguous");
  return true;
}

function write(ctx,input,update) {
  const {operationId,market,direction,kind,content,noteId,previous}=input;
  let committing=false;
  try {
    const account=check(ctx,"write",input);
    requireValue(text(operationId) && text(content) && ["motive","reflection"].includes(kind),"invalid_note");
    requireValue(["long","short"].includes(direction) && market?.kind==="perp" &&
      includesMarket(ctx.scope.markets,market),"invalid_market");
    requireValue(update ? text(noteId) && Number.isSafeInteger(previous) && previous>0 :
      noteId==null && previous==null,"invalid_revision");
    const actionKeys=keysOf(input.actionKeys);
    const binding=JSON.stringify({market:marketKey(market),direction,actionKeys,kind});
    const payload=JSON.stringify({content:content.trim(),event:eventData(input.event),source:"recall"});
    const hash=digest([binding,payload,noteId,previous]);
    return noteTransaction(ctx.root,true,(db,readStored)=>{
      const prior=db.prepare("SELECT * FROM trade_notes WHERE account=? AND operation=?").get(account,operationId);
      if (prior) {
        requireValue(prior.request_hash===hash,"operation_conflict");
        return {phase:"committed",noteId:prior.note_id,revision:prior.revision};
      }
      requireValue(matchesTrade(readStored(ctx),ctx.tradeProof,market,direction,actionKeys,kind),"missing_evidence");
      // 一个动作组可有多条独立反思，修订和判重只比较每条的最新版。
      const now=ctx.now();
      const heads=db.prepare(`SELECT n.* FROM trade_notes n WHERE account=? AND binding=?
        AND (note_id=? OR ? IS NULL) AND NOT EXISTS (
          SELECT 1 FROM trade_notes newer WHERE newer.account=n.account
          AND newer.note_id=n.note_id AND newer.revision>n.revision)`)
        .all(account,binding,noteId ?? null,noteId ?? null);
      const duplicate=heads.find(row=>row.payload===payload);
      if (duplicate) return {phase:"unchanged",noteId:duplicate.note_id,revision:duplicate.revision};
      if (update) {
        requireValue(heads.length===1,"binding_mismatch");
        requireValue(heads[0].revision===previous,"revision_conflict");
        requireValue(now>=heads[0].recorded_at,"invalid_clock");
      } else requireValue(kind==="reflection" || !heads.length,"revision_conflict");
      requireValue(Number.isSafeInteger(now) && now>=0,"invalid_clock");
      const id=noteId ?? randomUUID(), revision=(previous ?? 0)+1;
      db.prepare("INSERT INTO trade_notes VALUES(?,?,?,?,?,?,?,?)")
        .run(account,id,revision,operationId,hash,now,binding,payload);
      requireValue(check(ctx,"write",input)===account,"restricted");
      committing=true;
      return {phase:"committed",noteId:id,revision};
    });
  } catch(error) {
    if (["missing_evidence","ambiguous"].includes(error.message)) return {phase:"pending",reason:error.message};
    return committing ? {phase:"unknown",operationId} : failure(error);
  }
}

export const saveNote=(ctx,input)=>write(ctx,input,false);
export const updateNote=(ctx,input)=>write(ctx,input,true);

export function getNotes(ctx,selection) {
  try {
    const account=check(ctx,"read",selection);
    const selected=new Set(keysOf(selection.actionKeys));
    const {market,direction,versions}=selection;
    requireValue(includesMarket(ctx.scope.markets,market),"restricted");
    return noteTransaction(ctx.root,false,db=>{
      const found=new Map();
      if (db) for (const row of db.prepare("SELECT * FROM trade_notes WHERE account=? AND recorded_at<? ORDER BY revision DESC")
        .iterate(account,ctx.scope.asOf)) {
        const {note_id:noteId,revision,recorded_at:recordedAt}=row;
        if (found.has(noteId) || versions && !versions.some(v=>v.noteId===noteId && v.revision===revision)) continue;
        const bound=JSON.parse(row.binding);
        if (bound.market!==marketKey(market) || bound.direction!==direction ||
            !bound.actionKeys.every(key=>selected.has(key))) continue;
        found.set(noteId,{noteId,revision,recordedAt,market,direction,kind:bound.kind,
          actionKeys:bound.actionKeys,...JSON.parse(row.payload)});
      }
      requireValue(check(ctx,"read",selection)===account,"restricted");
      if (versions && versions.length!==found.size) return {phase:"blocked",reason:"missing_revision"};
      return {phase:"preview",value:[...found.values()]};
    });
  } catch(error) { return failure(error); }
}
