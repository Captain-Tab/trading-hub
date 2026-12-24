import Decimal from "decimal.js";
import {paths,risk} from "./scenarios.mjs";

const D=Decimal.clone({precision:100});
const step=15*60*1000;
const modes=["now","pullback","breakout","reclaim"];

function price(value) {
  if (typeof value!=="string" || !/^\d{1,32}(\.\d{1,32})?$/.test(value) || !new D(value).gt(0))
    throw new Error("invalid_price");
  return new D(value);
}

function windowBars({symbol,decision,end,history}) {
  if (typeof symbol!=="string" || !symbol || symbol!==history.symbol || ![decision,end,history.cutoff].every(Number.isSafeInteger) ||
      decision<0 || decision%step || end%step || end<=decision || end>history.cutoff ||
      history.missing.length || history.issues.length) throw new Error("invalid_window");
  const bars=history.bars.filter(b=>b.t>=decision && b.t<end);
  if (bars.length!==(end-decision)/step) throw new Error("incomplete_window");
  for (const [i,b] of bars.entries()) {
    if (b.s!==symbol || b.i!=="15m" || b.t!==decision+i*step || b.T!==b.t+step-1 ||
        price(b.h).lt(D.max(price(b.o),price(b.c))) || price(b.l).gt(D.min(b.o,b.c)))
      throw new Error("invalid_bar");
  }
  return bars;
}

// 确认只看完整信号根，入场最早在下一根开盘。
function signal(bars,plan,sign) {
  if (plan.mode==="now") {
    if (plan.level!=null || plan.confirm!=null) throw new Error("unexpected_signal");
    return {index:0,touched:null};
  }
  const level=price(plan.level).times(sign);
  const confirm=price(plan.confirm??plan.level).times(sign);
  if (plan.confirm!=null && (plan.mode!=="reclaim" || confirm.lt(level))) throw new Error("invalid_confirmation");
  const stop=price(plan.stop).times(sign),target=price(plan.target).times(sign);
  let touched=false;
  for (const [i,b] of bars.entries()) {
    const high=new D(sign===1?b.h:b.l).times(sign);
    const low=new D(sign===1?b.l:b.h).times(sign);
    const breakout=plan.mode==="breakout";
    const hit=breakout ? high.gte(level) : low.lte(level);
    if (low.lte(stop) || high.gte(target)) return {touched:touched||hit,status:"invalidated"};
    if (!hit) continue;
    touched=true;
    if (plan.mode==="pullback" || new D(b.c).times(sign).gt(confirm))
      return {index:i+1,touched,signalTime:b.T+1};
  }
  return {touched,status:touched?"unconfirmed":"untouched"};
}

function simulate(bars,plan,end) {
  const {id,direction,mode,stop,target,cost,limit,until=end}=plan;
  const sign=direction==="long"?1:-1;
  if (!modes.includes(mode) || !["long","short"].includes(direction) ||
      !Number.isSafeInteger(until) || until%step || until<=bars[0].t || until>end ||
      price(stop).minus(price(target)).times(sign).gte(0)) throw new Error("invalid_plan");
  if (limit!=null && (!price(limit).gt(D.min(target,stop)) || !price(limit).lt(D.max(target,stop))))
    throw new Error("invalid_limit");
  if (cost!=null && (typeof cost!=="string" || !/^\d{1,32}(\.\d{1,32})?$/.test(cost))) throw new Error("invalid_cost");
  const eligible=bars.filter(b=>b.t<until);
  const {index,touched,signalTime,status}=signal(eligible,plan,sign);
  const base={id,mode,direction,touched,signalTime,entered:false,
    move:new D(bars.at(-1).c).minus(bars[0].o).times(sign).toFixed()};
  if (status) return {...base,status};
  if (index>=eligible.length) return {...base,status:"late"};
  let start=index;
  if (limit!=null) {
    start=-1;
    for (let i=index;i<eligible.length;i++) {
      const b=eligible[i];
      if (sign===1?new D(b.l).lte(limit):new D(b.h).gte(limit)) {
        start=i;
        break;
      }
      if (sign===1?new D(b.h).gte(target):new D(b.l).lte(target)) return {...base,status:"invalidated"};
    }
    if (start<0) return {...base,status:"missed"};
  }
  const first=bars[start];
  if (limit!=null && new D(first.o).minus(target).times(sign).gte(0)) return {...base,status:"invalidated"};
  const inside=limit!=null && new D(first.o).minus(limit).times(sign).gt(0);
  const entry=inside?limit:first.o;
  if (new D(entry).minus(stop).times(sign).lte(0) || new D(target).minus(entry).times(sign).lte(0))
    return limit==null?{...base,status:"invalidated"}:{...base,entered:null,status:"unknown"};
  const opened={...base,entered:true,entry,entryBar:first.t};
  // 限价在根内成交时，极值与成交的顺序未知，不能把成交前的行情当成收益。
  if (inside && (sign===1?new D(first.h).gte(target):new D(first.l).lte(target)))
    return {...base,entered:null,status:"unknown"};
  if (inside && (sign===1?new D(first.l).lte(stop):new D(first.h).gte(stop)))
    return {...opened,status:"unknown"};
  const trade={direction,entry,stop,target,cost,size:"1",multiplier:"1"};
  const {grossLoss}=risk(trade);
  const [result]=paths(trade,[{touch:true,confirmed:true,prices:bars.slice(start)}]).results;
  if (!result) return {...opened,status:"unknown"};
  const {status:exit,price:exitPrice,mae,mfe,gross,net}=result;
  return {...opened,status:exit,exitPrice,mae:inside?null:mae,mfe:inside?null:mfe,gross,net,
    netR:net==null?null:new D(net).div(grossLoss).toFixed()};
}

export function compare(input,plans) {
  const bars=windowBars(input);
  const ids=new Set(["wait"]);
  const results=plans.map(plan=>{
    if (typeof plan.id!=="string" || !plan.id.trim() || ids.has(plan.id)) throw new Error("invalid_id");
    ids.add(plan.id);
    return simulate(bars,plan,input.end);
  });
  return [...results,{id:"wait",status:"wait",entered:false}];
}
