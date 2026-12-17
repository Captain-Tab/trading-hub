import Decimal from "decimal.js";

const Money = Decimal.clone({ precision: 160 });
const sum = values => values.reduce((total, x) => total.plus(x), new Money(0));
const key = ({ market }) => JSON.stringify([market.dex, market.coin]);
const ref = row => ({ tid: row.tid, oid: row.oid, evidence: row.evidence });

function totals(rows) {
  const known = name => rows.length && rows.every(r => r[name] != null) ? sum(rows.map(r => r[name])) : null;
  const uniform = name => rows.length && rows.every(r => r[name] === rows[0][name]) ? rows[0][name] : null;
  const settlement = uniform("settlement"), feeToken = uniform("feeToken");
  const gross = settlement ? known("closedPnl") : null;
  const fees = feeToken ? known("fee") : null;
  const net = gross && fees && feeToken === settlement ? gross.minus(fees) : null;
  return { settlement, feeToken, gross: gross?.toFixed() ?? null, fees: fees?.toFixed() ?? null,
    net: net?.toFixed() ?? null };
}

// 同毫秒只有共享同一可信批次的行号，才能作为顺序依据。
function orderedGroup(group) {
  if (group.length < 2) return group;
  const shared = group[0].evidence.filter(e => e.ordered && group.every(row =>
    row.evidence.some(v => v.ordered && v.batch === e.batch)));
  if (!shared.length) return null;
  const index = (row, batch) => row.evidence.find(v => v.batch === batch).row;
  const sorted = group.toSorted((a, b) => index(a, shared[0].batch) - index(b, shared[0].batch));
  return shared.every(e => sorted.every((row, i) => !i || index(row, e.batch) > index(sorted[i - 1], e.batch)))
    ? sorted : null;
}

function reconstruct(rows, breaks) {
  const actions = [], cycles = [], gaps = [];
  let last = null, active = null;
  const interrupt = (reason, row) => {
    gaps.push({ reason, time: row.time, ...ref(row) });
    active = null;
    last = null;
  };
  const timed = Map.groupBy(rows, r => r.time);
  const boundaries = new Map();
  for (const gap of breaks) {
    if (!gap.market || key(gap) === key(rows[0])) {
      boundaries.set(gap.start, Math.max(boundaries.get(gap.start) ?? 0, gap.T));
    }
  }
  let unknownUntil = 0;
  const times = new Set([...timed.keys(), ...boundaries.keys()]);
  for (const time of [...times].sort((a, b) => a - b)) {
    if (boundaries.has(time)) {
      // 缺口两边即使仓位恰好相等，也不能拼成一个可计胜率的周期。
      gaps.push({ reason: "evidence_gap", time });
      active = null;
      last = null;
      unknownUntil = Math.max(unknownUntil, boundaries.get(time));
    }
    if (time < unknownUntil) continue;
    const group = timed.get(time);
    const ordered = orderedGroup(group);
    if (!ordered) {
      interrupt("unknown_order", group[0]);
      continue;
    }
    for (const row of ordered) {
      if (row.startPosition == null) {
        interrupt("missing_position", row);
        continue;
      }
      const before = new Money(row.startPosition);
      const after = before.plus(new Money(row.sz).times(row.side === "B" ? 1 : -1));
      if (row.posAfter !== null && !after.eq(row.posAfter)) {
        interrupt("position_mismatch", row);
        continue;
      }
      if (last && !last.eq(before)) interrupt("discontinuity", row);
      const flip = before.times(after).lt(0);
      const type = before.isZero() ? "open" : after.isZero() ? "close" : flip ? "reverse"
        : after.abs().gt(before.abs()) ? "increase" : "reduce";
      const action = { ...ref(row), time: row.time, px: row.px, type, before: before.toFixed(), after: after.toFixed() };
      if (flip) Object.assign(action, { closed: before.abs().toFixed(), opened: after.abs().toFixed() });
      actions.push(action);
      if (before.isZero()) active = { direction: after.gt(0) ? "long" : "short", fills: [] };
      else if (last === null) gaps.push({ reason: "missing_open", ...ref(row) });
      if (active) active.fills.push(row);
      if (active && (after.isZero() || flip)) {
        const first = active.fills[0];
        const result = totals(active.fills);
        if (flip || active.fromFlip) {
          result.fees = null;
          result.net = null;
          result.reason = "unsplit_fee";
        }
        cycles.push({ direction: active.direction, start: first.time, end: row.time,
          duration: row.time - first.time, refs: active.fills.map(ref), ...result });
        active = null;
      }
      // 新方向引用同一笔成交，平仓盈亏全部归旧方向。
      if (flip) active = { direction: after.gt(0) ? "long" : "short", fromFlip: true,
        fills: [{ ...row, closedPnl: "0", fee: null }] };
      last = after;
    }
  }
  if (last && !last.isZero()) gaps.push({ reason: "open_end", ...ref(rows.at(-1)) });
  return { market: rows[0].market, actions, cycles, gaps, lastPosition: last?.toFixed() ?? null };
}

function cycleStats(cycles) {
  const defined = cycles.filter(c => c.net != null);
  const winners = defined.filter(c => new Money(c.net).gt(0));
  const flat = defined.filter(c => new Money(c.net).isZero()).length;
  const sameUnit = defined.length && defined.every(c => c.settlement === defined[0].settlement);
  const total = sameUnit ? sum(defined.map(c => c.net)) : null;
  const largest = winners.length && sameUnit ? winners.reduce((a, b) => new Money(a.net).gte(b.net) ? a : b) : null;
  return { count: cycles.length, defined: defined.length, excluded: cycles.length - defined.length,
    wins: winners.length, flat, winRate: defined.length ? winners.length + "/" + defined.length : null,
    settlement: sameUnit ? defined[0].settlement : null, knownNet: total?.toFixed() ?? null,
    withoutLargest: largest ? total.minus(largest.net).toFixed() : null, largest };
}

export function replay(view) {
  const { scope, fills, coverage, funding } = view;
  const markets = [...Map.groupBy(fills, key).values()].map(rows => reconstruct(rows, view.breaks ?? []));
  const window = totals(fills);
  const hasFunding = coverage.funding?.complete === true;
  window.fundingUSDC = hasFunding ? sum(funding.map(f => f.usdc)).toFixed() : null;
  window.afterFunding = hasFunding && coverage.fills?.complete && window.net != null && window.settlement === "USDC"
    ? new Money(window.net).plus(window.fundingUSDC).toFixed() : null;
  const notionals = markets.map(m => sum(m.actions.map(a => new Money(a.after).minus(a.before).abs().times(a.px))));
  const total = sum(notionals);
  const complete = coverage.fills?.complete === true;
  const knownVolume = complete && window.settlement && markets.every(m => !m.gaps.some(g =>
    ["missing_position", "unknown_order", "position_mismatch"].includes(g.reason))) && total.gt(0);
  const gaps = [...view.gaps];
  if (fills.length && fills.every(f => f.fee != null && !f.feeToken)) {
    const unverified = sum(fills.map(f => f.fee));
    window.unverifiedFeeSum = unverified.toFixed();
    window.ifSameUnit = window.gross == null ? null : new Money(window.gross).minus(unverified).toFixed();
  }
  if (!hasFunding) gaps.push("funding_unknown");
  if (window.net == null) gaps.push("missing_or_mixed_amounts");
  const cycles = cycleStats(markets.flatMap(m => m.cycles));
  if (!cycles.defined) gaps.push("no_priced_cycles");
  if (cycles.excluded) gaps.push("unpriced_cycles");
  if (!knownVolume) gaps.push("concentration_unknown");
  return { version: "trader-v1", scope, refs: view.refs, coverage, gaps, disputed: view.disputed,
    fills: fills.length, orders: new Set(fills.filter(f => f.oid != null).map(f => key(f) + f.oid)).size,
    window, cycles, frequency: { cycles: cycles.count, coveredMs: complete ? scope.T - scope.start : null },
    markets: markets.map((m, i) => ({ ...m, notionalShare: knownVolume ? notionals[i].div(total).toFixed(8) : null })),
    positions: view.positions, equity: view.equity };
}
