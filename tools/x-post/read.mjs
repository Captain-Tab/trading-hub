import { json } from "node:stream/consumers";
import { loadSettings, parsePostId, readBalance } from "./client.mjs";
import { run } from "./public.mjs";

const USAGE = "用法：node tools/x-post/read.mjs <链接或 ID> [--thread] | --discover <关键词> | --balance";

async function main([input, ...flags]) {
  if (input === "--balance" && !flags.length) return { balanceUsd: readBalance(loadSettings()) };
  // 标准输入只接受公开读取与纯解析操作，不提供收费请求入口。
  if (input === "--json" && !flags.length) return run(await json(process.stdin));
  const search = input === "--discover";
  if (!input || flags.length > 1 || (search ? !flags.length : flags.length && flags[0] !== "--thread")) {
    throw Error(USAGE);
  }
  const result = run(search ? { action: "discover", term: flags[0], maxRequests: 16 } :
    { postId: parsePostId(input), thread: flags.length === 1 });
  const { rows, ...output } = result;
  const phase = !output.items.length ? "blocked" : output.gaps.length ? "partial" : "complete";
  process.exitCode = phase === "complete" ? 0 : 2;
  if (!search && !flags.length && output.items.length) {
    return { ...output.items[0], phase, requests: output.requests, gaps: output.gaps };
  }
  return { ...output, phase };
}

try {
  const args = process.argv.slice(2);
  console.log(["-h", "--help"].includes(args[0]) ? USAGE : JSON.stringify(await main(args)));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
