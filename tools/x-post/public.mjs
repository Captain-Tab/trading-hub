import { spawnSync } from "node:child_process";
import { parsePostId } from "./client.mjs";
import { chain, choose, observation } from "./normalize.mjs";

const ENDPOINTS = {
  fx: "https://api.fxtwitter.com/i/status/",
  thread: "https://api.fxtwitter.com/2/thread/",
  vx: "https://api.vxtwitter.com/i/status/",
};
const INDEX = "https://mcp.exa.ai/mcp";
const MAX_BYTES = 6_000_000;
const REQUEST_MS = 12_000;
const MAX_CONTEXT = 100;

function request(source, target, timeout) {
  const search = source === "search";
  const url = search ? INDEX : ENDPOINTS[source] + parsePostId(target);
  const args = ["-q", "-sS", "--max-time", String(timeout / 1000), "--max-filesize", String(MAX_BYTES),
    "--proto", "=https", "-w", "\n%{http_code}"];
  const input = search ? JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call",
    params: { name: "web_search_exa", arguments: { query: "site:x.com " + target, numResults: 5 } } }) : "";
  const headers = search ? ["-H", "Content-Type: application/json", "-H", "Accept: application/json, text/event-stream",
    "--data-binary", "@-"] : [];
  const result = spawnSync("curl", [...args, ...headers, url], {
    input, timeout, encoding: "utf8", maxBuffer: MAX_BYTES,
  });
  if (result.status !== 0 || !result.stdout.endsWith("\n200")) throw Error("unavailable");
  const raw = result.stdout.slice(0, -4);
  const data = search ? raw.match(/^data: *(.*)$/m)?.[1] : null;
  return JSON.parse(data ?? raw);
}

function candidates(reply) {
  if (reply.result?.isError || !Array.isArray(reply.result?.content)) throw Error("index_unavailable");
  const hits = new Map();
  for (const block of reply.result.content) {
    for (const match of (block.text ?? "").matchAll(/^URL: *(https:\/\/\S+)/gm)) {
      if (!URL.canParse(match[1])) continue;
      const path = new URL(match[1]).pathname;
      const id = path.match(/(?:\/status\/|-tw-)(\d{1,20})\/?$/)?.[1];
      const handle = path.match(/^\/(\w{1,15})\/status\//)?.[1]?.toLowerCase() ?? "";
      if (id) hits.set(id, handle);
    }
  }
  return [...hits];
}

// 同一 ID 的原件先合并判断，再进入关系图，避免后写覆盖。
function reconcile(rows) {
  const item = choose(rows);
  const sources = rows.map((row, i) => ({ ...row, observedStatus: item.fields[i].status }));
  return { item, sources };
}

function read(scope, get) {
  const key = parsePostId(scope.postId);
  const order = scope.thread ? ["thread", "fx", "vx"] : ["fx", "thread", "vx"];
  const rows = [];
  const gaps = [];
  const related = new Map();
  let context = false;
  for (const source of order) {
    let reply;
    try {
      reply = get(source, key);
      const post = source === "vx" ? reply : reply.tweet ?? reply.status;
      const row = observation(source, post);
      if (row.postId !== key) continue;
      rows.push(row);
    } catch {
      continue;
    }
    if (scope.thread && source === "thread" && Array.isArray(reply.thread)) {
      context = true;
      if (reply.thread.length > MAX_CONTEXT) gaps.push("context_limit");
      for (const post of reply.thread.slice(0, MAX_CONTEXT)) {
        try {
          const row = observation(source, post);
          const group = row.postId === key ? rows : related.get(row.postId) ?? [];
          if (!group.some(other => other.rawHash === row.rawHash)) group.push(row);
          if (row.postId !== key) related.set(row.postId, group);
        } catch {
          gaps.push("excluded_context");
        }
      }
    }
    if (choose(rows).quality === "full") break;
  }
  if (!rows.length) return { items: [], rows, gaps: ["unavailable"] };
  const { item, sources } = reconcile(rows);
  if (item.quality !== "full") gaps.push(item.quality);
  if (!scope.thread) return { items: [item], rows: sources, gaps };
  if (!context) gaps.push("thread_unavailable");
  const groups = Array.from(related.values(), reconcile);
  const linked = chain([item, ...groups.map(group => group.item)], key);
  const ids = new Set(linked.items.map(row => row.postId));
  if (linked.items.some(row => row.quality !== "full")) gaps.push("incomplete_context");
  return { items: linked.items, rows: [...sources, ...groups.flatMap(group => ids.has(group.item.postId) ? group.sources : [])],
    gaps: [...gaps, ...linked.gaps] };
}

export function run(scope, transport = request) {
  const { maxRequests = 4, seconds = 30, action = "read" } = scope;
  if (!Number.isInteger(maxRequests) || maxRequests < 1 || maxRequests > 100 ||
      !Number.isFinite(seconds) || seconds <= 0 || seconds > 120) throw Error("invalid_limit");
  const deadline = Date.now() + seconds * 1000;
  let requests = 0;
  function get(source, target) {
    const remaining = deadline - Date.now();
    if (remaining <= 0 || requests >= maxRequests) throw Error("limit");
    requests++;
    return transport(source, target, Math.min(REQUEST_MS, remaining));
  }
  if (action === "chain") return chain(scope.items, scope.postId);
  if (action === "official") {
    const row = observation("x-api", scope.post);
    if (row.postId !== scope.postId) throw Error("invalid_post");
    const { item, sources } = reconcile([...scope.rows, row]);
    return { items: [item], rows: sources, requests: 0 };
  }
  if (action === "read") return { ...read(scope, get), requests };
  if (!["search", "discover"].includes(action) || typeof scope.term !== "string" ||
      !scope.term.trim() || scope.term.length > 200 || /[\x00-\x1f]/.test(scope.term)) throw Error("invalid_query");
  let hits;
  try {
    hits = candidates(get("search", scope.term));
  } catch {
    return { requests, items: [], gaps: ["index_unavailable"], hits: [], coverageComplete: false };
  }
  if (action === "search") return { hits, requests, gaps: [] };
  const items = [];
  const pending = [];
  for (const [postId] of hits) {
    const [item] = read({ postId }, get).items;
    if (item?.quality === "full") items.push(item);
    else pending.push(postId);
  }
  const gaps = hits.length ? [] : ["no_new_evidence"];
  if (pending.length) gaps.push("unverified_candidates");
  return { items, candidates: pending, gaps, requests, coverageComplete: false };
}
