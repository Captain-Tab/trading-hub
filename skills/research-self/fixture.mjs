import { sandbox, account, market, scope, fills } from "../../service/lib/trading-data/fixture.mjs";

export { account, market, scope, fills };

export function local(t) {
  return { ...sandbox(t), owner: account, access: () => true, now: () => 300 };
}

export function source(rows = fills, observedAt=110) {
  return {kind:"fills",raw:JSON.stringify(rows),meta:{source:"example",observedAt,ordered:true,complete:true,settlement:"USDC"}};
}

export function cycle(i,pnl=98,unit="USDC") {
  return fills.map((fill,k)=>({...fill,tid:String(2*i+k+1),oid:String(2*i+k+11),
    time:fill.time+20*i,closedPnl:k ? String(pnl+2) : "0",feeToken:unit,settlement:unit}));
}
