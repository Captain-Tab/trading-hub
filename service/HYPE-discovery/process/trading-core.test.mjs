import assert from "node:assert/strict";
import { test, beforeEach } from "node:test";
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { A, B, C, D, E, F, HOUR, INFO, NOW, pair, recommendedAt, requests, sample } from "./offline-fixture.mjs";

delete process.env.HTTP_PROXY;
delete process.env.http_proxy;
const api = await import("../api/index.mjs");
const { evaluate, __internals: metrics } = await import("./evaluate.mjs");
const { sliceByCoin } = await import("./coinSlice.mjs");
const { score } = await import("./score.mjs");
const { shadow } = await import("./shadow.mjs");
const service = fileURLToPath(new URL("../../", import.meta.url));
const entry = "HYPE-discovery/main.mjs";
const profile = "HYPE-discovery/profile.mjs";
const preload = "HYPE-discovery/process/offline-fixture.mjs";

function temporary(t) {
  const path = mkdtempSync(join(tmpdir(), "hype-replay-"));
  t.after(() => rmSync(path, { recursive: true, force: true }));
  return path;
}

function isolated(t, omit) {
  const cwd = join(temporary(t), "service");
  const files = [
    entry, profile, "HYPE-discovery/api/index.mjs", "lib/hyperliquid/index.mjs",
    "lib/trading-analysis/metrics.mjs", "lib/WARP/index.mjs", "lib/notify.mjs",
    "tool/format.mjs", "tool/watchCandidates.mjs",
    ...readdirSync(join(service, "HYPE-discovery/process")).filter((name) => name.endsWith(".mjs"))
      .map((name) => "HYPE-discovery/process/" + name),
  ];
  for (const name of files) {
    if (name === omit) continue;
    mkdirSync(dirname(join(cwd, name)), { recursive: true });
    copyFileSync(join(service, name), join(cwd, name));
  }
  writeFileSync(join(cwd, "HYPE-discovery/config.json"), JSON.stringify({ topK: 1, poolMax: 3, excludeWatched: false }));
  return cwd;
}

function run(cwd, args, env = {}) {
  const result = spawnSync(process.execPath, ["--import", "./" + preload, ...args], {
    cwd, encoding: "utf8", timeout: 15000, env: { OFFLINE_ENTRY: "1", TZ: "UTC", ...env },
  });
  if (result.error) throw new Error([result.error.message, result.stdout, result.stderr].join("\n"));
  return result;
}

function success(result, patterns) {
  assert.equal(result.status, 0, result.stderr + result.stdout);
  for (const pattern of patterns) assert.match(result.stdout, pattern);
  return result.stdout;
}

const mainArgs = [entry, "--dry-run"];
const profileArgs = [profile, "--address=" + D];
const mainReport = [/扫描 3 行/, /深评：合格 2 个（淘汰 1/, /推荐 \*\*1\*\*.*截断 1/,
  new RegExp("#1 · 评分 74.5 .*" + B), /新观察 2/, /记账 2 条/];
const coinReport = [/成交 2 笔/, /HYPE\s+\+\$100\s+\$2\s+2\s+1\s+\$2,100\s+100%\s+专精·盈利/];

const addressRow = (address) => ({ address });
const relaxed = { evaluate: { minTrades: 1, minActiveDays: 0, minMedNotional: 0, minMedTradePnl: 0 } };

async function checkParameters(t, client) {
  const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, INFO);
    assert.equal(options.method, "POST");
    return Response.json(JSON.parse(options.body));
  });
  const result = await Promise.all([
    client.fetchClearinghouseState(A), client.fetchClearinghouseState(A, "xyz"), client.fetchSpotState(A),
    client.fetchUserFills(A), client.fetchUserFillsByTime(A, 0), client.fetchUserFillsByTime(A, null),
    client.fetchUserFillsByTime(A), client.fetchUserFillsByTime(A, 1000), client.fetchUserFunding(A, 1000),
  ]);
  assert.deepEqual(result, [
    { type: "clearinghouseState", user: A }, { type: "clearinghouseState", user: A, dex: "xyz" },
    { type: "spotClearinghouseState", user: A }, ...Array(4).fill({ type: "userFills", user: A }),
    { type: "userFillsByTime", user: A, startTime: 1000 }, { type: "userFunding", user: A, startTime: 1000 },
  ]);
  fetch.mock.restore();
}

// 每轮使用更晚的时钟起点，避免模块级 lastStartAt 从前一个模拟窗口带入等待。
let clock = NOW;
beforeEach((t) => {
  clock += 200_000;
  t.mock.method(Date, "now", () => clock);
});
async function checkThrottle(t, client) {
  clock += 120;
  const origin = clock;
  t.mock.timers.enable({ apis: ["setTimeout"] });
  t.mock.method(Math, "random", () => 0.5);
  const tick = async (ms) => {
    clock += ms;
    t.mock.timers.tick(ms);
    await new Promise((resolve) => setImmediate(resolve));
  };
  const pending = [];
  const times = [];
  t.mock.method(globalThis, "fetch", (url, { signal }) => new Promise((resolve, reject) => {
    times.push(Date.now() - origin);
    pending.push((status) => resolve(Response.json([], { status })));
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  }));
  const mixed = Promise.allSettled([api.fetchUserFills(A), client.fetchSpotState(B), client.fetchUserFunding(C, 1),
    api.fetchClearinghouseState(D), client.fetchUserFillsByTime(E, 1)]);
  await tick(0);
  assert.deepEqual(times, [0]);
  pending.shift()(429);
  await tick(0);
  await tick(120);
  assert.deepEqual(times, [0, 120, 120, 120]);
  pending.shift()(400);
  await tick(0);
  await tick(120);
  assert.deepEqual(times, [0, 120, 120, 120, 240]);
  for (const finish of pending.splice(0)) finish(200);
  await tick(1759);
  assert.equal(times.length, 5);
  await tick(1);
  assert.equal(times.at(-1), 2000);
  pending.shift()(200);
  const results = await mixed;
  assert.deepEqual(results.map((r) => r.reason?.status ?? r.status), ["fulfilled", 400, "fulfilled", "fulfilled", "fulfilled"]);

  const burst = Promise.all([A, B, C, D].map(client.fetchUserFills));
  await tick(0);
  await tick(120);
  assert.equal(pending.length, 4);
  for (const finish of pending.splice(0)) finish(200);
  await burst;
  const exhausted = assert.rejects(client.fetchSpotState(A), { status: 503 });
  await tick(0);
  await tick(120);
  for (const delay of [2000, 4000, 8000, 16000, 32000, 60000]) {
    pending.shift()(503);
    await tick(0);
    await tick(delay - 1);
    assert.equal(pending.length, 0);
    await tick(1);
  }
  pending.shift()(503);
  await exhausted;
  assert.deepEqual(times.slice(10), [2240, 4240, 8240, 16240, 32240, 64240, 124240]);
  const timeout = assert.rejects(client.fetchSpotState(A), { name: "AbortError" });
  await tick(0);
  const { signal } = globalThis.fetch.mock.calls.at(-1).arguments[1];
  await tick(9999);
  assert.equal(signal.aborted, false);
  await tick(1);
  assert.equal(signal.aborted, true);
  await timeout;
  assert.equal(times.length, 18);
}

async function checkFees(t) {
  const first = requests.length;
  const { profiles: [p] } = await evaluate([addressRow(D)], relaxed);
  assert.deepEqual(requests.slice(first), [{ type: "userFills", user: D }, { type: "userFunding", user: D, startTime: 1 }]);
  assert.deepEqual([p.nTrades, p.nFills, p.netProfit, p.fundingTotal, p.truePnl, p.medNotional], [1, 2, 98, -3, 95, 2100]);
  assert.equal(p.profitFactor, Infinity);
  assert.equal(p.recoveryFactor, Infinity);
  assert.deepEqual(sliceByCoin(sample).coins[0], {
    coin: "HYPE", netPnl: 100, feeTotal: 2, nFills: 2, nTrades: 1, medNotional: 2100, pnlShare: 1, label: "专精·盈利",
  });
  const short = pair(1, 10, 110, 1);
  assert.equal(metrics.aggregateTrades(short)[0].pnl, 98);
  const fetch = t.mock.method(globalThis, "fetch", async (_, options) =>
    Response.json(JSON.parse(options.body).type === "userFills" ? short : []));
  const { eliminated } = await evaluate([addressRow(D)], relaxed);
  assert.match(eliminated[0].reason, /^HFT /);
  fetch.mock.restore();
}

function checkCycles(core) {
  const reversal = [[0, "B", 1], [1, "A", 2], [-1, "B", 1]].map(([startPosition, side, sz], time) =>
    ({ ...sample[0], coin: "BTC", startPosition, side, sz, time }));
  assert.deepEqual([reversal, reversal.slice(0, 1), reversal.slice(-1)].map((rows) => core.aggregateTrades(rows).length), [1, 0, 1]);
  const [open, close] = pair(2, 10, 98, 2).map((row) => ({ ...row, coin: "BTC" }));
  const rows = Object.freeze([close, sample[1], open, sample[0]].map(Object.freeze));
  const m = core.deriveTradeMetrics(rows);
  assert.deepEqual(m.trades, [
    { coin: "BTC", pnl: -22, notional: 1980, fills: 2, openMs: 2, closeMs: 4 },
    { coin: "HYPE", pnl: 98, notional: 2100, fills: 2, openMs: 1, closeMs: 7200001 },
  ]);
  assert.deepEqual([m.netProfit, m.maxDD, m.winRate, m.medNotional], [76, 22, 0.5, 2100]);
  assert.equal(core.aggregateTrades([open, { ...close, time: open.time }])[0].fills, 2);
}

function checkCap(core, slice) {
  for (const length of [1999, 2000]) {
    const rows = Array.from({ length }, (_, i) => ({
      ...sample[0], coin: i === 0 ? "BTC" : "HYPE", time: i, closedPnl: [-20, 80][i] ?? 0,
    }));
    const result = slice(rows);
    assert.equal(result.capped, length === 2000);
    assert.equal(core.deriveTradeMetrics(rows).capped, result.capped);
    assert.deepEqual(result.coins.map((c) => [c.coin, c.pnlShare]), [["HYPE", 0.8], ["BTC", 0.2]]);
    assert.deepEqual(sliceByCoin(rows).coins.map((c) => c.label), ["专精·盈利", "涉猎·亏损"]);
  }
}

async function checkRanking() {
  const { profiles, eliminated } = await evaluate([A, B, C].map(addressRow), {});
  assert.deepEqual(eliminated, [{ address: C, stage: "evaluate", reason: "成交记录不足" }]);
  const result = score(profiles, { topK: 1 });
  assert.deepEqual(result.scored.map((p) => [p.address, p.truePnl, p.score]), [[B, 19990, 74.5], [A, 990, 70]]);
  assert.deepEqual(result.ranked.map((p) => p.address), [B]);
  assert.equal(result.truncated, 1);
  return result;
}

async function checkLedger(t) {
  const { scored, ranked } = await checkRanking();
  const logDir = temporary(t);
  const path = join(logDir, "ledger.json");
  const outcome = { pnlSince: {}, tradesSince: {}, maxDrawdownSince: {}, matured: false };
  writeFileSync(path, JSON.stringify({ old: { address: E, recommendedAt, outcome } }));
  const read = () => JSON.parse(readFileSync(path, "utf8"));
  const ctx = { logDir, generatedAt: new Date(NOW) };
  await shadow(scored, ranked, [], ctx);
  const { old, ...rest } = read();
  assert.deepEqual(Object.values(rest).map((r) => [r.address, r.stage, r.predict.profitFactor]), [[B, "discovery", null], [A, "control", null]]);
  const bucket = (row) => [row.outcome.pnlSince["2w"], row.outcome.tradesSince["2w"], row.outcome.maxDrawdownSince["2w"]];
  assert.deepEqual(bucket(old), [76, 2, -22]);
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json([], { status: 400 }));
  await shadow([], [], [], ctx);
  assert.deepEqual(bucket(read().old), [0, 0, 0]);
  fetch.mock.restore();
  const { profiles, eliminated } = await evaluate([D, F].map(addressRow), relaxed);
  assert.deepEqual(profiles.map((p) => p.truePnl), [95]);
  assert.deepEqual(eliminated, [{ address: F, stage: "evaluate", reason: "画像拉取失败: HTTP 400 info userFunding" }]);
}

test("baseline 原服务输入与输出", async (t) => {
  const cwd = isolated(t);
  success(run(cwd, mainArgs), mainReport);
  success(run(cwd, profileArgs), coinReport);
  assert.ok(!existsSync(join(cwd, "HYPE-discovery/log")));
  await checkParameters(t, api);
  await checkFees(t);
  checkCycles(metrics);
  checkCap(metrics, sliceByCoin);
  await checkLedger(t);
  await checkThrottle(t, api);
});

test("S02 账户读取参数与回退", async (t) => {
  const client = await import("../../lib/hyperliquid/index.mjs");
  assert.equal(api.ENVS.production.info, client.INFO_URL);
  for (const name of ["fetchClearinghouseState", "fetchSpotState", "fetchUserFills", "fetchUserFillsByTime", "fetchUserFunding"]) {
    assert.equal(api[name], client[name]);
  }
  await checkParameters(t, client);
});

test("S03 混合入口限流、重试与超时", async (t) => {
  await checkThrottle(t, await import("../../lib/hyperliquid/index.mjs"));
});

test("S01 独立导入无副作用，代理由服务初始化", (t) => {
  for (const proxy of ["", "http://proxy.invalid:1234"]) {
    const cwd = isolated(t);
    rmSync(join(cwd, "HYPE-discovery/config.json"));
    const stub = join(cwd, "node_modules/undici");
    mkdirSync(stub, { recursive: true });
    writeFileSync(join(stub, "index.js"), `
      exports.ProxyAgent = class { constructor(url) { this.url = url; } };
      exports.setGlobalDispatcher = (agent) => globalThis.events.push(agent.url);
    `);
    const before = readdirSync(cwd, { recursive: true });
    const probe = `
      import assert from "node:assert/strict";
      import { registerHooks } from "node:module";
      import { requests, sample } from "./HYPE-discovery/process/offline-fixture.mjs";
      globalThis.events = [];
      const guard = registerHooks({
        resolve(id, context, next) {
          const result = next(id, context);
          assert.match(result.url, /\\/lib\\/(trading-analysis\\/metrics|hyperliquid\\/index)\\.mjs$/);
          return result;
        },
      });
      const active = process.getActiveResourcesInfo();
      const client = await import("./lib/hyperliquid/index.mjs");
      const core = await import("./lib/trading-analysis/metrics.mjs");
      assert.equal(core.deriveTradeMetrics(sample).netProfit, 98);
      assert.equal(typeof client.fetchUserFills, "function");
      assert.deepEqual(process.getActiveResourcesInfo(), active);
      assert.deepEqual([events, requests], [[], []]);
      guard.deregister();
      globalThis.fetch = async () => { events.push("request"); return Response.json([]); };
      const api = await import("./HYPE-discovery/api/index.mjs");
      await api.fetchSpotState("test");
      assert.deepEqual(events, [process.env.HTTP_PROXY, "request"].filter(Boolean));
      console.log("import OK");
    `;
    success(run(cwd, ["--input-type=module", "-e", probe], { HTTP_PROXY: proxy }), [/import OK/]);
    assert.deepEqual(readdirSync(cwd, { recursive: true }), before);
  }
});

test("S04 交易净额、资金费、币种盈亏分列", async (t) => {
  const core = await import("../../lib/trading-analysis/metrics.mjs");
  assert.equal(core.aggregateTrades, metrics.aggregateTrades);
  assert.equal(core.deriveTradeMetrics, metrics.deriveTradeMetrics);
  assert.deepEqual(core.deriveCoinMetrics(sample), {
    totalFills: 2, capped: false,
    coins: [{ coin: "HYPE", netPnl: 100, feeTotal: 2, nFills: 2, nTrades: 1, medNotional: 2100, pnlShare: 1 }],
  });
  await checkFees(t);
});

test("S05 反手、残缺周期与跨币种时序", async () => {
  const core = await import("../../lib/trading-analysis/metrics.mjs");
  checkCycles(core);
  const coins = ["HYPE", "constructor", "__proto__", "toString"];
  const interleaved = sample.flatMap((row) => coins.map((coin) => ({ ...row, coin })));
  const expected = coins.map((coin) => ({ coin, pnl: 98, notional: 2100, fills: 2, openMs: 1, closeMs: 7200001 }));
  const first = core.aggregateTrades(interleaved);
  const second = core.aggregateTrades(interleaved);
  assert.deepEqual(first, expected);
  assert.deepEqual(second, expected);
  first.forEach((trade, i) => assert.notEqual(trade, second[i]));

  const residual = (sz) => core.aggregateTrades([{ ...sample[0], sz }]).length;
  assert.equal(residual("0.0000000009"), 1);
  assert.equal(residual("0.000000001"), 0);
});

test("S06 1999/2000 条成交与币种集中度", async () => {
  const core = await import("../../lib/trading-analysis/metrics.mjs");
  checkCap(core, core.deriveCoinMetrics);
  assert.deepEqual(core.deriveCoinMetrics([]), { coins: [], totalFills: 0, capped: false });
  assert.equal(core.deriveCoinMetrics([sample[0]]).coins[0].pnlShare, 0);
});

test("S07 候选排名与观察名单", async (t) => {
  await checkRanking();
  const cwd = isolated(t);
  const watch = join(cwd, "HYPE-watch");
  mkdirSync(watch);
  writeFileSync(join(watch, "watch-observing.json"), JSON.stringify({ [C]: { lastScore: 60 } }));
  success(run(cwd, mainArgs), [...mainReport, /cccc.*上周评分60 · 成交记录不足/, /bbbb.*评分74\.5\n.*aaaa.*评分70/]);
});

test("S10 推荐时间边界和读取失败", checkLedger);

test("S08 独立 service 树运行测试及双入口", (t) => {
  assert.ok(!process.env.OFFLINE_ENTRY, "禁止副本递归运行部署测试");
  const cwd = isolated(t);
  const before = readdirSync(cwd, { recursive: true });
  const prefix = "HYPE-discovery/process/";
  const tests = run(cwd, ["--test", "--test-reporter=tap", "--test-skip-pattern=^S0[89] ",
    prefix + "domain.test.mjs", prefix + "trading-core.test.mjs"]);
  const output = success(tests, [/# fail 0/, /# skipped 0/, /ok \d+ - baseline /]);
  assert.ok(Number(output.match(/# pass (\d+)/)?.[1]) >= 35);
  for (const id of ["01", "02", "03", "04", "05", "06", "07", "10"]) {
    assert.match(output, new RegExp("ok [0-9]+ - S" + id + " "));
  }
  success(run(cwd, mainArgs), mainReport);
  success(run(cwd, profileArgs), coinReport);
  assert.deepEqual(readdirSync(cwd, { recursive: true }), before);
});

test("S09 缺模块、榜单跳过和成交不足均不能通过验收", (t) => {
  const missing = run(isolated(t, "lib/trading-analysis/metrics.mjs"), mainArgs);
  assert.notEqual(missing.status, 0);
  assert.match(missing.stderr, /ERR_MODULE_NOT_FOUND.*lib\/trading-analysis\/metrics\.mjs/);
  assert.throws(() => success(missing, mainReport), assert.AssertionError);

  const skipped = run(isolated(t), mainArgs, { BOARD_FAILURE: "1" });
  assert.equal(skipped.status, 0);
  assert.match(skipped.stderr, /采集失败，跳过本轮.*503/);
  assert.throws(() => success(skipped, mainReport), assert.AssertionError);

  const insufficient = run(isolated(t), [profile, "--address=" + C]);
  assert.equal(insufficient.status, 0);
  assert.match(insufficient.stdout, /成交记录不足.*无法画像/);
  assert.throws(() => success(insufficient, coinReport), assert.AssertionError);
});
