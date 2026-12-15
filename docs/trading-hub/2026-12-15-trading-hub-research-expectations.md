# 第六期 A · 预期差与定价分析

2026-12-15，需求分析草案。以 [第五期最终验收](2026-12-15-trading-hub-research-agent-final.md) 和 `0f2e6de` 为基线。本次做了公开资料取证、现有函数探测和独立复算，尚未改变产品行为。

## 优先解决的问题

用户看完财报后，需要知道结果相对哪一次事前预期有多少差异，差异来自哪里，是否足以改变原研究判断。首个可独立交付的范围建议限定为美股单家公司、单财季、合并总收入。先支持给定来源或已有可核对资料。历史覆盖、自动补取另行验证。

| 问题 | 比较对象 | 允许得出的结论 |
|---|---|---|
| 财报是否超预期 | 本次首次公布的实际值与此前同口径分析师共识 | 相对指定提供方及版本的差额、比例 |
| 公司是否兑现指引 | 实际值与管理层原指引和最近一次有效修订 | 高于区间、区间内或低于区间，标明版本 |
| 自己的原判断是否需要调整 | 事前冻结的预测与同一实际值 | 核实原假设，分开记录预测偏差和共识偏差 |
| 价格要求什么 | 当时可见价格、股本及一组显式假设 | 条件成立所需的收入、利润率或稀释上限。无法唯一反推出市场一致预期 |

## 免费公开资料的最短验证

金额按百万美元，时点转 UTC。下列两个共识值来自披露前发布的报道。报道时间能说明数字已对外出现，不能证明供应商最后一次采样时间。当前通过网页回查，只能做公开历史重建，不能声称当年已经入库。保留报道原始精度。

| 样本 | 事前证据 | 经营证据 | 独立复算 |
|---|---|---|---|
| NVDA FY2025 Q4，季末 2025-01-26 | [Reuters 引用 LSEG](https://www.marketscreener.com/quote/stock/NVIDIA-CORPORATION-57355629/news/Market-Talk-Nvidia-s-Q4-earnings-of-massive-importance-to-stocks-49159467/)，2025-02-25 21:35，38.05 billion | [公司新闻稿时间](https://www.globenewswire.com/news-release/2025/02/26/3033384/0/en/NVIDIA-Announces-Financial-Results-for-Fourth-Quarter-and-Fiscal-2025.html) 2025-02-26 21:20，[季度收入行](https://investor.nvidia.com/news/press-release-details/2025/NVIDIA-Announces-Financial-Results-for-Fourth-Quarter-and-Fiscal-2025/default.aspx) 39,331 | 39,331 − 38,050 = **+1,281**，约 **+3.37%** |
| COST FY2024 Q4，季末 2024-09-01 | [Dow Jones 引用 FactSet](https://ca.marketscreener.com/quote/stock/COSTCO-WHOLESALE-CORPORAT-4866/news/Costco-Wholesale-4Q-Earnings-Profit-Expected-to-Rise-Earnings-Preview-47937329/)，按最后修改时间 2024-09-25 13:18，79.91 billion | [公司新闻稿时间](https://www.globenewswire.com/news-release/2024/09/26/2954153/0/en/costco-wholesale-corporation-reports-fourth-quarter-and-fiscal-year-2024-operating-results.html) 2024-09-26 20:15，[16 周总收入行](https://investor.costco.com/news/news-details/2024/Costco-Wholesale-Corporation-Reports-Fourth-Quarter-and-Fiscal-Year-2024-Operating-Results/default.aspx) 79,697 | 79,697 − 79,910 = **−213**，约 **−0.27%** |

**反例决定了首版需要哪些约束**

1. [NVIDIA 上季度指引](https://investor.nvidia.com/news/press-release-details/2024/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2025/default.aspx)为 37,500 上下浮动 2%。实际值高于指引上限 1,081，高于中点 1,831，高于该次分析师共识 1,281。三者回答不同问题。还需核查产品组合和毛利后才能判断增收能否转化为新增利润。
2. COST 净销售额 78,185，另有会员费 1,512。错用净销售额会得到 −1,725，偏差正好等于会员费。对照报道的去年同期 78.94 billion 与财报上年总收入 78,939 一致。不能把少一周的影响直接解释为需求转弱。
3. [GuruFocus 同季预览](https://www.gurufocus.com/news/2534176/costco-wholesale-corp-cost-q4-2024-earnings-report-preview-what-to-expect)给出 79.97 billion，相减为 −273。该页面的时间缺时区，不能据其判定盘中先后或取代 FactSet。保留来源差异，不按事后误差大小选择基准。
4. 只有报后回顾引用旧值、网页发生报后改写且找不到旧版、或财报前已发布同指标初步结果时，不能把后来的数字当作最初预期。找到更早的正式披露时相应前移比较边界。

两次均可免费读到具名转述及公司表格。部分 Zacks 页面返回访问拦截，未绕过。上述证据支持逐例核对，尚不足以证明长期免费、可批量获取或可归档。未使用收费 API、注册新来源或写入正式资料库。

## 现有实现探测

- [研究入口](../../skills/research-agent/SKILL.md#L39)已有时间与口径要求。[consensus_record](../../skills/research-company/scripts/judgment.py#L20)验证研究截止时间，[expectation](../../skills/research-company/scripts/judgment.py#L43)计算研究预测与共识之差。[完整报告](../../skills/research-company/scripts/research.py#L230)在显式方法下调用。保留这一语义，经营查询无需开启评级、行情或三情景。
- 将表中两次预期按美元传入现有入口，研究上界分别为 2025-02-28 和 2024-09-28 零时。事前记录均可读，摘要前缀 `ee61c0b59ccb`、`29ecc071d45f`。构造仅修改 knownAt 的副本，等于披露或晚于披露但早于研究截止，旧入口仍接收；等于研究截止以及外部注入 asOf 均拒绝。原函数没有实际披露时点入参。独立试算补上严格早于披露的条件后，仅事前组有差额。
- [财期校验](../../tools/research_core.py#L25)的普通季长为 80–100 天。COST 四季度 112 天，按普通 10-Q 或全年 10-K 测试均为 False。优先采用公司明确标注的独立季度列与起止日，缺证时停止该项。禁止把年度值冒充第四季度或放宽所有期间校验。
- [资料可见性](../../research_data/visibility.py#L9)区分公开、修订和实际获取。资料库已有版本时沿用原绑定；只有临时证据时仅支持当次预览。估值继续使用[现有工具](../../tools/valuation/run.py)。无需新增决策数据库或调度系统。

## 建议流程和验收边界

1. 固定证券、财季起止、计量口径、研究截止和授权。以同一指标最早可核实的公开实绩为事件边界，明确是否查过预披露。只有日期时按可能区间判断，时间重叠保留未知。
2. 先独立核实财报，再按事件边界筛选共识与指引。保留提供方、发布方、原文位置、原始数值及精度、币种、单位、版本、公开时间和可得的获取时间。原始采样时间未知时明示。转载去重。同源修订保留原版。不同提供方分列，用户未指定且存在分歧时不合成单一值。
3. 代码检查同主体、同财季、同合并范围、同指标与可换算单位，使用 Decimal 复算。首版仅正共识计算相对差额，非正基准保留绝对值与缺口。先归一化，最后展示时舍入。缺资料保留其他已核实结论。
4. Agent 解释量价、成本、基数与一次性因素，列最有可能推翻解释的证据。经营超预期、指引兑现和定价是否有吸引力分别交付。缺估值输入时只交付经营判断。若后续授权保存，复用 study/，不覆盖原判断。

最小复算逻辑如下，前提是来源、版本、期间和单位均已核实。输入为十进制字符串与统一时区的时间。

```python
from decimal import Decimal

def revenue_gap(actual, estimate, published, released, cutoff):
    if not published < released < cutoff:
        return None
    baseline = Decimal(estimate)
    delta = Decimal(actual) - baseline
    return delta, delta / baseline if baseline > 0 else None
```

## 下一步

建议先让同一经营入口在独立于评级的条件下处理上述两组材料、同日时间反例与无共识样本。先验证可用证据，再决定是否扩展采集器。批量接入前还需验证连续财季覆盖、转载来源、历史修订、存储许可和稳定性。EPS、分部指引、跨币种换算、自动持续跟踪暂列后续候选，范围尚待确认。
