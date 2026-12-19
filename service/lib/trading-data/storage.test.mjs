import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, symlinkSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { sandbox, market, fills, scope, sample } from "./fixture.mjs";
import { prepareBatch, readWindow, saveBatch, collect } from "./index.mjs";
import { safePath } from "./store.mjs";
import { replay } from "../trading-analysis/replay.mjs";

const meta = { source: "archive", observedAt: 110, ordered: true, settlement: "USDC", complete: true };
const prepare = (rows = fills, options = {}) => prepareBatch(scope, "fills", JSON.stringify(rows), { ...meta, ...options });
const writable = t => ({ ...sandbox(t), grants: ["read", "save"] });
function network(t, modes, fetchText) {
  return { ...writable(t), grants: ["read", "network", "save"], network: modes, fetchText,
    scope: { ...scope, markets: "allPerps" } };
}

test("S03 预览与越界阻断，重开只读无资金费", t => {
  const ctx = sandbox(t);
  assert.throws(() => saveBatch(prepare(), "one", ctx), /restricted/);
  assert.equal(readWindow(scope, ctx).fills.length, 0);
  assert.deepEqual(readdirSync(ctx.root), []);
  const writer = { ...ctx, grants: ["save"] };
  saveBatch(prepare(), "one", writer);
  assert.deepEqual(readdirSync(join(ctx.root, "data")), ["trading.sqlite"]);
  assert.equal(readWindow(scope, ctx).fills.length, 2);
  assert.throws(() => readWindow({ ...scope, T: 101 }, ctx), /restricted/);
  assert.throws(() => safePath(ctx.root, ["..", "x"], true), /restricted/);
  const isolated = join(ctx.root, "other");
  mkdirSync(isolated);
  symlinkSync(ctx.root, join(isolated, "data"));
  assert.throws(() => saveBatch(prepare(), "two", { ...writer, root: isolated }), /restricted/);
});

test("S04 S18 多来源重叠、冲突隔离与冻结旧版本", t => {
  const ctx = writable(t);
  const first = saveBatch(prepare(), "one", ctx);
  const next = prepare([fills[1], { ...fills[0], tid: "3", time: 40 }], { source: "api" });
  const receipt = saveBatch(next, "two", ctx);
  assert.deepEqual(saveBatch(next, "two", ctx), receipt);
  assert.deepEqual(saveBatch(next, "other", ctx), receipt);
  const v = readWindow(scope, ctx);
  assert.equal(v.fills.length, 3);
  assert.equal(v.fills[1].evidence.length, 2);
  saveBatch(prepare([{ ...fills[1], px: "105" }]), "three", ctx);
  assert.equal(readWindow(scope, ctx).disputed.length, 1);
  assert.deepEqual(readWindow(scope, ctx).fills.map(f => f.tid), ["1", "3"]);
  assert.equal(readWindow(scope, ctx, { refs: [first.ref] }).fills[1].px, "110");
  const past = { ...scope, asOf: 110 };
  assert.equal(readWindow(past, { ...ctx, scope: past }).fills.length, 0);
  assert.throws(() => readWindow(scope, { ...ctx, permitted: () => false }, { refs: [first.ref] }), /unavailable/);
});

test("S05 近期截断、续页失败、同毫秒停滞、资金费失败", async t => {
  const rows = Array.from({ length: 2000 }, (_, i) => ({ ...fills[0], tid: String(i) }));
  const ctx = network(t, { fills: "recent" }, async () => JSON.stringify(rows));
  const recent = await collect(ctx.scope, ctx);
  assert.ok(recent.gaps.includes("fills:truncated"));
  const seen = [];
  ctx.network = { fills: "history", funding: "history" };
  ctx.fetchText = async body => {
    seen.push([body.type, body.startTime]);
    if (body.type === "userFunding") throw new Error("HTTP 400");
    if (body.startTime) throw new Error("offline");
    return JSON.stringify(rows);
  };
  const view = await collect(ctx.scope, ctx, { save: true });
  assert.equal(view.fills.length, 2000);
  assert.ok(view.gaps.includes("funding:fetch_or_storage_failed"));
  assert.deepEqual(seen, [["userFillsByTime", 0], ["userFillsByTime", 10], ["userFunding", 0]]);
  ctx.fetchText = async body => {
    assert.equal(body.startTime, 10);
    return JSON.stringify(rows);
  };
  ctx.network = { fills: "history" };
  const retry = await collect(ctx.scope, ctx, { save: true });
  assert.equal(retry.fills.length, 2000);
  assert.ok(retry.gaps.includes("fills:stalled"));
});

test("S22 请求约束、大整数、不同市场与无效记录", async t => {
  const seen = [];
  const raw = JSON.stringify(fills).replace('"tid":"1"', '"tid":9007199254740992').replace('"tid":"2"', '"tid":9007199254740993');
  const ctx = network(t, { fills: "recent" }, async body => { seen.push(body); return raw; });
  assert.ok((await collect(scope, { ...ctx, scope })).gaps.includes("fills:network_scope"));
  for (const address of ["0x11", "0x" + "z".repeat(40)]) {
    await assert.rejects(collect({ ...scope, account: { ...scope.account, address } }, ctx));
  }
  assert.equal(seen.length, 0);
  const result = await collect(ctx.scope, ctx);
  assert.deepEqual(seen, [{ type: "userFills", user: scope.account.address }]);
  assert.deepEqual(result.fills.map(f => f.tid), ["9007199254740992", "9007199254740993"]);
  assert.throws(() => prepareBatch(scope, "fills", JSON.parse(raw), meta), /raw_text_required/);
  const bad = ["A", "B"].map((side, i) => ({ ...fills[i], side, time: scope.T }));
  const values = [{ kind: "spot" }, { coin: "@1" }, { dex: "xyz" }, { user: "other" }, { sz: "NaN" }];
  assert.equal(prepare([...bad, ...values.map(v => ({ ...fills[0], ...v }))]).rejected.length, 7);
  assert.deepEqual(readdirSync(ctx.root), []);
});

test("S23 提交失败回滚、丢回执恢复、标识冲突、未知版本", t => {
  const ctx = writable(t);
  const batch = prepare();
  saveBatch(batch, "one", ctx);
  const path = join(ctx.root, "data/trading.sqlite");
  const db = new DatabaseSync(path);
  db.exec("CREATE TRIGGER fault BEFORE INSERT ON batches BEGIN SELECT RAISE(ABORT, 'interrupted'); END");
  const next = prepare([fills[0]], { cursor: { next: 30 } });
  assert.throws(() => saveBatch(next, "two", ctx), /interrupted/);
  assert.equal(readWindow(scope, ctx).refs.length, 1);
  db.exec("DROP TRIGGER fault");
  saveBatch(next, "two", ctx);
  assert.equal(saveBatch(next, "two", ctx).phase, "committed");
  assert.equal(readWindow(scope, ctx).refs.length, 2);
  assert.throws(() => saveBatch(batch, "two", ctx), /operation_conflict/);
  db.exec("PRAGMA user_version=9");
  assert.throws(() => saveBatch(batch, "other", ctx), /unsupported_schema/);
  assert.equal(db.prepare("SELECT count(*) AS n FROM batches").get().n, 2);
  db.close();
});

test("S24 同源资金费仅一次，同毫秒内不同事件保留", t => {
  const ctx = sandbox(t);
  const raw = JSON.stringify([...sample.funding, ...sample.funding]);
  const extra = ["original", "mirror"].map(source => prepareBatch(scope, "funding", raw, { ...meta, source }));
  assert.equal(readWindow(scope, ctx, { extra }).funding.length, 2);
});

test("S03 字符串授权和被撤销的批次不能建库", t => {
  const ctx = writable(t);
  for (const policy of [{ grants: "read-no-save" }, { permitted: () => false }, { permitted: () => "false" }]) {
    assert.throws(() => saveBatch(prepare(), "one", { ...ctx, ...policy }), /restricted/);
  }
  assert.deepEqual(readdirSync(ctx.root), []);
});

test("S22 逐层检查归属，不能用正确的外层声明遮盖另一账户", () => {
  const other = { ...scope.account, address: "0x" + "c".repeat(40) };
  for (const envelope of [{ account: other }, { summary: { user: scope.account.address }, user: other.address },
    { summary: { account: { ...scope.account, network: "testnet" } } }, { network: "testnet" }]) {
    assert.throws(() => prepare({ ...envelope, fills }), /wrong_account/);
  }
  assert.equal(prepare({ account: scope.account, fills }).records.length, 2);
});

test("S04 核对全体可见修订后截窗，推导前仓不造成伪冲突", t => {
  const ctx = writable(t);
  const derived = { ...fills[0], startPosition: null, posAfter: "10" };
  const extra = [prepare([derived], { market }), prepare([fills[0]])];
  for (const order of [extra, extra.toReversed()]) {
    const same = readWindow(scope, ctx, { extra: order });
    assert.equal(same.fills.length, 1);
    assert.equal(same.fills[0].evidence.length, 2);
    assert.deepEqual(same.fills[0].derived, []);
  }
  const first = saveBatch(prepare(), "old", ctx);
  const later = { ...scope, start: 16 };
  const revision = prepareBatch(later, "fills", JSON.stringify([{ ...fills[0], time: 17 }]), meta);
  saveBatch(revision, "later", { ...ctx, scope: later });
  const narrow = { ...scope, T: 16 };
  const result = readWindow(narrow, { ...ctx, scope: narrow });
  assert.deepEqual([result.disputed.length, result.fills.length], [1, 0]);
  assert.equal(readWindow(scope, ctx, { refs: [first.ref] }).fills.length, 2);
});

test("S05 同一资金费流翻页并保留同毫秒多笔", async t => {
  const [row] = sample.funding;
  const ctx = network(t, { funding: "history" }, async body => JSON.stringify(
    body.startTime ? [row, row] : [{ ...row, time: 12 }, row, row]));
  const result = await collect(ctx.scope, ctx, { save: true });
  assert.deepEqual([result.funding.length, result.disputed.length], [3, 0]);
  assert.deepEqual(result.funding.map(f => f.evidence.length), [1, 2, 2]);
  assert.ok(result.gaps.includes("funding:stalled"));
});

test("S24 原生与整理档凭同源行定位合并，缺定位仍隔离", t => {
  const ctx = sandbox(t);
  const make = (row, source, eventRefs) => prepareBatch(scope, "funding", JSON.stringify([row]),
    { ...meta, source, market, eventRefs });
  const native = make(sample.funding[0], "native", ["original/row/42"]);
  const flat = { time: 15, usdc: "-3.00" };
  const same = make(flat, "flat", ["original/row/42"]);
  const result = readWindow(scope, ctx, { extra: [native, same, prepare()] });
  assert.deepEqual([result.funding.length, result.funding[0]?.usdc, result.coverage.funding.complete], [1, "-3", true]);
  assert.equal(replay(result).window.afterFunding, "95");
  const ambiguous = readWindow(scope, ctx, { extra: [native, make(flat, "flat")] });
  assert.equal(ambiguous.coverage.funding.complete, false);
  assert.equal(ambiguous.funding.length, 0);
});

test("S18 相邻覆盖并集与缺一个毫秒的反例", t => {
  const ctx = sandbox(t);
  const part = (start, T) => prepareBatch({ ...scope, start, T }, "funding", "[]", meta);
  for (const start of [49, 50, 51]) {
    const view = readWindow(scope, ctx, { extra: [part(start, 100), part(0, 50)] });
    assert.equal(view.coverage.funding.complete, start <= 50);
  }
});

test("S22 原始字符串快照只请求一次，权益持仓分别回读", async t => {
  const ctx = network(t, { positions: "snapshot", equity: "snapshot" }, async () =>
    JSON.stringify({ assetPositions: [{ position: { coin: "BTC", szi: "1" } }], marginSummary: { accountValue: "123" } }));
  ctx.scope = { ...ctx.scope, kinds: ["positions", "equity"], T: 150 };
  const fetchText = t.mock.fn(ctx.fetchText);
  const view = await collect(ctx.scope, { ...ctx, fetchText });
  assert.deepEqual([view.positions[0].szi, view.equity[0].accountValue, fetchText.mock.callCount()], ["1", "123", 1]);
  const wrong = await collect(ctx.scope, { ...ctx, fetchText: async () =>
    JSON.stringify({ user: "0x" + "c".repeat(40), assetPositions: [], marginSummary: { accountValue: "123" } }) });
  assert.equal(wrong.equity.length, 0);
  assert.ok(wrong.gaps.includes("equity:wrong_account"));
});

test("S04 不同市场的覆盖和仓位断点互不替代", t => {
  const ctx = sandbox(t);
  const eth = { ...market, coin: "ETH" };
  const both = { ...scope, markets: [market, eth] };
  const btc = prepare();
  const rows = fills.map(row => ({ ...row, coin: "ETH" }));
  const ethereum = records => prepareBatch({ ...scope, markets: [eth] }, "fills", JSON.stringify(records), meta);
  const combined = extra => readWindow(both, { ...ctx, scope: both }, { extra });
  assert.equal(combined([btc]).coverage.fills.complete, false);
  assert.equal(combined([btc, ethereum(rows)]).coverage.fills.complete, true);
  const invalid = ethereum([rows[0], { ...rows[0], time: 12, sz: "-1" }, rows[1]]);
  const result = replay(combined([btc, invalid]));
  assert.equal(result.cycles.count, 1);
  assert.equal(result.markets.find(m => m.market.coin === "BTC").cycles.length, 1);
});

test("混合页和纯现货页按原始时间续传，不打断合约周期", async t => {
  const spot = time => ({ ...fills[0], coin: "@142", time });
  const pages = new Map([[0, [fills[0], spot(12)]], [12, [spot(12), spot(15)]],
    [15, [spot(15), fills[1]]], [20, [fills[1]]]]);
  const seen = [];
  const ctx = network(t, { fills: "history" }, async ({startTime}) => {
    seen.push(startTime);
    return JSON.stringify(pages.get(startTime));
  });
  const view = await collect(ctx.scope, { ...ctx, settlement: "USDC" }, { save: true });
  assert.deepEqual(seen, [0, 12, 15, 20]);
  assert.equal(view.fills.length, 2);
  assert.equal(replay(view).cycles.knownNet, "98");
  assert.equal(view.coverage.fills.complete, false);
  assert.ok(view.gaps.includes("fills:stalled"));
  assert.equal(readWindow(ctx.scope, ctx).breaks.length, 0);
});

test("未知品种、倒序现货、错账户和坏合约不能被当成可跳过的现货", async t => {
  const ctx = network(t, { fills: "history" });
  for (const attrs of [{ coin: "@abc" }, { coin: "@142", time: 5 }, { coin: "@142", user: "bad" }, { sz: "-1" }]) {
    const rows = [fills[0], { ...fills[1], ...attrs }];
    const fetchText = t.mock.fn(async () => JSON.stringify(rows));
    const view = await collect(ctx.scope, { ...ctx, fetchText });
    assert.equal(fetchText.mock.callCount(), 1);
    assert.ok(view.gaps.includes("fills:page_gap"));
  }
});

test("获准后按完整合约名和代币索引解析结算单位，持久化后无需联网", async t => {
  const rows = ["BTC", "hyna:BTC", "other:BTC"].flatMap(coin => fills.map(f => ({ ...f, coin })));
  const replies = {
    userFills: rows,
    allPerpMetas: [{ universe: [{ name: "BTC" }], collateralToken: 0 },
      { universe: [{ name: "hyna:BTC" }], collateralToken: 235 }],
    spotMeta: { tokens: [{ index: 235, name: "USDE" }, { index: 0, name: "USDC" }] },
  };
  const requests = [];
  const ctx = network(t, { fills: "recent", metadata: true }, async body => {
    requests.push(body);
    return JSON.stringify(replies[body.type]);
  });
  await collect(ctx.scope, ctx, { save: true });
  const view = readWindow(ctx.scope, ctx);
  assert.deepEqual(requests.slice(1), [{ type: "allPerpMetas" }, { type: "spotMeta" }]);
  assert.deepEqual(view.fills.slice(0, 3).map(f => f.settlement), ["USDC", "USDE", null]);
  assert.equal(replay(view).cycles.defined, 1);
  assert.equal(replay(view).window.net, null);
});

test("无元数据许可或查询失败保留成交，不从费用币种推断结算", async t => {
  for (const metadata of [undefined, "true", true]) {
    const fetchText = t.mock.fn(async body => {
      if (body.type !== "userFills") throw new Error("offline");
      return JSON.stringify(fills);
    });
    const ctx = network(t, { fills: "recent", metadata }, fetchText);
    const view = await collect(ctx.scope, ctx);
    assert.equal(view.fills.length, 2);
    assert.equal(replay(view).window.net, null);
    assert.equal(fetchText.mock.callCount(), metadata === true ? 2 : 1);
    if (metadata === true) assert.ok(view.gaps.includes("fills:metadata_unavailable"));
  }
});

test("分页仅取一份元数据，明确币种冲突必须隔离，空页不外取币种", async t => {
  const replies = { allPerpMetas: [{ universe: [{ name: "BTC" }], collateralToken: 0 }],
    spotMeta: { tokens: [{ index: 0, name: "USDC" }] } };
  const calls = [];
  const ctx = network(t, { fills: "history", metadata: true }, async body => {
    calls.push(body.type);
    if (body.type === "userFillsByTime") return JSON.stringify(body.startTime ? [fills[1]] : fills);
    return JSON.stringify(replies[body.type]);
  });
  const view = await collect(ctx.scope, ctx);
  assert.deepEqual(calls, ["userFillsByTime", "allPerpMetas", "spotMeta", "userFillsByTime"]);
  assert.equal(replay(view).window.net, "98");
  assert.match(view.fills[0].evidence[0].unitEvidence.spotMeta, /^[0-9a-f]{64}$/);
  const conflict = await collect(ctx.scope, { ...ctx, settlement: "USDH" });
  assert.equal(conflict.fills.length, 0);
  assert.equal(conflict.coverage.fills.sources[0].rejected[0].reason, "settlement_conflict");
  const empty = t.mock.fn(async () => "[]");
  await collect(ctx.scope, { ...ctx, fetchText: empty });
  assert.equal(empty.mock.callCount(), 1);
});

test("单元素数组不是时间，不能推动本次或恢复后的游标", async t => {
  const seen = [];
  const ctx = network(t, { fills: "history" }, async ({ startTime }) => {
    seen.push(startTime);
    return JSON.stringify(startTime ? [] : [fills[0], { coin: "@142", time: [90] }]);
  });
  const first = await collect(ctx.scope, ctx, { save: true });
  await collect(ctx.scope, ctx);
  assert.deepEqual(seen, [0, 0]);
  assert.ok(first.gaps.includes("fills:page_gap"));
  const bad = first.coverage.fills.sources[0].rejected[0];
  assert.deepEqual([bad.reason, bad.time], ["invalid_time", null]);
  for (const time of [[10], null, true, "1.5", "9007199254740992"]) {
    assert.equal(prepare([{ ...fills[0], time }]).rejected[0].reason, "invalid_time");
  }
  for (const time of [10, "10"]) assert.equal(prepare([{ ...fills[0], time }]).records[0].value.time, 10);
});

test("结算依据不因来源优先级丢失，手续费单位单独核对", t => {
  const ctx = sandbox(t);
  const rows = fills.map(row => ({ ...row, settlement: "USDC" }));
  const units = { markets: new Map([["BTC", "USDC"]]) };
  for (const opts of [{ settlement: "USDH" }, { settlement: "USDH", units }, { feeToken: "USDH" }]) {
    const batch = prepare(rows, opts);
    const result = replay(readWindow(scope, ctx, { extra: [batch] }));
    assert.equal(result.window.net, null);
    assert.equal(result.cycles.defined, 0);
    assert.equal(batch.rejected[0].reason, opts.feeToken ? "fee_token_conflict" : "settlement_conflict");
  }
  const consistent = prepare(rows, { units, feeToken: "USDC" });
  assert.equal(replay(readWindow(scope, ctx, { extra: [consistent] })).window.net, "98");
  const different = prepare(fills, { settlement: "USDH" });
  assert.equal(different.records.length, 2);
  assert.equal(replay(readWindow(scope, ctx, { extra: [different] })).window.net, null);
});

import { syncChecks } from "./store.mjs";
import * as notes from "./index.mjs";

function noteStore(t) {
  const ctx={...writable(t),accountId:"main",now:()=>150, noteAccess:()=>true};
  const {ref}=saveBatch(prepare(),"initial",ctx);
  syncChecks({...ctx,scope:{...scope,markets:"allPerps"}},["fills"]);
  const db=new DatabaseSync(join(ctx.root,"data/trading.sqlite"),{readOnly:true});
  t.after(()=>db.close());
  const snapshot=()=>({
    schema:db.prepare("PRAGMA user_version").get(),
    rows:["batches","receipts","sync_checks"].map(table=>db.prepare("SELECT * FROM "+table).all()),
    replay:replay(readWindow(scope,ctx)),
  });
  const binding={market,direction:"long",actionKeys:['["close","2"]'],refs:[ref]};
  const input={...binding,operationId:"first",kind:"motive",content:"保护利润"};
  return {ctx,db,snapshot,input,binding};
}

test("TN10 旧库首次备注不改交易事实",t=>{
  const {ctx,db,snapshot,input}=noteStore(t);
  const before=snapshot();
  assert.equal(before.rows.length,3);
  assert.equal(notes.saveNote(ctx,input).phase,"committed");
  assert.equal(db.prepare("SELECT COUNT(*) n FROM trade_notes").get().n,1);
  assert.deepEqual(snapshot(),before);
});

test("TN14 只读旧库及同地址外部读取隔离",t=>{
  const {ctx,db,input,binding}=noteStore(t);
  const view=readWindow(scope,ctx);
  assert.deepEqual(notes.getNotes(ctx,binding).value,[]);
  assert.equal(db.prepare("SELECT name FROM sqlite_master WHERE name='trade_notes'").get(),undefined);
  assert.equal(notes.saveNote(ctx,input).phase,"committed");
  const external={...ctx,noteAccess:undefined,includeNotes:true};
  assert.equal(notes.getNotes(external,binding).reason,"restricted");
  assert.deepEqual(readWindow(scope,external),view);
});

test("TN13 回滚、丢失回执及同操作恢复",t=>{
  const {ctx,input,db}=noteStore(t);
  const {noteId}=notes.saveNote(ctx,input);
  const change={...input,noteId,previous:1,operationId:"second",content:"修正"};
  let checks=0;
  assert.equal(notes.updateNote({...ctx,noteAccess:()=>++checks===1},change).reason,"restricted");
  const count=()=>db.prepare("SELECT COUNT(*) n FROM trade_notes").get().n;
  assert.equal(count(),1);
  const exec=DatabaseSync.prototype.exec;
  let lost=true;
  t.mock.method(DatabaseSync.prototype,"exec",function(sql){
    const result=exec.call(this,sql);
    if (lost && sql==="COMMIT") { lost=false; throw Error("lost"); }
    return result;
  });
  assert.deepEqual(notes.updateNote(ctx,change),{phase:"unknown",operationId:"second"});
  assert.deepEqual(notes.updateNote(ctx,change),{phase:"committed",noteId,revision:2});
  assert.equal(notes.updateNote(ctx,{...change,content:"另一原因"}).reason,"operation_conflict");
  assert.equal(count(),2);
});

test("备注绑定必须来自同一已落库周期",t=>{
  const {ctx,input,db}=noteStore(t);
  saveBatch(prepare(fills.map(row=>({...row,time:row.time+30,tid:String(Number(row.tid)+2)}))),"more",ctx);
  for (const actionKeys of [['["close","never-existed"]'],['["open","1"]','["close","4"]'],['["open","2"]']]) {
    assert.equal(notes.saveNote(ctx,{...input,actionKeys}).phase,"pending");
  }
  assert.equal(db.prepare("SELECT name FROM sqlite_master WHERE name='trade_notes'").get(),undefined);
});
