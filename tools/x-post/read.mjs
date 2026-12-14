import { loadSettings, parsePostId, readBalance, readPost } from "./client.mjs";

const USAGE = "用法：node tools/x-post/read.mjs <X 帖子链接或 ID | --balance>";
const args = process.argv.slice(2);
if (args.length === 1 && ["--help", "-h"].includes(args[0])) {
  console.log(USAGE);
} else {
  try {
    if (args.length !== 1) throw new Error(USAGE);
    const balanceOnly = args[0] === "--balance";
    const postId = balanceOnly ? null : parsePostId(args[0]);
    const settings = loadSettings();
    if (balanceOnly) {
      console.log(JSON.stringify({ balanceUsd: readBalance(settings) }));
    } else {
      try {
        readBalance(settings);
      } catch (error) {
        // 余额接口不可用时明确提示，查询仍保留自身的 HTTP 错误。
        console.error(`无法提前检查 X API 余额：${error.message}`);
      }
      console.log(JSON.stringify(readPost(postId, settings), null, 2));
    }
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
