// 仅供测试进程预加载。所有地址、成交及榜单均为构造数据。
import { Socket } from "node:net";
import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";

export const NOW = Date.UTC(2026, 11, 16);
export const DAY = 86_400_000;
export const HOUR = 3_600_000;
export const [A, B, C, D, E, F] = [..."abcdef"].map((letter) => "0x" + letter.repeat(40));
export const INFO = "https://api.hyperliquid.xyz/info";
const BOARD = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard";

export function pair(time, size, price, duration = HOUR) {
  const base = { coin: "HYPE", fee: "1", sz: String(size) };
  return [
    { ...base, time, side: "B", px: "100", startPosition: "0", closedPnl: "0" },
    { ...base, time: time + duration, side: "A", px: String(price), startPosition: String(size), closedPnl: String(size * (price - 100)) },
  ];
}

const series = (price) => [9, 7, 5, 3, 1].flatMap((days) => pair(NOW - days * DAY, 100, price));
export const sample = pair(1, 10, 110, 2 * HOUR);
export const recommendedAt = NOW - 14 * DAY;
const fills = new Map([
  [A, series(102)], [B, series(140)], [C, [sample[0]]], [D, sample], [F, sample],
  [E, [...pair(recommendedAt - HOUR, 10, 150), ...pair(recommendedAt + 1, 10, 110), ...pair(recommendedAt + DAY, 10, 98)]],
]);

// 服务有捕获错误后正常退出的路径，未匹配的请求必须使整个回放失败。
function deny() {
  process.once("exit", () => { process.exitCode = 1; });
  throw new Error("离线回放禁止真实连接或未匹配的请求");
}
Socket.prototype.connect = deny;
export const requests = [];
globalThis.fetch = async (url, options) => {
  if (url === BOARD) {
    const leaderboardRows = [A, B, C].map((ethAddress) => ({
      ethAddress, accountValue: "15000",
      windowPerformances: [["month", { pnl: "20000", vlm: "250000", roi: "0.2" }]],
    }));
    return Response.json({ leaderboardRows }, { status: process.env.BOARD_FAILURE ? 503 : 200 });
  }
  if (url !== INFO || options?.method !== "POST") deny();
  const body = JSON.parse(options.body);
  requests.push(body);
  const rows = fills.get(body.user);
  if (rows && body.type === "userFills") return Response.json(rows);
  if (rows && body.type === "userFunding" && body.startTime === rows[0].time) {
    return Response.json(body.user === D ? [{ delta: { usdc: "-3" } }] : [], { status: body.user === F ? 400 : 200 });
  }
  deny();
};

if (process.env.OFFLINE_ENTRY) {
  const NativeDate = Date;
  globalThis.Date = class extends NativeDate {
    constructor(...args) { super(...(args.length ? args : [NOW])); }
    static now() { return NOW; }
  };
  // 限定子进程只能解析临时树内的文件和内置模块。
  const root = pathToFileURL(process.cwd() + "/").href;
  registerHooks({
    resolve(specifier, context, next) {
      const result = next(specifier, context);
      if (!result.url.startsWith("node:") && !result.url.startsWith(root)) deny();
      return result;
    },
  });
}
