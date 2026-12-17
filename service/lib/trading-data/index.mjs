import { fetchResearchText } from "../hyperliquid/index.mjs";
import { authorize, checkOwner, digest, parseOriginal, prepareBatch, requireValue } from "./records.mjs";
import { readWindow, saveBatch } from "./store.mjs";

export { readWindow, saveBatch, prepareBatch };
const PAGE_CAP = 2000;
const MAX_PAGES = 32;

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

// 只接受本次显式允许的完整响应类型。近期、快照和未经证实的分页均不证明全史覆盖。
export async function collect(input, ctx, { save = false, extra: initial = [] } = {}) {
  const scope = authorize(input, ctx, "read");
  const local = readWindow(scope, ctx, { extra: initial });
  const extra = [...initial], gaps = [], writes = [];
  if (save) authorize(scope, ctx, "save");
  if (!ctx.network) return { ...local, writes };
  authorize(scope, ctx, "network");
  const fetchText = ctx.fetchText ?? fetchResearchText;
  let snapshot;
  for (const kind of scope.kinds) {
    const mode = ctx.network[kind];
    const { sources, complete } = local.coverage[kind];
    if (complete || !mode) continue;
    const stream = digest([scope.account, scope.markets, scope.start, scope.T, kind, mode]);
    let cursor = Math.max(scope.start, ...sources.filter(s => s.cursor?.stream === stream).map(s => s.cursor.next));
    try {
      for (let page = 0; page < MAX_PAGES; page++) {
        const body = requestFor(scope, kind, mode, cursor);
        if (mode === "snapshot") snapshot ??= await fetchText(body);
        const response = mode === "snapshot" ? snapshot : await fetchText(body);
        const observedAt = ctx.now?.() ?? Date.now();
        const raw = mode === "snapshot" ? JSON.stringify(snapshotRows(response, kind, observedAt, scope.account)) : response;
        const rows = parseOriginal(raw);
        requireValue(Array.isArray(rows), "invalid_response");
        const batch = prepareBatch(scope, kind, raw, { observedAt, source: body.type, settlement: ctx.settlement,
          eventRefs: kind === "funding" ? fundingRefs(rows) : undefined });
        const times = batch.records.map(r => r.value.time);
        const next = Math.max(cursor, ...times);
        const history = mode === "history";
        const blocked = batch.rejected.length || times.some((v, i) => v < cursor || (i && v < times[i - 1]));
        const more = history && rows.length && !blocked && next > cursor;
        batch.cursor = { stream, next: more ? next : cursor };
        if (save) {
          const result = saveBatch(batch, digest(batch), ctx);
          writes.push(result);
          requireValue(result.phase === "committed", "receipt_unknown");
        } else extra.push(batch);
        if (!more) {
          if (mode === "recent") gaps.push(kind + (rows.length >= PAGE_CAP ? ":truncated" : ":recent"));
          if (history) gaps.push(kind + (blocked ? ":page_gap" : rows.length ? ":stalled" : ":end_unverified"));
          break;
        }
        cursor = next;
        if (page + 1 === MAX_PAGES) gaps.push(kind + ":page_limit");
      }
    } catch (err) {
      const allowed = ["network_scope", "page_gap", "receipt_unknown", "invalid_batch", "wrong_account", "restricted"];
      gaps.push(kind + ":" + (allowed.includes(err.message) ? err.message : "fetch_or_storage_failed"));
    }
  }
  const view = readWindow(scope, ctx, { extra });
  return { ...view, gaps: [...view.gaps, ...gaps], writes };
}
