import {openOrdersRequest,readInfoOnce} from "../hyperliquid/index.mjs";
import {authorize,checkOwner,parseOriginal,requireValue} from "./records.mjs";

function decode(raw,account,dex,orders) {
  const data=parseOriginal(raw);
  checkOwner(data,account);
  const rows=orders ? data : data.assetPositions.map(item=>item.position);
  requireValue(Array.isArray(rows),"invalid_rows");
  for (const row of rows) {
    checkOwner(row,account);
    const parts=row.coin.split(":");
    requireValue(parts.length===(dex ? 2 : 1) && (!dex || parts[0]===dex) && parts.at(-1),"market_mismatch");
    requireValue(/^-?\d+(\.\d+)?$/.test(orders ? row.sz : row.szi),"invalid_size");
    if (orders) requireValue(["A","B"].includes(row.side),"invalid_side");
  }
  if (orders) return {rows:rows.map(row=>({...row,exitOnly:row.reduceOnly===true || row.isPositionTpsl===true}))};
  checkOwner(data.marginSummary,account);
  return {positions:rows,equity:data.marginSummary?.accountValue ?? null};
}

// 两种接口都返回整个 dex 的数据，不能用单一合约读权发起。
export async function current(ctx,{dexes,budget,orders=true,timeoutMs=10000}) {
  const scope=authorize(ctx.scope,ctx,"read");
  const {account,kinds}=authorize(scope,ctx,"network");
  requireValue(account.network==="mainnet" && scope.markets==="allPerps" &&
    kinds.includes("positions") && kinds.includes("equity") && (!orders || ctx.grants.includes("orders")),"restricted");
  requireValue(dexes.length && dexes.every(d=>["","xyz"].includes(d) && ctx.allowedDex?.includes(d)),"restricted");
  requireValue(Number.isSafeInteger(budget) && budget>=0 && Number.isFinite(timeoutMs),"invalid_budget");
  const start=Date.now();
  const until=Math.min(scope.T,scope.asOf);
  requireValue(scope.start<=start && start<until,"restricted");
  const deadline=Math.min(start+timeoutMs,until);
  const markets=Object.fromEntries(dexes.map(d=>[d,{}]));
  let calls=0;
  for (const key of orders ? ["state","orders"] : ["state"]) {
    for (const dex of Object.keys(markets)) {
      const body=key==="orders" ? openOrdersRequest(account.address,dex)
        : {type:"clearinghouseState",user:account.address,...(dex ? {dex} : {})};
      const meta={source:body.type,dex};
      requireValue(ctx.canContinue?.()!==false,"restricted");
      if (calls>=budget || Date.now()>=deadline) {
        markets[dex][key]={...meta,issue:calls>=budget?"budget":"timeout"};
        continue;
      }
      calls++;
      try {
        const raw=await (ctx.fetchText ?? readInfoOnce)(body,deadline);
        const observedAt=Date.now();
        requireValue(observedAt<deadline,"deadline");
        markets[dex][key]={...meta,observedAt,...decode(raw,account,dex,key==="orders")};
      } catch(error) {
        const timeout=error.name==="AbortError" || error.message==="deadline";
        markets[dex][key]={...meta,issue:timeout?"timeout":"unavailable"};
      }
      requireValue(ctx.canContinue?.()!==false,"restricted");
    }
  }
  return {markets,calls};
}
