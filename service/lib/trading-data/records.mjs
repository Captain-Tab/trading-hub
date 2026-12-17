import { createHash } from "node:crypto";
import Decimal from "decimal.js";
import { isAddress } from "../../tool/format.mjs";

export const digest = value => createHash("sha256").update(typeof value === "string" ? value : JSON.stringify(value)).digest("hex");
export const marketKey = m => JSON.stringify([m.kind, m.dex, m.coin]);
export function normalizeAccount({ exchange, network, address, uid }) {
  requireValue(["mainnet", "testnet"].includes(network), "invalid_account");
  if (exchange === "hyperliquid") {
    requireValue(isAddress(address) && uid === undefined, "invalid_account");
    return { exchange, network, address: address.toLowerCase() };
  }
  requireValue(["okx", "binance"].includes(exchange) && address === undefined &&
    typeof uid === "string" && /^[1-9]\d*$/.test(uid), "invalid_account");
  return { exchange, network, uid };
}

export function accountKey(input) {
  const account = normalizeAccount(input);
  return [account.exchange, account.network, account.address ?? account.uid].join("-");
}
export const includesMarket = (markets, m) => markets === "allPerps" || markets.some(item => marketKey(item) === marketKey(m));
const kinds = ["fills", "funding", "positions", "equity"];
const Amount = Decimal.clone({ precision: 100 });

export function requireValue(ok, reason = "invalid_input") {
  if (!ok) throw new Error(reason);
}

function validateMarket(m) {
  requireValue(m.kind === "perp" && typeof m.dex === "string" && /^[a-zA-Z0-9_-]*$/.test(m.dex)
    && typeof m.coin === "string" && /^[a-zA-Z0-9_.-]+$/.test(m.coin), "unknown_market");
  return { kind: "perp", dex: m.dex, coin: m.coin };
}

export function normalizeScope({ account, markets, start, T, asOf, kinds: selected }) {
  // 身份登记不代表已有对应交易所的原件解析和回放能力。
  requireValue(account?.exchange === "hyperliquid", "unsupported_exchange");
  const owner = normalizeAccount(account);
  requireValue([start, T, asOf].every(Number.isSafeInteger) && start >= 0 && start < T && asOf > 0, "invalid_window");
  requireValue(Array.isArray(selected) && selected.length && selected.every(k => kinds.includes(k)));
  requireValue(markets === "allPerps" || (Array.isArray(markets) && markets.length));
  return { account: owner,
    markets: markets === "allPerps" ? markets : markets.map(validateMarket), start, T, asOf, kinds: [...new Set(selected)] };
}

export function authorize(input, ctx, grant) {
  const scope = normalizeScope(input);
  requireValue(Array.isArray(ctx.grants) && ctx.grants.every(g => typeof g === "string") && ctx.grants.includes(grant)
    && digest(scope) === digest(normalizeScope(ctx.scope)), "restricted");
  return scope;
}

export function permitted(ctx, ref, source) {
  return ctx.permitted === undefined || (typeof ctx.permitted === "function" && ctx.permitted(ref, source) === true);
}

export function checkOwner(record, account) {
  if (record == null) return;
  for (const field of ["network", "exchange"]) {
    requireValue(record[field] == null || record[field] === account[field], "wrong_account");
    requireValue(record.account?.[field] == null || record.account[field] === account[field], "wrong_account");
  }
  if (record.account != null) {
    requireValue(record.account.exchange === account.exchange && record.account.network === account.network
      && isAddress(record.account.address), "wrong_account");
  }
  for (const address of [record.user, record.address, record.account?.address]) {
    requireValue(address == null || (isAddress(address) && address.toLowerCase() === account.address), "wrong_account");
  }
}

export function parseOriginal(raw) {
  requireValue(typeof raw === "string", "raw_text_required");
  return JSON.parse(raw, (key, value, token) => {
    if (typeof value !== "number") return value;
    requireValue(token?.source, "lossless_json_required");
    return token.source;
  });
}

function id(value) {
  if (value == null) return null;
  requireValue(typeof value === "string" && /^\d+$/.test(value), "invalid_id");
  return value;
}

function amount(value, positive = false) {
  if (value == null && !positive) return null;
  requireValue(typeof value === "string" && /^-?\d{1,32}(?:\.\d{1,32})?(?:[eE][+-]?\d{1,2})?$/.test(value), "invalid_amount");
  const x = new Amount(value);
  requireValue(x.e >= -32 && x.e < 32 && x.dp() <= 32 && (!positive || x.gt(0)), "invalid_amount");
  return x.toFixed();
}

function marketOf(record, fallback) {
  const coin = record.coin ?? record.delta?.coin ?? fallback?.coin;
  requireValue(typeof coin === "string" && !record.isSpot && (!record.kind || record.kind === "perp"), "unknown_market");
  const parts = coin.split(":");
  const dex = parts.length === 2 ? parts.shift() : record.dex ?? fallback?.dex ?? "";
  requireValue(record.dex == null || dex === record.dex, "dex_mismatch");
  return validateMarket({ kind: "perp", dex, coin: parts[0] && parts.join(":") });
}

function resolveUnit(conflict, ...candidates) {
  const units = candidates.filter(value => value != null);
  for (const unit of units) {
    requireValue(typeof unit === "string" && /^[A-Za-z0-9._-]+$/.test(unit), "invalid_unit");
  }
  requireValue(new Set(units).size <= 1, conflict);
  return units[0] ?? null;
}

function normalizeFill(row, meta, market) {
  requireValue(["A", "B"].includes(row.side) && !row.aggregated, "invalid_fill");
  const sz = amount(row.sz, true);
  const posAfter = amount(row.posAfter);
  let startPosition = amount(row.startPosition);
  const derived = [];
  if (startPosition == null && posAfter != null && meta.ordered === true && meta.market) {
    startPosition = new Amount(posAfter).minus(row.side === "B" ? sz : "-" + sz).toFixed();
    derived.push("startPosition");
  }
  const feeToken = resolveUnit("fee_token_conflict", row.feeToken, meta.feeToken);
  const name = market.dex ? market.dex + ":" + market.coin : market.coin;
  const settlement = resolveUnit("settlement_conflict", row.settlement, meta.settlement, meta.units?.markets.get(name));
  return { tid: id(row.tid), oid: id(row.oid), side: row.side, sz, px: amount(row.px, true),
    startPosition, posAfter, derived, closedPnl: amount(row.closedPnl), fee: amount(row.fee), feeToken, settlement };
}

// parseOriginal 已将数值保留为原始字符串，禁止数组等通过隐式转换变成时间。
function eventTime(value) {
  if (typeof value !== "string" || !/^\d+$/.test(value)) return null;
  const time = Number(value);
  return Number.isSafeInteger(time) ? time : null;
}

function normalizeRow(kind, row, scope, meta) {
  const time = eventTime(row?.time);
  requireValue(time !== null, "invalid_time");
  requireValue(time >= scope.start && time < scope.T, "outside_window");
  requireValue(time <= meta.observedAt, "future_event");
  checkOwner(row, scope.account);
  checkOwner(row.delta, scope.account);
  // 原生现货对不进入合约链。先校验时间和账户，避免坏记录借现货标记越过游标。
  if (kind === "fills" && typeof row.coin === "string" && !row.dex && row.kind !== "perp"
    && (/^@\d+$/.test(row.coin) || row.coin === "PURR/USDC")) throw new Error("outside_market");
  if (kind === "equity") {
    requireValue(scope.markets === "allPerps" && row.accountValue != null, "unscoped_equity");
    return { time, accountValue: amount(row.accountValue), dex: row.dex ?? "" };
  }
  const market = marketOf(row, meta.market);
  requireValue(includesMarket(scope.markets, market), "outside_market");
  if (kind === "fills") return { time, market, ...normalizeFill(row, meta, market) };
  if (kind === "funding") {
    const usdc = amount(row.delta?.usdc ?? row.usdc);
    requireValue(usdc !== null, "missing_funding");
    return { time, market, usdc, eventId: id(row.eventId) };
  }
  requireValue(row.szi != null, "missing_position");
  return { time, market, szi: amount(row.szi), unrealizedPnl: amount(row.unrealizedPnl) };
}

function rejectedRow(row, index, err, meta) {
  const reason = err instanceof TypeError ? "invalid_row" : err.message;
  const time = eventTime(row?.time);
  let market = null;
  try { market = marketOf(row, meta.market); }
  catch { /* 市场无法定位时保留时间缺口。 */ }
  return { index, reason, time, market };
}

// 来源、单合约依据、顺序与覆盖声明由调用方提供，不能从材料中读取授权。
export function prepareBatch(input, kind, raw, meta) {
  const scope = normalizeScope(input);
  requireValue(scope.kinds.includes(kind) && Number.isSafeInteger(meta.observedAt) && meta.observedAt >= 0
    && meta.observedAt < scope.asOf && typeof meta.source === "string" && meta.source.length, "invalid_batch");
  if (meta.market) requireValue(includesMarket(scope.markets, validateMarket(meta.market)));
  const parsed = parseOriginal(raw);
  const rows = Array.isArray(parsed) ? parsed : parsed[kind];
  requireValue(Array.isArray(rows), "invalid_records");
  checkOwner(parsed, scope.account);
  checkOwner(parsed.summary, scope.account);
  if (meta.eventRefs != null) {
    requireValue(kind === "funding" && Array.isArray(meta.eventRefs) && meta.eventRefs.length === rows.length &&
      meta.eventRefs.every(ref => typeof ref === "string" && ref.trim()) &&
      new Set(meta.eventRefs).size === rows.length, "invalid_event_refs");
  }
  const records = [], rejected = [];
  rows.forEach((row, index) => {
    try {
      const value = normalizeRow(kind, row, scope, meta);
      records.push({ index, value, original: row, eventRef: meta.eventRefs?.[index] });
    } catch (err) {
      rejected.push(rejectedRow(row, index, err, meta));
    }
  });
  const source = meta.source, observedAt = meta.observedAt;
  const batch = { scope, kind, source, observedAt, digest: digest(raw), ordered: meta.ordered === true,
    complete: meta.complete === true && !rejected.length && scope.T <= observedAt,
    cursor: meta.cursor ?? null, records, rejected };
  if (meta.units) batch.unitEvidence = meta.units.evidence;
  if (meta.keepAuxiliary === true && kind === "fills" && meta.market) {
    batch.auxiliary = { orders: parsed.orders ?? [], ledger: parsed.ledger ?? [] };
  }
  return batch;
}
