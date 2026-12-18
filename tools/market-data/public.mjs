import { readFileSync } from "node:fs";
import { readInfoOnce } from "../../service/lib/hyperliquid/index.mjs";

const {body,deadline} = JSON.parse(readFileSync(0,"utf8"));
if (!["l2Book","metaAndAssetCtxs","candleSnapshot"].includes(body.type)) throw new Error("public_only");
if (process.env.HTTPS_PROXY) {
  const {ProxyAgent,setGlobalDispatcher} = await import("undici");
  setGlobalDispatcher(new ProxyAgent(process.env.HTTPS_PROXY));
}
process.stdout.write(await readInfoOnce(body,deadline));
