import { collect, prepareBatch, readWindow, saveBatch } from "../../service/lib/trading-data/index.mjs";
import { authorize, digest, requireValue } from "../../service/lib/trading-data/records.mjs";
import { replay } from "../../service/lib/trading/replay.mjs";

export function route({ dossier, address, trades, compare }) {
  if (compare && (address || trades)) return "research-agent";
  if (dossier) return "research-account";
  return address || trades ? "research-trader" : "research-account";
}

// 调用者只传已获许可的原始文本。材料不能决定是否入库或发出请求。
export async function research(input, ctx, { sources = [], save = false } = {}) {
  const scope = authorize(input, ctx, "read");
  const extra = sources.map(({ kind, raw, meta }) => prepareBatch(scope, kind, raw, meta));
  const writes = [];
  if (save) {
    authorize(scope, ctx, "save");
    for (const batch of extra) {
      const receipt = saveBatch(batch, digest(batch), ctx);
      writes.push(receipt);
      if (receipt.phase !== "committed") return { phase: "unknown", writes };
    }
  }
  const local = readWindow(scope, ctx, { extra: save ? [] : extra });
  let view = local;
  if (ctx.network && scope.kinds.some(k => !local.coverage[k].complete && ctx.network[k])) {
    const network = Object.fromEntries(scope.kinds.filter(k => !local.coverage[k].complete).map(k => [k, ctx.network[k]]));
    view = await collect(scope, { ...ctx, network }, { save, extra: save ? [] : extra });
    writes.push(...view.writes);
  }
  if (!view.fills.length && !view.positions.length && !view.equity.length && !view.funding.length) {
    return { phase: "blocked", gaps: view.gaps, writes, coverage: view.coverage };
  }
  return { phase: "preview", result: replay(view), writes };
}

export function casesFor(result) {
  return result.markets.flatMap(m => m.cycles.map(c => ({
    ...c, market: m.market, actions: m.actions.filter(a => a.time >= c.start && a.time <= c.end &&
      c.refs.some(r => r.evidence.some(e => a.evidence.some(v => e.batch === v.batch && e.row === v.row)))),
  })));
}

// 研究库为 UTC 微秒。毫秒事件与微秒端点比较时保留尾数。
function micros(value) {
  const match = typeof value === "string" && value.match(/(?:\.(\d{1,6}))?Z$/);
  const ms = Date.parse(value);
  requireValue(match && Number.isSafeInteger(ms), "invalid_time");
  return BigInt(ms) * 1000n + BigInt((match[1] ?? "").padEnd(6, "0").slice(3));
}

export function compareStatements(link, event, statements, asOf) {
  requireValue(link.status === "confirmed" && !link.shared && !link.superseded &&
    link.account.address === event.address && link.account.network === event.network, "identity_mismatch");
  requireValue(Number.isSafeInteger(event.time) && Number.isSafeInteger(asOf), "invalid_time");
  const at = BigInt(event.time) * 1000n;
  if (!(micros(link.validFrom) <= at && (link.validUntil == null || at < micros(link.validUntil))
    && micros(link.confirmedAt) < BigInt(asOf) * 1000n && event.time < asOf)) return [];
  return statements.filter(s => s.sourceId === link.sourceId && s.verified === true
    && Number.isSafeInteger(s.observedAt) && s.observedAt >= 0 && s.observedAt < asOf
    && (s.published == null || s.published < asOf)).map(s => ({
    id: s.id, timing: !Number.isSafeInteger(s.published) || s.published === event.time ? "uncertain"
      : s.published < event.time ? "before" : "after",
  }));
}
