import { fetchResearchText } from "../hyperliquid/index.mjs";
import { authorize, checkOwner, digest, parseOriginal, prepareBatch, requireValue } from "./records.mjs";
import { readWindow, saveBatch } from "./store.mjs";

export { readWindow, saveBatch, prepareBatch };
const PAGE_CAP = 2000;
const MAX_PAGES = 32;
const OVERLAP_MS = 24 * 60 * 60 * 1000;

function requestFor(scope, kind, mode, startTime) {
  const user = scope.account.address;
  requireValue(scope.account.network === "mainnet" && scope.markets === "allPerps", "network_scope");
  if (kind === "fills" && mode === "recent") return { type: "userFills", user };
  if (mode === "history" && ["fills", "funding"].includes(kind)) {
    return { type: kind === "fills" ? "userFillsByTime" : "userFunding", user, startTime, endTime: scope.T - 1 };
  }
  if (mode === "snapshot" && ["positions", "equity"].includes(kind)) return { type: "clearinghouseState", user };
  throw new Error("network_scope");
}

function snapshotRows(raw, kind, time, account) {
  const payload = parseOriginal(raw);
  checkOwner(payload, account);
  checkOwner(payload.summary, account);
  if (kind === "positions") return payload.assetPositions.map(item => ({ ...item.position, time }));
  return [{ accountValue: payload.marginSummary.accountValue, time }];
}

// 同一接口重叠页按原始事件及其在同组中的出现次序定位，不跨来源猜测。
function fundingRefs(rows) {
  const counts = new Map();
  return rows.map(row => {
    const hash = digest(row);
    const ordinal = counts.get(hash) ?? 0;
    counts.set(hash, ordinal + 1);
    return "userFunding/" + hash + "/" + ordinal;
  });
}

// 按交易所代币索引和含 dex 的合约全名关联，手续费币种不代表结算币种。
async function marketUnits(fetchText) {
  const perps = await fetchText({ type: "allPerpMetas" });
  const spot = await fetchText({ type: "spotMeta" });
  const tokens = new Map(), markets = new Map();
  for (const { index, name } of parseOriginal(spot).tokens) {
    requireValue(typeof index === "string" && /^\d+$/.test(index) && !tokens.has(index), "invalid_metadata");
    tokens.set(index, name);
  }
  for (const { universe, collateralToken } of parseOriginal(perps)) {
    const unit = tokens.get(collateralToken);
    for (const { name } of universe) {
      requireValue(typeof name === "string" && !markets.has(name), "invalid_metadata");
      markets.set(name, typeof unit === "string" && /^[A-Za-z0-9._-]+$/.test(unit) ? unit : null);
    }
  }
  return { markets, evidence: { allPerpMetas: digest(perps), spotMeta: digest(spot) } };
}

// 仅用归一化结果按原始行号还原页边界。已核验的现货保留时间，其余拒收项阻断续页。
function pageBoundary(batch, cursor) {
  const times = [];
  for (const row of batch.records) times[row.index] = row.value.time;
  for (const row of batch.rejected) {
    if (row.reason !== "outside_market" || row.time == null) return null;
    times[row.index] = row.time;
  }
  let next = cursor;
  for (const time of times) {
    if (time < next) return null;
    next = time;
  }
  return next;
}

// 只接受本次显式允许的完整响应类型。近期、快照和未经证实的分页均不证明全史覆盖。
export async function collect(input, ctx, { save = false, extra: initial = [], canContinue = () => true } = {}) {
  const scope = authorize(input, ctx, "read");
  const savedKeys = save && ctx.network?.incremental === true
    ? new Map(scope.kinds.map(kind => [kind, new Set()])) : undefined;
  const local = readWindow(scope, ctx, { extra: initial, savedKeys });
  const extra = [...initial], gaps = [], writes = [];
  if (save) authorize(scope, ctx, "save");
  if (!ctx.network) return { ...local, writes };
  authorize(scope, ctx, "network");
  // 等待响应期间授权可能失效。停止后只交还此前已提交的回执。
  const stopped = { phase: "blocked", reason: "restricted", writes };
  const fetchText = body => {
    requireValue(canContinue(), "restricted");
    return (ctx.fetchText ?? fetchResearchText)(body);
  };
  let snapshot;
  for (const kind of scope.kinds) {
    let units;
    const mode = ctx.network[kind];
    const { sources, complete } = local.coverage[kind];
    if (complete || !mode) continue;
    // 手动同步跨截止时间续取。普通研究仍只恢复完全相同的查询窗口。
    const incremental = ctx.network.incremental === true && mode === "history" && save;
    const backfill = incremental && ctx.network.from > 0;
    const windowKey = backfill ? ["from",ctx.network.from] : incremental ? "sync" : scope.T;
    const stream = digest([scope.account, scope.markets, scope.start, windowKey, kind, mode]);
    const previous = sources.filter(s => s.cursor?.stream === stream && s.T <= scope.T)
      .sort((a,b) => b.cursor.next - a.cursor.next || b.observedAt - a.observedAt)[0]?.cursor;
    let cursor = Math.max(scope.start, previous?.next ?? scope.start);
    const known = incremental ? savedKeys.get(kind) : null;
    if (incremental) {
      const from = ctx.network.from ?? cursor - OVERLAP_MS;
      cursor = Math.max(scope.start, from);
    }
    try {
      for (let page = 0; page < MAX_PAGES; page++) {
        const body = requestFor(scope, kind, mode, cursor);
        if (mode === "snapshot") snapshot ??= await fetchText(body);
        const response = mode === "snapshot" ? snapshot : await fetchText(body);
        if (!canContinue()) return stopped;
        const snapshotTime = mode === "snapshot" ? ctx.now?.() ?? Date.now() : null;
        const raw = mode === "snapshot" ? JSON.stringify(snapshotRows(response, kind, snapshotTime, scope.account)) : response;
        const rows = parseOriginal(raw);
        requireValue(Array.isArray(rows), "invalid_response");
        if (kind === "fills" && rows.length && page === 0 && ctx.network.metadata === true) {
          try { units = await marketUnits(fetchText); }
          catch {
            gaps.push("fills:metadata_unavailable");
            if (incremental) break;
          }
        }
        const observedAt = snapshotTime ?? ctx.now?.() ?? Date.now();
        const batch = prepareBatch(scope, kind, raw, { observedAt, source: body.type, settlement: ctx.settlement, units,
          eventRefs: kind === "funding" ? fundingRefs(rows) : undefined });
        const history = mode === "history";
        const next = history ? pageBoundary(batch, cursor) : cursor;
        const blocked = next === null;
        const more = !blocked && next > cursor;
        batch.cursor = { stream, next: more ? next : cursor };
        if (!canContinue()) return stopped;
        if (incremental) {
          if (blocked) { gaps.push(kind + ":page_gap"); break; }
        }
        // 回查整页时按归一化事件去重，包含同毫秒资金费的出现序号。
        const keys = known && batch.records.map(r => digest([r.value, r.eventRef]));
        const unchanged = known && keys.every(k => known.has(k));
        if (save && !unchanged) {
          const result = saveBatch(batch, digest(batch), ctx);
          writes.push(result);
          requireValue(result.phase === "committed", "receipt_unknown");
          if (known) for (const key of keys) known.add(key);
        } else if (!save) extra.push(batch);
        if (!more) {
          if (mode === "recent") gaps.push(kind + (rows.length >= PAGE_CAP ? ":truncated" : ":recent"));
          const stalled = rows.length && (!incremental || rows.length >= PAGE_CAP);
          if (history) gaps.push(kind + (blocked ? ":page_gap" : stalled ? ":stalled" : ":end_unverified"));
          break;
        }
        cursor = next;
        if (page + 1 === MAX_PAGES) gaps.push(kind + ":page_limit");
      }
    } catch (err) {
      if (!canContinue()) return stopped;
      const allowed = ["network_scope", "page_gap", "receipt_unknown", "invalid_batch", "wrong_account", "restricted"];
      gaps.push(kind + ":" + (allowed.includes(err.message) ? err.message : "fetch_or_storage_failed"));
    }
  }
  if (!canContinue()) return stopped;
  const view = readWindow(scope, ctx, { extra });
  return { ...view, gaps: [...view.gaps, ...gaps], writes };
}
export { saveNote, updateNote, getNotes } from "./notes.mjs";
