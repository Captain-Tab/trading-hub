import Decimal from "decimal.js";

const Money=Decimal.clone({precision:160});
function amount(value, allowZero=false) {
  if (typeof value!=="string" || !/^\d{1,32}(?:\.\d{1,32})?$/.test(value)) throw new Error("invalid_decimal");
  const n=new Money(value);
  if (!allowZero && n.isZero()) throw new Error("zero_amount");
  return n;
}

function terms({direction,entry,size,multiplier}) {
  if (!["long","short"].includes(direction)) throw new Error("invalid_direction");
  const initial=amount(entry), quantity=amount(size), unit=amount(multiplier);
  const delta=price=>amount(price).minus(initial).times(direction==="long"?1:-1);
  return {initial,quantity,unit,delta};
}

// 每个情景必须覆盖整笔数量，剩余持仓需给出假设估值价。
export function outcome(trade) {
  const {initial,quantity,unit,delta}=terms(trade);
  let filled=new Money(0), gross=new Money(0);
  for (const exit of trade.exits) {
    const size=amount(exit.size);
    filled=filled.plus(size);
    gross=gross.plus(delta(exit.price).times(size).times(unit));
  }
  if (!filled.eq(quantity)) throw new Error("size_mismatch");
  const baseline=trade.reference==null ? null : delta(trade.reference).times(quantity).times(unit);
  const net=trade.cost==null ? null : gross.minus(amount(trade.cost,true));
  return {notional:initial.times(quantity).times(unit).toFixed(),gross:gross.toFixed(),net:net?.toFixed()??null,
    giveback:baseline?.minus(gross).toFixed()??null};
}

export function risk(trade) {
  const {delta,quantity,unit}=terms(trade);
  // 当前可退出价决定剩余风险，开仓价只决定整笔盈亏。
  const baseline=delta(trade.reference ?? trade.entry);
  const loss=baseline.minus(delta(trade.stop)), reward=delta(trade.target).minus(baseline);
  if (!loss.gt(0) || !reward.gt(0)) throw new Error("invalid_levels");
  const planned=loss.times(quantity).times(unit);
  const equity=trade.equity==null ? null : amount(trade.equity);
  const fraction=trade.riskFraction==null ? null : amount(trade.riskFraction);
  if (fraction?.gt(1)) throw new Error("invalid_fraction");
  return {stopPnl:delta(trade.stop).times(quantity).times(unit).toFixed(),grossLoss:planned.toFixed(),grossReward:reward.times(quantity).times(unit).toFixed(),
    rewardRisk:reward.div(loss).toFixed(),lossFraction:equity ? planned.div(equity).toFixed() : null,
    maxGrossSize:equity && fraction ? equity.times(fraction).div(loss.times(unit)).toFixed() : null};
}

function trace(trade,prices) {
  const {delta}=terms(trade);
  const up=delta(trade.target), down=delta(trade.stop);
  let mae=new Money(0),mfe=new Money(0),price,status="expired";
  if (!prices?.length) return null;
  for (const point of prices) {
    const bar=typeof point==="object";
    if (bar && (!point || amount(point.h).lt(amount(point.l)) || point.c!=null && amount(point.c).gt(point.h) ||
        point.c!=null && amount(point.c).lt(point.l))) throw new Error("invalid_bar");
    const a=delta(bar?point.h:point), b=delta(bar?point.l:point);
    const high=Money.max(a,b), low=Money.min(a,b);
    if (high.gte(up) && low.lte(down)) return null;
    price=bar?point.c:point;
    if (high.gte(up) || low.lte(down)) {
      status=high.gte(up)?"wins":"losses";
      // 假设触线成交。退出根内另一侧极值可能出现在退出后。
      price=status==="wins"?trade.target:trade.stop;
      if (bar) {
        mae=mfe=null;
        break;
      }
      mae=Money.max(mae,delta(price).negated());
      mfe=Money.max(mfe,delta(price));
      break;
    }
    mae=Money.max(mae,low.negated());
    mfe=Money.max(mfe,high);
  }
  const exit=outcome({...trade,exits:[{price,size:trade.size}]});
  return {status,price,mae:mae?.toFixed()??null,mfe:mfe?.toFixed()??null,...exit};
}

// 样本从确认入场后开始，窗口结束按末价估值，缺失样本单列。
export function paths(trade,samples) {
  risk({...trade,reference:null});
  const r={method:"linear-touch",total:samples.length,touchKnown:0,confirmationKnown:0,touched:0,entered:0,wins:0,losses:0,
    expired:0,unknown:0,excluded:[],results:[],mean:null};
  for (const [index,s] of samples.entries()) {
    if (typeof s.touch!=="boolean") { r.excluded.push(index); continue; }
    r.touchKnown++;
    if (!s.touch) continue;
    r.touched++;
    if (typeof s.confirmed!=="boolean") { r.excluded.push(index); continue; }
    r.confirmationKnown++;
    if (!s.confirmed) continue;
    r.entered++;
    if (s.gap) {
      r.excluded.push(index);
      r.unknown++;
      continue;
    }
    const result=trace(trade,s.prices);
    if (!result) { r.unknown++; continue; }
    r[result.status]++;
    r.results.push({index,...result});
  }
  if (r.results.length && trade.cost!=null) {
    r.mean=r.results.reduce((sum,x)=>sum.plus(x.net),new Money(0)).div(r.results.length).toFixed();
  }
  return r;
}
