import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";

export const address = "0x" + "ab".repeat(20);
export const account = { exchange: "hyperliquid", network: "mainnet", address };
export const market = { kind: "perp", dex: "", coin: "BTC" };
export const scope = { account, markets: [market], start: 0, T: 100, asOf: 200, kinds: ["fills", "funding"] };
export const fills = [
  { coin: "BTC", tid: "1", oid: "11", time: 10, side: "B", sz: "10", px: "100", startPosition: "0", closedPnl: "0", fee: "1", feeToken: "USDC" },
  { coin: "BTC", tid: "2", oid: "12", time: 20, side: "A", sz: "10", px: "110", startPosition: "10", closedPnl: "100", fee: "1", feeToken: "USDC" },
];
export const sample = { fills, funding: [{ time: 15, delta: { coin: "BTC", usdc: "-3" } }] };

export function sandbox(t) {
  const root = mkdtempSync(join(tmpdir(), "trader-test-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  t.mock.method(globalThis, "fetch", () => assert.fail("禁止出站"));
  return { root, scope, grants: ["read"], now: () => 110 };
}

export function historical(name) {
  const files = {
    coolish: ["../Trader-Archives/coolish/trades/data/hyperliquid/baseline.json", "e448e1b4843db210fe7d669fdb34aaa4b46d15efda2a2469dff2331864bb66fb"],
    laoemo: ["../Trader-Archives/laoemo/trades/data/trades.json", "95031b9bfc0895cd91bb0153a9f1af1646eacef50c8548a3bfed21a4049a6b89"],
    copy: ["study/account/老恶魔/data/seventh-run-trades.json", "95031b9bfc0895cd91bb0153a9f1af1646eacef50c8548a3bfed21a4049a6b89"],
  };
  const [path, digest] = files[name];
  const raw = readFileSync(path, "utf8");
  assert.equal(createHash("sha256").update(raw).digest("hex"), digest);
  return raw;
}
