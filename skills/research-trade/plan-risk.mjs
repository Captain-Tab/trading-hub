import Decimal from "decimal.js";
import {readFileSync} from "node:fs";
import {outcome, risk} from "../../service/lib/trading-analysis/scenarios.mjs";
// 每单位仓位的毛损益。只比较确定的退出路径，不推断路径概率。
function splitScenarios(trade, targets, weights) {
  const valid = Array.isArray(weights) && targets.length >= 2 && weights.length === targets.length &&
    weights.every(w => typeof w === "string" && /^0\.[0-9]{1,32}$/.test(w) && !new Decimal(w).isZero());
  if (!valid) throw new Error("分批比例须与目标一一对应且介于 0 和 1 之间");
  const exits = targets.map((price, i) => ({price, size:weights[i]}));
  const filled = outcome({...trade, exits});
  const {grossLoss} = risk({...trade, target:targets[0]});
  const partial = exits.slice(1).map((_, i) => {
    const after = i + 1;
    const closeRest = price => outcome({...trade, exits:exits.map((exit, j) =>
      j < after ? exit : {...exit, price})}).gross;
    return {after, originalStop:closeRest(trade.stop), atEntry:closeRest(trade.entry)};
  });
  return {weights, grossLoss, gross:filled.gross, rewardRisk:new Decimal(filled.gross).div(grossLoss).toFixed(2), partial};
}

const data = JSON.parse(readFileSync(0, "utf8"));
for (const direction of ["short", "long"]) {
  const {entry, stop, targets = [], errors = []} = data[direction] ?? {};
  const pct = price => new Decimal(price).minus(entry).div(entry).times(100).toFixed(2);
  const trade = {direction, entry, stop, size:"1", multiplier:"1"};
  const ratios = targets.map(target => {
    if (!entry || !stop || !target) return null;
    try {
      const result = risk({...trade, target});
      return {target, changePct:pct(target), rewardRisk:new Decimal(result.rewardRisk).toFixed(2)};
    } catch (error) {
      if (!["invalid_levels", "invalid_decimal", "zero_amount"].includes(error.message)) throw error;
      return null;
    }
  });
  let split = null;
  if (Object.hasOwn(data[direction] ?? {}, "weights")) {
    if (!ratios.every(Boolean)) errors.push("入场、止损或目标缺失或无效，暂停分批测算");
    else {
      try {
        split = splitScenarios(trade, targets, data[direction].weights);
      } catch (error) {
        errors.push(error.message === "size_mismatch" ? "分批比例之和必须等于 1" : error.message);
      }
    }
  }
  console.log(JSON.stringify({direction, errors, split, stopPct:ratios.some(Boolean) ? pct(stop) : null, ratios}));
}
