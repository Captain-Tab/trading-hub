# 合约服务与研究接入

[返回总体架构](architecture.md) · [资料库](2026-12-14-trading-hub-research-data.md) · [采集](2026-12-14-trading-hub-research-collect.md)

> **状态**　交易员发现、持仓监控、单次查询和模拟对账已有 Node.js 实现。第 4 节区分已接入的成交研究和待接入的监控快照。本文按仓库代码说明能力，不推断服务器的启用状态。

## 1. 服务之间怎样传递信息

```text
SoDEX / Hyperliquid 永续合约
  ├─ 定时发现 → 筛选地址 → 历史表现评估 → 候选报告
  │                                          │ 人工选择并配置
  ├─ 持仓监控 ←──────────────────────────────┘
  │     ├─ 状态变化 → 快照、变动通知、定期汇总
  │     └─ 可选信号文件 → 通知 HYPE-copy 重新对账
  └─ SoDEX 单次查询 → 当前持仓与挂单

HYPE-copy 每轮数据来源
  SoDEX 单个目标账户 → 真实仓位 ─────┐
  Hyperliquid → 价格、合约规格 ──────┼→ 模拟对账 → 记录拟执行动作
  本地配置与状态 → 模拟余额、仓位 ───┘

后续监控快照接入
  有来源的观察记录 → 按需只读采集 → 资料库 → 账号研究
```

发现回答“值得看谁”，监控回答“这个地址发生了什么变化”。候选报告需要人工筛选，监控地址由配置决定。无需先跑发现任务，也能直接监控指定地址。

## 2. 各服务负责什么

| 模块 | 输入与处理 | 产物及边界 |
|---|---|---|
| [sodex-discovery](../../service/sodex-discovery/main.mjs) · [HYPE-discovery](../../service/HYPE-discovery/main.mjs) | 拉取排行榜、排除已监控地址，初筛后读取历史并评分 | 排名前列的候选及筛选依据，可推送报告。不会自动增加监控目标 |
| [sodex-watch](../../service/sodex-watch/main.mjs) · [HYPE-watch](../../service/HYPE-watch/main.mjs) | 订阅账户状态，比较前后快照，按需经 REST 补查挂单或平仓记录 | 持仓变化、去重通知、汇总、可选变化信号。采样间隔内的每笔成交需另查 |
| [sodex-watch/query](../../service/sodex-watch/query.mjs) | 按地址单次查询 | 此刻可见的仓位和挂单，不能重建完整交易历史 |
| [HYPE-copy](../../service/HYPE-copy/main.mjs#L236) | 启动、信号或定时触发后，读取 SoDEX 目标仓位及 Hyperliquid 价格与合约规格 | 对照本地模拟仓位，记录在 Hyperliquid 上拟执行的动作，不签名、不提交 |
| [app](../../service/app/index.mjs#L31) | 根据配置生成或应用 systemd 单元、查询状态 | 管理发现定时器、监控和模拟跟单实例。默认配置关闭跟单，目标列表为空 |

服务内部的 [tool](../../service/tool/) 处理候选读取、快照、去重和格式化。[共享通知](../../service/lib/notify.mjs)负责发现和监控的 Telegram 推送与重试。[跟单通知](../../service/HYPE-copy/notify/)单独组织对账结果。[运行周报](../../service/running-log/script/generate.sh)从系统日志汇总运行情况。这些记录用于运维，不能直接当作交易历史。

## 3. 为什么收到信号还要重新查询

[SoDEX 监控](../../service/sodex-watch/process/watcher.mjs#L200)和 [Hyperliquid 监控](../../service/HYPE-watch/process/watcher.mjs#L226)可写入[变化信号](../../service/lib/copy-signal/index.mjs#L13)。文件只有 `seq`、`ts` 和 `address`，分别表示序号、写入时间与地址。价格、数量、方向和成交编号都不在里面。

信号来源不改变仓位查询平台。[每轮对账](../../service/HYPE-copy/main.mjs#L79)都按配置中的目标地址向 [SoDEX 查询仓位](../../service/HYPE-copy/api/index.mjs#L155)，同时从 [Hyperliquid 读取行情](../../service/HYPE-copy/api/index.mjs#L171)和合约规格。即使信号由 Hyperliquid 监控写入，对账也不会转去读取该平台的目标仓位。[可用余额](../../service/HYPE-copy/main.mjs#L222)由本地模拟参数提供。

```text
启动 / 文件变化 / 定时补查
          ↓
同一时刻只做一轮对账 → 重查目标状态 → 对照预算、基线和已记录仓位
                                       ├─ 无需调整 → 保留原因
                                       └─ 需要调整 → 生成模拟记录
```

例如连续两次加仓后，读取者可能只看到最后一个信号。重新查询能取得最新状态，仍无法还原两笔成交。信号目录缺失时保留定时补查。旧设计稿中的执行设想以当前[单目标校验](../../service/HYPE-copy/process/mapping.mjs#L72)、[对账计算](../../service/HYPE-copy/process/reconcile.mjs)和[模拟提交边界](../../service/HYPE-copy/api/index.mjs#L224)为准。`would-place` 只表示拟下单。

## 4. 成交研究与监控快照

[外部地址研究](../../skills/research-trader/SKILL.md)和[个人复盘](../../skills/research-self/SKILL.md)共用 [trading-data](../../service/lib/trading-data/index.mjs) 和 [replay](../../service/lib/trading-analysis/replay.mjs)。在本次授权范围内从本地读取，必要时按明确授权补取。交易原件写入 `data/trading.sqlite` 需要独立许可。个人计划及复盘在 `study/self/`，不由服务加载或同步到 VPS。外部监控地址不能用于认定本人身份。

### 监控快照的后续接入

建议先支持一份经授权的持仓观察记录，复用采集与资料库的保存机制。当前没有自动导入、跨库联查或研究结果回写。

| 环节 | 最小要求 | 异常处理 |
|---|---|---|
| 取证 | 保留平台、地址、合约、观察时间、获取时间、记录类型和可核对的来源 | 只有信号或通知时，列为待查线索 |
| 归档 | 有原始事件编号时按平台和编号去重，快照按对象、时点和内容核对 | 同一时点内容更正保留前后版本，重放同一记录不增加事件数 |
| 关联 | 将平台地址和 X 账号分别建档，关联要有独立依据 | 昵称相同、方向相同或同时发言都不足以合并身份 |
| 分析 | 区分快照、已确认成交、模拟动作和消息转述 | 有缺口时只描述已观察到的变化，不推断完整盈亏 |

核验用例可以从两份快照开始。某地址的仓位由 2 增至 5，只能确认净增 3。重复导入后仍应保留两个观察时点。即使同时收到三条通知，也不能凭此断言成交三次。研究端不修改目标配置、服务状态或交易参数。

## 5. 进一步阅读

- **发现与查询**　[SoDEX 发现](../discovery/sodex.md) · [Hyperliquid 发现](../discovery/hype.md) · [SoDEX 查询](../query/sodex.md)
- **实时观察**　[SoDEX 监控](../watch/sodex.md) · [Hyperliquid 监控](../watch/hype.md) · [币种画像](../coin-profile/hype.md)
- **模拟与运维**　[跟单流程](../copy/core-flow.md) · [通知设计](../notify/notification-design.md) · [systemd 部署](../systemd-setup.md)
