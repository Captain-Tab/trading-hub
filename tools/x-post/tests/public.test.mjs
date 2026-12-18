import { test } from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { choose, observation } from "../normalize.mjs";
import { run } from "../public.mjs";

const id = "2031206712846463321";
const post = { id, author: { id: "123" }, text: "Blackwell", created_timestamp: 1767225600 };

test("26 仅复制工具后无需 Python、研究库或令牌即可读取和搜索", t => {
  const root = mkdtempSync(join(tmpdir(), "standalone-x-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const file of ["read.mjs", "client.mjs", "public.mjs", "normalize.mjs", "discover.mjs"]) {
    copyFileSync(new URL("../" + file, import.meta.url), join(root, file));
  }
  const index = { result: { content: [{ text: "URL: https://example.invalid/status/" + id }] } };
  const stub = `#!/bin/sh
case "$*" in
  *api.fxtwitter.com*) echo '${JSON.stringify({ tweet: post })}' ;;
  *mcp.exa.ai*) echo '${JSON.stringify(index)}' ;;
  *) exit 1 ;;
esac
printf 200`;
  writeFileSync(join(root, "curl"), stub, { mode: 0o700 });
  const files = readdirSync(root);
  function invoke(file, arg) {
    const out = spawnSync(process.execPath, [file, arg], { cwd: root, env: { PATH: root }, encoding: "utf8" });
    assert.equal(out.status, 0, out.stderr + out.stdout);
    return JSON.parse(out.stdout);
  }
  const link = invoke("read.mjs", "https://x.com/example/status/" + id);
  assert.deepEqual(invoke("read.mjs", id), link);
  assert.equal(link.text, post.text);
  assert.equal(link.postId, id);
  assert.equal(invoke("discover.mjs", "Blackwell").items[0].postId, id);
  assert.deepEqual(readdirSync(root), files);
});

test("03 身份错配和无稳定身份的来源均不能覆盖正文", () => {
  const rows = [post, { ...post, text: "Opposite" }, { ...post, author: { id: "321" } },
    { ...post, author: {} }].map(p => observation("fx", p));
  const result = choose(rows);
  assert.equal(result.text, null);
  assert.deepEqual(result.fields.map(field => field.status),
    ["conflict", "conflict", "identity_mismatch", "unverified"]);
});

test("07 只有文章摘要时不得用普通链接补齐", () => {
  const result = run({ postId: id }, source => source === "fx" ?
    { tweet: { ...post, article: { id: "10", title: "summary" } } } :
    { status: { ...post, text: "https://t.co/link" } });
  assert.equal(result.items[0].quality, "missing_full_text");
  assert.equal(result.items[0].text, null);
});

test("串帖同一 ID 的相反正文保留冲突，重复原件只计一次", () => {
  const child = { ...post, id: "12", replying_to_status: id, text: "yes" };
  for (const target of [post, child]) {
    const thread = [child, target, { ...target, text: "no" }];
    const result = run({ postId: id, thread: true }, () => ({ status: post, thread }));
    const disputed = result.items.filter(item => item.postId === target.id);
    assert.equal(disputed.length, 1);
    assert.equal(disputed[0].quality, "conflict");
    assert.equal(disputed[0].text, null);
    assert.ok(result.gaps.length);
  }
});

test("官方桥接的账号、单帖和分页统一拒绝已过期的请求", t => {
  const root = mkdtempSync(join(tmpdir(), "x-deadline-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const file of ["client.mjs", "query.mjs", "budget.mjs", "research-bridge.mjs"]) {
    copyFileSync(new URL("../" + file, import.meta.url), join(root, file));
  }
  writeFileSync(join(root, "curl"), '#!/bin/sh\necho "$5" >> sent\nprintf "{}\\n200"\n', { mode: 0o700 });
  function fetch(mode, deadlineMs) {
    const scope = { mode, handle: "example", id, cursor: "next",
      start: "2026-01-01T00:00:00Z", end: "2026-01-02T00:00:00Z" };
    return spawnSync(process.execPath, ["research-bridge.mjs"], {
      cwd: root, env: { PATH: root, X_BEARER_TOKEN: "fixture" },
      input: JSON.stringify({ action: "fetch", scope, deadlineMs }),
    }).status;
  }
  const modes = ["user", "ids", "all", "timeline", "counts"];
  assert.deepEqual(modes.map(mode => fetch(mode, 1)), modes.map(() => 1));
  assert.ok(!readdirSync(root).includes("sent"));
  for (const mode of modes) assert.equal(fetch(mode, Date.now() + 5000), 0);
});
