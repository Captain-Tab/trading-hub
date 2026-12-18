// 只读 Info 接口共用本模块的限流队列。调用方负责初始化代理。
export const INFO_URL = "https://api.hyperliquid.xyz/info";
const REQUEST_TIMEOUT_MS = 10_000;
const CONCURRENCY = 4;          // info 全局并发上限
const MIN_INTERVAL_MS = 120;    // 相邻请求最小启动间隔，平滑 QPS
const MAX_RETRIES = 6;          // 429/503 限流最大重试
const THROTTLE_STATUSES = new Set([429, 503]); // Hyperliquid 限流/不可用

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// 指数退避：2→4→8…封顶 60s，± 20% jitter
function backoffMs(attempt) {
  const base = Math.min(2 ** (attempt + 1), 60) * 1000;
  return Math.round(base + base * 0.2 * (Math.random() * 2 - 1));
}

let activeCount = 0;
const waiters = [];
let lastStartAt = 0;
function scheduleWaiters() {
  while (activeCount < CONCURRENCY && waiters.length) { activeCount += 1; waiters.shift()(); }
}
async function acquireSlot(deadline = Infinity) {
  await new Promise((resolve,reject) => {
    let timer;
    const ready = () => { clearTimeout(timer); resolve(); };
    if (deadline !== Infinity) {
      const remaining = deadline-Date.now();
      if (!(remaining>0)) return reject(new Error("deadline"));
      timer = setTimeout(() => {
        const index = waiters.indexOf(ready);
        if (index<0) return;
        waiters.splice(index,1);
        reject(new Error("deadline"));
      },remaining);
    }
    waiters.push(ready);
    scheduleWaiters();
  });
  const wait = Math.max(0, lastStartAt + MIN_INTERVAL_MS - Date.now());
  if (Date.now()+wait >= deadline) {
    releaseSlot();
    throw new Error("deadline");
  }
  if (wait > 0) await sleep(wait);
  lastStartAt = Date.now();
}
function releaseSlot() { activeCount = Math.max(0, activeCount - 1); scheduleWaiters(); }

// POST info（带超时）；429/503 走退避重试，其余 HTTP 错误抛出
async function postInfoWithRetry(body, attempt, raw, retries = MAX_RETRIES, timeout = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const res = await fetch(INFO_URL, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body), signal: controller.signal,
    });
    if (!res.ok) {
      if (THROTTLE_STATUSES.has(res.status) && attempt < retries) {
        clearTimeout(timer); await sleep(backoffMs(attempt));
        return postInfoWithRetry(body, attempt + 1, raw, retries, timeout);
      }
      const err = new Error(`HTTP ${res.status} info ${body.type}`); err.status = res.status; throw err;
    }
    // 响应体读完之前不能解除超时。
    return await (raw ? res.text() : res.json());
  } finally { clearTimeout(timer); }
}

// info 统一入口（经全局限流 gate）
async function postInfo(body, raw = false) {
  await acquireSlot();
  try { return await postInfoWithRetry(body, 0, raw); }
  finally { releaseSlot(); }
}

// 实时研究按实际请求记预算，排队计入截止时间，不隐式重试。
export async function readInfoOnce(body, deadline) {
  if (!["clearinghouseState","frontendOpenOrders","l2Book","metaAndAssetCtxs","candleSnapshot"].includes(body.type)) {
    throw new Error("unsupported_query");
  }
  await acquireSlot(deadline);
  try {
    const remaining = deadline - Date.now();
    if (!Number.isFinite(remaining) || remaining <= 0) throw new Error("deadline");
    return await postInfoWithRetry(body, 0, true, 0, Math.min(remaining, REQUEST_TIMEOUT_MS));
  } finally { releaseSlot(); }
}

// 研究端须在 JSON 数值转为浮点前保留原文。
export function fetchResearchText(body) {
  if (!["userFills", "userFillsByTime", "userFunding", "clearinghouseState", "allPerpMetas", "spotMeta"].includes(body.type)) {
    throw new Error("unsupported_query");
  }
  return postInfo(body, true);
}

// 当前持仓 + 账户保证金（marginSummary.totalMarginUsed / assetPositions[].position.marginUsed/unrealizedPnl）
// dex 参数区分 native perps (dex="") 和 HIP-3 index perps (dex="xyz"，股票代币)；两者持仓独立存储，须分别查
export const fetchClearinghouseState = (address, dex = "") => {
  const body = { type: "clearinghouseState", user: address };
  if (dex) body.dex = dex;
  return postInfo(body);
};
// 现货余额（balances[].total/hold）；判断「账户是否清空」必须结合它，否则「合约平仓转现货」会被误判成清仓离场
export const fetchSpotState = (address) => postInfo({ type: "spotClearinghouseState", user: address });
// 逐笔成交（含 closedPnl / fee / dir / time），单次上限 2000 笔
export const fetchUserFills = (address) => postInfo({ type: "userFills", user: address });
// 按时间翻页拿历史成交（单次仍 2000 上限，startTime 递增翻页）。
// startTime 为 0/null/undefined 时回退到 fetchUserFills——HYPE API 的 userFillsByTime 在 startTime=0
// 时可能返回截断数据（实测某帐号漏了近 7 天 200 条 fill），无时间过滤的 userFills 更可靠。
export const fetchUserFillsByTime = (address, startTime) =>
  startTime
    ? postInfo({ type: "userFillsByTime", user: address, startTime })
    : fetchUserFills(address);
// 资金费历史（startTime 起；逐条 delta.usdc 正=净收/负=净付），用于真实 PnL 修正（不在 closedPnl 内）
export const fetchUserFunding = (address, startTime) => postInfo({ type: "userFunding", user: address, startTime });

// Watch 和研究共用请求形状，各自保留限流和过滤语义。
export function openOrdersRequest(user, dex = "") {
  return {type:"frontendOpenOrders",user,...(dex ? {dex} : {})};
}
