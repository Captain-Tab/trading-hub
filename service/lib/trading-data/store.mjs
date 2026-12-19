import { chmodSync, existsSync, lstatSync, mkdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { createRequire } from "node:module";
import { accountKey, authorize, digest, includesMarket, marketKey, permitted, requireValue } from "./records.mjs";

const SCHEMA_VERSION = 1;

export function safePath(root, parts, write = false) {
  let path = resolve(root);
  requireValue(lstatSync(path).isDirectory(), "restricted");
  for (const [i, part] of parts.entries()) {
    requireValue(typeof part === "string" && /^[\w.-]+$/.test(part) && ![".", ".."].includes(part), "restricted");
    path = join(path, part);
    const info = lstatSync(path, { throwIfNoEntry: false });
    if (i === parts.length - 1) requireValue(!info || (info.isFile() && info.nlink === 1), "restricted");
    else if (info) requireValue(info.isDirectory(), "restricted");
    else if (write) mkdirSync(path, { mode: 0o700 });
  }
  return path;
}

function database(root, write, run) {
  const file = safePath(root, ["data", "trading.sqlite"], write);
  const fresh = !existsSync(file);
  if (fresh && !write) return run(null);
  for (const suffix of ["-journal", "-shm", "-wal"]) safePath(root, ["data", "trading.sqlite" + suffix]);
  const { DatabaseSync } = createRequire(import.meta.url)("node:sqlite");
  const db = new DatabaseSync(file, { readOnly: !write });
  try {
    if (fresh) chmodSync(file, 0o600);
    db.exec(write ? "BEGIN IMMEDIATE" : "BEGIN");
    if (fresh) db.exec(`CREATE TABLE batches(
      ref TEXT PRIMARY KEY, account TEXT NOT NULL,
      kind TEXT NOT NULL, observed INTEGER NOT NULL, payload TEXT NOT NULL);
      CREATE TABLE receipts(operation TEXT PRIMARY KEY, ref TEXT NOT NULL REFERENCES batches(ref));
      CREATE INDEX by_window ON batches(account,kind,observed);
      PRAGMA user_version=1;`);
    requireValue(db.prepare("PRAGMA user_version").get().user_version === SCHEMA_VERSION, "unsupported_schema");
    const result = run(db);
    db.exec("COMMIT");
    return result;
  } finally { db.close(); }
}

export function saveBatch(batch, operation, ctx) {
  const scope = authorize(batch.scope, ctx, "save");
  requireValue(typeof operation === "string" && operation.length && scope.kinds.includes(batch.kind), "invalid_operation");
  requireValue(!batch.auxiliary || ctx.grants.includes("auxiliary"), "restricted");
  const payload = JSON.stringify(batch);
  const ref = digest(payload);
  requireValue(permitted(ctx, ref, batch.source), "restricted");
  let staged = false;
  try {
    return database(ctx.root, true, db => {
      const old = db.prepare("SELECT ref FROM receipts WHERE operation=?").get(operation);
      requireValue(!old || old.ref === ref, "operation_conflict");
      if (!old) {
        // 一个不可变批次同时携带记录、证据和分页位置，避免游标与明细分开提交。
        db.prepare("INSERT INTO batches VALUES(?,?,?,?,?) ON CONFLICT(ref) DO NOTHING")
          .run(ref, accountKey(scope.account), batch.kind, batch.observedAt, payload);
        db.prepare("INSERT INTO receipts VALUES(?,?)").run(operation, ref);
        staged = true;
      }
      return { phase: "committed", ref, digest: batch.digest };
    });
  } catch (err) {
    if (staged) return { phase: "unknown", operationId: operation };
    throw err;
  }
}

function coversWindow(sources, scope) {
  const ranges = sources.filter(s => s.complete).sort((a, b) => a.start - b.start);
  const markets = scope.markets === "allPerps" ? [null] : scope.markets;
  return markets.every(market => {
    let end = scope.start;
    for (const range of ranges) {
      if (range.start > end) break;
      if (range.markets === "allPerps" || (market && includesMarket(range.markets, market))) {
        end = Math.max(end, range.T);
      }
      if (end >= scope.T) return true;
    }
    return false;
  });
}

function identity(kind, row, evidence) {
  const id = kind === "fills" ? row.tid : row.eventId;
  const sourceKey = evidence.eventRef ? ["event", evidence.eventRef] : [evidence.digest, evidence.row];
  return JSON.stringify([kind, row.market ? marketKey(row.market) : row.dex, id ?? sourceKey]);
}

// 对照共同可见的业务字段。推导标志保留在各自的证据里，不作为成交内容冲突。
function reconcile(entry, value) {
  const merged = { ...entry.value };
  for (const [field, next] of Object.entries(value)) {
    if (field === "market" || field === "derived" || next == null) continue;
    if (merged[field] != null && merged[field] !== next) entry.conflict = true;
    else merged[field] = next;
  }
  if (entry.kind === "fills") {
    const direct = [entry.value, value].some(row => row.startPosition != null && !row.derived.includes("startPosition"));
    merged.derived = !direct && merged.startPosition != null ? ["startPosition"] : [];
  }
  entry.value = merged;
}

function mergeBatch(entries, batch, ref, scope) {
  const { kind, observedAt, source, ordered, records } = batch;
  for (const { index, value, eventRef } of records) {
    if (value.market ? !includesMarket(scope.markets, value.market) : scope.markets !== "allPerps") continue;
    const evidence = { batch: ref, source, observedAt, digest: batch.digest, row: index, ordered, eventRef };
    if (batch.unitEvidence) evidence.unitEvidence = batch.unitEvidence;
    if (value.derived?.length) evidence.derived = value.derived;
    const key = identity(kind, value, evidence);
    const entry = entries.get(key);
    if (entry) {
      entry.evidence.push(evidence);
      entry.times.add(value.time);
      reconcile(entry, value);
    } else entries.set(key, { kind, value, times: new Set([value.time]), evidence: [evidence] });
  }
}

function inWindow(time, scope) {
  return scope.start <= time && time < scope.T;
}

function includeSource(out, batch, ref) {
  const { scope } = out;
  const { kind, observedAt, source, cursor, complete } = batch;
  const { start, T, markets } = batch.scope;
  const rejected = batch.rejected.filter(r => !["wrong_account", "outside_window", "outside_market"].includes(r.reason)
    && (r.time == null || inWindow(r.time, scope)) && (!r.market || includesMarket(scope.markets, r.market)));
  out.coverage[kind].sources.push({ ref, source, observedAt, cursor, rejected, start, T, markets, complete });
  if (kind === "fills") {
    for (const row of rejected) {
      out.breaks.push({ market: row.market, start: row.time ?? start, T: row.time == null ? T : row.time + 1 });
    }
  }
}

function projectEntries(out, entries, included) {
  const byTime = new Map();
  for (const entry of entries.values()) {
    const { kind, value, evidence, times } = entry;
    const visible = [...times].filter(time => inWindow(time, out.scope));
    if (!visible.length) continue;
    for (const e of evidence) included.add(e.batch);
    evidence.sort((a, b) => a.batch.localeCompare(b.batch));
    if (entry.conflict) {
      out.disputed.push({ kind, evidence, reason: "conflict" });
      if (kind === "fills") for (const start of visible) out.breaks.push({ market: value.market, start, T: start + 1 });
      continue;
    }
    const key = JSON.stringify([kind, value.time, value.market, value.dex]);
    const group = byTime.get(key) ?? [];
    group.push(entry);
    byTime.set(key, group);
  }
  for (const group of byTime.values()) {
    // 同一时间同一合约的匿名资金费，只有同页共现才能证明是不同事件。
    const changedFunding = group.length > 1 && group.every(e => e.kind === "funding" &&
      e.value.eventId == null && e.evidence.some(v => v.eventRef?.startsWith("userFunding/"))) &&
      !group[0].evidence.some(v => group.every(e => e.evidence.some(w => w.batch === v.batch)));
    const ambiguous = changedFunding || group.length > 1 && group.some(e => e.value.tid == null && e.value.eventId == null && !e.evidence[0].eventRef)
      && new Set(group.map(e => e.evidence[0].digest)).size > 1;
    for (const { kind, value, evidence } of group) {
      if (ambiguous) {
        out.disputed.push({ kind, evidence, reason: "uncertain_overlap" });
        if (kind === "fills") out.breaks.push({ market: value.market, start: value.time, T: value.time + 1 });
      } else out[kind].push({ ...value, evidence });
    }
  }
}

export function readWindow(input, ctx, options) {
  return windowFromStore(input,ctx,options);
}

function windowFromStore(input, ctx, { refs, extra = [], savedKeys } = {}, transaction) {
  const scope = authorize(input, ctx, "read");
  requireValue(!refs || !extra.length, "frozen_input");
  const coverage = Object.fromEntries(scope.kinds.map(k => [k, { complete: false, sources: [] }]));
  const out = { scope, coverage, refs: [], gaps: [], fills: [], funding: [], equity: [], positions: [], disputed: [], breaks: [] };
  const entries = new Map(), batches = new Map(), included = new Set();
  const selected = new Set(refs);
  const add = (batch, ref) => {
    if (batches.has(ref)) return;
    requireValue(accountKey(batch.scope.account) === accountKey(scope.account) && scope.kinds.includes(batch.kind)
      && batch.observedAt < scope.asOf, "scope_mismatch");
    if (!permitted(ctx, ref, batch.source)) {
      out.gaps.push("restricted");
      return;
    }
    batches.set(ref, batch);
    const markets = batch.scope.markets;
    const matches = scope.markets === "allPerps" || scope.markets.some(m => includesMarket(markets, m));
    if (!matches) return;
    if (batch.scope.T > scope.start && batch.scope.start < scope.T) included.add(ref);
    // 争议行不能参与收益计算，但同一原件再次到达时仍须去重。
    const known = savedKeys?.get(batch.kind);
    if (known) for (const { value, eventRef } of batch.records) {
      if (inWindow(value.time, scope) && (!value.market || includesMarket(scope.markets, value.market))) {
        known.add(digest([value, eventRef]));
      }
    }
    mergeBatch(entries, batch, ref, scope);
  };
  const loadBatches = db => {
    if (!db) return;
    for (const kind of scope.kinds) {
      const query = db.prepare("SELECT ref,payload FROM batches WHERE account=? AND kind=? AND observed<? ORDER BY observed,ref");
      for (const row of query.iterate(accountKey(scope.account), kind, scope.asOf)) {
        if (refs && !selected.has(row.ref)) continue;
        requireValue(digest(row.payload) === row.ref, "digest_mismatch");
        add(JSON.parse(row.payload), row.ref);
      }
    }
  };
  if (!refs || refs.length) {
    if (transaction) loadBatches(transaction);
    else database(ctx.root, false, loadBatches);
  }
  if (refs) requireValue(selected.size === batches.size, "unavailable_evidence");
  for (const batch of extra) add(batch, digest(batch));
  // 先在同一可见快照内判冲突，再投影事件窗口，避免时间修订恰好跨越截止线。
  projectEntries(out, entries, included);
  out.refs = [...included].sort();
  for (const ref of out.refs) includeSource(out, batches.get(ref), ref);
  for (const kind of scope.kinds) {
    const status = coverage[kind];
    status.complete = coversWindow(status.sources, scope) && !out.disputed.some(d => d.kind === kind)
      && !status.sources.some(s => s.rejected.length);
    out[kind].sort((a, b) => a.time - b.time || a.evidence[0].batch.localeCompare(b.evidence[0].batch)
      || a.evidence[0].row - b.evidence[0].row);
    if (!status.complete) out.gaps.push(kind + ":incomplete");
  }
  return out;
}

// 空页也记录查询截止时间，不能把它当作完整覆盖证明或分页进度。
export function syncChecks(ctx, completed = [], {current=false} = {}) {
  const scope = authorize(ctx.scope, ctx, completed.length ? "save" : "read");
  const account = accountKey(scope.account);
  return database(ctx.root, completed.length > 0, db => {
    if (!db) return {};
    // 当前持仓不能借用截止点之后才到达的同步结果。
    if (current && db.prepare("SELECT 1 FROM batches WHERE account=? AND kind='fills' AND observed>=? LIMIT 1")
      .get(account,scope.asOf)) return {};
    if (completed.length) {
      db.exec("CREATE TABLE IF NOT EXISTS sync_checks(account TEXT,kind TEXT,until INTEGER,PRIMARY KEY(account,kind))");
      const put = db.prepare(`INSERT INTO sync_checks VALUES(?,?,?) ON CONFLICT(account,kind)
        DO UPDATE SET until=max(until,excluded.until)`);
      for (const kind of completed) {
        requireValue(scope.kinds.includes(kind) && scope.markets === "allPerps" && scope.start === 0);
        put.run(account,kind,scope.T);
      }
    } else if (!db.prepare("SELECT 1 FROM sqlite_master WHERE name='sync_checks'").get()) return {};
    const rows = db.prepare("SELECT kind,until FROM sync_checks WHERE account=?").all(account);
    return Object.fromEntries(rows.filter(r => scope.kinds.includes(r.kind)).map(r => [r.kind,r.until]));
  });
}

// 复用旧库事务，纯读取绝不初始化备注表。
export function noteTransaction(root,write,run) {
  return database(root,write,db=>{
    if (write) db.exec(`CREATE TABLE IF NOT EXISTS trade_notes(
      account TEXT NOT NULL, note_id TEXT NOT NULL, revision INTEGER NOT NULL,
      operation TEXT NOT NULL, request_hash TEXT NOT NULL, recorded_at INTEGER NOT NULL,
      binding TEXT NOT NULL, payload TEXT NOT NULL,
      PRIMARY KEY(account,note_id,revision), UNIQUE(account,operation))`);
    else if (!db?.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='trade_notes'").get()) return run(null);
    return run(db,ctx=>windowFromStore(ctx.scope,ctx,{},db));
  });
}
