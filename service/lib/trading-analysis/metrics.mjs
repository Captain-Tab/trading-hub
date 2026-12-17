// 基于 Hyperliquid 逐笔成交计算，仅使用传入的记录。
const MS_PER_DAY = 86_400_000;
const FILLS_CAP = 2000;

// 偶数样本沿用原口径，取中间两个值中较大的值。
export function median(arr) {
  if (!arr.length) return 0;
  const s = [...arr].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}

// 按 coin 重建仓位周期：持仓从 startPosition 出发，逐 fill 累加方向量，归 0 即一笔交易完成。
// 每笔交易 = { pnl: 周期净额(Σ closedPnl − Σ fee，fee 为正成本), notional: 名义累加, fills: 拆单数, openMs/closeMs }
export function aggregateTrades(fills) {
  const sorted = [...fills].sort((a, b) => Number(a.time) - Number(b.time));
  const open = Object.create(null); // 币种名与原型属性同名时也要独立累计
  const trades = [];
  for (const f of sorted) {
    const coin = f.coin;
    const sz = Number(f.sz);
    const px = Number(f.px);
    const signed = f.side === "B" ? sz : -sz; // B=buy(+) / A=sell(-)
    const startPos = Number(f.startPosition);
    const endPos = startPos + signed;
    if (!open[coin]) open[coin] = { coin, pnl: 0, notional: 0, fills: 0, openMs: Number(f.time) };
    const cur = open[coin];
    cur.pnl += Number(f.closedPnl ?? 0) - Number(f.fee ?? 0); // 净额：已实现盈亏减手续费（fee 为正成本）
    cur.notional += Math.abs(sz * px);
    cur.fills += 1;
    cur.closeMs = Number(f.time);
    if (Math.abs(endPos) < 1e-9) { trades.push(cur); delete open[coin]; } // 持仓归 0 → 周期结束
  }
  return trades; // 未平仓周期（open 里残留）= 当前活跃仓位，不计入（未结束）
}

// 从交易级序列算画像
export function deriveTradeMetrics(fills) {
  const nFills = fills.length;
  const capped = nFills >= FILLS_CAP;
  const times = fills.map((f) => Number(f.time)).filter(Number.isFinite).sort((a, b) => a - b);
  const spanDays = times.length >= 2 ? (times[times.length - 1] - times[0]) / MS_PER_DAY : 0;

  const trades = aggregateTrades(fills);
  const nTrades = trades.length;
  const tradesPerDay = spanDays > 0 ? nTrades / spanDays : nTrades; // 交易级开平频率（HFT 判据）

  // 按时间排序的交易盈亏 → PF/胜率/回撤
  const ordered = [...trades].sort((a, b) => a.closeMs - b.closeMs);
  let wins = 0, sumProfit = 0, sumLossAbs = 0, maxWin = 0, maxLoss = 0, cum = 0, peak = 0, maxDD = 0;
  for (const t of ordered) {
    if (t.pnl > 0) { wins += 1; sumProfit += t.pnl; if (t.pnl > maxWin) maxWin = t.pnl; }
    else if (t.pnl < 0) { const l = Math.abs(t.pnl); sumLossAbs += l; if (l > maxLoss) maxLoss = l; }
    cum += t.pnl;
    if (cum > peak) peak = cum;
    if (peak - cum > maxDD) maxDD = peak - cum;
  }
  const winRate = nTrades > 0 ? wins / nTrades : 0;
  const profitFactor = sumLossAbs > 0 ? sumProfit / sumLossAbs : (sumProfit > 0 ? Infinity : 0);
  const netProfit = sumProfit - sumLossAbs;
  const recoveryFactor = maxDD > 0 ? netProfit / maxDD : (netProfit > 0 ? Infinity : 0);

  // 下注规模（交易级名义，非 fill 级）+ 中位单笔交易净利
  const notionals = trades.map((t) => t.notional).filter((x) => x > 0);
  const medNotional = median(notionals);
  const maxNotional = notionals.length ? Math.max(...notionals) : 0;
  const tradePnls = trades.map((t) => t.pnl);
  const medTradePnl = median(tradePnls.filter((x) => x > 0)); // 中位盈利交易净利

  return {
    nFills, capped, nTrades, tradesPerDay, winRate, profitFactor, netProfit, maxDD, recoveryFactor,
    maxWin, maxLoss, medNotional, maxNotional, medTradePnl, activeDays: Math.round(spanDays),
    trades, // 逐笔交易（含 coin/pnl/closeMs），供 ⑥ observing 取「近期精彩」；output 序列化前剔除
  };
}

// 币种统计包含窗口内全部成交，手续费单列，不扣入 netPnl。
export function deriveCoinMetrics(fills) {
  const list = Array.isArray(fills) ? fills : [];
  const totalFills = list.length;
  const capped = totalFills >= FILLS_CAP;

  // 按 coin 分组
  const byCoin = new Map();
  for (const f of list) {
    const coin = f.coin ?? "?";
    if (!byCoin.has(coin)) byCoin.set(coin, []);
    byCoin.get(coin).push(f);
  }

  // 先各币算净利，再求集中度分母 Σ|netPnl|
  const raw = [];
  for (const [coin, group] of byCoin) {
    const netPnl = group.reduce((s, f) => s + Number(f.closedPnl ?? 0), 0);
    const feeTotal = group.reduce((s, f) => s + Number(f.fee ?? 0), 0);
    const trades = aggregateTrades(group); // 完整仓位周期（窗口内未平周期不计入）
    const medNotional = median(trades.map((t) => t.notional).filter((x) => x > 0));
    raw.push({ coin, netPnl, feeTotal, nFills: group.length, nTrades: trades.length, medNotional });
  }
  const totAbs = raw.reduce((s, c) => s + Math.abs(c.netPnl), 0);

  const coins = raw.map((c) => {
    const pnlShare = totAbs > 0 ? Math.abs(c.netPnl) / totAbs : 0;
    return { ...c, pnlShare };
  });

  coins.sort((a, b) => b.pnlShare - a.pnlShare);

  return { coins, totalFills, capped };
}
