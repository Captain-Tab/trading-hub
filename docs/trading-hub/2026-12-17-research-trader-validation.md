# 第七期 B 外部合约交易员离线验证

基线 `61d1ce9`。按 [研究入口](../../skills/research-trader/SKILL.md) 执行。仅使用隔离目录、同级只读档案和模拟响应，无真实交易所或 VPS 操作。

## 任务实测

**请快速分析这个地址，盈利足以证明交易方法有效吗？**

Coolish 的单 BTC 整理档有 375 条成交、224 个涉及订单。逐笔已实现毛额为 1873.703051，费用原值相加为 283.539985，同单位假设下差额为 1590.163066。费用币种缺失，不能认定为已核实的账户净收益。末仓仍为 +2.23557 BTC，档案权益快照的未实现盈亏为 −18866.78 美元，不能仅用已实现毛额评价整体风险。快照不代表历史回撤。

**沿用同一批记录，找出反例。**

按档案零起始行号，0–73 的多头周期毛额为 +3605.16015，73–76 的空头周期毛额为 −331.13302。第 73 行为反手，两个周期共享成交定位。一次反手后的亏损说明不能把首段盈利归为稳定的双向择时能力。行情方向和仓位规模都可能影响结果。可练习的是记录反手前后敞口，再按同方向及相近规模比较后续周期，若去掉最大盈利后优势消失则撤回假设。没有事前计划，无法确认交易动机。10 个已结束方向周期都无法核实分段扣费结果，胜率不报。

**单独对照老恶魔整理案例。** 外部档与项目副本摘要一致。15 笔案例共 41 条操作，只有 6 笔标注精确平仓时间，其余区分转述与推断。不给转录补造官方成交。

**保存一次研究，用下一笔亏损复查。** 独立构造三个周期 +498、+98、−22 USDC。首版剔除最大盈利后仍为 +76。隔离落盘、按版本回读，加入下一时段 −100 后旧窗仍为 +76，新累计为 +474，剔除最大盈利后为 −24。第二版撤回该观察，保留首版定位。这些数字不属于上述真实地址。

## == TOOL EVIDENCE ==

在仓库根执行。S 对应总纲场景。每行列出实际测试名或任务证据。真实样本缺失或摘要变化会使对应测试失败。

```sh
node --test service/lib/trading-data/*.test.mjs service/lib/trading/replay.test.mjs skills/research-trader/*.test.mjs
python3 -B -m unittest -v research_data.tests.test_trading_accounts
python3 -B -m unittest discover -s research_data/tests -t .
python3 -B -m unittest discover -s skills/research-account/tests
python3 -B -m unittest discover -s skills/research-agent/tests -p test_archive.py
env -i PATH="$PATH" node --test service/HYPE-discovery/process/domain.test.mjs service/HYPE-discovery/process/trading-core.test.mjs
```

| 场景 | 验证结果与定位 |
|---|---|
| S01 | replay.test.mjs 与 research.test.mjs。毛额 100、扣费 98、含资金费 95 |
| S02 | research.test.mjs。只有直播提及走账号研究，原档案入口兼容测试 23 项通过 |
| S03 | storage.test.mjs。空目录无写入，授权后回读，越界路径与链接拒绝 |
| S04 | storage.test.mjs。两来源三条逻辑成交，冲突隔离，旧版可回读 |
| S05 | storage.test.mjs。2000 条截断、次页失败、同毫秒停滞、资金费失败 |
| S06 | fixture.test.mjs 与 replay.test.mjs。真实摘要 e448e1b4…，1682 条订单，9023 条资金费，10 次反手 |
| S07 | fixture.test.mjs。独立零仓诊断为 0、43、197 个断点，研究端区分首仓缺失和 42 个中途断点 |
| S08 | research.test.mjs。真实摘要 95031b9b…，完整、部分、缺明细分别为 10、3、2 |
| S09 | replay.test.mjs。6 条撮合、5 个订单、两段方向，毛额 12，手续费 6 |
| S10 | replay.test.mjs。残缺、未平和断档均不计完整周期，极小仓位仍保留 |
| S11 | replay.test.mjs。复用 7A E，扣费 574，剔除后 76，胜率 2/3 |
| S12 | research.test.mjs。两次在 +1 仓位、110 价格加仓，扣费分别 +27、−33。价格后续延续或反转均能解释，不能从加仓本身推断优势。下次按相同加仓前条件对照不加仓结果 |
| S13 | test_s13_arrival_order_and_rename。三种顺序与更名、地址大小写 |
| S14 | test_s14_separate_accounts。作者查两户，单地址只返回自己。相反仓位不能直接相抵 |
| S15 | test_s15_no_implicit_ownership。提及、伪布尔、共管与争议均不归因 |
| S16 | test_s16_revoke_replay_and_revision。历史回执重放与过期写入分离 |
| S17 | research.test.mjs。09:55 为事前、10:05 为事后，同毫秒时点不明，11 月排除 |
| S18 | research.test.mjs。原版 2、补录后原窗 3、新窗 1、累计 4，缺件拒绝回放 |
| S19 | research.test.mjs。重复发布复用，注入刷盘中断后旧档仍可读 |
| S20 | research.test.mjs。只存报告无交易库，撤权后冻结引用无法复算 |
| S21 | 上述任务、research.test.mjs 与原服务 37 项、账号 23 项、综合归档 3 项通过，覆盖隔离双入口与单地址、联合归档 |
| S22 | storage.test.mjs。受限零请求，允许近期完整响应时一次请求，相邻大 ID 各自保留 |
| S23 | storage.test.mjs。SQLite 触发器拒绝写入、回执丢失恢复、未知库版本拒绝 |
| S24 | replay.test.mjs。返费后 99.25，含资金费 96.25，缺值与零分离 |
| S25 | test_s25_handoff_and_pagination 和 test_s25_generic_access_and_hidden_source。首屏外争议、交接与通用读取保护 |
| S26 | research.test.mjs。新交易导致观察由 +76 改为 −24，旧版仍能复算 |

## 增量反例

在原有基线上先补失败断言，修复前重现 11 个 Node 用例和 1 个研究库用例失败。快照原始文本的正常读取单独通过。下列反例均在同一组测试命令内运行。

| 关联场景 | 反例与成功条件 |
|---|---|
| S03、S20、S22 | 字符串授权、错账户信封、被撤权的来源在保存前拒绝，旧上下文不能代替今天的许可 |
| S04、S05、S24 | 两个窗口中的同一成交 ID 发生时间冲突，窄窗也要隔离。直接字段与相同的推导值不冲突。资金费同源定位只扣一次得 95，未知来源不合计，跨页同毫秒多笔保留原次数 |
| S10、S18 | 中途坏成交只阻断受影响周期。后续独立周期、另一市场仍可核实。相邻完整区间能合并，缺一毫秒不能补零。扩大复查区间时，旧窗仍为 95，新增窗口未覆盖时金额未知 |
| S02、S17、S25 | 联合对照优先，保留明确的作者档案入口。未知观测时点不作依据。微秒交接不取整。隐藏账号不显示争议标记，公开的另一端仍不能单独认领 |

## 范围与限制

Node v22.23.5 的 node:sqlite 有实验性提示。未验证真实线上分页、字段覆盖或 VPS 环境。额外运行综合研究发现套件时，test_s06、test_s19 在本机与基线隔离副本同样返回 collection_dependencies_missing。当前 Python 缺 yaml、defusedxml。test_s03 和 test_s16 因没有本次临时 SEC 原句而跳过。未将这些项统计为通过。
