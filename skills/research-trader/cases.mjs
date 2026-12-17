import { digest, requireValue } from "../../service/lib/trading-data/records.mjs";

// 转录材料只统计可定位的案例，时间置信度沿用原档。
export function reviewCases(originals) {
  const seen = new Set();
  const cases = [];
  for (const text of originals) {
    const hash = digest(text);
    if (seen.has(hash)) continue;
    seen.add(hash);
    const { trades } = JSON.parse(text);
    requireValue(Array.isArray(trades), "invalid_cases");
    for (const trade of trades) {
      cases.push({ hash, id: trade.id, instrument: trade.inst, detail: trade.legs_status,
        actions: trade.legs?.length ?? 0, confidence: trade.close_conf,
        exactClose: trade.close_conf === "exact" ? trade.close_ts : null });
    }
  }
  return { sources: seen.size, cases };
}
