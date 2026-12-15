# 采集验收记录 · 2026-12-14

**按收敛后的工具职责，V1–V8 均取得实证。** 原口径 5/8 和各轮数据限制保留在下方。验收只证明指定材料的获取、隔离、交接与复查能力，不代表全部历史均已取得或已生成公司分析报告。

## 本轮收敛验收

按下方离线命令逐组重跑。采集 71、资料库 96、性能 5、X 工具 25、通用预检 36、账号 23、公司 22，共 278 项通过。首轮 276 项后补充 2 项图片边界测试，已重跑采集 71 项、资料库 96 项与真实 CJ 包，其余组沿用本轮结果。沙箱内通用预检两项 OCR 缺少图片结果，获准在沙箱外重跑该组 36 项全部通过。未将重试累加。入口基准 brief / full 分别 459 / 1019 字节，进程内原件调用均为 0。百万行 SQL 新连接 / 预热 P95 毫秒，单条 0.072 / 0.061，账号页 0.412 / 0.300，深分页 0.249 / 0.184，期间 0.272 / 0.210，实体 9.091 / 11.448，英文全文 2.497 / 2.155，中文短词 193.308 / 209.618。

本轮复用已授权隔离库并读取实际 CJ 单账号根，新增外部请求 0，新增预留 0。PDF 原件在沙箱内预检未获可用结果，授权环境复查通过。历史外部请求、费用、时间及入口见后文。

| 组 | 验收结果与边界 |
|---|---|
| V1、V2 | 分别按 FY2026-Q2、earnings_release 与 10-Q 选取，IR 16,507 字符、SEC 204,576 字符。两者均以 v1 和 acquisitionId 读回正文、原始字节，校验 SHA-256 前缀 d20af024a073、92991421e35c |
| V3 | 沿用已授权 X 两页证据。复查 3 条，抽核 v1 原件 0b3526677866，窗口 matched=0、partial，13 条受限未重判，游标未耗尽。未新增 X 请求，续页及未知账单行为另用隔离模拟验证 |
| V4 | 真实 CJ 单账号根重新隔离导入 465 条正文，1 条 suspicious-text 按记录摘要隔离，119 个图片引用延后，没有缺失路径。未声明 OCR 或 UTC 完整。实际图片抽检沿用前轮，按需补图另有隔离测试 |
| V5、V6、V7 | RSS 20 条索引，SIA 网页正文 2,944 字符，PDF 2,124 字符。网页与 PDF v1 原件摘要前缀 33d38548f7c7、cc0f85aa4db9。仅本地复查时已过新鲜期，返回 partial，不声称最新 |
| V8 | 复用前轮账号引用和事件快照，对 V1、V2 逐件核对文种、季度、正文、版本、获取 ID 与摘要。公司估值及事件比较成稿不在采集验收范围 |

新反例见 test_planning、test_recovery 和 test_source_policy。明确季度前零请求，历史截止收窄远端窗口，历史 asOf 不付费。子项已提交而父回执中断时有游标只取剩余页，无游标仍受限时零请求。相同小型 HTML 首次提交由 5 次原件检查降至 1 次，本地预览及提交各 1 次，异常可定位，未读图片与已补图证据按不同获取 ID 复查。缺授权时即使已有正文仍返回补图缺口，首次缺件后补齐图片可获得独立获取证据。

## 历史验证环境

使用临时隔离根 trading-collect.U6zzVkyN/isolated 和 b-web，未切换用户资料库。账号与公司回查共用 V3。

## 方案 B 扩展复验

本轮采集 61、资料库 96、X 工具 25、账号 23、公司 22，共 227 项通过。新增的 7 项包含在采集套件中，可单独运行 `python3 -B -m unittest -v research_collect.tests.test_source_policy`。百万行性能及通用预检的上次结果单列，本轮未重跑这两组。git diff --check 通过。

| 组 | 复验内容 | 结论 |
|---|---|---|
| V1 | 美光 FY2026 Q2 IR，清单 6416288228fd，1 次请求，3.61 秒 | 完成。结构化公开时间 2026-03-18T15:01:00Z，纯文本 16,507 字符，v1 原件摘要 d20af024a07392 |
| V2 | 美光 SEC 10-Q，清单 2d5e4db08406，3 次请求，35.10 秒 | 完成。分开识别回购授权用语和凭据。正文 204,576 字符，v1 原件摘要 92991421e35c6e，两份 JSON 附件均从隔离库逐字节核对摘要 |
| V6 | SIA 行业网页，清单 65bfd9f8de7e，1 次请求，2.24 秒 | 完成。公开时间 2026-05-04T12:00:18Z，正文 2,944 字符，v1 原件摘要 33d38548f7c721 |
| V3 | 仅复用原 Serenity 隔离库，无新增 X 请求或预留 | 原范围、附加同账号来源、降低阅读要求、扩大至 12 小时均返回 incomplete_batch，匹配数为 0。先前受限的 13 条未重判，仍有游标 |
| V4 | CJ 单账号目录直接核查，另以隔离样本测试 Swift 预检和入库 | 465 条正文通过预检，1 条待复核。6 条第三方分析引用 12 个可定位帖子。119 个图片路径均可在授权根内读取。抽样 3 条推文及 3 张图均通过归档和哈希核对。未对其余图片逐一执行 OCR，时间精度仍有缺口 |
| V5、V7、V8 | 沿用首轮证据 | RSS 和 PDF 完成，公司完整报告仍待验证 |

V1、V2、V6 均为免费公开请求，表中列本轮端到端调用，不含排查误报时的只读探测。三份 HTML 的原始扫描状态为 REVIEW，普通读取只交付复检通过的静态正文。三个本地复查均为 0 远程请求。用隔离库重新核验了三份原件及两份附件的 SHA-256。未开放域名级整站豁免。

## == TOOL EVIDENCE ==

仓库根目录，macOS、Python 3.15、SQLite 3.54.1、Node、Swift。新套件依赖见研究采集 requirements。以下命令不需访问外部渠道。

```sh
python3 -B -m unittest discover -s research_collect/tests -t .
python3 -B -m unittest -v research_data.tests.test_contracts research_data.tests.test_storage research_data.tests.test_import research_data.tests.test_sync research_data.tests.test_query research_data.tests.test_migration research_data.tests.test_regressions research_data.tests.test_repairs
python3 -B -m unittest -v research_data.tests.test_performance
node --test tools/x-post/tests/*.test.mjs
python3 -B -m unittest discover -s tools/source-check/tests
python3 -B -m unittest discover -s skills/research-account/tests
python3 -B -m unittest discover -s skills/research-company/tests
python3 -B tools/research-collect/benchmark.py
```

| 套件 | 结果 |
|---|---|
| 采集、原资料、性能 | 50、96、5 通过 |
| X 原工具 | 25 通过，跳过 0 |
| 预检 | 沙箱内 Swift 生成样本失败 4 项。P3 在沙箱外复跑 36 项全通过，此后预检代码未变，计一次 |
| 账号、公司 | 23、22 通过 |
| 静态 | Python 语法与 git diff --check 通过 |

### 场景证据范围

[测试目录](../../research_collect/tests/) 中 test_sNN 按总纲编号定位。各组数量含旧接口回归，不能视作实测渠道数。

| 场景 | 证据和限制 |
|---|---|
| 1–4、23、27 | test_registry、test_catalog、test_cli。登记、别名、停启、冲突、筛选分页和配置重放 |
| 5–9、22、28–29 | test_planning、test_permissions。期间、临时、权限与替代路径。未确定财季时不联网，目录推导交给公司研究端 |
| 10–13、30–31 | test_adapters。CIK、RSS/Atom、登录页、文件与四级预检。混合文件使用不可解析的 PDF 样本 |
| 14–18、24、32–33 | test_ingestion。原件与附件、撤销、增量、版本与双截止。场景 33 的两个时间界限都允许第 2 版。明确限定已撤销入口时不可交付，不限定入口时测试要求返回仍合法的第 2 版。总纲场景 33 已明确这两种入口范围 |
| 19–21、34 | test_recovery。7/10 加续办、回滚、未知结果和重放。7/10 用十个入口模拟。另注入父回执中断，分别验证存在下一页和受限末页的恢复行为 |
| 25–26 | test_upgrade。旧库差异与重复升级恢复 |
| 35 | test_consumers 与原账号、公司测试。链接当前可定位和历史锁版分离 |
| 36 | 实测见下表，缺项保留。test_validation 另验证 5 份归档复用零新增请求和部分窗口不可冒充完整 |

### 性能

100 个入口中 3 个符合条件，首屏 2 个 ID 一致。20 次 P95，单位毫秒。进程内每次仍经公共接口打开连接。进程内证据读取探针两种模式均为 0。

| 模式 | 返回字节 | 新进程 | 同进程 |
|---|---:|---:|---:|
| brief | 459 | 69.787 | 1.297 |
| full | 1019 | 67.172 | 1.263 |

百万行测试，20 次 SQL P95 毫秒，按新连接 / 预热连接记录。单条 0.069 / 0.052，账号页 0.472 / 0.310，深分页 0.270 / 0.191，期间 0.239 / 0.214，实体 8.684 / 7.818，英文全文 3.085 / 1.999，中文短词 165.080 / 182.208。只覆盖既有资料查询，未据此推断百万条采集覆盖查询的性能。

## 首轮实际验证

通过 research_collect.execute 逐项登记隔离入口，preview 后按清单执行，归档经 content.get 指定版本与获取 ID 复查原件。除 X 外未使用付费渠道。秒数包含本轮准备及处理。未将原文、凭据、联系邮箱或个人目录提交到仓库。

| 组 | 实际范围和依据 | 请求与结果 |
|---|---|---|
| V1 部分 | [美光 FY2026 Q2 IR](https://investors.micron.com/news/press-release/2026/Micron-Technology-Inc--Reports-Results-for-the-Second-Quarter-of-Fiscal-2026-03-18-2026/default.aspx)，e77da7fbbc1d | 首次沙箱网络失败，外部 1 次，3.71 秒。REVIEW，未交付正文 |
| V2 部分 | [美光 10-Q](https://www.sec.gov/Archives/edgar/data/723125/000072312526000006/0000723125-26-000006-index.htm)，26719b93b7c5 | 3 次，21.41 秒。submissions 和 companyfacts 均通过，核对 CIK 0000723125 和 2026-02-26。文件 BLOCK，未交付正文，未归档该组 |
| V3 部分 | Serenity，账号 1940360837547565056，2026-03-10 UTC 00:00 至 04:00，f04cae866835 | 历史检索 2 页，首轮 3.59 秒，续办进程 2.30 秒。3 条原文可复核，13 条受限，仍有游标。首条 v1 摘要 a07a185f887636。获准 0.50 美元和 40 条，累计预留 0.10 美元，实扣未知。停止继续付费 |
| V4 部分 | Trader-Archives/cj/data，29f55f1ea010 | 本地 0 请求，6.12 秒。437 个正文对象，873 次获取，首条 v1 摘要 f27d4c0b1f2f70。191 条受限、12 条校验失败，119 个附件引用。437 条未确认 UTC，不作完整历史覆盖 |
| V5 通过 | [美联储新闻 RSS](https://www.federalreserve.gov/feeds/press_all.xml)，6bb36f523994、6117aa8743da | 两次各取一页，共 2.65 秒。20 条均有时间，第一次新增 20，第二次重复 20，新增 0。索引读回 20，未抓链接，范围外未知 |
| V6 部分 | [SIA 行业网页](https://www.semiconductors.org/global-semiconductor-sales-increase-25-from-q4-2025-to-q1-2026/)，c062d21a7635 | 1 次，3.16 秒。REVIEW，未交付正文 |
| V7 通过 | [SIA 2026 年 4 月 PDF](https://www.semiconductors.org/wp-content/uploads/2026/06/April-2026-GSR-Table-and-Graph.pdf)，738ca21ed76e | 1 次，8.73 秒。预检覆盖第 1、2 页，未报缺页。全文 v1 原件回读摘要 cc0f85aa4db9f3，后续本地查询 0 次远程 |
| V8 部分 | 共用 V3 原件及用户已有 MU 财务、行情快照的隔离副本 | 0 外部请求。原件摘要与预检一致，账号链接核对 0 问题，不证明历史版本。测试事件第 1 版证据回查及两个独立快照读取通过。未验证完整公司估值及事件比较报告 |

X 的本地回读原先把部分窗口算作已覆盖，实测促成修正。复查同一窗口为 incomplete_batch，第二页以原任务和预算续办。后续不得用另一个任务重置预算。归档计数与独立正文数须分别报告。

## 单独配置探测

绑定项目 SEC_CONTACT_EMAIL 的 User-Agent 请求 SEC 官方 submissions，HTTP 200，核对美光 10-Q 申报号 0000723125-26-000006。FRED_API_KEY 请求官方 observations 端点，FEDFUNDS 2025-01 返回 HTTP 200 和 1 行有效记录。仅验证密钥可用性，本期不含 FRED 采集适配器。

## 方案 B 最小验证

本轮聚焦已核验的 X 账号和 post 入口。策略由宿主根据来源、入口、格式和访问方式选择，提交时复核，读取按获取记录保存的规则重新扫描。仅处理 JSON 推文正文字段开头符合格式的账号提及。普通导入、CSV 输入、非正文字段及未核验入口沿用原限制。

运行 `python3 -B -m unittest -v research_collect.tests.test_social_policy`，4 项通过，包含在本轮采集测试 54 项内。资料库 96 项通过，预检 36 项通过，共 186 项。预检中两项本地图片识别在沙箱内失败，在沙箱外复跑全部通过。

| 验证层级 | 实际结果 |
|---|---|
| 原始 JSON 片段扫描对照 | cj 的 466 条从 436 条通过变为 465 条，0xmagnolia 的 781 条从 258 条通过变为 777 条。仅比较扫描规则，没有批量入库 |
| 真实本地样本 | 用 0xmagnolia 归档里的账号资料作本地绑定，选取 5 条原先被公式规则拦截且无本地附件的原始 JSON。隔离库新增 5 条正文、5 条独立标注。原件 SHA-256 比对、本地回读和 CSV 转义各 5/5，通过后清理临时样本 |
| 负例 | 混合批次 9 条中仅正常提及入库，7 条预检拒绝、1 条身份冲突。未核验入口不能采集，伪造策略参数被拒绝。模拟 X 后续危险响应没有撤销先前的可读版本 |

无付费或真实 X 请求。未重判旧库受限记录，未验证 SEC 网页放行、真实 X 续页、附件定位或跨窗口覆盖，本轮结果不改变前述综合验收状态。
