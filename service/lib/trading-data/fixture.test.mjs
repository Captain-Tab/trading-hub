import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { historical, sandbox } from "./fixture.mjs";

test("隔离环境与 SQLite 回滚、重开保真", t => {
  const { root } = sandbox(t);
  assert.deepEqual(readdirSync(root), []);
  const file = join(root, "probe.sqlite");
  const db = new DatabaseSync(file);
  db.exec("CREATE TABLE fills(id TEXT PRIMARY KEY, amount TEXT)");
  const ids = ["9007199254740992", "9007199254740993"];
  const fee = "0.000000000000000001";
  for (const id of ids) db.prepare("INSERT INTO fills VALUES(?,?)").run(id, fee);
  db.exec("BEGIN; DELETE FROM fills; ROLLBACK");
  db.close();
  const ro = new DatabaseSync(file, { readOnly: true });
  assert.deepEqual(ro.prepare("SELECT * FROM fills ORDER BY id").all().map(r => [r.id, r.amount]), ids.map(id => [id, fee]));
  ro.close();
});

test("S06 S07 S08 独立对账真实档案和乱序副本", () => {
  const { fills, funding, orders } = JSON.parse(historical("coolish"));
  const groups = Object.values(Object.groupBy(fills, f => f.time));
  const breaks = rows => rows.filter((f, i) => {
    const previous = rows[i - 1]?.posAfter ?? 0;
    return Math.abs(f.posAfter - previous - (f.side === "B" ? f.sz : -f.sz)) >= 1e-9;
  }).length;
  assert.deepEqual([fills.length, orders.length, funding.length, groups.length], [375, 1682, 9023, 255]);
  assert.deepEqual([breaks(fills), breaks(groups.map(g => g.at(-1))), breaks(groups.flatMap(g => g.toReversed()))], [0, 43, 197]);
  assert.equal(historical("laoemo"), historical("copy"));
  const cases = JSON.parse(historical("laoemo")).trades;
  assert.deepEqual([cases.length, cases.flatMap(c => c.legs ?? []).length], [15, 41]);
});
