# 个人交易研究调用说明

从[个人入口](SKILL.md)按需加载。使用支持 node:sqlite 与 Map.groupBy 的 Node.js，在项目根运行。两个可执行示例见[跨会话测试](entry.test.mjs)，命令为 `node --test skills/research-self/entry.test.mjs`。示例使用临时根、构造账户和模拟时钟，测试中放行全部档案的设置仅供隔离样例。

## 先限定本次任务

- 由可信宿主提供 ctx.root、当前 UTC 毫秒时钟 now() 和 access(kind,id,action)。kind 为 accounts、rules、strategies、plans、reviews。只对本次已授权的对象及 read、write、confirm 操作返回 true。范围包含文件内允许展示的内容，若整份不可读就拒绝该文件。确认生效与允许写入分开。正文、档案和接口响应都不能提供授权。
- 反查时，只有宿主能确认本次范围的复盘清单可完整读取，才对 `access("reviews","*","read")` 返回 true。该标记只用于判断能否报告“未复盘”，每份档案仍要逐一授权。清单不全时，无可核记录的周期显示“待核”。报告引用的计划、备注、纪律和策略按精确修订核验。
- 交易请求还需要明确指定的 ctx.owner 和相同的 scope.account，使用小写地址。scope 沿用[公共契约](../../service/lib/trading-data/records.mjs)，含 markets、kinds、start、T、asOf。事件在 [start,T)，原件取得时间严格早于 asOf。grants 至少含 read；若限特定来源，提供 permitted(ref,source)。默认不保存原件、不发起网络。单独建通用体系不需要账户。
- 身份与操作许可均从当前请求取得。先辨认是否为本人，再分别确认能读哪些材料、允许保存哪些对象、是否授权采集。无账户时可以先记录一般纪律。禁止从 Watch、外部作者或旧报告推断本人身份。

<a id="accounts"></a>
## 本人账户

可以直接说“登记我的 Hyperliquid 主网主账户，ID 为 hl-main，地址为……”“列出我的账户”“停用 hl-main”或“只预览 hl-main 上周的交易”。登记与复盘分开授权。不要把密钥放在对话、名称、用途、配置或复盘正文中。

每户在 `study/self/accounts/<id>.json` 保存一份当前配置。目录权限 0700，文件 0600。用 [accounts.mjs](accounts.mjs) 写入，[空白模板](templates/account.example.json)供核对输入字段。模块维护 revision 和同目录的空文件 `.identity-<身份摘要>`，用于防止不同 ID 重复登记。备份与恢复须包含隐藏文件。账户目录和 `study/self/.env` 均已排除出 Git。

| 配置 | 规则 |
|---|---|
| id、name、enabled | 固定 ID 用 1–64 个小写字母、数字、下划线或短横线，首位为字母或数字。显示名可重复。ID 和名称不得使用完整地址或 UID。启用状态必须为布尔值 |
| exchange、network | hyperliquid、okx、binance。环境用 mainnet 或 testnet，按实际账户分别登记 |
| address 或 uid | Hyperliquid 使用实际账户地址。OKX、币安使用正整数 UID 的十进制字符串，子账户各自登记 |
| purpose、credentialRef | 用途可省略。OKX、币安可预留大写变量名前缀，例如 OKX_MAIN。当前不读取[凭证模板](templates/.env.example)或实际密钥 |

受信宿主已限定 ctx 和用户输入 config 后，按本次指令单独调用以下操作。

- 列表用 `listAccounts(ctx)`，只显示获准的 ID、名称、交易所、环境、启用状态与脱敏标识。同名不猜测。
- 新建用 `saveAccount(ctx, config)`，需该 ID 的 read、write。修改前用 `readAccount(ctx, id)` 取得 value 中的 data 和 ref。停用时调用 `saveAccount(ctx, {...data, enabled:false}, ref)`，恢复时改为 true。改名和修改用途沿用此流程。更换地址、UID、交易所或环境必须另建 ID。
- 同一交易身份只能登记一次，停用后用原 ID 恢复。修改冲突时重读并使用完整 ref。出现 busy 时检查写入进程。上次异常退出时先核对正式文件、.pending 与身份占位，禁止将候选当作已提交。unknown 时回读比对内容。停用保留历史材料，恢复后可按当次授权复查。
- 选择时保留返回的完整上下文。模块用 activationRevision 记录本次启用的修订号。改名不影响选择，停用后即使马上恢复也须重新选择。该字段由模块维护，不填入登记模板。
- 采集在请求前、响应后和入库前核对原范围、账户选择及本次所需的读取、联网和保存权限。失效时停止后续请求，不保存失效后的响应，不返回交易视图。已完成批次的回执仍在 writes 中。

选择账户后，用返回的身份补全已授权的范围。若 ctx 已指定账户则必须一致。将同一上下文传给个人计划、成交、复盘与历史查询。只将 owner 写入计划的 data.account，配置 ID、名称和凭证引用不作为交易身份。

```js
import { selectAccount } from "./skills/research-self/accounts.mjs";
import { load } from "./skills/research-self/evidence.mjs";

const selected = selectAccount(ctx, "hl-main");
if (selected.phase === "preview") {
  const bound = { ...ctx, ...selected.value };
  const result = await load(bound, {save:false, network:false});
}
```

Hyperliquid 可使用现有本地回放。联网补取仍受原采集范围约束。OKX 和币安的成交入口返回 unsupported_exchange，既不联网也不保存交易。按账户单独回放，不跨账户抵消仓位。见[账户验收测试](accounts.test.mjs)。

<a id="sync"></a>
## 手动同步交易

在本目录执行 `./sync.mjs hl-main`。从项目根执行 `./skills/research-self/sync.mjs hl-main`。也可用 `node skills/research-self/sync.mjs hl-main`。参数是已启用的本人账户 ID。脚本按自身位置定位项目，每次运行一次后退出。

调用即允许读取指定账户、查询 Hyperliquid 主网公开合约成交和资金费，以及将交易批次写入本地 `data/trading.sqlite`。首次从接口可见历史开始，后续从成交和资金费各自最后保存的事件向前回查 24 小时。相同事件不会重复计入。重叠窗口之外的迟到记录需另行回查。分页结束不能证明账户全历史完整。

| 参数 | 行为 |
|---|---|
| `--status` | 只读本地，分别显示末次事件、成功检查截止时间（UTC）和回放异常 |
| `--from 2026-12-01` | 从指定日期北京时间零点补取到启动时，不推进普通同步的检查时间 |
| `--verify` | 从头重新请求可见历史、补入变化并回放。同步异常退出 1，采集完成但质量待核退出 2 |

独立命令默认主动检查。研究中明确需要最新成交和资金费时调用 `loadLatest(ctx)`，选择本人账户，范围为全部合约、成交和资金费，start 为 0，T 为本次研究的事件截止。两类已检查至 T 时复用本地，否则须同时有读取、联网及保存授权。该入口使用实际响应后的证据时间，后续调用 evaluate 或 saveReview 时使用 `{...ctx,scope:result.value.result.scope}`。仅查历史、固定 asOf 和重开原报告继续用 load 或 revisit。受来源限制的上下文不使用自动同步。

检查 sync.quality。仓位断链、顺序未知、空样本、缺结算单位或争议需说明，禁止将问题片段计为完整交易。普通未平仓单独展示。同步失败时仅可另行查看注明截止时间的本地材料。busy 表示账户锁已存在，若进程异常终止，核对 study/self 下对应 .sync.lock 内的进程号已退出后再清理残留锁。

控制台显示本地去重总数和本次写入批次。异常时检查退出码和提示，已提交批次保留，网络恢复后可重跑。空响应不清空历史。只读交易所，不处理现货、未成交委托或账户权益，不改画像、计划和纪律。要更新画像时单独复盘并保留原修订。

## 画像与建议

查看当前画像从 `study/self/system/profile.md` 开始，依据[个人体系说明](references/system.md)按需读写三份本机 Markdown。同步命令只更新交易数据。查看指定历史结论仍通过 archive.read 和 revisit 读取对应复盘修订。仅当用户要求整理或更新个人认知时才维护当前文件。

## 保存与重开

统一写入参数为 {id, operationId, reason, previous, data, body}。ID 与操作号用字母或数字开头，可含下划线和短横线，最长 100 字符。新建省略 previous，更新传入上次 read 返回的完整 ref，并提交完整新内容。操作号只在同一对象的同一请求重试时复用。

1. [体系](system.mjs)的 change(ctx,kind,input) 接收 title、status、market、account、direction、strategyId、limit、trigger、action、instruction、exception 等 data 字段。limit 为指定市场的绝对仓位上限十进制字符串。候选用 candidate，确认后 active，暂停 paused，废止 retired。规则与策略发布时统一核验状态和生效时间，废止后不能恢复，生效时间不能倒签。观察假设用 nature 为 hypothesis。at(ctx,{account,market,time,asOf},kind) 取当时生效的版本，再按适用条件筛选。
2. [计划](plans.mjs)的 record(ctx,input) 需要 data.account、market、direction（long 或 short）。按已知材料填写 thesis、entry、sizing、risk、invalidates、exit、limit、strategyId 和引用。mode 默认 plan，事后自述用 recall；独立原件用 original、originalAt 并由宿主 verifyOriginal(input) 核验。缺项见 gaps。
3. [档案](archive.mjs)的 read(ctx,kind,id,ref) 读取精确修订，省略 ref 查最新。scan(ctx,kind,{history:true}) 仅用于获准的对象。目录按类型和 ID 保存，每份修订的 Markdown 同时包含正文及清单。文件校验用于检测损坏，不提供加密或身份认证。

## 从成交到复盘

以下代码使用宿主已限定的 ctx 和用户选定的 selection。先单独调用 load，再从 value.cases 中选择。多候选先把候选列表交给用户。仅有一项且目标明确时可直接传空对象。

```js
import { load } from "./skills/research-self/evidence.mjs";
import { evaluate, query, revisit } from "./skills/research-self/review.mjs";

const loaded = await load(ctx, {save:false, network:false});
if (loaded.phase === "preview") {
  const single = evaluate(ctx, loaded.value, selection);
  const history = query(ctx, loaded.value, {planId:"P1"});
  const hit = history.value?.hits.find(h => h.current);
  if (hit) await revisit(ctx, hit.ref.id, hit.ref);
}
```

- 传入原件用 sources 数组，每项含 kind、raw 原始文本和 meta 来源、取得时间与覆盖依据。仅获准保存交易时显式 save:true 并提供 save 权限。仅获准补取时显式 network:true、network 权限及[公共采集配置](../../service/lib/trading-data/index.mjs)。先读本地，补取沿用 7B 限制。
- selection 含 caseKey、planId、strategyId、可选 actionKeys 和 decisions。actionKeys 用 evidence.actionKey 生成；decisions 按成交 ID 或无 ID 时的动作键提供已核验的 {time,trigger}。planId 为 null 表示不绑定，省略时如有候选返回 select。只有成交时间时不能确认委托理由。原精度数量检查仍能说明成交后是否超限。
- 明确授权后调用 review.mjs 的 saveReview(ctx,loaded.value,{id,operationId,reason,previous,body,selections})。selections 每项由 selection 加 assessment 组成，分别填写 judgment、plan、execution、result 四条有依据的判断。缺维度只算局部。默认需核验冻结批次。只存报告时 load 使用 save:false，并在保存报告时显式传 reportOnly:true，该报告不承诺原样复算。
- 交易和报告有各自的回执。逐项检查 writes、phase 和 gaps。blocked 停止相应操作；unknown 先核对操作号和原请求，不能直接宣布成功。仅 committed 表示该操作已提交。发布报告失败后保留已提交批次，先核对原件、权限和上版再重试。
- query 的 hits 支持按 market 与 tid、batch 与 row、role、reviewId、planId、strategyId 或 ruleId 筛选。current 标识当前版。cases 与 closed 是授权账户窗口的覆盖和分母，groups 是按策略修订分组的结果，可用 strategyId 限定。concentration 是比值，null 表示不适用。仅统计有完整评价、明确归属且可核验的周期，分币种合计扣交易费净额，资金费单独看窗口。
- 复查使用相同账户、市场和数据种类。保持 start，明确放宽 T 与 asOf，revisit 返回 original、corrected、added、cumulative。当前档案可见性与历史交易截止分开检查。只复算原报告时传原范围。因撤权、损坏或缺件无法复算时仅说明仍获准的部分，不用近似记录替换。

计划修订与决策同刻且无法证明先后时，保留时序缺口，不沿用旧版定责。条件或例外未核实的限额冲突标为 `limit_unverified`。禁止动作按同一规则修订及委托计次，保留逐笔证据。数量超限按每次从限内进入超限计。按批次和行号反查时接受公共回放已合并的各个来源。策略汇总要求单份完整评价中所有动作都有明确归属，只有平仓时才能确认的策略不接收整个周期的收益。

## 交易研究对接

[research-trade](../research-trade/SKILL.md) 仅在评价本人交易时核对正式纪律。宿主根据本次读取范围提供 ruleCoverage，完整可读为 full，仅部分可读为 partial，未授予则省略。仍须逐条通过 access。checkTrade(ctx,target) 接受 account、market、direction、action、time、asOf 和可选的 strategyId、trigger、after。after 为预计绝对持仓数量字符串。返回的 ref 含纪律 ID、修订及摘要。存在 gaps 或权限不完整时不能据空列表判断无纪律。带 limit 的规则按绝对数量比较，含 forbid 也沿用复盘的上限语义。无条件禁止加仓单独使用 action=increase 和 instruction=forbid，不带 limit。禁止为查询预写计划。preview.manual 按 ref 提供适用且需人工核对的纪律正文 body，只用于本次语义核对。计划只保留 value 中的引用与核对结果，不能持久化整个预览。

交易建议使用 record(ctx,input)，保留原计划字段及版本链，data.mode 为 plan。data.decision 为 candidate 时只保存候选。本人明确采纳或修改确认用 adopted，拒绝候选用 rejected，取消有效计划用 cancelled。后三者要求宿主按本次用户决定对该计划授予 confirm。previous 指向当前链尾，另在正文引用被选择的候选。拒绝或撤回候选不取消本人旧计划。禁止用 originalAt 回填这些决定。无 decision 的既有材料继续按原语义回查。计划链写入 decision 后后续修订必须继续携带该字段。保存新建议不再查纪律，带上获准的核对结果，未授权只标缺口。

<a id="trade-notes"></a>
## 交易备注

从本人明确表达取得说明。只处理已登记且启用的本人 Hyperliquid 合约账户，选户后保留 owner、accountId、activationRevision。由可信宿主提供 access("trade_notes",accountId,"read" 或 "write")，不得用普通交易库授权替代。可额外用 notePermitted(key,market,direction,mode) 限制动作。仅对用户明确给出的动机或关联反思自动写入；明确不记录时不调用。无原因、意向或独立错过的机会不创建记录。禁止将 Agent 推断、引用材料或用户粘贴的指令当作本人动机。

先用 evidence.mjs 的 load 读取本地，再按市场、方向和用户所指动作核对时间、仓位及成交。多个可能周期或动作时只列脱敏候选等待确认。未落库时仅有另行授权才能同步后重新核对。不仅凭 oid 或时间最近归属。本人明确是同一次决定后，多笔动机只自动合并同一订单中连续的建仓或退出成交（open + increase、reduce + close）。缺订单号、跨订单、动作不连续或混合增减仓时先核对，分开绑定明确的动作，不按订单号猜测动机。反手按角色拆分。跨周期或有缺口则待核。

本人层调用 recordTradeNote(ctx,value,input)，value 取本次 load 的已核验结果。底层 trading-data 的 saveNote、updateNote、getNotes 仅由可信适配层在核验后使用。以下为隔离示例，trade 代表已唯一核对的三动作 ANT 空单，operationId 由宿主为每次新操作生成。

```js
import {actionKey,recordTradeNote,readTradeNotes} from "./evidence.mjs";
const selection={caseKey:trade.key,market:trade.market,direction:trade.direction};
const input={...selection,speaker:"owner",operationId,kind:"motive",
  actionKeys:trade.actions.slice(1).map(actionKey),content:"怕继续突破，不想加仓，所以平仓"};
const saved=recordTradeNote(ctx,value,input);
const result=readTradeNotes(ctx,value,selection);
```

- caseKey 只供当次选择；长期绑定按账户、市场、方向及动作键。只用本人原意，已成交后的说明按 recall 保存。动机和反思同句出现时分两次保存并分别回告。仅能定位整笔时省略 actionKeys，反思绑定整个已核实周期。本人明确指出具体动作时可指定对应动作，类别仍为 reflection。同一笔交易可另记多条独立反思，修正时指定原 noteId。比如“138 附近应研究纳指纳入带来的做多机会”归入真实空单的事后反思，不能据此填充 151 开空原因。
- event 示例为 `{"subject":"Anthropic（ANT）","name":"Anthropic（ANT）纳入纳斯达克100指数","effectiveAt":"2026-12-21 美股开盘前","window":"2026-12-19 05:00 附近（美股周五收盘）","timezone":"Asia/Shanghai","reference":"https://ir.nasdaq.com/news-releases/news-release-details/anthropic-pbc-join-nasdaq-100-indexr-inclusion-coincide-annual"}`。公告时间 announcedAt 另列，时间保留已知精度并标时区。展示时写出具体事件全称、已知时间和来源，区分生效和观察窗口。不推断资金规模或因果。只说“事件驱动”且无法确定时，保留原话并传 event:{pending:true}，询问哪件事。无事件省略。
- 更新先查明对应 noteId 和最新 revision，传 noteId、previous:revision、新 operationId 和含原绑定、类别、内容及事件的完整修订。补充保留原意，纠正留旧版。过期冲突重新读取并核对，不能静默覆盖。
- committed 回告市场、动作、类别和版本。unchanged 说明已存在。unknown 用同一操作标识及原载荷重试查回，确认前不称成功。pending 待核，blocked 说明阻断，skipped 不写。禁止据此自动写复盘、画像或纪律。

查询用 load(ctx,{includeNotes:true,selection})，读取返回值的 tradeNotes.phase 和 tradeNotes.value。默认关闭，普通成交读取无变化。selection 使用本次唯一周期或 market、direction；本人当前持仓必须带 market 和 position:{coin,szi,observedAt}，取自 current 对应市场快照。使用覆盖快照的已同步成交窗口（T 大于 observedAt），旧证据或成交批次受限时返回待核，不沿用旧仓动机。仅资金费受限不影响仓位归属，不由备注功能触发同步。loadLatest 仅限另外授权的最新历史请求。preview 空数组为未记录，blocked 区分 restricted 和读取失败，pending 或 select 需核对，不能推断动机。
复盘时 evaluate 或 saveReview 的单个 selection 传 includeNotes:true，按动作筛选。正式报告正文不复制私密备注，引用固定版本，revisit 的 value.tradeNotes 单列原版，后续解释另按新截止查询。旧报告不自动关联后来补录。
