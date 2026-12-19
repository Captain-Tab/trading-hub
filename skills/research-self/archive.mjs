import { owns } from "./accounts.mjs";
import {
  closeSync, fsyncSync, linkSync, lstatSync, mkdirSync, openSync,
  readFileSync, readdirSync, unlinkSync, writeFileSync,
} from "node:fs";
import { randomUUID } from "node:crypto";
import { basename, dirname, join } from "node:path";
import { digest, requireValue } from "../../service/lib/trading-data/records.mjs";
import { safePath } from "../../service/lib/trading-data/store.mjs";

const paths = new Map([
  ["rules", ["system", "rules"]], ["strategies", ["system", "strategies"]],
  ["plans", ["plans"]], ["reviews", ["reviews"]],
]);
const transitions = {
  initial: ["candidate","active"], candidate: ["candidate","active","retired"],
  active: ["active","paused","retired"], paused: ["paused","active","retired"], retired: [],
};
const validId = id => typeof id === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}$/.test(id);
export const blocked = reason => ({ phase: "blocked", reason });
export const preview = (value, gaps = []) => ({ phase: "preview", value, gaps });
export const now = ctx => ctx.now?.() ?? Date.now();
export const sameRef = (a,b) => a?.id === b?.id && a?.revision === b?.revision && a?.digest === b?.digest;
export function allowed(ctx, kind, id, action) {
  return paths.has(kind) && validId(id) && ctx.access?.(kind,id,action) === true;
}

function folder(ctx,kind,id,create = false) {
  requireValue(paths.has(kind) && (id === undefined || validId(id)));
  const parts = ["study","self",...paths.get(kind)];
  if (id) parts.push(id);
  return privateDirectory(ctx,parts,create);
}

export function accountsDirectory(ctx,create = false) {
  return privateDirectory(ctx,["study","self","accounts"],create);
}

function privateDirectory(ctx,parts,create) {
  let dir = safePath(ctx.root, []);
  for (const part of parts) {
    dir = join(dir,part);
    if (create) {
      try { mkdirSync(dir,{mode:0o700}); }
      catch (e) { if (e.code !== "EEXIST") throw e; }
    }
    const info = lstatSync(dir,{throwIfNoEntry:false});
    if (!info) return null;
    requireValue(info.isDirectory() && (part === "study" || !(info.mode & 0o077)));
  }
  return dir;
}

// 发布与清理之间可能中断。只认同目录、同修订、同一文件的暂存名。
function privateLinks(file,info) {
  if (info.nlink === 1) return true;
  if (info.nlink !== 2) return false;
  const prefix = basename(file)+".";
  const sameFile = stat => stat?.dev === info.dev && stat.ino === info.ino;
  for (const name of readdirSync(dirname(file))) {
    if (!name.startsWith(prefix) || !/^[a-f0-9-]{36}\.tmp$/.test(name.slice(prefix.length))) continue;
    if (sameFile(lstatSync(join(dirname(file),name),{throwIfNoEntry:false}))) return true;
  }
  const current = lstatSync(file);
  return sameFile(current) && current.nlink === 1;
}

function decode(file,kind,id,revision,previous) {
  const info = lstatSync(file);
  requireValue(info.isFile() && privateLinks(file,info) && !(info.mode & 0o077));
  const text = readFileSync(file,"utf8");
  const pos = text.lastIndexOf("\n<!-- sha256 ");
  const content = text.slice(0,pos+1);
  requireValue(pos > 0 && text.slice(pos+1) === `<!-- sha256 ${digest(content)} -->\n`);
  const record = JSON.parse(content.trimEnd().split("\n").at(-1));
  requireValue(record.kind === kind && record.id === id && record.revision === revision &&
    (previous ? sameRef(record.previous,previous.ref) && record.recordedAt >= previous.recordedAt : record.previous === null));
  return { ...record, ref: { id,revision,digest:digest(text) } };
}

function chain(ctx,kind,id,until) {
  requireValue(allowed(ctx,kind,id,"read"));
  const dir = folder(ctx,kind,id);
  if (!dir) return [];
  const names = readdirSync(dir).filter(name=>!name.endsWith(".tmp"));
  requireValue(names.every(name=>/^[1-9]\d*\.md$/.test(name)));
  const rows = [];
  for (let revision=1; revision<=names.length && (!until || revision<=until.revision); revision++) {
    rows.push(decode(join(dir,revision+".md"),kind,id,revision,rows.at(-1)));
  }
  if (until) requireValue(sameRef(rows.at(-1)?.ref,until));
  return rows;
}

// 备注也携带计划引用。先核对可见性，再回读所引用的精确版本。
function reviewIssue(ctx,data,checked = new Map()) {
  const refs = new Map();
  function include(kind,ref) {
    if (ref) refs.set(JSON.stringify([kind,ref.id,ref.revision,ref.digest]),{kind,ref});
  }
  for (const trade of data.cases) {
    if (trade.tradeNoteRefs?.length) {
      if (!ctx.accountId || !owns(ctx,data.scope.account) ||
          ctx.access?.("trade_notes",ctx.accountId,"read")!==true) return "restricted";
      for (const ref of trade.tradeNoteRefs) {
        if (ref.actionKeys.some(key=>ctx.notePermitted?.(key,trade.market,trade.direction,"read")===false)) return "restricted";
      }
    }
    for (const action of trade.actions) {
      include("plans",action.plan);
      include("strategies",action.strategy);
      for (const note of action.notes ?? []) include("plans",note.ref);
      for (const check of action.checks) include("rules",check.ref);
    }
  }
  for (const {kind,ref} of refs.values()) {
    if (!allowed(ctx,kind,ref.id,"read")) return "restricted";
  }
  for (const [key,{kind,ref}] of refs) {
    if (!checked.has(key)) checked.set(key,read(ctx,kind,ref.id,ref).phase === "preview");
    if (!checked.get(key)) return "damaged";
  }
}

export function read(ctx,kind,id,ref) {
  if (!allowed(ctx,kind,id,"read")) return blocked("restricted");
  try {
    const item = chain(ctx,kind,id,ref).at(-1);
    if (!item) return blocked("unavailable");
    const issue = kind === "reviews" && reviewIssue(ctx,item.data);
    if (issue === "restricted") return blocked(issue);
    return preview(item,issue ? [issue] : []);
  } catch { return blocked("damaged"); }
}

// 先按对象过滤，避免撤权资料出现在错误或统计中。
export function scan(ctx,kind,{history=false,asOf=Infinity}={}) {
  const rows = [], gaps = new Set(), checked = new Map();
  try {
    const dir = folder(ctx,kind);
    for (const id of dir ? readdirSync(dir).sort() : []) {
      if (!allowed(ctx,kind,id,"read")) continue;
      try {
        const visible = chain(ctx,kind,id).filter(row=>row.recordedAt < asOf);
        for (const row of history ? visible : visible.slice(-1)) {
          if (kind !== "reviews") { rows.push(row); continue; }
          const current = row === visible.at(-1);
          const issue = reviewIssue(ctx,row.data,checked);
          if (!issue) rows.push({...row,current});
          else if (current) gaps.add(issue === "restricted" ? "coverage_unconfirmed" : issue);
        }
      } catch { gaps.add("damaged"); }
    }
  } catch { gaps.add("unavailable"); }
  return preview(rows,[...gaps]);
}

function encode(record) {
  const content = `# ${record.id} · 修订 ${record.revision}\n\n${record.body}\n\n## 档案清单\n\n${JSON.stringify(record)}\n`;
  return content + `<!-- sha256 ${digest(content)} -->\n`;
}

// 目标名只取决于对象和修订。并发发布时只有一个硬链接能占用目标。
function install(file,text) {
  const tmp = file+"."+randomUUID()+".tmp";
  const fd = openSync(tmp,"wx",0o600);
  try {
    try { writeFileSync(fd,text); fsyncSync(fd); }
    finally { closeSync(fd); }
    linkSync(tmp,file);
    return tmp;
  } catch (e) {
    unlinkSync(tmp);
    if (e.code !== "EEXIST") throw e;
    return null;
  }
}

function validateLifecycle(data,parent,recordedAt) {
  const from = parent ? parent.data.status : "initial";
  requireValue(transitions[from]?.includes(data.status),"invalid_transition");
  if (data.effectiveAt === undefined) return;
  requireValue(Number.isSafeInteger(data.effectiveAt) && data.effectiveAt >= recordedAt &&
    data.effectiveAt >= (parent?.data.effectiveAt ?? 0),"invalid_effective_time");
}

export function publish(ctx,kind,input,validate = () => {}) {
  const {id,operationId,reason,data,previous=null,body=reason} = input;
  const committed = ref => ({phase:"committed",ref,operationId});
  let installed = false;
  try {
    if (!allowed(ctx,kind,id,"write") || !allowed(ctx,kind,id,"read")) return blocked("restricted");
    if (kind==="plans" && data?.decision !== undefined) {
      if (!["candidate","adopted","rejected","cancelled"].includes(data.decision) ||
          data.mode !== "plan" || data.originalAt !== undefined) return blocked("invalid_decision");
      if (data.decision !== "candidate" && !allowed(ctx,"plans",input.id,"confirm")) {
        return blocked("confirmation_required");
      }
    }
    const system = kind === "rules" || kind === "strategies";
    if (system && data?.status !== "candidate" && !allowed(ctx,kind,id,"confirm")) return blocked("confirmation_required");
    requireValue(validId(operationId) && typeof reason === "string" && reason.trim() &&
      typeof body === "string" && data && typeof data === "object");
    if (kind === "reviews") {
      const issue = reviewIssue(ctx,data);
      if (issue) return blocked(issue);
    }
    const request = {kind,id,operationId,reason,previous,body,data};
    const hash = digest(request);
    const rows = chain(ctx,kind,id);
    const saved = rows.find(row=>row.operationId === operationId);
    if (saved) return saved.requestHash === hash ? committed(saved.ref) : blocked("operation_conflict");
    const parent = rows.at(-1);
    if (parent ? !sameRef(parent.ref,previous) : previous !== null) return blocked("conflict");
    // 已进入决策流程的链不能用无状态旧格式跳过本人确认。
    if (kind==="plans" && parent?.data.decision !== undefined && data.decision === undefined) {
      return blocked("decision_required");
    }
    const recordedAt = now(ctx);
    requireValue(Number.isSafeInteger(recordedAt) && recordedAt >= (parent?.recordedAt ?? 0));
    validate(parent,recordedAt);
    if (system) validateLifecycle(data,parent,recordedAt);
    // 原件时间决定能否作为事前证据，所有写入路径都必须由宿主核验。
    if (kind === "plans" && data.mode === "original") {
      requireValue(Number.isSafeInteger(data.originalAt) && data.originalAt >= 0 && data.originalAt <= recordedAt &&
        ctx.verifyOriginal?.(input) === true,"unverified_original");
    }
    const revision = rows.length+1;
    const text = encode({...request,revision,recordedAt,requestHash:hash});
    const dir = folder(ctx,kind,id,true);
    const file = join(dir,revision+".md");
    const tmp = install(file,text);
    installed = tmp !== null;
    if (installed) unlinkSync(tmp);
    const row = decode(file,kind,id,revision,parent);
    if (row.requestHash !== hash) return blocked("conflict");
    return committed(row.ref);
  } catch (e) {
    if (installed) return {phase:"unknown",operationId};
    return blocked(e.code ? "write_failed" : e.message);
  }
}
