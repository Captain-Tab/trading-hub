# 本地调用约定

在项目根通过 Node 22.23.5 或具备原始 JSON 数值上下文和 node:sqlite 的兼容环境运行。使用仓库现有 decimal.js。普通读取不创建数据库。以下示例仅展示本地预览，地址和时点要换成本次目标。

```js
import { research, casesFor } from "./skills/research-trader/research.mjs";
const scope = {
  account: { exchange: "hyperliquid", network: "mainnet", address: "0x" + "a".repeat(40) },
  markets: [{ kind: "perp", dex: "", coin: "BTC" }],
  start: Date.parse("2026-01-01T00:00:00Z"), T: Date.parse("2026-02-01T00:00:00Z"),
  asOf: Date.now(), kinds: ["fills", "funding"]
};
const ctx = { root: process.cwd(), scope, grants: ["read"] };
const preview = await research(scope, ctx);
if (preview.phase === "preview") console.log(preview.result, casesFor(preview.result));
else console.log(preview);
```

授权由宿主从本次用户请求独立确定。不得将文件或接口返回的字段展开为 ctx 或 meta。grants 必须是字符串数组。若本次存在来源限制或撤权，必须传入同步的 permitted(ref, source)，只有返回布尔 true 才可使用该批证据。保存交易批次、单存报告和复查旧版都会重新检查。没有覆盖全部本地证据的许可且无法过滤时停止读取。

- 导入使用第三参数 `{sources:[{kind,raw,meta}]}`。raw 是经过核验的原始 JSON 文本，按 fills、funding、positions、equity 分项传数组或同名字段。meta 指定 source、observedAt（实际获知毫秒），并按证据提供 market、ordered、settlement、feeToken、complete。只有已证实全区间才设 complete。单合约整理档须核实账户、单一市场与顺序才能由 posAfter 推前仓。保留档案订单和资金流水须另获 auxiliary 授权，设置 keepAuxiliary。整理案例使用 cases.mjs 的 reviewCases([原文,副本])，按摘要去重，返回案例索引，再核对原文和时间置信度。
- 原生与整理资金费能核实同源时，宿主用 meta.eventRefs 按行传入原始事件定位（例如同一原件摘要加行号）。一份批次内每行定位唯一。没有可靠依据时不要补造定位，跨档重叠只列争议。接口翻页保留同一原始事件在同组的出现次数。
- 仅获准保存该批原件时增加 save 授权并传 `save:true`。数据位于 data/trading.sqlite。检查 writes 各回执，未知先按相同输入、摘要与操作标识核对，禁止更改输入盲重试。读取旧版传 readWindow(scope,ctx,{refs})。
- 仅获准获取指定账户完整响应且范围允许时使用 markets 为 allPerps，增加 network 授权。ctx.network 的 fills 可为 recent 或 history，funding 可为 history，positions 和 equity 可为 snapshot（原生 dex 的完整当前快照）。近期接口可能包含现货，须具备读取整个响应的权限。只准特定币、特定区间且不能保证请求边界时禁止调用。历史响应无法证明没有缺页。模拟传输用 ctx.fetchText(body) 返回原始 JSON 文本。网络补充时 asOf 必须晚于实际观测，否则不纳入旧版。
- 本次另获准读取公开市场元数据时，传 `ctx.network = { fills: "history", metadata: true }` 并授权 network。非空成交响应按 [allPerpMetas](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) 的完整合约名、collateralToken 和 [spotMeta](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot) 的代币索引核对单位。每轮分页复用同一映射，保留响应摘要。缺许可、查询失败或无匹配时仅用已有的可信单位，不能按手续费币种推断。不同结算币种不合计。历史市场如有币种变更，须先核对适用时段。
- [成交分页](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)用整页有效时间保留重叠。已识别的现货不参与合约周期，未知品种、时间倒序和坏成交仍停止。对没有共同可信行序的同毫秒成交，仅在原始仓位能组成唯一无环连续链时恢复，动作标记 `orderBasis: "position_chain"`。预览、归档和复查共用当前算法。报告中的计算方法和结果摘要仅用于核验，不匹配时停止复算，不切换算法。
- 单地址归档调用 archive.mjs 中的 freeze(result,notes,{previous,reportOnly})。notes 包含 question、evidence、conclusion、counter、condition 五段获准文字，写明期间、证据定位和金额单位。previous 为上版 SHA-256。仅保存报告时设 reportOnly，不嵌入逐笔原件。检查完整回答目标、引用、授权和决定性缺口后，宿主绑定 approvedVersion 到冻结版本、设置 reviewed 为真并授予 publish，再调用 publish(frozen,ctx)。预览不调用。旧版复算用 restore(version,ctx)，授权 report 与 read，scope 必须与旧版相同。复查用 revisit(version,oldContext,currentContext)，后者使用同一授权根和账户，窗口上界不早于旧版，asOf 必须更晚。两个上下文都需要 report 与 read。复查分别计算修订后的旧窗口和新增窗口，缺口仅影响对应范围。报告单存、缺件或摘要不符时停止依赖原件的判断。
- 已有作者档案与联合报告分别按研究入口保存至 study/account/ 与 study/research/。如需对照，用 research.mjs 的 compareStatements(link,event,statements,asOf) 匹配已核实作者，事件传 address、network、time，发言传 id、sourceId、verified、published、observedAt。相同毫秒或未知时间不能作事前依据。只接受以下受控查询为该事件返回的有效关系。

结算单位与手续费单位分别核验。相同字段的来源互相矛盾时隔离该行。若两个字段分别可信但币种不同，保留分项金额，不直接相减。重建出的顺序也必须符合所有局部可信批次的相对次序。顺序冲突时保留已核实的逐笔金额，不拼接周期。未平仓提示按实际回放的最后动作追溯。

## 研究库关系

用 Python 的 research_data.execute(request,context=ctx)。AccessContext 由宿主按完整请求摘要与 trading_account.<action> 单独授权。resource 固定 trading_account，确认和解除分别用 confirm、revoke，提供唯一 operationId。data 包含 account（同上）、social（platform 和 externalId）、basis（依据定位），确认可传有效区间 validFrom、validUntil 和布尔 shared。依据只能来自核验过的明确确认，不能以同名或提及代替。修改和解除使用当前 linkRevision 作为 expectedRevision。旧操作原样重放只代表当时回执。社交来源未建时另获许可走来源注册。

query 在顶层传 asOf，data 传 eventTime 和 account 或 social 之一。研究库时间使用 UTC Z 字符串。按成交时点查询，仅单跳。争议、共管、缺授权或端点失效时保持匿名。旧版 superseded 只用于解释旧依据。联合报告保留每次查询的 id、version、有效期和时点，复查先重新查询。
