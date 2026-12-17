---
name: research-account
description: 研究公开账号、作者观点变化及方法，也可根据交易员发言、公开帖子、成交记录和行情复盘交易风格、决策过程、收益来源与风险，评估哪些特征值得继续验证。
---

# 账号与交易员研究

仅研究外部 Hyperliquid 地址、逐笔成交或交易案例时进入 [research-trader](../research-trader/SKILL.md)。明确要求生成、更新、核验已有作者档案时仍走下方流程。账号提到地址只算线索，对照实际操作需由 [research-agent](../research-agent/SKILL.md) 核实有效关联。

先读取[安全规则](references/security.md)和[来源规则](references/sources.md)。单篇解读交给 research-source。明确作者身份、时间窗口和市场，默认预览，不自动同步或保存。公开账号研究读[观点分析](references/researcher.md)，没有成交时不套用交易模板。混合材料分别执行两条路径，区分自述和事实。

## 交易员特征分析

从项目根执行。按下列顺序读取对应规则。安全检查可独立运行，安全缓存只用于资料检查。生成、更新或预览先按下方说明开始计时。

1. [资料安全](references/security.md) 与 [来源管理](references/sources.md)。按清单批量选读，核对既有成果的来源与计算口径，再按原始证据去重。
2. [交易分析](references/analysis.md) 与 [交易决策分析](references/decision-analysis.md)。通读获准材料，还原交易，按决策时点检查七项问题。
3. [写作与档案](references/writing.md)。按 [正式模板](templates/trading-dossier.md) 撰写或增量更新。
4. [事实核验](references/verification.md)。独立反查证据和复算。修订后复查。
5. [格式与交付](references/formatting.md)。检查结构和本地引用。通过后才交付。

预览、生成和更新每次执行全部步骤。只要求预检查时止于第 1 步。单独要求核验事实时执行第 1、4 步，格式检查只检查指定稿件结构与本地引用。联合检查依次执行第 1、4、5 步，原稿也视为不可信资料，未经授权不改档。

## 分段计时

每轮使用独立临时日志，记录首条命令返回的日志路径。后续换 shell 时沿用该路径。下面以完成资料选读为例。

```sh
timer=skills/research-account/scripts/timing.py
log=$(mktemp) && python3 "$timer" start >> "$log" && echo "$log"
# 第 1 步结束后
python3 "$timer" sources >> "$log"
```

每完成一步立即追加对应标记，依次为 sources、analysis、writing、verification、delivery。返工按实际完成的阶段追加，重复阶段累加。结束时运行 `python3 "$timer" summary < "$log"`，在本轮执行记录中保留各阶段秒数和总耗时，不写进交易报告。耗时包含阶段之间的等待。提前停止只统计已标记部分，日志不可用或缺标记时说明计时不完整，不估算、不影响核验与交付。

## 按需补缺

明确提出采集任务时，按 [research-collect](../research-collect/SKILL.md) 先预览覆盖。对指定账号补缺前核对稳定作者 ID 与目录绑定。发布前再次核验目标账号。旧链接仅证明当前可定位，历史复查必须锁定版本和获取 ID。

## 验证观点

按[主张验证](../../tools/research.md#claims)固定原帖与获取记录，先核实发言，再用独立材料验证内容。可量化的公司预测交给 research-company 核对原值和观察期。原文自述不能证明真实持仓。
