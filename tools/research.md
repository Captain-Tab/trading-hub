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
2. 将核对结果随原请求提交。每个 claims 元素含唯一 id、kind（fact 或 hypothesis）、text、instrument、period、所引原值的 unit 和 refs。每条引用从 facts 复制 accession、version、location 和可选 value，补上 direction（support、oppose、unknown）及 reason。支持与反对并存时程序可输出 conflict。方向来自原文核对，不能直接指定最终 status。
3. 用 alternative 写最有力的替代解释，用 gaps 列关键缺口。缺口使该项变为 unknown，报告保留其余判断。资料齐全但无法区分解释时允许 complete 且结论为 unknown。tests 列出 metric、date、action 及适用的 operator、threshold。到期后在原条件的 review 中填写该项已核实的引用、方向和 checkedAt，时间必须落在检查日开始至截止前。核实反证也能完成复查。若 review 提供 metric，必须与原条件一致。旧 method 的 tests 及各关 gates 也支持 review，关键核对未获支持时不能为绿。
4. 公开时间须早于 cutoff。asOf 另限取得时间且排除临时资料。使用现行方法回看生效前资料时 retrospective 为真。要求当时已生效的方法可传 historicalMethod=true，不可用时会列缺口。
5. save=true 只发布完整结果。未同步的外部输入仅留摘要和引用。复查用 operating- 文件名中的 64 位摘要作为 reviewOf，沿用原问题、稳定主张编号和更晚的 cutoff。analysis.review 列出新增披露和判断变化。系统回放同时限制旧报告的依据，旧版快照尚未取得或只有未同步摘要时返回 partial，不展示旧结论。见[可执行请求示例](../skills/research-company/tests/test_operating.py)。
