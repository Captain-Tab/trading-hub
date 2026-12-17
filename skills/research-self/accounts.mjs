import { closeSync, fsyncSync, lstatSync, openSync, readFileSync, readdirSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { accountKey, digest, normalizeAccount, requireValue } from "../../service/lib/trading-data/records.mjs";
import { accountsDirectory, blocked, preview, sameRef } from "./archive.mjs";

const validId = id => typeof id === "string" && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(id);
const permitted = (ctx,id,action) => validId(id) && ctx.access?.("accounts",id,action) === true;
const fields = new Set(["id","name","purpose","exchange","network","address","uid","enabled","credentialRef"]);

function normalizeConfig(input) {
  requireValue(input && Object.keys(input).every(key=>fields.has(key)), "invalid_account_fields");
  const {id,name,enabled,purpose,credentialRef} = input;
  requireValue(validId(id) && typeof name === "string" && name.trim() && typeof enabled === "boolean");
  requireValue(purpose === undefined || typeof purpose === "string");
  const identity = normalizeAccount(input);
  // 列表会原样显示 ID 和名称，不能借这两个字段暴露完整交易标识。
  for (const label of [id,name]) {
    const exposed = identity.address ? label.toLowerCase().includes(identity.address) :
      label.match(/\d+/g)?.includes(identity.uid);
    requireValue(!exposed,"invalid_account_label");
  }
  if (credentialRef !== undefined) {
    requireValue(identity.uid && typeof credentialRef === "string" &&
      /^[A-Z][A-Z0-9_]{0,63}$/.test(credentialRef), "invalid_credential_ref");
  }
  return {id,name:name.trim(),...identity,enabled,purpose,credentialRef};
}

function existing(dir,id) {
  if (!dir) return null;
  const path = join(dir,id+".json");
  const info = lstatSync(path,{throwIfNoEntry:false});
  if (!info) return null;
  requireValue(info.isFile() && info.nlink === 1 && !(info.mode & 0o077));
  const raw = readFileSync(path,"utf8");
  const {revision,activationRevision,...config} = JSON.parse(raw);
  requireValue(Number.isSafeInteger(revision) && revision > 0);
  requireValue(Number.isSafeInteger(activationRevision) && activationRevision > 0 && activationRevision <= revision);
  const data = normalizeConfig(config);
  requireValue(data.id === id);
  return {data,activationRevision,ref:{id,revision,digest:digest(raw)}};
}

export function readAccount(ctx,id) {
  if (!permitted(ctx,id,"read")) return blocked("restricted");
  try {
    const item = existing(accountsDirectory(ctx),id);
    return item ? preview(item) : blocked("unavailable");
  } catch { return blocked("invalid_config"); }
}

export function listAccounts(ctx) {
  const accounts = [], gaps = new Set();
  try {
    const dir = accountsDirectory(ctx);
    for (const file of dir ? readdirSync(dir).sort() : []) {
      if (!file.endsWith(".json")) continue;
      const id = file.slice(0,-5);
      if (!permitted(ctx,id,"read")) continue;
      const item = readAccount(ctx,id);
      if (!item.value) { gaps.add("invalid_config"); continue; }
      const {name,exchange,network,enabled,address,uid} = item.value.data;
      const identifier = address ?? uid;
      accounts.push({id,name,exchange,network,enabled,
        masked:identifier.length > 4 ? "…"+identifier.slice(-4) : "…"});
    }
  } catch { return blocked("unavailable"); }
  return preview(accounts,[...gaps]);
}

// 不读取其他账户的私档。首次登记时原子占用身份，停用后也保留该占位。
function installConfig(dir,tmp,path,data,isNew) {
  const claim = join(dir,".identity-"+digest(accountKey(data)));
  if (isNew) {
    try { writeFileSync(claim,"",{flag:"wx",mode:0o600}); }
    catch (e) {
      if (e.code==="EEXIST") return false;
      throw e;
    }
  }
  try { renameSync(tmp,path); }
  catch (e) {
    if (isNew) unlinkSync(claim);
    throw e;
  }
  return true;
}

// 持有 ID 写锁时核对上版并生成修订号，恢复到相同内容也不会复用旧摘要。
export function saveAccount(ctx,input,previous = null) {
  const id = input?.id;
  if (!permitted(ctx,id,"write") || !permitted(ctx,id,"read")) return blocked("restricted");
  let data;
  try { data = normalizeConfig(input); }
  catch { return blocked("invalid_config"); }
  try {
    const dir = accountsDirectory(ctx,true);
    const path = join(dir,id+".json");
    const tmp = path+".pending";
    const fd = openSync(tmp,"wx",0o600);
    let installed = false, raw, old;
    try {
      try {
        old = existing(dir,id);
        if (old && accountKey(old.data)!==accountKey(data)) return blocked("identity_changed");
        if (old && digest(old.data)===digest(data)) return {phase:"committed",ref:old.ref};
        if (old ? !sameRef(previous,old.ref) : previous!==null) return blocked("conflict");
        const revision = (old?.ref.revision ?? 0)+1;
        // 改名沿用当前选择，重新启用则必须重选。
        const activationRevision = !old || (!old.data.enabled && data.enabled) ? revision : old.activationRevision;
        raw = JSON.stringify({...data,revision,activationRevision},null,2)+"\n";
        writeFileSync(fd,raw);
        fsyncSync(fd);
      } finally { closeSync(fd); }
      installed = installConfig(dir,tmp,path,data,!old);
      if (!installed) return blocked("conflict");
    } finally {
      if (!installed) unlinkSync(tmp);
    }
    const result = readAccount(ctx,id);
    if (result.value?.ref.digest!==digest(raw)) return {phase:"unknown",id};
    return {phase:"committed",ref:result.value.ref};
  } catch (e) { return blocked(e.code==="EEXIST" ? "busy" : "write_failed"); }
}

// 账户配置只能补全身份，不改变调用者已经限定的账户、交易范围或本次授权。
export function selectAccount(ctx,id) {
  const item = readAccount(ctx,id);
  if (!item.value) return item;
  const {data} = item.value;
  if (!data.enabled) return blocked("disabled");
  try {
    const owner = normalizeAccount(data);
    if (ctx.accountId != null && ctx.accountId!==id) return blocked("restricted");
    for (const known of [ctx.owner,ctx.scope?.account]) {
      if (known && accountKey(known)!==accountKey(owner)) return blocked("restricted");
    }
    return preview({accountId:id,activationRevision:item.value.activationRevision,owner,scope:{...ctx.scope,account:owner}});
  } catch { return blocked("invalid_account"); }
}

export function owns(ctx,account) {
  try {
    if (!ctx.owner || !account || accountKey(ctx.owner)!==accountKey(account)) return false;
    if (ctx.accountId === undefined) return true;
    const selected = selectAccount(ctx,ctx.accountId);
    return selected.phase === "preview" && selected.value.activationRevision === ctx.activationRevision;
  } catch { return false; }
}
