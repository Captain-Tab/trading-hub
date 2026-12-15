# 方法来源与案例索引

[方法库](README.md) · [v2 对照实测](../docs/trading-hub/2026-12-15-trading-hub-method-validation.md) · [总体架构](../docs/trading-hub/architecture.md)

## 1. v1 从 Serenity 框架提取了什么

2026-12-15 静态阅读 [suoha-serenity-skill](https://github.com/suoha888/suoha-serenity-skill) 的本地副本。下表路径相对该副本，行号对应阅读时的文件。它是第三方对公开观点的整理，引用它只能说明问题的由来。每个具体主张仍需独立取证。

| 参考位置 | 在 Trading Hub 中的处理 |
|---|---|
| `kernel/RESEARCH_KERNEL.md:7–43`、`scripts/method_catalog.py:19–73` | 先确认对象与时间，再选问法。独立公司研究不预读博主立场。只从项目内的固定目录选题，外部候选不自动生效 |
| `references/serenity-playbook.md:46–66,99–107` | 把瓶颈、认知差、估值与资金风险拆成可追问的问题。保留反例，不照搬颜色评级、绝对阈值和交易动作 |
| `references/advanced-bottleneck-diagnostics.md:45–104,139–151` | 先证明产品必须经过该环节，再验证有效供给、客户、议价权和股东收益。分别检查绕开、替代、内用和需求收缩 |
| `references/company-type-routing.md:19–25,60–77`、`kernel/FINANCIAL_TRANSLATOR.md:7–60` | 用业务与产品阶段选择指标，分别核对营收、利润、现金和稀释。首版只覆盖制造、设备和存储，其余保留通用问题 |
| `references/serenity-exceptions.md:7–34`、`references/serenity-case-library.md:120–127,283–291` | 把合同递延、扩产融资、供给替代、时点错判写入反例，避免把所有融资或延迟看成同一种失效 |
| `references/evidence-ladder.md:5–39`、`kernel/THESIS_TIMELINE.md:18–33` | 原帖适合证明发言，合同和财报用于验证经营，后来的价格另列。公开时间和实际获取时间均可追溯 |

## 2. MU 存储提价 · 真实材料，事后重评

方法为 v1 的 company、supply、mature、memory。这里选取已在销售的存储产品线，依据为[公司档案的分部收入和季度出货说明](../study/company/NASDAQ-MU-STOCK-USD/research.md)。不能由此推断所有新产品均已量产。

| 核查问题 | 现有材料能定位什么 | 还要找什么 |
|---|---|---|
| 行业报价是否变成厂商实际售价 | 3 月 10 日的发言提供调查线索，3 月 18 日披露的 10-Q 提到售价对 NAND 销售增长的贡献 | 对齐合同重定价日期、位元均价和销量。销售额环比增长 82% 不能当作售价涨幅 |
| 涨价能否持续传导到利润 | 披露的经营期截至 2 月 26 日，早于发言。集团同时经营 DRAM | 后续完整经营期的价格、成本、产品结构与现金流，另查客户减配或供应商扩产 |
| 观点是否超出共识 | 现有情景估值使用研究假设 | 补独立机构在当时发布的同口径预测。市场相对表现不能填补这一项 |

## 3. 身份和来源 · 真实反例

[账号档案](../study/account/serenity/research-dossier.md)的 3 月 10 日样本只有四篇可读原帖。外部 `assets/serenity-public-timeline.json` 的 MU 条目将 `2031272426961776663` 和 `2031277516166472022` 汇为一条摘要。本地只核验了第一篇。按 account 方法，第二篇及其上下文列为待查，合并摘要的立场标签不回填到单篇原帖。

同一档案里两条 AAOI 发言转述同一客户推测。可保留两次公开发言的时间，但不能将其当成两份独立订单证据。应另查公司、客户或合同披露。

## 4. 认证与量产 · 合成对照

假设同一存储厂商推出新产品，只有送样公告。用 company、supply、certification 查客户验收、订单取消条款和可支撑月份，先不问规模出货的环比。若后续资料表明开始批量交付，再换用 ramp 和 memory，核对良率、签收与位元出货。

再把主体改成设备商。若客户递延验收，设备会留在积压订单中。用 equipment 查履约节点和取消额，避免把设备台数与存储位元价格相乘。两个例子仅用于验证方法选择。
