import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { join } from "node:path";
import { sandbox, scope, fills, sample, historical } from "../../service/lib/trading-data/fixture.mjs";
import { research, casesFor, compareStatements, route } from "./research.mjs";
import { freeze, publish, restore, revisit } from "./archive.mjs";

const notes = { question: "这次交易扣费后盈利吗？", evidence: "构造批次第 1–2 行，USDC。",
  conclusion: "本次盈利。", counter: "一次交易无法证明稳定性。", condition: "下一笔同类操作亏损时检查累计金额。" };
function source(rows, observedAt = 110, kind = "fills") {
  return { kind, raw: JSON.stringify(rows), meta: { source: "fixture", observedAt, complete: true, ordered: true, settlement: "USDC" } };
}
function context(t) {
  return { ...sandbox(t), grants: ["read", "save", "report", "publish"] };
}
function issue(frozen, ctx) {
  return publish(frozen, { ...ctx, approvedVersion: frozen.version, reviewed: true });
}
async function stored(ctx) {
  const { result } = await research(ctx.scope, ctx, { sources: [source(fills), source(sample.funding, 110, "funding")], save: true });
  const frozen = freeze(result, notes);
  assert.equal(issue(frozen, ctx).phase, "committed");
  return frozen;
}

test("S02 社交材料不擅自调用交易入口，原档案保留", () => {
  assert.equal(route({ statements: ["直播提及一个地址"] }), "research-account");
  assert.equal(route({ trades: true, dossier: true }), "research-account");
  assert.equal(route({ address: true }), "research-trader");
  assert.equal(route({ compare: true, trades: true }), "research-agent");
});

test("S01 S11 S12 预览、同批加仓正反例与可核查价格", async t => {
  const ctx = sandbox(t);
  const quick = await research(scope, ctx, { sources: [source(fills), source(sample.funding, 110, "funding")] });
  assert.equal(quick.result.window.afterFunding, "95");
  const pair = (time, exit, pnl) => [
    ["B", 0, 1, 100, 0], ["B", 1, 1, 110, 0], ["A", 2, 2, exit, pnl],
  ].map(([side, startPosition, sz, px, closedPnl], i) => ({
    coin: "BTC", side, startPosition, sz, px, closedPnl, time: time + i, fee: "1", feeToken: "USDC" }));
  const rows = [...pair(10, 120, 30), ...pair(20, 90, -30)];
  const deep = await research(scope, ctx, { sources: [source(rows)] });
  const cases = casesFor(deep.result);
  assert.deepEqual(cases.map(c => c.net), ["27", "-33"]);
  assert.ok(cases.every(c => c.actions[1].type === "increase" && c.actions[1].before === "1" && c.actions[1].px === "110"));
  assert.deepEqual(fs.readdirSync(ctx.root), []);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("S17 事前、事后、同毫秒、作者与归属窗口", () => {
  const time = Date.parse("2026-12-10T10:00:00Z");
  const link = { status: "confirmed", account: scope.account, validFrom: "2026-12-01T00:00:00Z",
    confirmedAt: "2026-12-01T00:00:00Z", validUntil: "2027-01-01T00:00:00Z", sourceId: "123" };
  const posts = [-5, 5, 0].map((n, i) => ({ sourceId: "123", verified: true, id: i,
    published: time + 60000 * n, observedAt: time + 400000 }));
  const inputs = [...posts, { ...posts[0], sourceId: "456" }, { ...posts[0], verified: "true" }];
  const compare = at => compareStatements(link, { ...scope.account, time: at }, inputs, time + 500000);
  assert.deepEqual(compare(time).map(v => v.timing), ["before", "after", "uncertain"]);
  assert.deepEqual(compare(Date.parse("2026-11-30T00:00:00Z")), []);
});

test("S18 原样复算、T 边界、迟到历史与缺件隔离", async t => {
  const ctx = context(t);
  const original = await stored(ctx);
  const later = { ...ctx, scope: { ...scope, T: 210, asOf: 300 } };
  const rows = [{ ...fills[0], tid: "3", time: 98 }, { ...fills[1], tid: "4", time: 100 }];
  await research(later.scope, later, { save: true, sources: [source(rows, 220)] });
  const review = revisit(original.version, ctx, later);
  assert.deepEqual([review.original.result.fills, review.corrected.fills, review.added.fills, review.cumulative.fills], [2, 3, 1, 4]);
  const file = join(ctx.root, "data/trading.sqlite");
  fs.renameSync(file, file + ".missing");
  assert.throws(() => restore(original.version, ctx), /unavailable_evidence/);
});

test("S19 重复发布与刷盘中断后回读", async t => {
  const ctx = context(t);
  const first = await stored(ctx);
  assert.equal(issue(first, ctx).digest, first.version);
  const result = restore(first.version, ctx).result;
  const second = freeze(result, { ...notes, question: "为何盈利？" }, { previous: first.version });
  const mock = t.mock.method(fs, "fsyncSync", () => { throw new Error("interrupted"); });
  syncBuiltinESMExports();
  try { assert.throws(() => issue(second, ctx), /interrupted/); }
  finally { mock.mock.restore(); syncBuiltinESMExports(); }
  assert.equal(restore(first.version, ctx).text, first.text);
  assert.equal(issue(second, ctx).phase, "committed");
  assert.equal(restore(second.version, ctx).previous, first.version);
});

test("预览、归档和扩窗复查统一按仓位链计算，拒绝不同口径的报告", async t => {
  const ctx = context(t);
  const batch = source([{ ...fills[0], tid: "3", startPosition: "4", sz: "6" },
    { ...fills[0], sz: "4" }, fills[1]]);
  batch.meta.ordered = false;
  const current = await research(scope, ctx, { sources: [batch], save: true });
  assert.equal(current.result.cycles.count, 1);
  const incompatible = freeze({ ...current.result, version: "unrelated-method" }, notes);
  assert.throws(() => issue(incompatible, ctx), /cannot_replay/);
  const report = freeze(current.result, notes);
  issue(report, ctx);
  const review = revisit(report.version, ctx, { ...ctx, scope: { ...scope, T: 150, asOf: 250 } });
  assert.equal(review.added.cycles.count, 0);
  for (const r of [review.original.result, review.corrected, review.cumulative]) {
    assert.deepEqual(r.cycles, current.result.cycles);
  }
});

test("S20 仅发布报告、拒绝撤权后复算", async t => {
  const ctx = context(t);
  const { result } = await research(scope, ctx, { sources: [source(fills)] });
  const single = freeze(result, notes, { reportOnly: true });
  assert.throws(() => publish(single, ctx), /review_required/);
  assert.equal(issue(single, ctx).phase, "committed");
  assert.deepEqual(fs.readdirSync(ctx.root), ["study"]);
  assert.ok(!single.text.includes("startPosition"));
  assert.throws(() => restore(single.version, ctx), /report_only/);
  const old = await stored(ctx);
  assert.throws(() => restore(old.version, { ...ctx, permitted: () => false }), /unavailable_evidence/);
});

test("S21 S26 快速画像、深度反例、发布和旧观察改判", async t => {
  const ctx = context(t);
  const cycle = (time, size, px) => fills.map((r, i) => ({ ...r, time: time + i, tid: String(time + i),
    oid: String(time + i), sz: String(size), px: i ? String(px) : "100", startPosition: i ? String(size) : "0",
    closedPnl: i ? String(size * (px - 100)) : "0" }));
  const initial = [...cycle(10, 10, 150), ...cycle(20, 10, 110), ...cycle(30, 10, 98)];
  const { result } = await research(scope, ctx, { save: true, sources: [source(initial)] });
  assert.deepEqual(casesFor(result).map(c => c.net), ["498", "98", "-22"]);
  const frozen = freeze(result, { question: "去掉最大盈利后，其他周期的扣费总额还为正吗？",
    evidence: "构造明细第 1–6 行，三个完整方向周期，未计资金费。", conclusion: "余下 +76 USDC。",
    counter: "第三笔亏损 22 USDC，可能只受趋势影响。", condition: "下一批加入后剔除最大盈利，若不再为正则改判。" });
  issue(frozen, ctx);
  const later = { ...ctx, scope: { ...scope, T: 250, asOf: 300 } };
  await research(later.scope, later, { save: true, sources: [source(cycle(201, 49, 98), 260)] });
  const review = revisit(frozen.version, ctx, later);
  assert.deepEqual([review.original.result.cycles.withoutLargest, review.corrected.cycles.withoutLargest,
    review.added.cycles.knownNet, review.cumulative.cycles.withoutLargest], ["76", "76", "-100", "-24"]);
  const second = freeze(review.cumulative, { ...notes, question: "复查剔除最大盈利后的扣费总额",
    evidence: "新增第 201–202 号成交合计 −100 USDC。", conclusion: "撤回扩大样本后仍为正的判断，现为 −24 USDC。" },
    { previous: frozen.version });
  issue(second, later);
  assert.ok(restore(second.version, later).text.includes("撤回"));
});

test("S08 真实转录案例只计一次，估算时间不可用于精确择时", async () => {
  const { reviewCases } = await import("./cases.mjs");
  const { sources, cases } = reviewCases([historical("laoemo"), historical("copy")]);
  assert.deepEqual([sources, cases.length, cases.reduce((n, c) => n + c.actions, 0)], [1, 15, 41]);
  assert.deepEqual(["complete", "partial", "none"].map(k => cases.filter(c => c.detail === k).length), [10, 3, 2]);
  assert.ok(cases.filter(c => c.confidence !== "exact").every(c => c.exactClose === null));
});

test("S02 明确对照优先于档案标志", () => {
  assert.equal(route({ dossier: true, address: true, compare: true }), "research-agent");
});

test("S17 微秒交接和缺失观测时点", () => {
  const time = Date.parse("2026-12-10T10:00:00Z");
  const end = "2026-12-10T10:00:00.000500Z";
  const link = { status: "confirmed", account: scope.account, validFrom: "2026-12-01T00:00:00Z",
    confirmedAt: "2026-12-01T00:00:00Z", validUntil: end, sourceId: "123" };
  const post = { sourceId: "123", verified: true, id: "a", published: time - 1, observedAt: time };
  const compare = (relation, observedAt) => compareStatements(relation, { ...scope.account, time },
    [{ ...post, observedAt }], time + 10);
  assert.equal(compare(link, time).length, 1);
  assert.deepEqual(compare({ ...link, validFrom: end, validUntil: null }, time), []);
  for (const bad of [null, "", false, time + 10]) assert.deepEqual(compare({ ...link, validUntil: null }, bad), []);
});

test("S18 S20 扩窗独立核对原窗覆盖且现时撤权优先", async t => {
  const ctx = context(t);
  const frozen = await stored(ctx);
  const later = { ...ctx, scope: { ...scope, T: 180, asOf: 300 } };
  const review = revisit(frozen.version, ctx, later);
  assert.equal(review.corrected.window.afterFunding, "95");
  assert.equal(review.added.coverage.funding.complete, false);
  assert.equal(review.cumulative.window.afterFunding, null);
  assert.throws(() => revisit(frozen.version, ctx, { ...later, permitted: () => false }), /restricted|unavailable/);
  assert.throws(() => revisit(frozen.version, ctx, { ...later, grants: ["read"] }), /restricted/);
});

test("S20 报告单存和直接导入均在写入前核对本次许可", async t => {
  const ctx = context(t);
  const sources = [source(fills)];
  const { result } = await research(scope, ctx, { sources });
  const report = freeze(result, notes, { reportOnly: true });
  const revoked = { ...ctx, permitted: (ref, source) => source !== "fixture" };
  assert.throws(() => issue(report, revoked), /restricted/);
  await assert.rejects(research(scope, revoked, { sources, save: true }), /restricted/);
  assert.deepEqual(fs.readdirSync(ctx.root), []);
});

test("S10 拒收的中间成交阻断周期，但不删除后续完整周期", async t => {
  const rows = [fills[0], { ...fills[0], sz: "-1", tid: "3", time: 12 }, fills[1],
    ...fills.map((r, i) => ({ ...r, time: 30 + i, tid: String(4 + i) }))];
  const { result } = await research(scope, sandbox(t), { sources: [source(rows)] });
  assert.equal(result.cycles.count, 1);
  assert.equal(casesFor(result)[0].start, 30);
  assert.ok(result.markets[0].gaps.some(g => g.reason === "evidence_gap"));
});
