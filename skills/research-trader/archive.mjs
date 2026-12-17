import { closeSync, existsSync, fsyncSync, linkSync, openSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { accountKey, authorize, digest, permitted, requireValue } from "../../service/lib/trading-data/records.mjs";
import { safePath, readWindow } from "../../service/lib/trading-data/store.mjs";
import { replay } from "../../service/lib/trading-analysis/replay.mjs";

const VERSION = /^[a-f0-9]{64}$/;
const location = (scope, version) => ["study", "trader", accountKey(scope.account), version + ".md"];

// 传输警告随报告保存，复算只比较冻结输入产生的确定性结果。
function fingerprint(result) {
  const { scope, refs, window, cycles, markets, fills, orders, positions, equity, version } = result;
  return digest({ scope, refs, window, cycles, markets, fills, orders, positions, equity, version });
}

export function freeze(result, notes, { reportOnly = false, previous = null } = {}) {
  requireValue(!previous || VERSION.test(previous));
  for (const field of ["question", "evidence", "conclusion", "counter", "condition"]) {
    requireValue(typeof notes[field] === "string" && notes[field].trim(), "missing_review");
  }
  const sources = Object.fromEntries(Object.values(result.coverage).flatMap(c => c.sources.map(s => [s.ref, s.source])));
  const manifest = { scope: result.scope, method: result.version, refs: result.refs, previous,
    sourceDigest: digest(result.refs.map(ref => sources[ref])),
    replayable: !reportOnly, calculation: fingerprint(result) };
  const text = [
    "# 外部合约交易员研究", "", notes.question, "",
    "## 核实结果", "", "成交 " + result.fills + " 条，完整周期 " + result.cycles.count + " 个。",
    "窗口逐笔口径 " + JSON.stringify(result.window),
    "周期胜率（扣交易费，不含资金费） " + (result.cycles.winRate ?? "不可判定"),
    "缺口 " + JSON.stringify([...result.gaps, ...result.markets.flatMap(m => m.gaps.map(g => g.reason))]),
    notes.evidence, "", "## 判断与反例", "", notes.conclusion, notes.counter,
    "", "## 改判条件", "", notes.condition, "",
    reportOnly ? "仅保存报告，无法按原件复算。" : "复查前重新核对本次读取权限。",
    "", "## 冻结清单", "", JSON.stringify(manifest), "",
  ].join("\n");
  return { version: digest(text), text, manifest, sources };
}

function parse(text, version) {
  requireValue(digest(text) === version, "report_conflict");
  return JSON.parse(text.trimEnd().split("\n").at(-1));
}

function reproduce(manifest, ctx) {
  const scope = authorize(manifest.scope, ctx, "read");
  const result = replay(readWindow(scope, ctx, { refs: manifest.refs }));
  requireValue(result.version === manifest.method && fingerprint(result) === manifest.calculation, "cannot_replay");
  return result;
}

function writeOnce(file, text) {
  if (existsSync(file)) return;
  const temp = file + "." + randomUUID() + ".tmp";
  const fd = openSync(temp, "wx", 0o600);
  try {
    try {
      writeFileSync(fd, text);
      fsyncSync(fd);
    } finally { closeSync(fd); }
    try { linkSync(temp, file); }
    catch (err) { if (err.code !== "EEXIST") throw err; }
  } finally { unlinkSync(temp); }
}

export function publish(frozen, ctx) {
  const { version, text } = frozen;
  const manifest = parse(text, version);
  const scope = authorize(manifest.scope, ctx, "publish");
  requireValue(ctx.approvedVersion === version && ctx.reviewed === true, "review_required");
  if (manifest.replayable) reproduce(manifest, ctx);
  else {
    // 仅存报告时不把来源名称写进文件，发布前仍按冻结引用核验。
    authorize(scope, ctx, "read");
    const sources = manifest.refs.map(ref => frozen.sources?.[ref]);
    requireValue(sources.length && digest(sources) === manifest.sourceDigest &&
      manifest.refs.every((ref, i) => typeof sources[i] === "string" && permitted(ctx, ref, sources[i])), "restricted");
  }
  const path = location(scope, version);
  const file = safePath(ctx.root, path, true);
  writeOnce(file, text);
  try {
    const saved = readFileSync(safePath(ctx.root, path), "utf8");
    requireValue(saved === text, "report_conflict");
    return { phase: "committed", ref: path.join("/"), digest: version };
  } catch (err) {
    if (err.message === "report_conflict") throw err;
    return { phase: "unknown", operationId: version };
  }
}

export function restore(version, ctx) {
  requireValue(VERSION.test(version), "invalid_version");
  const scope = authorize(ctx.scope, ctx, "report");
  const path = location(scope, version);
  const text = readFileSync(safePath(ctx.root, path), "utf8");
  const manifest = parse(text, version);
  requireValue(digest(scope) === digest(manifest.scope), "scope_mismatch");
  requireValue(manifest.replayable, "report_only");
  const result = reproduce(manifest, ctx);
  return { version, text, result, previous: manifest.previous };
}

export function revisit(version, oldContext, currentContext) {
  const scope = authorize(currentContext.scope, currentContext, "read");
  authorize(scope, currentContext, "report");
  const old = authorize(oldContext.scope, oldContext, "read");
  requireValue(currentContext.root === oldContext.root && scope.T >= old.T && scope.asOf > old.asOf &&
    digest({ ...scope, T: old.T, asOf: old.asOf }) === digest(old), "scope_mismatch");
  const original = restore(version, { ...oldContext, permitted: (ref, source) =>
    permitted(currentContext, ref, source) && permitted(oldContext, ref, source) });
  const view = readWindow(scope, currentContext);
  const split = (start, T) => {
    const window = { ...scope, start, T };
    return replay(readWindow(window, { ...currentContext, scope: window }, { refs: view.refs }));
  };
  return { original, corrected: split(scope.start, old.T),
    added: scope.T > old.T ? split(old.T, scope.T) : null, cumulative: replay(view) };
}
