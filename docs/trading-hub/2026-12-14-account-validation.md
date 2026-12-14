# 一期账号验收 · 2026-12-14

## 真实同步

任务 serenity-dec14 只允许 0.50 美元和 40 条。@aleabitoreddit 解析到 1940360837547565056。首次连接失败也计入上界。完整历史计数为 3 月 10 日全天 47、上半日 22。时间统一为 2026-03-10 UTC，右端点不含。计数仅用于选窗。

| 已提交范围 | 真实结果 | 本地核对 |
|---|---|---|
| 00:00 到 00:01 | 空结果，终页 | pages 第一个窗口只有一页 |
| 扩展到 12:00 | 从 00:01 开始，第一页放行 3 条，保存游标 | 未重取前一分钟 |
| 恢复原窗口 | 沿第一个游标继续两页，累计放行 4 条 | 第二个窗口 history 长度 3，第三个游标已保存，未验下一页 |

额度按两次身份请求、两次计数和四页分别预留 0.02、0.02、0.20 美元。spending 合计 0.24 美元、40 条，未查实扣。停止请求。4 条原件通过新范围校验回放，17 个缺口没有进入结论。同期缓存有 17 个公式复核提示，旧页未保存逐项原因，无法逐条归因。概览返回 partial。此处验证分页与恢复，不证明已抓全。

## 交叉检查

[账号样本](../../study/account/serenity/research-dossier.md)列出时间和来源。social.sqlite 以 posts.id 串联 events.payload 的 evidenceIds，4 个唯一 ID，4 个事件，原件按 posts.digest 查找。前三条 ID 离线复读 3/3，零请求、零缺口。最后一条单篇核对得到 NAND 供给与价格推论，未读附件、未收录新材料、零账号查询。老恶魔 7 个文件逐个核对 SHA-256 一致，两个档案引用检查通过。

## 人工预览样例

- 取样本首两条原文，在 04:00 加一条模拟第三方摘要。时间线依次为 01:08:28 并购类比（原文）、03:13:12 客户推测（原文引用他人）、04:00 客户说法（转述，未核实）。成交 0，收益未知。预览不写档案。
- 同一账户同期口述加仓，成交记录只有一笔平仓。实际成交计平仓 1、加仓 0，口述与流水不符，缺少其他订单，无法确认净持仓变化。
- 资料入口只给一条正文和一张未核验附件。正文只支持作者的观点，附件未读，账号请求 0，新增收录 0。

## 迁移基线与修复复验

2026-12-14 在迁移前保留的独立副本重跑 `python3 -B -m unittest discover -s skills/trader-characterization/tests`，18 项通过。旧路径运行 check_references.py 退出 0。旧档和新档 diff -rq 无差异，以下为迁移前清单。将路径前缀替换为 study/account/老恶魔/ 后，逐文件 SHA-256 校验 7/7 一致，引用检查未发现断链。

```text
229f2112509571de93864705c12359814e88edc1434576fe0d570d9ca56e598e  study/老恶魔/trading-dossier.md
1b36541d12e558cc9d5ccf5c7da9ac618420cb427c5aab56a2b95de7476a6c91  study/老恶魔/origin/sources.md
fd2818aa1a8b4fc4eac0a3bb8d8d9526282fb05cc7d029834366dc5a589ac442  study/老恶魔/origin/老恶魔谈合约_高清重排版.pdf
95031b9bfc0895cd91bb0153a9f1af1646eacef50c8548a3bfed21a4049a6b89  study/老恶魔/data/seventh-run-trades.json
1a9a52f6f1eda10ef936bc3c79bfbf59d3e4a374e7928bbb007f2f9de84c40d6  study/老恶魔/data/seventh-run-summary.json
b34f71b6f0d9c1ff947baf8e8247a927aa910fe6a92380d95ca9e57a9551bb68  study/老恶魔/data/decision-review.json
31c0bbb458e2bacac86268883c2468da0d136e516edd174024b941d1e2293044  study/老恶魔/data/market-review.json
```

| 根目录执行的命令 | 结果 |
|---|---|
| `python3 -B -m unittest discover -s skills/research-account/tests` | 22 项，退出 0 |
| `python3 -B -m unittest discover -s tools/source-check/tests` | 36 项，退出 0，使用可运行系统 Swift 和图像识别的环境 |
| `node --test tools/x-post/tests/*.test.mjs` | 23 项，退出 0 |
| `python3 -B skills/research-account/scripts/check_references.py study/account/老恶魔` | 退出 0 |
| `python3 -B skills/research-account/scripts/check_references.py study/account/serenity` | 退出 0 |

v1 副本故意缺少逐窗清单，事务回滚后仍为 v1。补齐清单后迁移成功。真实库按上面两段已确认窗口登记 0 和 4 条关联，移出旧数字目录后再次核验。原件现位于 study/account/serenity/origin/x/，4 个文件与备份逐字节相同。accounts、posts、events、spending 和 pages 逐行不变，完整性检查为 ok，真实离线复查 4 条、17 个历史缺口、请求 0 次。本轮没有再次请求 X，保留原联调证据。

自动化反例覆盖同 ID 受限异文双向顺序及跨页撤销、空时间线、终页缺口复查、丢失原件同文修复、混合候选覆盖拒绝、账号更名及目录冲突。证据分流测试核对两条原文和一条转述、加仓自述与平仓记录，具体语义仍需对照原文人工核验。
