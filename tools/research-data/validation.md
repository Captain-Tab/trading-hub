# 第三期 A · 研究资料库验收记录

<a id="local-switch"></a>

## 2026-12-15 本地旧账号库切换

本次只处理当前工作区的 `social.sqlite` v2 和对应 Serenity 原件。先在副本迁移、备份、恢复并复算，再由 `maintain.py migrate` 切换本地活动库。用正式快照恢复到另一空目录，补入独立的公司和行情库副本后重复核对。全程未调用外部 API。

| 核对项 | 实测 |
|---|---|
| 身份和证据 | 1 个账号，4 条原帖，4 个事件。原始字节、摘要、时间线正文和事件引用与旧库相符。旧报告的链接可定位，未据此声称历史引用版本已证实 |
| 历史进度 | 2 个窗口，4 条窗口成员，保留游标和历史。1 个窗口未结束，17 条缺口，查询均保留部分覆盖状态 |
| 原有预算记录 | `serenity-dec14` 保留 0.24 美元和 40 条的旧账字段。不能据此确定真实扣费。无新请求或预留 |
| 采集回读 | 迁移写入 `category=post` 后，按账号查 3 月 10 日 UTC 前 12 小时，`local_only` 返回 4 条正文，窗口仍为 `partial`。没有入口扫描记录，不能据此认定整段已采完 |
| 时间隔离 | 以 3 月 10 日 12:00 UTC 作为系统取得时间上限时返回 0 条。实际原件在 12 月取得 |
| 下游复算 | 旧 X 窗口命令返回 4 条、17 个缺口、0 次请求。账号档案引用通过。MU 的财报版本、财务指标、技术指标、情景估值和 7 个交易日相对 QQQ 的表现均与已有案例相符 |
| 备份与恢复 | SQLite 完整性、外键、原件摘要、代次和清除记录核对通过。旧库、四份原件、账号报告、公司与行情库切换前后 SHA-256 相同 |

本机 `data/backups/2026-12-15/` 下的 `legacy/` 保存旧库和原件，`active/` 保存新研究库快照。另有校验清单和迁移摘要。备份在本地同一磁盘，不含公司库、行情库或报告副本。保留活动库及代次标记，后续恢复按[维护说明](README.md#维护说明)写入隔离目录。

### 本地回读复测

在项目根运行以下只读命令。具体数字对应切换当日的本机数据，新增采集后以实际输出为准。

```bash
node tools/x-post/sync.mjs --mode all --handle aleabitoreddit --from 2026-03-10T00:00:00Z --to 2026-03-10T12:00:00Z
python3 -B skills/research-account/scripts/check_references.py study/account/serenity
echo '{"kind":"comparison","instrument":"NASDAQ:MU:STOCK:USD","benchmark":"NASDAQ:QQQ:ETF:USD","eventId":"x:2031272426961776663","eventVersion":1,"sessions":7,"cutoff":"2026-03-20T00:00:00Z"}' | python3 -B skills/research-company/scripts/research.py
```

迁移和采集衔接的[回归测试](../../research_collect/tests/test_legacy_posts.py)使用隔离数据，覆盖正文可读、窗口不完整、来源与入口不匹配、文种过滤和取得时间限制。

## 2026-12-14 隔离环境记录

2026-12-14 · trading-hub-research-data · 原计划 68 步、修复复验 7 个阶段，43 项原规格场景均有测试映射。下方合计 207 项测试，其中包含 27 项修复回归。单个测试通过仅说明其断言成立。

本次只运行隔离样本和本地回归。外部项目按样本格式模拟，X 传输使用测试响应。没有验证线上权限、价格、完整外部数据包或真实库切换。旧报告只有 URL 时只能验证当前可读性。

## 百万条读取

macOS-14.8.9-arm64-arm-64bit-Mach-O，Python 3.15.2，SQLite 3.54.1，FTS5 trigram。固定种子 42，100 个账号各 10,000 条，每批 10,000 条。同秒 10 条，实体命中 1,000 条，短词及英文全文各命中 100 条，含 1 条隔离记录。深分页从第 900,000 条之后读取。

每格为冷组 / 暖组 P95，单位 ms。各 20 次取排序后第 19 项。冷组新建连接，暖组复用已预热连接，均未清空操作系统缓存。SQL 计时不含建连，Python 计时为连接内查询，原件校验单独测量。CLI 每次新建进程。

| 查询 | SQL | 原件校验 | Python | CLI | SQL 参考 |
|---|---:|---:|---:|---:|---:|
| 单 ID | 0.065 / 0.055 | 0.241 / 0.235 | 0.149 / 0.106 | 72.856 / 72.423 | 20 |
| 账号最新 50 条 | 0.384 / 0.293 | 2.936 / 2.84 | 3.373 / 3.057 | 79.81 / 75.946 | 50 |
| 深分页 | 0.233 / 0.204 | 2.716 / 2.903 | 3.277 / 3.232 | 73.899 / 77.809 | 100 |
| 时间范围 | 0.252 / 0.205 | 3.005 / 2.845 | 3.561 / 3.098 | 76.295 / 78.199 | 100 |
| 实体关联 | 8.113 / 20.451 | 3.901 / 3.419 | 10.187 / 11.272 | 84.797 / 90.102 | 150 |
| 全文 earnings | 1.97 / 2.003 | 3.832 / 3.45 | 5.848 / 5.312 | 81.964 / 76.171 | 300 |
| 中文短词「美光」 | 310.09 / 181.892 | 3.823 / 3.793 | 178.351 / 195.478 | 266.426 / 247.195 | 单列 |

六类 SQL 均低于参考值。两字短词使用子串扫描，耗时明显增加。CLI 的 --help 启动基线 P95 为 47.673 ms，包含参数处理和帮助输出。批量读取宜复用 Python 进程。

合成建库约 94,492 条/秒，库文件合计 905,687,072 字节，测试主进程峰值 40.69 MiB。建库使用合成 SQL，不能据此估计真实资料的预检和导入速度。

另用 WAL 隔离库执行 1 写 2 读，10 批共 5,000 条。写入及快照校验折合 6,027.36 条/秒，BEGIN IMMEDIATE 最大 0.009542 ms（含获取写锁），打开写事务全程最大 0.557 ms。两个旧读者始终看到原快照，新读者只看到已提交批次。失败 0 次。没有模拟多个写者竞争。

详见[原始计时、结果摘要和查询计划](benchmark.json)及[复跑说明](README.md#离线性能复测)。

## == TOOL EVIDENCE ==

### 全量验收

从仓库根目录分组执行。资料预检依赖 macOS Vision，沙箱内 OCR 失败，获得许可后在沙箱外运行本地测试。

```text
$ python3 -B -m unittest -v research_data.tests.test_contracts research_data.tests.test_storage research_data.tests.test_import research_data.tests.test_sync research_data.tests.test_query research_data.tests.test_migration research_data.tests.test_regressions research_data.tests.test_repairs
Ran 96 tests in 3.797s
OK
```

```text
$ python3 -B -m unittest -v research_data.tests.test_performance
Ran 5 tests in 58.753s
OK
```

```text
$ node --test tools/x-post/tests/*.test.mjs
# tests 25
# suites 0
# pass 25
# fail 0
# cancelled 0
# skipped 0
# todo 0
# duration_ms 6125.110583
```

```text
$ python3 -B -m unittest discover -s tools/source-check/tests
Ran 36 tests in 8.616s
OK
```

```text
$ python3 -B -m unittest discover -s skills/research-company/tests
Ran 22 tests in 0.791s
OK
```

```text
$ python3 -B -m unittest discover -s skills/research-account/tests
Ran 23 tests in 0.426s
OK
```

### 修复反例与成功范围

新增回归首轮运行 19 个测试方法（含子用例），产生 19 个失败和 1 个错误。补充桥接授权和在途互斥后，21 个方法通过。复核新增 6 个组合反例，修复前 6 项均失败，修复后 27 项全部通过。

| 类型 | 反例 | 通过条件 |
|---|---|---|
| 存储 | 移走主库、删去清除记录、撤销唯一渠道 | 读写关闭、恢复失败、改标签不能生成新渠道 |
| 导入 | CSV 换列、标的换名、附件落盘后写入失败 | 旧清单拒绝、无主附件清理 |
| 同步 | 超时换键、在途重新预览、标准输入声明授权 | 禁止重复请求，原预留保留 |
| 查询 | 标注更新后回放、分页导出 | 读到当时观点，三种格式均可导出选定页 |
| 消费者 | 只有受限缺口、同级候选发布、四条链接一条损坏 | 受限 ID 不复活、绑定目标账号、只报告损坏链接 |
| 组合条件 | 双时间上界、元数据修订、同文异附件、终页遗留缺口、空目录查账、同名实体筛选 | 旧版可见、真实获取次数不变、附件按渠道清除、缺口保留、无新库、先过滤再限量 |

```text
test_closed_window_retains_gaps (research_data.tests.test_repairs.Combined.test_closed_window_retains_gaps) ... ok
test_filtered_alias_limit (research_data.tests.test_repairs.Combined.test_filtered_alias_limit) ... ok
test_metadata_and_relinked_counts (research_data.tests.test_repairs.Combined.test_metadata_and_relinked_counts) ... ok
test_no_db_on_resume (research_data.tests.test_repairs.Combined.test_no_db_on_resume) ... ok
test_two_channels_with_different_attachments (research_data.tests.test_repairs.Combined.test_two_channels_with_different_attachments) ... ok
test_two_time_limits (research_data.tests.test_repairs.Combined.test_two_time_limits) ... ok
test_reject_ignored_selection_and_no_payload_in_stats (research_data.tests.test_repairs.Contract.test_reject_ignored_selection_and_no_payload_in_stats) ... ok
test_container_changes (research_data.tests.test_repairs.Import.test_container_changes) ... ok
test_failed_batch_removes_unowned_file (research_data.tests.test_repairs.Import.test_failed_batch_removes_unowned_file) ... ok
test_trader_identity (research_data.tests.test_repairs.Import.test_trader_identity) ... ok
test_candidate_publish (research_data.tests.test_repairs.Migration.test_candidate_publish) ... ok
test_omission_only (research_data.tests.test_repairs.Migration.test_omission_only) ... ok
test_export_page (research_data.tests.test_repairs.Query.test_export_page) ... ok
test_historical_annotation_and_scoped_gaps (research_data.tests.test_repairs.Query.test_historical_annotation_and_scoped_gaps) ... ok
test_incomplete_event_bindings (research_data.tests.test_repairs.Storage.test_incomplete_event_bindings) ... ok
test_keep_original_after_conflict (research_data.tests.test_repairs.Storage.test_keep_original_after_conflict) ... ok
test_ledger_gap_blocks_restore (research_data.tests.test_repairs.Storage.test_ledger_gap_blocks_restore) ... ok
test_metadata_cannot_recreate_withdrawn_channel (research_data.tests.test_repairs.Storage.test_metadata_cannot_recreate_withdrawn_channel) ... ok
test_missing_active_store_never_reinitializes (research_data.tests.test_repairs.Storage.test_missing_active_store_never_reinitializes) ... ok
test_purge_derived_copy_and_reports (research_data.tests.test_repairs.Storage.test_purge_derived_copy_and_reports) ... ok
test_author_renamed_and_internal_key (research_data.tests.test_repairs.Sync.test_author_renamed_and_internal_key) ... ok
test_bad_time_is_per_record (research_data.tests.test_repairs.Sync.test_bad_time_is_per_record) ... ok
test_concurrent_second_preview_after_reservation (research_data.tests.test_repairs.Sync.test_concurrent_second_preview_after_reservation) ... ok
test_local_20_missing_3 (research_data.tests.test_repairs.Sync.test_local_20_missing_3) ... ok
test_unknown_blocks_another_key (research_data.tests.test_repairs.Sync.test_unknown_blocks_another_key) ... ok
test_unknown_resume_never_sends (research_data.tests.test_repairs.Sync.test_unknown_resume_never_sends) ... ok
test_untrusted_legacy_input_never_authorizes (research_data.tests.test_repairs.Sync.test_untrusted_legacy_input_never_authorizes) ... ok
```

### P1.5 01-storage.md:58 场景 1：U1 账号改名

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_01
test_case_01 (research_data.tests.test_storage.Scenarios.test_case_01) ... ok
```

### P1.6 01-storage.md:63 场景 2：U1 同名实体

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_02
test_case_02 (research_data.tests.test_storage.Scenarios.test_case_02) ... ok
```

### P1.7 01-storage.md:68 场景 3：U4 修改研究标注

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_03
test_case_03 (research_data.tests.test_storage.Scenarios.test_case_03) ... ok
```

### P1.8 01-storage.md:73 场景 4：U4 停用与恢复

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_04
test_case_04 (research_data.tests.test_storage.Scenarios.test_case_04) ... ok
```

### P1.9 01-storage.md:78 场景 5：U4 永久清除

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_05
test_case_05 (research_data.tests.test_storage.Scenarios.test_case_05) ... ok
```

### P1.10 01-storage.md:83 场景 6：U1 管理来源

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_06
test_case_06 (research_data.tests.test_storage.Scenarios.test_case_06) ... ok
```

### P1.11 01-storage.md:88 场景 7：U4 冲突处置

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_07
test_case_07 (research_data.tests.test_storage.Scenarios.test_case_07) ... ok
```

### P1.12 01-storage.md:93 场景 8：U4 清除后恢复备份

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_08
test_case_08 (research_data.tests.test_storage.Scenarios.test_case_08) ... ok
```

### P1.13 01-storage.md:98 场景 9：正式事件追加

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_09
test_case_09 (research_data.tests.test_storage.Scenarios.test_case_09) ... ok
```

### P1.14 01-storage.md:103 场景 10：U4 并发更改与受限裁定

```text
$ python3 -B -m unittest -v research_data.tests.test_storage.Scenarios.test_case_10
test_case_10 (research_data.tests.test_storage.Scenarios.test_case_10) ... ok
```

### P2.4 02-import.md:55 场景 1：U2 本地预览

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_01
test_case_01 (research_data.tests.test_import.Scenarios.test_case_01) ... ok
```

### P2.5 02-import.md:60 场景 2：U2 长文与重复导入

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_02
test_case_02 (research_data.tests.test_import.Scenarios.test_case_02) ... ok
```

### P2.6 02-import.md:65 场景 3：U2 聚合标注

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_03
test_case_03 (research_data.tests.test_import.Scenarios.test_case_03) ... ok
```

### P2.7 02-import.md:70 场景 4：U2 多渠道冲突

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_04
test_case_04 (research_data.tests.test_import.Scenarios.test_case_04) ... ok
```

### P2.8 02-import.md:75 场景 5：U2 输入已变化

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_05
test_case_05 (research_data.tests.test_import.Scenarios.test_case_05) ... ok
```

### P2.9 02-import.md:80 场景 6：U2 原始字节与安全

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_06
test_case_06 (research_data.tests.test_import.Scenarios.test_case_06) ... ok
```

### P2.10 02-import.md:85 场景 7：顺带提及与受限附件

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_07
test_case_07 (research_data.tests.test_import.Scenarios.test_case_07) ... ok
```

### P2.11 02-import.md:90 场景 8：U2 分批导入与重排

```text
$ python3 -B -m unittest -v research_data.tests.test_import.Scenarios.test_case_08
test_case_08 (research_data.tests.test_import.Scenarios.test_case_08) ... ok
```

### P3.4 03-sync.md:51 场景 1：U3 无授权

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_01
test_case_01 (research_data.tests.test_sync.Scenarios.test_case_01) ... ok
```

### P3.5 03-sync.md:56 场景 2：U3 分页恢复

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_02
test_case_02 (research_data.tests.test_sync.Scenarios.test_case_02) ... ok
```

### P3.6 03-sync.md:61 场景 3：U3 官方单帖补缺

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_03
test_case_03 (research_data.tests.test_sync.Scenarios.test_case_03) ... ok
```

### P3.7 03-sync.md:66 场景 4：U3 未知提交

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_04
test_case_04 (research_data.tests.test_sync.Scenarios.test_case_04) ... ok
```

### P3.8 03-sync.md:71 场景 5：混合页与整页失败

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_05
test_case_05 (research_data.tests.test_sync.Scenarios.test_case_05) ... ok
```

### P3.9 03-sync.md:76 场景 6：U3 并发预留与恢复范围

```text
$ python3 -B -m unittest -v research_data.tests.test_sync.Scenarios.test_case_06
test_case_06 (research_data.tests.test_sync.Scenarios.test_case_06) ... ok
```

### P4.5 04-query.md:50 场景 1：U5 跨对象查询

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_01
test_case_01 (research_data.tests.test_query.Scenarios.test_case_01) ... ok
```

### P4.6 04-query.md:55 场景 2：U5 深分页与覆盖

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_02
test_case_02 (research_data.tests.test_query.Scenarios.test_case_02) ... ok
```

### P4.7 04-query.md:60 场景 3：U5 历史与隔离

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_03
test_case_03 (research_data.tests.test_query.Scenarios.test_case_03) ... ok
```

### P4.8 04-query.md:65 场景 4：U5 阅读层级

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_04
test_case_04 (research_data.tests.test_query.Scenarios.test_case_04) ... ok
```

### P4.9 04-query.md:70 场景 5：U5 跨页变化

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_05
test_case_05 (research_data.tests.test_query.Scenarios.test_case_05) ... ok
```

### P4.10 04-query.md:75 场景 6：U5 短词与关系

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_06
test_case_06 (research_data.tests.test_query.Scenarios.test_case_06) ... ok
```

### P4.11 04-query.md:80 场景 7：U5 迟到版本与导出撤销

```text
$ python3 -B -m unittest -v research_data.tests.test_query.Scenarios.test_case_07
test_case_07 (research_data.tests.test_query.Scenarios.test_case_07) ... ok
```

### P5.7 05-migration.md:58 场景 1：U6 成功切换

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_01
test_case_01 (research_data.tests.test_migration.Scenarios.test_case_01) ... ok
```

### P5.8 05-migration.md:63 场景 2：U6 故障回滚

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_02
test_case_02 (research_data.tests.test_migration.Scenarios.test_case_02) ... ok
```

### P5.9 05-migration.md:68 场景 3：U6 旧报告回放

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_03
test_case_03 (research_data.tests.test_migration.Scenarios.test_case_03) ... ok
```

### P5.10 05-migration.md:73 场景 4：U6 切换后故障

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_04
test_case_04 (research_data.tests.test_migration.Scenarios.test_case_04) ... ok
```

### P5.11 05-migration.md:78 场景 5：只有 URL 的历史账号报告

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_05
test_case_05 (research_data.tests.test_migration.Scenarios.test_case_05) ... ok
```

### P5.12 05-migration.md:83 场景 6：U6 写入隔离与恢复演练

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_06
test_case_06 (research_data.tests.test_migration.Scenarios.test_case_06) ... ok
```

### P5.13 00-overview.md:199 场景 1：跨渠道补缺

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_overview_01
test_overview_01 (research_data.tests.test_migration.Scenarios.test_overview_01) ... ok
```

### P5.14 00-overview.md:204 场景 2：历史引用与现行限制

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_overview_02
test_overview_02 (research_data.tests.test_migration.Scenarios.test_overview_02) ... ok
```

### P5.15 00-overview.md:209 场景 3：只保存报告

```text
$ python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_overview_03
test_overview_03 (research_data.tests.test_migration.Scenarios.test_overview_03) ... ok
```

### P6.3 06-performance.md:43 场景 1：U7 百万条读取

```text
$ python3 -B -m unittest -v research_data.tests.test_performance.Scenarios.test_case_01
test_case_01 (research_data.tests.test_performance.Scenarios.test_case_01) ... ok
```

### P6.4 06-performance.md:48 场景 2：U7 读写并行

```text
$ python3 -B -m unittest -v research_data.tests.test_performance.Scenarios.test_case_02
test_case_02 (research_data.tests.test_performance.Scenarios.test_case_02) ... ok
```

### P6.5 06-performance.md:53 场景 3：U7 接口等价

```text
$ python3 -B -m unittest -v research_data.tests.test_performance.Scenarios.test_case_03
test_case_03 (research_data.tests.test_performance.Scenarios.test_case_03) ... ok
```

## 文件清单

仅计入本次实现及验证文件。规格和计划由项目工作流单独管理。

### 修改 14 份

- `.gitignore`
- `docs/trading-hub/2026-12-14-company-validation.md`
- `skills/research-account/references/researcher.md`
- `skills/research-account/scripts/check_references.py`
- `skills/research-account/tests/test_report.py`
- `skills/research-company/SKILL.md`
- `skills/research-company/scripts/research.py`
- `skills/research-company/tests/test_integration.py`
- `skills/research-source/SKILL.md`
- `tools/x-post/README.md`
- `tools/x-post/archive.mjs`
- `tools/x-post/migrate.mjs`
- `tools/x-post/sync.mjs`
- `tools/x-post/tests/sync.test.mjs`

### 新增 41 份

- `research_data/__init__.py`
- `research_data/adapters/__init__.py`
- `research_data/adapters/local.py`
- `research_data/adapters/mapping.py`
- `research_data/adapters/x.py`
- `research_data/compat.py`
- `research_data/contracts.py`
- `research_data/events.py`
- `research_data/export.py`
- `research_data/imports.py`
- `research_data/query.py`
- `research_data/safety.py`
- `research_data/service.py`
- `research_data/sources.py`
- `research_data/storage/__init__.py`
- `research_data/storage/migration.py`
- `research_data/storage/migrations/001_research.sql`
- `research_data/storage/selection.py`
- `research_data/sync.py`
- `research_data/tests/__init__.py`
- `research_data/tests/benchmark.py`
- `research_data/tests/support.py`
- `research_data/tests/test_contracts.py`
- `research_data/tests/test_import.py`
- `research_data/tests/test_migration.py`
- `research_data/tests/test_performance.py`
- `research_data/tests/test_query.py`
- `research_data/tests/test_regressions.py`
- `research_data/tests/test_repairs.py`
- `research_data/tests/test_storage.py`
- `research_data/tests/test_sync.py`
- `research_data/versions.py`
- `research_data/visibility.py`
- `skills/research-library/SKILL.md`
- `tools/research-data/README.md`
- `tools/research-data/benchmark.json`
- `tools/research-data/cli.py`
- `tools/research-data/compat.py`
- `tools/research-data/maintain.py`
- `tools/research-data/validation.md`
- `tools/x-post/research-bridge.mjs`

无文件删除。
