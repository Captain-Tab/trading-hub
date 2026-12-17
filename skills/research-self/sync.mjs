#!/usr/bin/env node
import { writeFileSync, unlinkSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { collect, readWindow } from "../../service/lib/trading-data/index.mjs";
import { authorize, accountKey, digest } from "../../service/lib/trading-data/records.mjs";
import { safePath, syncChecks } from "../../service/lib/trading-data/store.mjs";
import { replay } from "../../service/lib/trading-analysis/replay.mjs";
import { owns, selectAccount } from "./accounts.mjs";

const root = fileURLToPath(new URL("../../", import.meta.url));
const kinds = ["fills","funding"];
const format = time => time == null ? "尚无记录" : new Date(time).toISOString();
const failed = reason => ({ok:false,reason});

function summarize(view, saved, checked, issues) {
  const result = replay(view);
  const gaps = result.markets.flatMap(m => m.gaps.map(g => g.reason)).filter(g => g !== "open_end");
  if (!view.fills.length) gaps.push("no_fills");
  if (view.disputed.length) gaps.push("disputed");
  if (view.fills.some(r => !r.settlement)) gaps.push("unknown_settlement");
  return {ok:!issues.length && !view.disputed.length, T:view.scope.T, saved, checked, issues,
    quality:[...new Set(gaps)], disputed:view.disputed.length, fills:view.fills.length, funding:view.funding.length,
    last:Object.fromEntries(kinds.map(k => [k,view[k].at(-1)?.time]))};
}

// 研究入口沿用调用方的账户和授权，只有独立命令自行建立同步授权。
export async function syncSelected(ctx,{status=false,from,ifNeeded=false}={}) {
  const scope = authorize(ctx.scope,ctx,"read");
  if (!ctx.accountId || !owns(ctx,scope.account) || ctx.permitted || scope.start!==0 ||
      scope.markets!=="allPerps" || scope.kinds.length!==2 || !kinds.every(k=>scope.kinds.includes(k))) {
    return failed("restricted");
  }
  if (scope.account.network!=="mainnet") return failed("unsupported_account");
  if (from!=null && (!Number.isSafeInteger(from) || from<0 || from>=scope.T)) return failed("invalid_start");
  const checked = syncChecks(ctx);
  if (status || (ifNeeded && from==null && kinds.every(k=>checked[k]>=scope.T))) {
    return summarize(readWindow(scope,ctx),0,checked,[]);
  }
  const allowed = () => {
    try {
      for (const grant of ["read","network","save"]) authorize(scope,ctx,grant);
      return !!ctx.accountId && !ctx.permitted && owns(ctx,scope.account);
    } catch { return false; }
  };
  if (!allowed()) return failed("restricted");
  const lock = safePath(ctx.root,["study","self",digest(accountKey(scope.account))+".sync.lock"]);
  try { writeFileSync(lock,String(process.pid),{flag:"wx",mode:0o600}); }
  catch (e) { if (e.code==="EEXIST") return failed("busy"); throw e; }
  try {
    // 只有采集视图允许看到新响应，授权检查始终使用宿主原上下文。
    const live = {...ctx,scope:{...scope,asOf:Number.MAX_SAFE_INTEGER},network:{fills:"history",funding:"history",metadata:true,incremental:true,from}};
    const view = await collect(live.scope,live,{save:true,canContinue:allowed});
    const saved = view.writes.filter(w=>w.phase==="committed").length;
    if (view.phase==="blocked" || !allowed()) return {...failed("restricted"),saved};
    const issues = view.gaps.filter(g=>!g.endsWith(":incomplete") && !g.endsWith(":end_unverified"));
    const completed = kinds.filter(k=>view.gaps.includes(k+":end_unverified") &&
      !issues.some(g=>g.startsWith(k+":")));
    // 局部补取不能证明从前次同步至今的整个区间已检查。
    return summarize(view,saved,from>0 ? checked : syncChecks(ctx,completed),issues);
  } finally { unlinkSync(lock); }
}

export async function syncAccount(projectRoot,id,{fetchText,status=false,from}={}) {
  const auth = {
    root:projectRoot, grants:status ? ["read"] : ["read","network","save"],
    access:(kind,key,action)=>kind==="accounts" && key===id && action==="read",
    scope:{markets:"allPerps",kinds,start:0,T:Date.now(),asOf:Number.MAX_SAFE_INTEGER},
  };
  const selected = selectAccount(auth,id);
  if (!selected.value) return failed(selected.reason);
  if (selected.value.owner.exchange!=="hyperliquid") return failed("unsupported_account");
  return syncSelected({...auth,...selected.value,fetchText},{status,from});
}

function options(args) {
  if (!args.length) return {};
  if (args.length===1 && args[0]==="--status") return {status:true};
  if (args.length===1 && args[0]==="--verify") return {from:0};
  if (args.length===2 && args[0]==="--from" && /^\d{4}-\d{2}-\d{2}$/.test(args[1])) {
    const from = Date.parse(args[1]+"T00:00:00+08:00");
    if (Number.isFinite(from) && new Date(from+8*3600000).toISOString().startsWith(args[1])) return {from};
  }
}

async function main([id,...args]) {
  const opts = options(args);
  if (!id || id.startsWith("-") || !opts) {
    console.log("用法  ./sync.mjs <账户ID> [--status | --from YYYY-MM-DD | --verify]");
    return id==="--help" ? 0 : 1;
  }
  const r = await syncAccount(root,id,opts);
  if (r.checked) {
    for (const k of kinds) console.log(k,r[k],"条，最后事件",format(r.last[k]),"成功检查至",format(r.checked[k]));
    console.log("回放检查",r.quality.join(" ") || "未发现断链","。接口可见范围不保证覆盖全历史。");
  }
  if (r.saved!=null) console.log(`本次写入 ${r.saved} 个批次。`);
  if (!r.ok) console.error("同步异常",r.reason ?? r.issues.join(" "),r.disputed ? `争议 ${r.disputed} 条` : "");
  if (!r.ok) return 1;
  return opts.from===0 && r.quality.length ? 2 : 0;
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href===import.meta.url) {
  process.exitCode = await main(process.argv.slice(2)).catch(()=>{
    console.error("同步失败，请检查账户配置及本地交易库。");
    return 1;
  });
}
