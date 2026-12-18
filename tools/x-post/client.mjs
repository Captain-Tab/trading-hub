import { spawnSync } from "node:child_process";
import { loadEnvFile } from "node:process";
import { fileURLToPath } from "node:url";

const API_ORIGIN = "https://api.x.com";
const DEFAULT_LOW_BALANCE_USD = 1;
const PROXY_PROTOCOLS = new Set(["http:", "https:", "socks5:", "socks5h:"]);
const X_HOSTS = new Set(["x.com", "www.x.com", "twitter.com", "www.twitter.com"]);
// 帖子 ID 超出 JavaScript 安全整数范围，全程保留为字符串。
const POST_ID = /^\d{1,20}$/;
const STATUS_PATH = /^\/(?:[a-z0-9_]+\/status|i\/status|i\/web\/status)\/(\d{1,20})\/?$/i;
export const POST_FIELDS = "article,attachments,author_id,created_at,entities,note_tweet,referenced_tweets";
const MEDIA_FIELDS = "type,url,preview_image_url,variants";
const REQUEST_TIMEOUT_MS = 20_000;
const RESPONSE_LIMIT_BYTES = 2 * 1024 * 1024;

export function parsePostId(input) {
  if (POST_ID.test(input)) return input;
  const url = URL.canParse(input) ? new URL(input) : null;
  if (url?.protocol !== "https:" || !X_HOSTS.has(url.hostname)) {
    throw new Error("请输入 X 帖子的 HTTPS 链接或数字 ID。");
  }
  const match = STATUS_PATH.exec(url.pathname);
  if (!match) throw new Error("X 链接中没有有效的帖子 ID。");
  return match[1];
}

export function loadSettings() {
  const envPath = fileURLToPath(new URL("../../.env", import.meta.url));
  try {
    loadEnvFile(envPath);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }

  const token = process.env.X_BEARER_TOKEN?.trim();
  if (!token || !/^[!-~]+$/.test(token)) {
    throw new Error("请在项目 .env 或进程环境中配置有效的 X_BEARER_TOKEN。");
  }
  const threshold = Number(process.env.X_LOW_BALANCE_USD?.trim() || DEFAULT_LOW_BALANCE_USD);
  if (!Number.isFinite(threshold) || threshold < 0) {
    throw new Error("X_LOW_BALANCE_USD 必须是非负数字。");
  }
  const proxy = process.env.X_API_PROXY?.trim();
  if (proxy && (!URL.canParse(proxy) || !PROXY_PROTOCOLS.has(new URL(proxy).protocol))) {
    throw new Error("X_API_PROXY 必须是有效的 HTTP(S) 或 SOCKS5 代理地址。");
  }
  return { token, threshold, proxy };
}

export function request(path, settings, deadlineMs) {
  const timeout = deadlineMs === undefined ? REQUEST_TIMEOUT_MS : Math.min(REQUEST_TIMEOUT_MS, deadlineMs - Date.now());
  if (!Number.isFinite(timeout) || timeout <= 0) throw Error("X 请求已超时");
  const args = [
    "-q", "--silent", "--show-error", "--max-time", String(timeout / 1000),
    "--write-out", "\n%{http_code}", "--config", "-",
  ];
  if (settings.proxy) args.push("--proxy", settings.proxy, "--noproxy", "");
  // 通过标准输入传递认证头，避免凭证出现在命令行参数中。
  const result = spawnSync("curl", [...args, API_ORIGIN + path], {
    encoding: "utf8",
    input: `header = ${JSON.stringify(`Authorization: Bearer ${settings.token}`)}\n`,
    timeout: deadlineMs === undefined ? timeout + 1000 : timeout,
    maxBuffer: RESPONSE_LIMIT_BYTES,
  });

  if (result.error?.code === "ENOENT") throw new Error("未找到 curl。");
  if (result.status === 28 || result.error?.code === "ETIMEDOUT") {
    throw new Error("X API 连接或响应超时，请检查网络与 X_API_PROXY。");
  }
  if (result.error || result.status !== 0) {
    throw new Error(`无法连接 X API（curl 退出码 ${result.status ?? "未知"}），请检查网络与代理。`);
  }

  const separator = result.stdout.lastIndexOf("\n");
  const status = Number(result.stdout.slice(separator + 1));
  if (status < 200 || status >= 300) {
    const hint = status === 402 ? "请检查开发者账户余额。" : "请检查认证、额度或访问权限。";
    throw new Error(`X API 返回 HTTP ${status}，${hint}`);
  }
  try {
    return JSON.parse(result.stdout.slice(0, separator));
  } catch {
    throw new Error("X API 没有返回有效的 JSON。");
  }
}

export function readBalance(settings) {
  const balance = request("/2/usage/credits", settings)?.data?.total_balance;
  if (typeof balance !== "number" || !Number.isFinite(balance) || balance < 0) {
    throw new Error("X API 未返回有效的美元余额。");
  }
  if (balance < settings.threshold || balance === 0) {
    console.error(`X API 余额提醒：当前 ${balance} 美元，预警阈值 ${settings.threshold} 美元。`);
  }
  return balance;
}

export function readPost(postId, settings) {
  const query = new URLSearchParams({
    "tweet.fields": POST_FIELDS,
    expansions: "attachments.media_keys",
    "media.fields": MEDIA_FIELDS,
  });
  const response = request(`/2/tweets/${postId}?${query}`, settings);
  const post = response?.data;
  if (!post) throw new Error("X API 未返回帖子，请核对 ID 和访问权限。");
  if (post.id !== postId) throw new Error("返回的帖子 ID 与请求不一致。");

  return envelope(post, response);
}

export function envelope(post, response = {}) {
  const postId = post.id;
  return {
    source: "x-api",
    postId,
    url: `https://x.com/i/status/${postId}`,
    // Article 和长帖的正文分别存放，普通 text 可能只有简介。
    text: post.article?.plain_text || post.note_tweet?.text || post.text || null,
    post,
    media: response.includes?.media ?? [],
    errors: response.errors ?? [],
  };
}

