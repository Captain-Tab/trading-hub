import { run } from "./public.mjs";

try {
  const args = process.argv.slice(2);
  if (args.length !== 1) throw Error("用法：node tools/x-post/discover.mjs <关键词>");
  const result = run({ action: "discover", term: args[0], maxRequests: 16 });
  const phase = !result.items.length ? "blocked" : result.gaps.length ? "partial" : "complete";
  console.log(JSON.stringify({ ...result, phase }));
  process.exitCode = phase === "complete" ? 0 : 2;
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
