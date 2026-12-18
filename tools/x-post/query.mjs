import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { envelope, POST_FIELDS, request, loadSettings } from "./client.mjs";

export const PAGE = 10;
const reader = fileURLToPath(new URL("../source-check/read.py", import.meta.url));
export const validId = value => typeof value === "string" && /^\d{1,20}$/.test(value);

export function checked(item, expected, issues = []) {
  if (!validId(expected) || item.postId !== expected) return null;
  return inspect(item, ["--post-id",expected], issues);
}

function inspect(item, binding, issues) {
  const source = "https://x.com/i/status/" + item.postId;
  const run = spawnSync("python3", ["-B", reader, "--stdin", "--source-id", source,
    "--item", item.postId + ".json", ...binding], {
    input: JSON.stringify(item), encoding: "utf8", maxBuffer: 4 * 1024 * 1024,
    env: { PATH: process.env.PATH, HOME: process.env.HOME, TMPDIR: process.env.TMPDIR },
  });
  if (run.status !== 0) {
    let reason = "UNVERIFIED";
    try {
      const status = JSON.parse(run.stdout).record?.status;
      if (["BLOCK","REVIEW"].includes(status)) reason = status;
    } catch { /* 检查器没有返回可解析的记录。 */ }
    issues.push({id:item.postId,reason});
    return null;
  }
  const result = JSON.parse(run.stdout);
  return result.text && result.text === item.text ? result.text : null;
}

export function inScope(post, scope) {
  const at = Date.parse(post?.created_at);
  return validId(post?.id) && post.author_id === scope.author && validId(scope.author) &&
    at >= scope.from && at < scope.to;
}

export function api(path, deadlineMs) {
  return request(path, loadSettings(), deadlineMs);
}

export function pagePath(scope, cursor) {
  const {mode, handle, author, from, to} = scope;
  const timeline = mode === "timeline";
  const count = mode === "counts";
  const params = new URLSearchParams({
    start_time: new Date(from).toISOString(), end_time: new Date(to).toISOString()
  });
  if (!timeline) params.set("query", "from:" + handle);
  if (!count) {
    params.set("tweet.fields", POST_FIELDS);
    params.set("max_results", String(PAGE));
  }
  if (cursor) params.set(timeline ? "pagination_token" : "next_token", cursor);
  const route = timeline ? "users/" + author + "/tweets" :
    count ? "tweets/counts/all" : "tweets/search/" + mode;
  return "/2/" + route + "?" + params;
}

export function fingerprint(item) {
  if (typeof item.text !== "string" || !item.text.trim()) return [];
  return [{id:item.postId,body:createHash("sha256").update(item.text).digest("hex")}];
}

export function parsePage(response, scope) {
  const data = response?.data ?? [];
  const meta = response?.meta;
  if (!Array.isArray(data) || data.length > PAGE || response?.errors?.length ||
      meta?.result_count !== data.length || (meta.next_token !== undefined &&
      (typeof meta.next_token !== "string" || !meta.next_token))) {
    throw new Error("分页响应不完整");
  }
  const issues = [];
  const fingerprints = [];
  const entries = data.map(post => {
    // 范围请求先绑定独立解析的作者和时间，再检查正文与标识是否自洽。
    if (!inScope(post, scope)) {
      issues.push({id:validId(post?.id) ? post.id : null,reason:"out-of-scope"});
      return null;
    }
    const item = envelope(post);
    fingerprints.push(...fingerprint(item));
    return inspect(item, ["--search",scope.author,String(scope.from),String(scope.to)], issues) ? item : null;
  });
  return { fingerprints, issues, entries: entries.filter(Boolean), rejected: entries.filter(x => !x).length,
    next: meta.next_token || "" };
}
