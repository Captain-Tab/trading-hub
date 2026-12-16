# 美股研究工具

使用 Python 3.11+ 标准库。在项目根运行 `python3 -B tools/<工具名>/run.py < request.json`，标准输出为 JSON。也可将 tools 加入 Python 模块路径后调用 research_core.call(name, request)。读取时优先指定 version。UTC 时间带 Z，起点包含，cutoff 排除。asOf 可另限本地版本采集时间。输入样例见 [集成测试](../skills/research-company/tests/test_integration.py) 与 [MU 实例](../study/company/NASDAQ-MU-STOCK-USD/research.md)。

## 获取资料

- market-data 与 company-data 共用 instrument、cutoff、可选 version。先查询本地库，检查目标日期和科目。没有可用快照才显式采集。将采集输出对象放入 sourceData，默认预览，加 sync=true 提交完整版本。一次导入应提供需要的完整比较窗口，库中旧版本仍可按摘要读取，不自动把多个版本拼为一条序列。
- `python3 -B tools/market-data/collect.py NASDAQ:MU:STOCK:USD 2026-03-10 2026-03-20` 从 Quiver 历史表格选取 Date、Open、High、Low、Close。网页结构或可达性变化时停止，亦可核对后导入 {instrument,source,adjustment,rows}，rows 各行为 [日期,开,高,低,收]。close 使用页面 Close，排除现金分红再投资。adjusted 只用于四价均按同一口径调整的输入。日线按纽约时区 16 点收盘，提前收盘日填 earlyCloses 数组。由操作者对照交易所日历确认完整性和证券类别。
- `python3 -B tools/company-data/collect.py NASDAQ:MU:STOCK:USD 2025-03-01T00:00:00Z 2026-03-20T00:00:00Z --files facts.json submissions.json`。也可换为 --cik 723125 和 --agent 指明含真实联系邮箱的 SEC User-Agent。来源为 [Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000723125.json) 与 [Submissions](https://data.sec.gov/submissions/CIK0000723125.json)。匹配 CIK、交易所、证券、accession、报告期及单位，公开时点取 acceptanceDateTime。10-Q 利润表取 80 至 100 天，10-K 取 350 至 380 天，现金流按财年累计。8-K 仅采集索引及项目号，正文另行选读。不能识别的自定义科目留缺口。
- 外部原始页面仅解析指定字段。规范化来源入库和复用均经过资料预检，按内容摘要保存在本地 SQLite。只读预览不建库。主键为数据类型、证券身份和版本，重复写入复用。每次更新是一个独立快照。既有库版本不支持时停止。

## 计算与组合

| 工具 | 请求 | 结果 |
|---|---|---|
| market-analysis | instrument、market（行情输出）、period（日数）、cutoff | SMA、样本、相对位置，缺样时只报数量 |
| event-performance | event（id、version、subject、knownAt、evidenceIds）、instrument、market、benchmark（基准行情输出）、cutoff、sessions | 首个严格晚于事件的收盘价至随后 N 个交易日。须传足够行情及覆盖窗口的 holidays、earlyCloses 日期数组，没有特殊日期时省略。sync 需对应行情已归档 |
| financial-metrics | company（公司数据输出）、cutoff | 当前与上年可比期、公式、输入、缺失原因 |
| valuation | method 为 PE、P/S（也接受 PS）或 EV/Sales，period、currency、shares、cases。各 bear/base/bull 写 revenue、multiple、dilution。PE 再填 margin，EV/Sales 再填顶层 netDebt，P/S 直接算股权价值，不扣净债务 | 比例按小数，金额与股数用原单位，输出股权价值、摊薄股数、每股值 |

公司入口 `python3 -B skills/research-company/scripts/research.py < request.json`。kind 默认为 company，填 instrument、cutoff、period（日数）、valuation（自动代入报告股数与净债务）。可选 method 的三关和证伪条件见 test_company.py 中 test_s12。kind 为 comparison 时填 eventId、eventVersion、instrument、benchmark（证券标识）、sessions、cutoff 及日历例外。

inputs 按证券标识再按 market 或 company 分组，每项传 {version} 或 {sourceData}，省略则使用该证券最新归档。sync 和 save 独立，默认均为 false。组合保存输出不可变版本 JSON，已有版本不会覆盖。仅保存外部预览时，版本文件只保留计算摘要、来源、核验时间和不可复用标识，不写入来源库。只复算行情表现不需要调用公司入口。样本代码不包含 API 密钥。

### 复核边界

均线与事件共用 holidays、earlyCloses。按截止前最近 N 个应收盘日计算，缺日不前移。回放 asOf 同时约束行情、披露和 X 原帖采集时间。正常研究入口返回 phase，partial 时先查看 gaps 或错误原因。

Serenity 预期差须独立核实共识来源。method.consensusEvidence 填 kind=consensus、instrument、publisher、uri、knownAt、metric、period、unit、value，consensus.source 使用 research_core.digest(record)。预测、关卡和信号引用本次披露编号。脚本只做离线一致性检查，不能验证发布者声明，不能将新提供的共识用于系统回放。完整调用见 skills/research-company/tests/test_boundaries.py。

<a id="operating"></a>

## 只研究经营情况

从项目根目录预览。默认只使用可见的公司快照。

```bash
python3 -B skills/research-company/scripts/research.py <<'JSON'
{"kind":"operating","instrument":"NASDAQ:MU:STOCK:USD","question":"最近一季毛利率是否超过六成？","cutoff":"2026-03-20T00:00:00Z"}
JSON
```

1. 从 facts 取同季 grossProfit 和 revenue，核对 metrics 中的公式、原值和单位。将 versions.company 固定为 inputs 下对应证券的 company.version。首次没有 claims 时为 partial，analysis.method.questions 给出待核问题，不发布档案。
2. 将核对结果随原请求提交。语义核对时，每个 claims 元素含唯一 id、kind（fact 或 hypothesis）、text、instrument、period、所引原值的 unit 和 refs。每条引用从 facts 复制 accession、version、location 和可选 value，补上 direction（support、oppose、unknown）及 reason。数值主张及 prediction 见[跨来源验证](#claims)。支持与反对并存时程序可输出 conflict。方向来自原文核对，不能直接指定最终 status。
3. 用 alternative 写最有力的替代解释，用 gaps 列关键缺口。缺口使该项变为 unknown，报告保留其余判断。资料齐全但无法区分解释时允许 complete 且结论为 unknown。tests 列出 metric、date、action 及适用的 operator、threshold。到期后在原条件的 review 中填写该项已核实的引用、方向和 checkedAt，时间必须落在检查日开始至截止前。核实反证也能完成复查。若 review 提供 metric，必须与原条件一致。旧 method 的 tests 及各关 gates 也支持 review，关键核对未获支持时不能为绿。
4. 公开时间须早于 cutoff。asOf 另限取得时间且排除临时资料。使用现行方法回看生效前资料时 retrospective 为真。要求当时已生效的方法可传 historicalMethod=true，不可用时会列缺口。
5. save=true 只发布完整结果。未同步的外部输入仅留摘要和引用。复查用 operating- 文件名中的 64 位摘要作为 reviewOf，沿用原问题、稳定主张编号和更晚的 cutoff。analysis.review 列出新增披露和判断变化。系统回放同时限制旧报告的依据，旧版快照尚未取得或只有未同步摘要时返回 partial，不展示旧结论。见[可执行请求示例](../skills/research-company/tests/test_operating.py)。

<a id="discovery"></a>

### 补缺、异常与候选

`kind=operating` 在有可见财报时自动输出 `analysis.health`。完整估值报告在顶层返回 `health`。单项主张、补缺、指标覆盖各有自己的状态。用 `requiredMetrics` 指定本题必需的 metrics 或 health.values 名称。缺少任一项时经营报告为 partial 且不能归档。默认不强迫每个问题都有全套指标。

下面的示例需要替换成已核实的目标财季和窗口。只有本次已授权免费外取才由宿主传入 `--allow-public-sec`，使用已有的 research_collect 环境。无此参数只查本地。

```sh
python3 -B skills/research-company/scripts/research.py --allow-public-sec <<'JSON'
{"kind":"operating","instrument":"NASDAQ:NVDA:STOCK:USD","cutoff":"2026-12-15T09:00:00Z",
 "question":"经营利润有多少转成现金？","business":"fabless_designer","discover":true,
 "requiredMetrics":["cashConversion"],
 "supplement":{"period":"FY2027-Q3","documentType":"10-Q","since":"2025-09-01T00:00:00Z",
               "fields":["revenue","netIncomeTtm","cashConversion","receivablesGapPp"]}}
JSON
```

- 需已登记公司实体的精确代码别名，以及唯一匹配的已启用、核验通过、公开且有 published 的 SEC 入口。也可用 endpointId 替换 period 和 documentType。仅支持 10-Q、10-K 及其修订。缺少联系配置、入口或授权时报告限制。fields 与 requiredMetrics 合并检查，两者均省略时默认 revenue、netIncome。自动选择最多检查 500 个匹配入口，超出时指定入口。显式 local_only、asOf、已固定版本、外部输入、核验、复查、保存与同步均不触发外取。
- 本地满足时不联网。补缺先预览再按清单提交，临时读取同一 CIK 的 Submissions 和 Company Facts，最多两个请求。仅投影授权窗口内的财务快照，不保存原件。仅在目标申报匹配且所需字段增加时使用新快照，不跨版本拼表。复用时移除 supplement，将 supplement.sourceData 与 versions.company 放入 inputs 下对应证券的 company.sourceData 和 company.version，再带 claims 核验。
- 424B4 支持人工核对后的单季实绩，要求 basis 为 actual、location 指定表名。可在同一申报中附 comparatives 数组，各项包含 period、values 与可选 expenses。备考列分开分析，不进入实绩序列。比较期事实用 `comparatives/日期/科目` 定位。参见[真实摘录和隔离测试](../skills/research-company/tests/test_discovery.py)。
- 滚动金额按最近全年，或全年加本年累计减上年同期累计，核对财年起点与连续性。招股书净利润只累加连续四季。招股书 cashFlowYtd 可在年末比较列提供完整年度数，按同申报内全年与前后两期累计桥接，收入四季连续且同窗时另给 cashFlowMarginTtm。现金转换为滚动经营现金流除以正净利。应收、存货同比增速减收入同比增速以百分点表示，其他比率为小数。缺失值不补零，alerts 仅提示核查。当前通用筛查采用增速差至少 20 个百分点、负债占资产至少 85%、现金转换低于 0.7，不能作为行业安全线或买卖条件。
- leads 按收入与利润率、盈亏转折提示研究方向。discover=true 另查本地最多 20 条资料的明确实体标注，返回最多 5 家共同提及公司、资料版本与获取 ID。仅用于候选，不读取其他公司财报。历史 asOf 不使用当前实体映射。空结果不能证明不存在其他机会。

### 本次披露摘录与反推

Agent 从通过预检且已读的原表摘录，纳入 company.sourceData 同一申报再固定版本。工具校验结构、时间和计算，语义、同名实体及是否实际下单需要回到原文核实。以下为结构示例，金额按美元原值。

```json
{"expenses":{"Infrastructure":{"kind":"operating","value":4100000,"unit":"USD","start":"2026-07-01","location":"Quarterly expenses, actual"}},
 "relationships":[{"name":"Example","role":"technology","location":"Infrastructure, paragraph 2"}]}
```

- expenses 在申报主列及招股书比较列填写，用同一原科目和性质对齐相邻两季或连续两年。operating 为经营费用，noncash 与 oneOff 分别为非现金与一次性项。重叠的调整项目不能直接加总。health.expenseChanges 返回差额、费用率和原表定位。仅经营项且收入增量为正时计算 shareOfIncrement。分项缺失不补零。该比率不代表单个客户毛利或特定供应商收入。
- relationships 在申报层按 supplier、customer、competitor、technology、alternative、investor、partner 标注原文关系。discover 合并截止前可见申报中的摘录候选与独立的本地共同提及，披露候选按名称和 ref（申报、时间、位置、版本）复核，不能依赖本地实体 ID。analysis.followUp 引用已有方法卡。无自动全文抽取、跨公司外取或自动投资评级。
- 补缺阻断原因区分 host_authorization_required、local_only、unsupported_document_type、issuer_unresolved 与 no_matching_sec_endpoint。缺少原始申报时不得用角色推断补财务指标。复查返回 newAlerts 和 noLongerFlagged，后者只说明未触发。
- valuation 可另传 cutoff 和 referencePrice，字段为 value、currency、asOf、source。使用同币种、截止前正价。返回各情景 returnRatio 和 implied，收入 revenue 固定倍数、股本及适用利润率，净利率 netMargin 仅对有收入的 PE 反推。正股权价值下 dilutionLimit 为相对原股本的总变动率，负值说明原股本已无法覆盖价格。EV/Sales 用基准股权价值加净债务反推。完整报告从完整窗口的 close 行情取得基准价，不接受外部覆盖。缺价或复权行情只给正向估值。反推均为条件假设。

<a id="opportunity"></a>

### 关联线索与优先研究复核

以下均用于 `kind=operating`、`discover=true`。示例为构造材料。

1. 同一申报可附 `"passages":{"Supply note":"We purchase optical modules from Atlas Optics and Northstar Systems."}`，键为实际章节，值为已核原文。保留英文采购、供应商列表、部分设备品牌和中文采购句中的名字，跳过部分否定和假设句。结果是有遗漏和误命中风险的 `textLead`。复查原句、主体与时间后再给关系定性。正文变化需要重新固定版本。临时摘录不传 sync。
2. 在本次可读范围内，`readLocalText=true` 另查本地资料正文。仅取明确标注目标的截止前资料，锁定 ID、版本、获取 ID 和摘要值。最多查 20 条，每条最多 20000 字符，截断即跳过。正文线索和共同提及合计最多 5 个本地候选，申报线索另计，asOf 跳过当前映射。未开启时只查共同标注。不会为候选发起外部请求。
3. 复查申报用 `facts` 的 accession、version、location。正文位置为 `passages/章节/字符偏移`，从零计。已有关系的 `ref.location` 保留原表位置，引用改用 `ref.factLocation` 对应的 `relationships/序号`。对核实后的具体关系给出 direction 和 reason。仅有本地提及或投资关系时，不能用来确认业务联系。
4. 优先研究关联方时，第二轮带 claims 和以下字段。driver 和 link 分别指向有数值条件及单位的经营主张、候选同名同位置的申报关系主张。两项均须为获支持的 fact。其他字段写清传导、最强替代、定价依据或缺口、反例和改判条件。

```json
{"opportunityReview":{"candidate":"Atlas Optics","driver":"sales","link":"supply",
 "transmission":"订单到毛利仍需核对份额和调价条款","alternative":"Northstar Systems",
 "pricing":"无可比价格，只排核查顺序","counterexample":"单价下调抵消销量增长",
 "revisit":"下一次分部毛利披露时复查"}}
```

`analysis.opportunityReview` 返回检查结果。缺项、引用错配或反证会使复核为 partial 并阻止保存。complete 仅表示字段及两项引用通过检查。因果关系、替代方案强弱与估值仍需研究者判断。单项经营查询及零候选预览可省略该字段。

#### 供货方向与候选自身经营

研究具体供货关系时，经营请求的 instrument 固定为候选，candidate 填该证券的标识符中代码或快照公司名。给上例的 opportunityReview 增加可选 supply，role 是候选相对 counterparty 的角色，取 supplier 或 customer。以下两种写法都要证明 BETA 向 ALPHA 供货，driver 始终引用 BETA 自己的同窗经营指标。

| 关系由谁披露 | supply | link 指向的原表 |
|---|---|---|
| BETA | `{"role":"supplier","counterparty":"ALPHA"}` | BETA 申报中 ALPHA 为 customer |
| ALPHA | `{"role":"supplier","counterparty":"ALPHA","disclosedBy":"NASDAQ:ALPHA:STOCK:USD"}` | ALPHA 申报中 BETA 为 supplier |

先按各自权限预览两份快照。把双方的原始主张放在同一个 claims 列表，各自写明 instrument、period、唯一编号及自己的 accession、version、location。外部披露方须在 inputs 的对应 company 下显式固定 version，临时摘录另带同版 sourceData，回放仅用当时已存版本。复核只读该版本，不替另一家公司补缺或同步。即使候选已入库，对方使用临时原文时也只归档摘要和引用，不能据此回填历史。名称只按原名或已核证券代码匹配，不猜别名。候选自己披露时 counterparty 须与关系行的名字匹配。纯线索须先回读并绑定明确的 relationships 记录。

成功匹配的关系在复核结果中保留 disclosedBy、role、counterparty、section、period 和原始引用。即使经营缺证也保留已核关系。section 供回读产品与合约有效期，period 为申报期间。仍须逐项核查同一产品、业务有效期及候选实际收益。缺少 supply 的旧请求维持原通用复核语义。

复查带供货核验的旧报告时，按上版候选和披露方分别重读原截止的固定版本。即使本次删去合同主张也要核对旧依据。旧版已入库时只读原快照。旧版为临时材料时，本次须获准重新提供同版原件。当前仍用同版时复用该公司输入的 sourceData，换版时将旧件放入同一 company 下的可选 priorSourceData，当前版本仍用 version 和 sourceData 或库内版本。旧件只用于复核，不随本次 sync 入库。回放不能使用临时依据。旧件缺失或摘要不符时保留可核实的当前事实，报告为 partial，不发布复查版。

#### 本地正文读取范围

`analysis.candidates` 中的本地候选按首次出现排序。同一材料先看正文，再看共同提及。可见企业全名或登记别名完整匹配（忽略大小写）且唯一时，正文与共同提及按实体 `id` 合并。同名不同 ID 分开。匹配不唯一、查询不完整或未登记时，按原名忽略大小写保留待核线索，占一个名额。企业身份匹配不能证明业务关系。

词内点号属于名称，例如 `Atlas.com` 不能按 `Atlas` 绑定。名称唯一指向研究主体时排除自身，与其他企业重名时保留待核正文。

首条依据保留 `name / relation / ref / question`，后续依据按发现顺序放入可选的 `additionalEvidence` 列表。按各自的 `ref.id / version / acquisitionId` 取回材料。正文另核 `digest` 和字符偏移 `offset`。同篇本地正文中同名的不同命中位置分别保留，同一原件只计一个来源。调查路线按名称提示，不用于统计企业数。申报段落仍按名称保留首次命中。

仅开启 `readLocalText` 时返回 `analysis.localText`。先看此处的 phase，再解释本地正文为什么没有产生线索。

| 状态 | 判断依据 | 交付说明 |
|---|---|---|
| complete | listed 和 read 均为 0 | 截止前本次查询没有匹配的本地资料 |
| complete | read 大于 0，未产生本地正文线索 | 已查这些正文，未命中相应名称 |
| partial | 有跳过项、达到候选上限、有后续页或资料库返回缺口 | 说明已读数量及未查范围，保留已核实的证据 |
| blocked | reason 为 historical_replay、issuer_unresolved 或 query_unavailable | 历史回放跳过当前映射、未能确定主体或无法查询 |

listed 仅计本页明确标注目标的资料，read 计完整取得并通过绑定核对的正文。skipped 按 id、version、acquisitionId 标明截断（truncated）、不可读（unavailable）或绑定变化（binding_changed）。limitReached 表示已满 5 席，补齐当前材料内已入选主体的依据后不再读下一条，hasMore 表示仍有后续页，gaps 保留资料库报告的缺口。本页尚未尝试读取的条数为 `listed - read - len(skipped)`。complete 仅限本次本地查询。该状态随经营报告保存，独立于经营主张核验。

<a id="claims"></a>

### 跨来源主张验证

以下为示例字段，按库中真实版本、获取记录和核对结果替换。项目根运行 `python3 -B -m research_analysis`，从标准输入传一份 JSON。只读核验，不补抓、不保存。subject 使用资料的 sourceId 或登记的 entityId。事件用其 subject。公开范围由 cutoff 限定，按系统取得时间回放须加 asOf，两个上界均不含等号。

```json
{"cutoff":"2026-04-01T00:00:00Z","claims":[
  {"id":"statement","kind":"fact","subject":"123","text":"作者曾提及销量",
   "refs":[{"resource":"content","id":"x:1","version":1,"acquisitionId":"a1",
            "direction":"support","reason":"已核实作者及原句"}]}
]}
```

核对“说过”可直接引用原文。核对“说得对”需另加 origin，填 content 的 resource、id、version、acquisitionId 或 event 的 resource、id、version，refs 换成独立资料。语义核对只检查可见性、归属与引用一致性，方向和理由来自原文阅读。重复编号、相同原件摘要不能独立验证出处。不同文字的转载需要人工核对。

核对财务指标时，将以下单项放入上文 [operating](#operating) 的 claims。用预览 facts 的 accession、version、location、period 和 unit 替换示例值。origin 绑定公司代码 MU 的事件或资料。公司证券标识仍使用全名。

```json
{"id":"sales","text":"当季收入超过100美元","kind":"prediction",
 "instrument":"NASDAQ:MU:STOCK:USD","period":"2026-03-30","unit":"USD",
 "origin":{"resource":"event","id":"statement","version":1},
 "condition":{"metric":"revenue","operator":">","threshold":100},
 "refs":[{"accession":"q","version":"公司快照摘要","location":"revenue"}]}
```

fact 也能使用 condition。比较符允许 >、>=、<、<=、==、!=，阈值为有限数字。程序直接读取快照原值，忽略传入的方向与状态。预测必须有 condition 和可核实的 origin。期间指标要求起止日期完整且整个期间晚于发言日，时点指标取观测日，UTC 同日无法区分先后时保留 unknown。保存和 reviewOf 沿用原流程，原件撤销会阻止复查。换条件、来源、类型、单位或期间时使用新主张编号。程序不从原文自动提取阈值。

<a id="sec-archive"></a>

### 复用已归档 SEC 原件

有完整原件读取授权时，把上文 company-data/collect.py 的 --files 参数替换为 `--archive CONTENT_ID VERSION ACQUISITION_ID --cik 723125 --grant original --binding REQUEST_DIGEST`。授权应对应下方请求，将占位符换成实际值，用 research_data.contracts.digest 计算请求摘要。摘要仅绑定授权范围。版本为整数。

```json
{"resource":"content","action":"get","mode":"original","id":"CONTENT_ID","version":1,"acquisitionId":"ACQUISITION_ID"}
```

同一获取记录须包含与 CIK 对应的 Company Facts 和 Submissions 两份完整 JSON。地址、摘要或身份不符直接失败，不联网重试。输出继续交给原有公司工具，另行授权同步。

<a id="expectations"></a>
### 单季合并收入预期差

在经营入口显式提供 `expectations`。以下缺证示例返回 unknown。可执行的完整请求见[历史摘录与构造反例](../skills/research-company/tests/test_expectations.py)的 historical 和 request。

```json
{"kind":"operating","instrument":"NASDAQ:NVDA:STOCK:USD","question":"本季合并收入与事前预期相差多少？","cutoff":"2025-02-28T00:00:00Z",
 "expectations":{"target":{"instrument":"NASDAQ:NVDA:STOCK:USD","year":2025,"quarter":4,"start":"2024-10-28","end":"2025-01-26","scope":"consolidated","currency":"USD","metric":"revenue"},"events":[],"consensus":[]}}
```

- 目标限定 Nasdaq 美元股票，季度起止均包含。先按发行人财历核季度，特殊 16 周实绩必须有独立单季表列和 weeks=16。不要把年度值、累计值或净销售额当作合并收入。
- events 填实绩列表，kind 为 preliminary、actual 或 restated。初值缺失时传 missingEarlier=true。仅核过指定新闻稿时，event 传该次原始版本号，输出 coverage=specified。已查过更早披露才能按最早可核版本交付，并在解读注明检索范围。consensus 按独立提供方分列，指定 provider、version 时不回退。
- 临时证据为 `{"record":记录,"digest":research_core.digest(记录)}`。记录含 target、kind、publisher、uri、location、excerpt（含原数的必要片段）、version、published、value 与 unit。value 使用十进制字符串，unit 取 USD、thousand、million 或 billion。可补 timeSource、revised、sampledAt、acquired。时间用带偏移的 ISO 时间，只有日期时另给 offset（Z 或 ±HH:MM），按整天的最晚可能时间判断。共识另填 provider 和 grade（snapshot 原始快照，reported 具名转述）。缺少 sampledAt 或其值为 null 时，共识引用在 refs 和 history 中以 `samplingStatus="unknown"` 明示，不用报道时间代替采样时间。sampledAt 只有日期时同样使用 offset，须能证明整天不晚于该版本的最早可见时刻。摘要只校验输入一致性。研究者负责核验原表定位、独立性、指标和引用链。
- 资料库证据传 `{"ref":{"id":"…","version":1,"acquisitionId":"…","sha256":"…"}}`，读取当时冻结的完整 JSON 记录。asOf 禁止注入当前摘录或套用最新映射。不能从纯文字旧件恢复当时的结构化绑定时列明缺口。原件访问、外取、同步与报告保存各自授权。
- 预览见 analysis.expectations。actual、revisions 和 comparisons 分列。compared 给原值、百万美元金额和带符号差额，ratio 为比例，展示时乘 100。incomparable 表明已知错配，unknown 列出缺口。未请求的定价不阻塞经营比较。原主张、财报和必需项的缺口仍阻止报告保存。

同一请求可另传 guidance 与 forecast 列表，证据格式相同，kind 用对应类别。省略的类别不要求补齐。明确传空列表表示用户要求该项但缺证。

- guidance 仅采用与实绩发布方一致的记录。混入第三方时逐条排除，保留公司的有效指引及撤回。点值用 value，百分比区间用 value 和 tolerance（2 表示上下 2%），直接区间用 low、high，撤回用 withdrawn=true。保留原版和最后一版。区间的 difference 相对中点，boundaryDifference 表示高于上限或低于下限的带符号距离，区间内为零。
- forecast 以 observation 固定观察编号，condition 保存原始条件，frozenAt 固定事前版本。研究者核对证据后才可标明 met=true。改阈值或改期另立编号，无法确认条件时列为未知。逐个 observation 判断，某一编号只有晚到版本时单列不可比，保留其他有效结果，报告仅预览。同一编号已有合格版本时，排除晚到记录不影响该项。实际示例见 test_e06 和 test_e13。

固定公司快照的实绩也可在 events 传 `{"companyVersion":"快照摘要","accession":"申报编号"}`，只取目标起止日一致的单季实绩。10-Q/A 只能提供修订依据。申报时间不代表最早新闻稿时间。明确指定该申报时 event 填申报编号。

**版本核对**　提供方和发布方名称比较时忽略大小写及首尾空白，引用保留原名。不自动合并别名。初报网页改写时，保留初次发布时间及修订时间。找不到初版就暂停首次偏差和定价，找回后按原时点计算。后续重述无法换算时在对应 revisions 项标明 changeMissing，保留原偏差，整份报告仅预览。默认选版前排除缺原值、量级不明或不独立的共识，明确指定版本时不回退。指引按版本合并，等值保留各处引用，同版数值或撤回状态冲突时该版未知。

**复查**　reviewOf 需覆盖原比较类别、共识提供方及预测编号。先按原截止、本次 asOf 和当前权限重读已存原件，核对摘要后与本次材料去重，一起确定首次披露和各项基准。临时依据须重新提交原记录及摘要，不能用于回放。共识旧版可在 history 中核对。原观察编号绑定冻结记录，修改条件或数值时保留原记录并另加新编号。缺证时仍可查看独立结果，不能发布复查版。

**事前定价**　在公司脚本路径下单独调用 `expectations.pricing_requirements(req, inputs, root)`。req 是原经营请求，复查保留 reviewOf，与经营比较共用首次披露时点。原披露无法核验时暂停定价。sharesAt 仅有日期时在 inputs 提供 offset，整天须严格早于事件。inputs 包含同一个 target、假设可见时间 published、假设出处 assumptionSource、股本日期 sharesAt、股本出处 sharesSource，以及原 valuation 三情景请求（含 referencePrice）。金额与股数保持相同量级。回放仅传指向已冻结定价输入的 ref。调用按最早可能披露时刻限制报价及全部假设，返回原有估值期间与各情景隐含要求，或 missing。测试见 test_e14。

输入、估值、报价或任一情景显式附带 instrument 时，必须与外层证券一致。原有未附带该字段的报价和情景继续沿用 target。
