import { test } from "node:test";
import assert from "node:assert/strict";
import Decimal from "decimal.js";
import { prepareBatch, readWindow } from "../trading-data/index.mjs";
import { sandbox, fills, sample, scope, market, historical } from "../trading-data/fixture.mjs";
import { replay } from "./replay.mjs";

const meta = { source: "local", observedAt: 110, settlement: "USDC", ordered: true, complete: true };
function analyze(ctx, rows, options = {}) {
  const input = options.scope ?? scope;
  const batches = [prepareBatch(input, "fills", JSON.stringify(rows), { ...meta, ...options.meta })];
  if (options.funding) batches.push(prepareBatch(input, "funding", JSON.stringify(options.funding), meta));
  return replay(readWindow(input, { ...ctx, scope: input }, { extra: batches }));
}

test("S01 S03 逐笔、周期、资金费分开，缺资金费不补零", t => {
  const ctx = sandbox(t);
  const report = analyze(ctx, fills, sample);
  assert.deepEqual([report.fills, report.cycles.count, report.window.gross, report.window.fees,
    report.window.net, report.window.afterFunding], [2, 1, "100", "2", "98", "95"]);
  assert.equal(analyze(ctx, fills).window.afterFunding, null);
});

test("S06 S07 Coolish 375 条连续成交、10 次反手、不可无条件扣费", t => {
  const ctx = sandbox(t);
  const raw = historical("coolish");
  const { summary, fills: original } = JSON.parse(raw);
  const input = { ...scope, account: { ...scope.account, address: summary.user }, T: summary.fetchedAtMs, asOf: summary.fetchedAtMs + 1 };
  const config = { ...meta, market, observedAt: summary.fetchedAtMs, complete: false, keepAuxiliary: true };
  const extra = ["fills", "funding"].map(kind => prepareBatch(input, kind, raw, config));
  const view = readWindow(input, { ...ctx, scope: input }, { extra });
  assert.deepEqual([extra[0].auxiliary.orders.length, extra[0].auxiliary.ledger.length, view.funding.length], [1682, 2, 9023]);
  assert.ok(view.fills.every(f => f.derived.includes("startPosition")));
  const result = replay(view);
  const m = result.markets[0];
  assert.deepEqual([result.fills, result.orders, m.lastPosition, m.actions.filter(a => a.type === "reverse").length,
    m.actions.filter(a => a.after === "0").length], [375, 224, "2.23557", 10, 0]);
  assert.deepEqual(m.gaps.map(g => g.reason), ["open_end"]);
  assert.equal(result.window.ifSameUnit, "1590.163066");
  const fees = view.fills.reduce((n, f) => n.plus(f.fee), new Decimal(0));
  assert.deepEqual([result.window.gross, fees.toFixed(), new Decimal(result.window.gross).minus(fees).toFixed(),
    result.window.net], ["1873.703051", "283.539985", "1590.163066", null]);
  const groups = [...Map.groupBy(original, f => f.time).values()];
  const changed = groups.flatMap(g => g.toReversed());
  const unordered = analyze(ctx, changed, { scope: input, meta: { ...config, ordered: false } });
  assert.ok(unordered.markets[0].gaps.some(g => g.reason === "unknown_order"));
  assert.equal(unordered.window.gross, result.window.gross);
  const compressed = analyze(ctx, groups.map(g => g.at(-1)), { scope: input, meta: config });
  // 第一组丢掉了从零开仓的 0.00016，独立诊断从零开始计为第 43 个断点。
  const partial = compressed.markets[0];
  assert.equal(partial.actions[0].before, "0.00016");
  assert.equal(partial.gaps[0].reason, "missing_open");
  assert.equal(partial.gaps.filter(g => g.reason === "discontinuity").length, 42);
});

test("S09 反手拆分，费用只入账一次", t => {
  const rows = ["2", "0.4", "0.6", "-1", "-3", "1"].map((sz, i) => ({
    ...fills[0], tid: String(i), oid: String([1, 2, 2, 3, 4, 5][i]), time: 10 + i,
    side: sz.startsWith("-") ? "A" : "B", sz: sz.replace("-", ""),
    startPosition: ["0", "2", "2.4", "3", "2", "-1"][i], closedPnl: ["0", "0", "0", "5", "10", "-3"][i],
  }));
  const report = analyze(sandbox(t), rows);
  const { actions } = report.markets[0];
  assert.deepEqual(actions.map(a => a.after), ["2", "2.4", "3", "2", "-1", "0"]);
  assert.deepEqual([actions[4].closed, actions[4].opened], ["2", "1"]);
  assert.deepEqual([report.orders, report.cycles.count, report.window.gross, report.window.fees,
    report.window.net, report.cycles.winRate], [5, 2, "12", "6", "6", null]);
});

test("S10 残缺、断档、未平仓和精确小余量", t => {
  const r = analyze(sandbox(t), [fills[1], { ...fills[0], coin: "ETH", sz: "2" },
    { ...fills[0], coin: "SOL" }, { ...fills[1], coin: "SOL", startPosition: "11" },
    { ...fills[0], coin: "ADA", sz: "0.000000000000000001" }], { scope: { ...scope, markets: "allPerps" } });
  assert.equal(r.cycles.count, 0);
  assert.equal(r.cycles.winRate, null);
  assert.ok(r.markets.find(m => m.market.coin === "SOL").gaps.some(g => g.reason === "discontinuity"));
  assert.equal(r.markets.find(m => m.market.coin === "ADA").lastPosition, "0.000000000000000001");
});

test("S24 负手续费、零与缺失、快照、非法数量", t => {
  const ctx = sandbox(t);
  const rows = fills.map((f, i) => i ? { ...f, fee: "-0.25" } : f);
  assert.equal(analyze(ctx, rows, sample).window.afterFunding, "96.25");
  assert.equal(analyze(ctx, rows, { funding: [] }).window.afterFunding, "99.25");
  assert.equal(analyze(ctx, rows).window.afterFunding, null);
  assert.equal(analyze(ctx, rows.map(r => ({ ...r, feeToken: null }))).window.net, null);
  assert.equal(analyze(ctx, [{ ...rows[0], sz: "-2" }]).fills, 0);
  const input = { ...scope, markets: "allPerps", kinds: ["equity"] };
  const batch = prepareBatch(input, "equity", '[{"time":25,"accountValue":"100"}]', meta);
  const snap = replay(readWindow(input, { ...ctx, scope: input }, { extra: [batch] }));
  assert.equal(snap.equity.length, 1);
  assert.ok(!("return" in snap) && !("drawdown" in snap));
});

test("S11 S26 从 7A E 原夹具复算并加入新亏损", async t => {
  const { E, NOW, INFO, pair } = await import("../../HYPE-discovery/process/offline-fixture.mjs");
  const raw = await fetch(INFO, { method: "POST", body: JSON.stringify({ type: "userFills", user: E }) });
  const rows = await raw.json();
  const ctx = sandbox(t);
  const options = { scope: { ...scope, account: { ...scope.account, address: E }, markets: "allPerps", T: NOW, asOf: NOW + 2 },
    meta: { ...meta, feeToken: "USDC", observedAt: NOW + 1 } };
  const old = analyze(ctx, rows, options);
  assert.deepEqual([old.window.gross, old.window.fees, old.window.net, old.cycles.withoutLargest, old.cycles.winRate],
    ["580", "6", "574", "76", "2/3"]);
  const recent = analyze(ctx, [...rows, ...pair(NOW - 100, 49, 98, 50)], options);
  assert.deepEqual([recent.cycles.knownNet, recent.cycles.withoutLargest, recent.cycles.winRate], ["474", "-24", "2/4"]);
});

test("同毫秒只恢复唯一连续的原始仓位链，保留原始行序", t => {
  const ctx = sandbox(t);
  const a = { ...fills[0], sz: "0.000000000000000001" };
  const b = { ...fills[0], tid: "3", startPosition: a.sz, sz: "9.999999999999999999" };
  const extra = [prepareBatch(scope, "fills", JSON.stringify([b, a, fills[1]]), { ...meta, ordered: false })];
  const view = readWindow(scope, ctx, { extra });
  const result = replay(view);
  assert.equal(result.cycles.count, 1);
  assert.deepEqual(result.markets[0].actions.map(r => r.tid), ["1", "3", "2"]);
  assert.equal(result.markets[0].actions[0].orderBasis, "position_chain");
  assert.deepEqual(view.fills.map(r => r.tid), ["3", "1", "2"]);
});

test("同毫秒环路、分叉、断链及与已知后仓冲突均不猜顺序", t => {
  const ctx = sandbox(t);
  const first = { ...fills[0], sz: "4" };
  const second = { ...first, tid: "3", startPosition: "4", sz: "6" };
  for (const rows of [[fills[0], { ...fills[1], time: 10 }], [first, { ...second, startPosition: "0" }],
    [first, { ...second, startPosition: "5" }], [{ ...first, posAfter: "6" }, second]]) {
    const result = analyze(ctx, rows, { meta: { ordered: false } });
    assert.equal(result.markets[0].gaps[0].reason, "unknown_order");
    assert.equal(result.cycles.count, 0);
  }
});

function splitOpening() {
  return ["0", "1", "2"].map((startPosition, i) => ({
    ...fills[0], tid: String(i + 3), startPosition, sz: i === 2 ? "8" : "1",
  }));
}

test("同毫秒六种排列、重叠来源和重复输入不改变仓位或金额", t => {
  const ctx = sandbox(t);
  const [a, b, c] = splitOpening();
  const batch = rows => prepareBatch(scope, "fills", JSON.stringify(rows), { ...meta, ordered: false });
  for (const rows of [[a, b, c], [a, c, b], [b, a, c], [b, c, a], [c, a, b], [c, b, a]]) {
    const full = batch([...rows, fills[1]]);
    const left = batch(rows.slice(0, 2)), right = batch([...rows.slice(1), fills[1]]);
    for (const extra of [[full], [left, right], [right, left, right, full]]) {
      const r = replay(readWindow(scope, ctx, { extra }));
      const m = r.markets[0];
      assert.deepEqual(m.actions.map(x => [x.tid, x.after]), [["3", "1"], ["4", "2"], ["5", "10"], ["2", "0"]]);
      assert.deepEqual([r.fills, m.lastPosition, r.cycles.count, r.cycles.knownNet], [4, "0", 1, "96"]);
      assert.deepEqual([r.window.gross, r.window.fees, r.window.net], ["100", "4", "96"]);
    }
  }
});

test("完整批次和仓位推导都要核对局部可信顺序", t => {
  const ctx = sandbox(t);
  const [a, b, c] = splitOpening();
  const batch = (rows, ordered) => prepareBatch(scope, "fills", JSON.stringify(rows), { ...meta, ordered });
  const duplicate = batch([a, b, c, a, b, c, fills[1]], true);
  assert.equal(replay(readWindow(scope, ctx, { extra: [duplicate] })).cycles.knownNet, "96");
  for (const ordered of [true, false]) {
    const full = batch([a, b, c, fills[1]], ordered);
    const conflict = batch([b, a], true);
    for (const extra of [[full, conflict], [conflict, full]]) {
      const r = replay(readWindow(scope, ctx, { extra }));
      assert.equal(r.cycles.count, 0);
      assert.equal(r.cycles.winRate, null);
      assert.equal(r.markets[0].gaps[0].reason, "unknown_order");
      assert.equal(r.window.net, "96");
    }
    for (const part of [batch([a, b], true), batch([b, a], false)]) {
      assert.equal(replay(readWindow(scope, ctx, { extra: [full, part] })).cycles.count, 1);
    }
  }
});

test("未平仓证据始终指向回放中最后实际执行的成交", t => {
  const ctx = sandbox(t);
  const [a, b] = splitOpening();
  for (const rows of [[a, b], [b, a]]) {
    const m = analyze(ctx, rows, { meta: { ordered: false } }).markets[0];
    const gap = m.gaps.find(g => g.reason === "open_end");
    assert.deepEqual([m.lastPosition, gap.tid, gap.oid], ["2", b.tid, b.oid]);
    assert.deepEqual(gap.evidence, m.actions.at(-1).evidence);
    assert.equal(rows[gap.evidence[0].row].tid, b.tid);
  }
});
