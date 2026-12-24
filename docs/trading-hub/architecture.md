# Trading Hub 总体架构

> **阅读入口**　2026-12-17。本文说明研究任务与合约服务各自怎样工作、数据由谁维护，以及后续在哪一层增加能力。实现状态按本地仓库核对，未核实线上部署。
>
> **当前进度**　第五期[综合研究入口](../../skills/research-agent/SKILL.md)已通过[离线最终验收](2026-12-15-trading-hub-research-agent-final.md)，正式环境 SEC 自动补取尚未验证。第六期已接入 A [单季合并收入预期差](2026-12-15-trading-hub-research-expectations.md)、B [主动发现](../../skills/research-agent/references/discovery.md)与 C [研究复盘](../../skills/research-agent/references/review.md)。行业、币种、宏观与事件研究仍为预留目录。第七期 A 已抽取交易公共能力，B 已接入[外部合约交易员研究](../../skills/research-trader/SKILL.md)。已用 7 个监控地址只读抽查成交分页和回放，历史覆盖与部署仍未验收。C 已接入[个人交易体系与复盘](../../skills/research-self/SKILL.md)，完成[隔离样例验证](2026-12-17-research-self-validation.md)。D1 已支持[本人多账户登记](../../skills/research-self/usage.md#accounts)。

[全景](#overview) · [目录与职责](#modules) · [研究入口](#entry) · [数据流](#data-flow) · [判断与决策](#judgment) · [合约服务](#services) · [案例](#case) · [路线与文档](#roadmap)

<a id="overview"></a>

## 1. 两条业务路径

研究从一个问题开始，交付有来源、时点和缺口的结论。合约服务从交易所的账户变化开始，交付候选名单、持仓告警和模拟对账记录。两条路径可以独立使用。

```text
研究路径 · 已有能力
用户问题 → skills/ 选择任务
            ├─ 材料、账号或公司研究 → tools/ 核验与计算 → 研究结果
            │                           └─ 按需读取公司库与行情库
            ├─ 选择研究问题 → research_knowledge → 证据清单、反例和缺口处理
            ├─ 逐项核对 → research_analysis ← 资料版本、公司事实和人工核对理由
            ├─ 合约成交 → trading-data → trading-analysis → 外部地址研究或个人复盘
            ├─ 个人体系与计划 → research-self → 按授权保留各次修订
            ├─ 资料管理 → research_data → 公共资料库
            └─ 按需获取 → research_collect
                           ├─ 查库，必要时读取外部渠道或本地包
                           └─ 获准保存 → research_data
研究结果 → 经确认保存 → study/

合约服务路径 · 已有能力
SoDEX / Hyperliquid → discovery → 候选报告 → 人工选取并配置
                                             ↓
交易所账户状态 ────────────────────────────→ watch
                                             ├─ 变动通知、快照
                                             └─ 可选信号 → 触发 HYPE-copy 对账
HYPE-copy 读取 SoDEX 目标仓位和 Hyperliquid 行情 → 模拟跟单记录

研究与服务的连接 · 规划
可核验的服务观察记录 → 只读采集 → 归档为研究证据
                                       ↓
研究方法 research_knowledge → research_analysis ← 工具计算结果
                                       ↓
用户目标与约束 ─────────────→ research-agent（第五期）
                                       ↓
                       投资逻辑、风险、研究倾向与复查条件
```

图中从下往上追问三个问题即可定位职责。**证据是什么**由资料库回答，**证据支持哪个判断**由分析模块回答，**接下来优先研究什么**由研究者或 Agent 结合目标回答。当前由研究者和 Skill 组织后两步，部分规则已有代码校验。

<a id="modules"></a>

## 2. 目录与模块职责

第五期由一个通用 Agent 按需组合专业 Skill，复用四个公共模块和已有工具。暂不新增独立的 Python 决策模块。下图同时标注已实现、规划和预留的入口。

```text
trading-hub/
├── research_collect/       信息源登记、按需采集和续办           三期 B
├── research_data/          公共资料、版本、证据和时间线         三期 A
├── research_knowledge/     研究方法、适用条件、案例索引         四期 A · v2 已实现
├── research_analysis/      证据比较、判断与证伪                 四期 B · 已实现
├── service/                交易员发现、持仓监控、模拟跟单       已有独立服务
├── tools/                  可独立调用的采集、核验与计算工具     已实现
├── skills/
│   ├── research-agent/     通用研究、决策支持和关联机会发现     六期 B
│   ├── research-company/   公司研究                             已实现
│   ├── research-trader/    外部交易员画像、复盘与历史复查       七期 B
│   ├── research-trade/     行情、交易选择与判断复查             八期
│   ├── research-self/      本人账户、纪律、计划与执行复盘       七期 D1
│   ├── research-account/   账号研究                             已实现
│   ├── research-source/    资料解读与比较                       已实现
│   ├── research-library/   资料管理与检索                       已实现
│   ├── research-collect/   采集预览、补缺与查账                 已实现
│   ├── research-industry/  行业研究                             预留
│   ├── research-crypto/    加密货币研究                         预留
│   ├── research-macro/     宏观研究                             预留
│   └── research-event/     事件研究                             按需扩展
├── study/                  研究档案与个人交易私档               按授权保存
├── data/                   SQLite 业务库及切换标记              本地运行数据
├── archive/                受管附件，归档时按需创建             按内容摘要引用
└── docs/                   架构、专题设计、操作和验收依据
```

| 用户想解决的问题 | 负责模块 | 主要输入 | 对外结果 |
|---|---|---|---|
| 哪里有官方材料，是否需要再取 | [research_collect](2026-12-14-trading-hub-research-collect.md) | 研究对象、文种、范围、阅读要求、权限 | 采集计划、可用材料、请求和费用、未结缺口 |
| 手上存了什么，当时能读到什么 | [research_data](2026-12-14-trading-hub-research-data.md) | 资料、获取记录、标注或筛选条件 | 内容版本、获取 ID、引用、时间线及覆盖情况 |
| 这类企业应该查什么 | [research_knowledge](2026-12-15-trading-hub-research-knowledge.md) | 方法、行业、公司阶段 | 调查问题、指标定义、证据要求和反例 |
| 现有证据足以支持论点吗 | [research_analysis](2026-12-15-trading-hub-research-analysis.md) | 研究问题、方法版本、可用证据和计算结果 | 分项判断、支持与反对证据、未知项、证伪条件 |
| 投资逻辑是否成立，哪些机会值得跟踪 | [research-agent](#research-agent) | 目标、约束、各对象的研究判断 | 研究倾向、风险与情景、优先级、暂缓原因和复查条件 |
| 行情怎么看、开仓还是等待、持仓如何调整 | [research-trade](../../skills/research-trade/SKILL.md) | 市场、期限、证据截止、授权 | 市场论证、行动比较、失效条件与复查 |
| 这个地址实际做了什么，哪些做法值得验证 | [research-trader](../../skills/research-trader/SKILL.md) | 账户、市场、时间窗与本次授权 | 操作链、分项金额、反例与改判条件 |
| 我为什么开仓、有没有遵守纪律、方法需要改吗 | [research-self](../../skills/research-self/SKILL.md) | 本人计划、当时生效的规则、获准成交和反例 | 四维评价、证据引用、复盘覆盖及修订建议 |
| 哪些交易员值得观察，发生了什么 | [service](2026-12-15-trading-hub-service.md) | 交易所数据、目标配置 | 候选报告、持仓变化、通知和模拟记录 |

<a id="entry"></a>

## 3. 从研究任务选择 Skill 和 Tool

### 3.1 综合研究入口与五个专业 Skill

Skill 决定研究步骤、证据标准和交付方式。单独研究一家公司不要求先找到一个看好它的博主。

| 入口 | 适合的任务 | 主要交付 |
|---|---|---|
| [research-agent](../../skills/research-agent/SKILL.md) | 综合研究、跨来源验证、比较与复查 | 研究倾向、反证、情景、缺口和改判条件 |
| [research-source](../../skills/research-source/SKILL.md) | 阅读原帖、文章、研报，比较不同出处 | 原文与转述的区别、观点、证据和局限 |
| [research-account](../../skills/research-account/SKILL.md) | 研究作者观点变化，或按成交记录复盘交易 | 作者时间线、交易风格、风险和依据 |
| [research-company](../../skills/research-company/SKILL.md) | 独立研究美股公司，或验证一个历史观点 | 财务快照、情景估值、经营证据与市场表现 |
| [research-library](../../skills/research-library/SKILL.md) | 导入、检索、标注、修订、导出和复查 | 可追溯的资料集合和缺口 |
| [research-collect](../../skills/research-collect/SKILL.md) | 维护信息入口、按需获取、查账和续办 | 本次实际读到什么、保存了什么、还缺什么 |

### 3.2 十个 Tool

| 工具 | 负责的工作 | 使用边界 |
|---|---|---|
| [x-post](../../tools/x-post/README.md) | 公开单帖、Thread、Article、关键词发现、账号窗口与续页 | 公开工具独立获取并输出统一 JSON。research_collect 负责本地优先、权限和预算，research_data 按授权归档，分别记录计数、时间线与全文覆盖 |
| [source-check](../../tools/source-check/README.md) | 预检文本、文件和提取内容 | 通过检查不代表陈述属实 |
| [research-collect](../../tools/research-collect/README.md) | 通过 JSON 请求管理入口、预览和执行采集 | 范围、权限、费用与留存策略分别核对 |
| [research-data](../../tools/research-data/README.md) | 通过 JSON 请求读写资料、时间线和版本 | 原件读取、导出、永久清除分别授权 |
| [company-data](../../tools/company-data/) | 按发行人和公开时点取得财报、公告 | 记录申报编号、期间、单位及披露版本 |
| [financial-metrics](../../tools/financial-metrics/) | 计算同口径财务指标和同比 | 缺少可比基期时列原因 |
| [market-data](../../tools/market-data/) | 获取或导入证券行情并保存快照 | 区分证券、市场、币种和复权口径 |
| [market-analysis](../../tools/market-analysis/) | 计算均线、位置与样本覆盖 | 只用已收盘数据，样本不足时标明 |
| [valuation](../../tools/valuation/) | 按 PE、P/S 或 EV/Sales 计算三情景估值 | 结果取决于收入、利润率、倍数、净债务和稀释等输入 |
| [event-performance](../../tools/event-performance/) | 计算事件后的收益、超额收益和回撤 | 市场表现与作者真实盈亏分开 |

根目录的 `tools/` 面向投研调用。`service/tool/` 是服务内部的格式化、去重、快照与通知辅助代码。两个目录的调用方和职责不同。详见[独立投研框架](2026-12-13-independent-research.md)及[美股工具输入输出](../../tools/research.md)。

### 3.3 专业研究的扩展方向

以下目录仅有规划说明，尚无可调用的 `SKILL.md`。现阶段可以使用已有方法和工具回答其中部分问题，报告需说明实际覆盖范围。

| 预留目录 | 将来要回答的问题 | 可复用的能力与边界 |
|---|---|---|
| [research-industry](../../skills/research-industry/README.md) | 产业链哪个环节限制供给，哪些企业受益 | 复用行业方法卡与公司披露，区分单家公司表现和行业趋势 |
| [research-crypto](../../skills/research-crypto/README.md) | 代币供给、解锁和链上活动如何变化 | 复用资料版本与证据核验，区分项目、网络和代币身份 |
| [research-macro](../../skills/research-macro/README.md) | 利率、通胀和流动性怎样影响行业或公司 | 复用公开时间和版本回放，区分初值、修订值和当时预期 |
| [research-event](../../skills/research-event/README.md) | 某次事件如何传导到经营或市场表现 | 复用时间线与 event-performance，另查同期事件和其他解释 |

新增研究方法先扩展 `research_knowledge`，新增计算交给工具，跨对象的验证规则归入 `research_analysis`。有独立、可重复的研究流程时，再启用对应专业 Skill。

<a id="data-flow"></a>

## 4. 一份资料如何进入研究

### 4.1 先明确缺什么，再决定是否获取

```text
对象 + 期间 + 文种 + 需要链接、摘要还是全文
                       ↓
预览本地可见版本、权限、时间范围和完整性
  ├─ local_only 或按过去的 asOf 回放 → 只返回本地可见材料和缺口
  └─ 其余请求按模式判断
       ├─ auto    → 本地已满足时直接返回，有缺口时只补缺
       └─ refresh → 即使本地已满足，也主动复核指定范围

需要补缺或刷新 → 核对入口、范围、费用和保存方式
  ├─ 范围不明或未获授权 → 列出原因，保留缺口
  └─ 获准获取 → 按渠道核验身份、原件和正文
                  ├─ temporary → 本次使用
                  ├─ index     → 保存定位信息
                  └─ archive   → 保存正文及原件依据
```

[采集模块](../../research_collect/) 支持 X、SEC、Trader-Archives 本地包、RSS/Atom、静态网页、PDF 和 Markdown。预览不联网。收费、登录、本地文件读取和持久化分别受授权约束。登记新闻订阅地址不会启动常驻抓取。

[采集计划](../../research_collect/planner.py#L201)区分公开时间和实际获取时间。只指定 `cutoff` 时，仍可获准补采截止前已公开的资料。若 `asOf` 早于或等于当前时间，即使指定 `refresh` 也只查当时已取得的材料。

[资料模块](../../research_data/) 统一处理公共资料写入。已有 X 同步和本地导入仍沿用各自的预算与批次机制。归档文本可在同一进程内复用成功检查指纹，读取仍校验实际摘要、权限、撤销和版本。独立 CLI 进程不共享指纹。

### 4.2 什么放在哪里

| 存放位置 | 保存内容 | 研究时如何引用 |
|---|---|---|
| `data/research.sqlite` | 公共来源、入口、对象、正文、原始记录或可核验片段、获取记录、标注、事件与同步进度 | 用内容 ID、版本和获取 ID 定位一份证据 |
| `archive/` | 按摘要复用的受管附件 | 通过资料库中的相对路径、摘要和状态回查 |
| `data/company.sqlite` | 发行人披露与财务快照 | 按证券、报告期、申报版本复算 |
| `data/market.sqlite` | 行情快照和事件表现 | 按证券、时间窗、基准及复权口径复算 |
| `study/account/`、`study/company/` | 人可阅读的档案和研究结果 | 从结论回到使用的证据、假设与时点 |
| `service/` 的运行状态与日志 | 监控快照、模拟对账进度、通知和运维记录 | 服务自行维护，当前没有自动写入公共资料库的通路 |

**本地切换状态**　2026-12-15 已启用 `data/research.sqlite` 与配套的 `research.active`。Serenity 的 4 条原帖和 4 个事件可回读，仍有 17 条缺口及 1 个未结束窗口。旧库和原件保留，公司库、行情库及报告保持原位。见[切换验收](../../tools/research-data/validation.md#local-switch)和[迁移实现](../../research_data/storage/migration.py)。这些数据库与备份均不进入 Git，其他工作区须单独核实状态。

### 4.3 读到什么就说明什么

- **时间**　公开历史看 `cutoff` 之前已公开的版本。复原系统当时所知，再加 `asOf` 限定实际获取时间。事后验证使用独立观察窗口。
- **完整性**　翻到本地最后一页只表示查询结束。未结游标、缺少正文、时间不明或访问受限仍需列出。账单或提交结果未知时先查账。
- **证据**　同一原帖可以被多个公司引用。第三方中文摘要和立场归入标注，保留原帖 ID。只有摘要时不能声称读过原文。
- **保存**　保存报告、同步新资料和读取原件分别授权。临时材料不能借报告或缓存变成长期可复用的原件。

<a id="judgment"></a>

## 5. 研究知识、判断和决策在哪一步实现

| 阶段 | 负责回答 | 以“存储涨价是否利好 MU”为例 |
|---|---|---|
| 四期 A · 研究知识 | 什么证据有解释力 | 区分售价、出货量、产品结构和成本，列出应核对的披露 |
| 四期 B · 分析判断 | 本次证据能证明什么 | 判断售价变化是否传导到利润，列出其他可能解释及缺失期间 |
| 五期 · 投资决策支持 | 核心逻辑有多充分，哪些条件会改变判断 | 分开评估盈利兑现和市场预期，说明风险、研究倾向与下一步 |

[研究方法库](../../research_knowledge/README.md)按对象、业务和产品阶段给出调查问题。已有 [judgment.py](../../skills/research-company/scripts/judgment.py) 校验显式选择的 Serenity 方法。颜色只反映这套规则的检查结果。

**第四期 B 已接入公司研究。** B1 统一单位、阶段名称、证据引用和复查规则。B2 通过现有公司 Skill 独立研究，按问题选用工具。只问经营情况时可跳过行情与估值。AI 对照原文解释主张，程序复核时点、引用和计算。详见[分析与判断](2026-12-15-trading-hub-research-analysis.md)。

**B3 按主张核对。** 账号、研报和公司指引都能提出主张。资料库校验出处，分析模块区分语义核对和数值复算，公司适配负责证券、财期和口径。第五期由 Agent 结合用户目标和反证安排研究顺序。多条工作流确实需要同一套确定性约束时，再提取成代码。

<a id="research-agent"></a>

### 5.1 第五期 · 通用研究 Agent 与投资决策支持

用户可以直接提出公司、账号、研报或跨对象问题。单项任务仍可使用原入口。综合研究由 `research-agent` 规划任务、核对反例并解释取舍。研究决策是这个入口的一项职责。

```text
目标、研究对象、截止时间与授权范围
               ↓
research-agent 选择需要回答的问题和可用 Skill
               ↓
专业研究 → 方法清单、可见资料、工具计算 → 逐项验证
               ↓
综合主张、反证、替代解释与关键缺口
    ├─ 证据不足 → 保留未知，列出能改变判断的材料
    └─ 证据充分 → 给出研究倾向、适用范围与失效条件
               ↓
研究优先级、下一步与复查条件
```

投资研究按问题需要比较市场预期与实际表现，评估潜在收益和下行风险，并列出乐观、中性、悲观情景及其假设。缺少同时点的预期数据时明确保留缺口。跨对象比较先对齐期间、指标和币种，无法对齐时分列。重复转述不增加证据权重。

追踪关联公司时，`research-company` 从可见申报和本次允许读取的本地资料找线索，`research_analysis` 校验经营主张和申报引用，`research-agent` 回读上下文，比较利润去向、替代方案和反证。[主动发现](../../skills/research-agent/references/discovery.md)还可从行业、产品和交易对方的原文继续查找，逐段核对方向、时间和候选自身经营。发现名字不会扩大权限。证据不足时可以交付零机会。详见[关联机会复核](2026-12-15-trading-hub-research-decision.md#opportunity)。

例如，MU 已披露的售价改善可以支持当季价格传导。若缺少发言后完整经营期的财报和同期市场预期，盈利持续性与预期差仍需分别验证。Agent 可以给出优先跟踪的指标和改判条件。具体进出场、仓位配置、组合管理与交易执行不在本期范围内。

<a id="services"></a>

## 6. service 如何进入整体架构

[服务专题](2026-12-15-trading-hub-service.md)单独说明 Node.js 服务的运行方式与接入边界。SoDEX 和 Hyperliquid 都支持交易员发现、持仓监控和通知。当前模拟跟单只读取一个 SoDEX 目标账户的仓位，按 Hyperliquid 行情和合约规则模拟对账。监控信号只提示状态有变，模拟记录不能证明真实成交。

第七期的交易研究分为数据管理和分析计算两层。

- [trading-data](../../service/lib/trading-data/index.mjs) 负责采集、校验和读取交易数据。获得保存授权后，将不可变批次和分页位置写入本地 `data/trading.sqlite`。
- `trading-analysis` 只计算传入的数据。HYPE-discovery 使用 [metrics.mjs](../../service/lib/trading-analysis/metrics.mjs) 按仓位归零统计交易指标，无需加载研究数据库。research-trader 与 research-self 使用 [replay.mjs](../../service/lib/trading-analysis/replay.mjs) 按账户、市场和方向复原仓位，保留逐笔证据。

账号与地址按 [研究库直接关系](../../research_data/trading_accounts.py) 版本化管理。先有地址或先有作者均可独立工作。身份有争议时只分析地址，多个地址并列展示。单地址报告在 `study/trader/`，原账号档案与联合研究仍分别归入 `study/account/` 和 `study/research/`。参见[调用约定](../../skills/research-trader/usage.md)和[验证记录](2026-12-17-research-trader-validation.md)。

### 个人交易如何复盘

[账户管理](../../skills/research-self/accounts.mjs)在本地 `study/self/accounts/<id>.json` 保存用户明确登记的账户。与 `study/account/` 下的外部作者档案隔离。显示名可变，交易身份由交易所、环境及 Hyperliquid 地址或 OKX、币安 UID 确定。个人账户配置不含密钥，登记不授予采集或原件入库权限。OKX 与币安目前支持账户登记和个人规则绑定，成交接入待独立验证。

[个人入口](../../skills/research-self/SKILL.md)允许从空白体系、未成交计划或历史成交开始。用户指定本人账户后才读取对应的 Hyperliquid 合约交易。计划和纪律按当时可知的修订分别核对。仅有成交时间时，委托动机仍未知。

- **当前画像**　[个人体系说明](../../skills/research-self/references/system.md)约定在 `study/self/system/` 下用 `profile.md` 汇总特征与入口，`experience.md` 对照成功、失败与反例，`suggestions.md` 跟踪建议及验证标准。三份本机私档由个人研究 Skill 按授权维护。历史证据保留在复盘修订中，生效状态以 `rules/` 和 `strategies/` 为准。
- **存储**　交易原件经单独授权进入公共交易库。个人策略与纪律在 `study/self/system/`，计划在 `study/self/plans/`，复盘在 `study/self/reviews/`。这些本地私档排除出 Git。建立计划无需保存成交。
- **[交易备注](../../skills/research-self/usage.md#trade-notes)**　研究交易和个人复盘共用本人入口。经单独授权，首次写入时在现有 `trading.sqlite` 创建 `trade_notes` 表。本人明确说明且成交动作唯一匹配时才记录动机。事后反思单独记录，涉及事件时区分事件名称、生效时间与交易窗口。修正追加版本，旧复盘保留原引用。普通交易查询不附带备注。
- **关联**　复盘记录选中成交的批次、行号、动作角色及对应计划和规则修订。整窗批次用于复算。反查以当前有效修订计覆盖，同笔多次评价只计一次。原件缺失时保留获准查看的报告并说明复算限制。
- **改判**　区分判断、计划、执行和结果。按策略修订及单位检验反例，保留旧结论和新增证据，用户确认后才更新纪律。见[调用说明](../../skills/research-self/usage.md)与[验收记录](2026-12-17-research-self-validation.md)。

研究结论不回写监控配置，不触发交易。新闻、财报和 X 的持续监听属于后续研究能力，当前合约持仓监听不能替代它。

<a id="case"></a>

## 7. 用一条 MU 观点走完整条路径

问题来自[已有 MU 研究档案](../../study/company/NASDAQ-MU-STOCK-USD/research.md)。Serenity 在 2026-03-10 提出供应受限、NAND 涨价可能利好 MU。如何复查这句话？

| 步骤 | 输入与操作 | 可以交付的结果 |
|---|---|---|
| ① 核对发言 | [账号档案](../../study/account/serenity/research-dossier.md)提供作者、原帖和公开时点 | 精确到一条发言，不能推定持仓或完整账号立场 |
| ② 独立研究公司 | 读取当时已披露财报，再单列 3 月 18 日披露的 10-Q | 可以核对涨价机制。该报告期在发言前已经结束 |
| ③ 观察市场 | 按共同交易日对齐 MU 与 QQQ，指定观察窗口 | 可复算价格表现，不能替代后续经营证据 |
| ④ 组织判断（公司） | 将结论拆为供给受限、涨价、利润兑现三个待核问题 | 每项分别列支持、反例和缺口，避免把一次股价变化当成整条逻辑成立 |
| ⑤ 提出复查条件 | 指定下一份覆盖发言后完整经营期的报告 | 给出需要补的指标及复查触发条件，保留原判断版本 |

第五期离线案例核对了原帖、经营事实和复查条件。第六期 C 的 [MU 复盘](2026-12-16-trading-hub-research-review-validation.md)把原判断、到期时可见的证据与以后才披露的结果分开。综合研究先独立形成当前判断，再对照相关历史。明确复盘可先读指定旧版。按[归档约定](../../skills/research-agent/references/archive.md)核验权限与版本，默认仅预览。

<a id="roadmap"></a>

## 8. 交付顺序与专题索引

| 顺序 | 专题 | 判断完成的依据 |
|---|---|---|
| 一、二期 | [账号验收](2026-12-14-account-validation.md) · [公司验收](2026-12-14-company-validation.md) | 原帖和事件可复核，公司可独立研究，历史对照可复算 |
| 三期 A | [资料库设计](2026-12-14-trading-hub-research-data.md) · [离线验收](../../tools/research-data/validation.md) | 版本、权限、撤销、迁移和查询已在隔离环境验证 |
| 三期 B | [采集设计](2026-12-14-trading-hub-research-collect.md) · [采集验收](../../tools/research-collect/validation.md) | 能解释实际取得范围、保存方式、费用和缺口 |
| 三期收尾 | [真实库切换](../../tools/research-data/validation.md#local-switch) | 已完成备份、旧库与原件核对、切换后回读、恢复演练 |
| 四期 A | [研究知识](2026-12-15-trading-hub-research-knowledge.md) | v2 已区分行业、财务筛选和产品阶段。见[Suoha 离线实测与反例](2026-12-15-trading-hub-method-validation.md) |
| 四期 B1 → B2 | [分析判断](2026-12-15-trading-hub-research-analysis.md) | 先统一公共规则，再对公司独立形成带出处、时点和反证的判断 |
| 四期 B3 | [跨来源主张验证](2026-12-15-trading-hub-research-analysis.md#claims) | 独立研究后核对原始观点。未来预测只接受发言后完整观察期的实际值 |
| 五期 · 离线验证 | [通用研究 Agent](#research-agent) · [研究取舍与复查](2026-12-15-trading-hub-research-decision.md) · [验收记录](2026-12-15-trading-hub-research-agent-validation.md) | 能按目标整合证据、解释投资逻辑与风险，说明研究倾向或暂缓理由及改判条件 |
| 六期 A · 经营比较 | [预期差与定价分析](2026-12-15-trading-hub-research-expectations.md) | 首版限 Nasdaq 美元股票单季合并收入，接受可核的具名事前转述。两组公开历史样本已逐例复算，不新增采集渠道 |
| 六期 B · 主动发现 | [发现流程](../../skills/research-agent/references/discovery.md) · [验证记录](2026-12-16-trading-hub-research-discovery-validation.md) | 在本次授权内多轮调查和反证，分别报告经营、预期、价格和关注度。按需复查，不常驻维护图谱 |
| 六期 C · 研究复盘 | [复盘流程](../../skills/research-agent/references/review.md) · [验证记录](2026-12-16-trading-hub-research-review-validation.md) | 在相关研究中检查到期条件，从结论回查原文，从新增证据反查改判及未变项 |
| 七期 A · 交易公共能力 | [共享计算与服务验证](2026-12-16-trading-core-validation.md) | 服务与研究入口共用交易计算，部署状态独立核验 |
| 七期 B · 外部交易员 | [验证记录](2026-12-17-research-trader-validation.md) | 按授权研究外部地址，保留批次、回放与历史复查依据 |
| 七期 C · 个人交易 | [个人复盘与反例](2026-12-17-research-self-validation.md) | 支持事前计划、持仓调整、纪律核对、反查与跨会话复查 |
| 七期 D1 · 本人账户 | [使用说明](../../skills/research-self/usage.md#accounts) · [隔离验证](2026-12-17-research-self-validation.md#accounts) | 支持三家账户登记，Hyperliquid 按指定账户复查，一次一个窗口 |
| 专业扩展 · 预留 | 行业、加密货币、宏观、事件 | 根据独立研究需求逐项启用，事件研究按需扩展 |
| 后续 | 持续跟踪与反馈 | 任务外定时检查与通知尚未接入 |

[服务架构与研究接入](2026-12-15-trading-hub-service.md)可独立推进。各专题中的设计状态按成文时间保留。查看当前能力先读本页，查算法、字段和验证条件再进入对应专题。


## 第八期交易研究

日内开仓默认按波段分析。[波动计算](../../tools/market-data/volatility.py) 只读已有小时行情，输出 1h/4h 简单 ATR、24 小时振幅与同起点指定期限双向空间分布。research-trade 对照主要结构、失效依据、确认周期和成本筛选机会，可双向放弃。图中每侧仅展开优先方案，可选第三目标。

追问止盈时沿用原期限，入场价改变后重新计算。支撑和压力先列为观察位。Agent 说明退出依据及仓位分配理由，缺少依据时只比较假设。[分批复算](../../skills/research-trade/plan-risk.mjs) 接收 `chart.py --plans` 校验后的目标及各档占原始总仓位的比例，复用 `scenarios.mjs` 的 `risk` 和 `outcome`，对比全部止盈、部分止盈后余仓回到原止损或入场价的整笔毛损益。没有路径概率时不能据此判断策略期望收益。

[同窗回放](../2026-12-19-trading-strategy-and-news.md#同窗回放)由 research-trade 判断市场状态并给出入场备选，compare.mjs 只读输入，trading-analysis/opportunities.mjs 提取信号和模拟入场，再复用 scenarios.mjs 计算结果。research-self 将未成交机会和个人实际成交分别复盘。回放不查账户、不写库、不交易。

复算按多空两侧分别处理。一侧目标列表格式错误或超过三档时，仅该侧报告错误。退出比例缺失时只计算有效单档，比例不完整或合计不为 1 时暂停该侧分批计算。字符图仍严格校验目标列表。详见[分批退出验证](2026-12-18-research-trade-validation.md#2026-12-21-分批退出复算)。

[交付指引](../../skills/research-trade/references/delivery.md) 在同一轮先给初步行情，再给重核后的判断，最后用本地 chart.py 从同一份公开行情快照输出 B 关键价位和 B10 阶梯式多空路径两张等宽字符图，直接展示在对话中，不生成图片。排版不访问网络、账户或研究库。开仓分析最后并列多空方案和观望条件，沿用同一份报价、触发价与目标，逐目标复用 scenarios.mjs 的 risk 计算毛盈亏比。仅查报价直接返回。

[市场指引](../../skills/research-trade/references/market.md) 调用 tools/market-data/perp.py 取得公开合约数据。仅按授权写 data/market.sqlite 的独立 perp 快照，同名证券和合约不共用数据。单纯查价不写判断。交易所只读请求受限流和本次预算约束。

[决策指引](../../skills/research-trade/references/decision.md) 调用 service/lib/trading-analysis/scenarios.mjs 复算风险和价格路径。本人授权后才用 trading-data/current.mjs 分别查看 native、xyz 账户状态及全部委托。当前状态不触发历史同步，不向公开搜索发送账户信息。Watch 保留自己的离场过滤。

通用判断归入 study/research/。本人规则与计划由 [research-self](../../skills/research-self/usage.md#交易研究对接) 管理。交易研究核对当时生效的正式纪律，候选建议不能代表本人采纳。后续研究核对判断，真实执行另按权限复盘。没有常驻任务、下单或自动撤单。
