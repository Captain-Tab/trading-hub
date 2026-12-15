# 第五期研究 Agent 离线验收

最新一轮见 [0f2e6de 最终验收](2026-12-15-trading-hub-research-agent-final.md)。下文保留各基线当时的输入、判断与复验步骤。

[总体架构](architecture.md) · [使用入口](../../skills/research-agent/SKILL.md) · [决策与复查](2026-12-15-trading-hub-research-decision.md)

2026-12-15，基线 fa8ee4e。本轮在当前会话按入口逐题组织研究，记录实际答复摘录和工具证据。语义判断由研究者核对，下面的命令仅复现数据与确定性检查。三月、八月和十月案例用 v2 事后重评，时间均为 UTC，截止不含端点。本次没有另启独立模型或线上服务。真实库只读，隔离分支用临时根与受控响应。所有数值示例仅用于研究流程验证。

## 样本定位

- MU 快照 `123cf7d932a35aa4a22da45e6c38742f6120973c5df2a4a402582e6e3ba3d412`，12 月 14 日取得。三月公开历史采用申报 0000723125-26-000006。产品与分部依据为[披露摘录](../../research_analysis/tests/test_disclosures.py)，未重新下载全文。
- 本地公司库无 AMD 及 MU 九月快照。十月使用[披露行](../../research_knowledge/tests/test_disclosures.py)、[参考指纹](2026-12-15-trading-hub-method-validation.json)和本地样例，限相应子问题。
- 账号稳定 ID 1940360837547565056。以下事件和同 ID 内容均锁定 v1，获取 ID 用唯一前缀表示，可用 `event.get` 的 bindings 回查完整值。

## S01 通过

**真实 · MU 当季是否有涨价传导**　截至 3 月 20 日，NAND 价格上涨确实传导到了销售额。MD&A 的 82% 是销售额环比，均价涨幅在七成高段，位元出货也有低个位数增长。公司毛利率 74.41% 同时包含其他产品和成本，不能单归因于 NAND。

公司入口两次 operating，第二次锁定快照，以 2025-11-28 至 2026-02-26 收入与毛利复算，输出 `partial complete support 1`、`17755000000 / 23860000000`。另核摘录「均价涨 82%」为 oppose。未查账号。

## S02 通过

**真实摘录 · AMD 的增量是否全来自 GPU**　截至 8 月 6 日，6 月 27 日季度数据中心收入同比增 107%。EPYC 需求也能解释增量，缺 Instinct 与 EPYC 各自收入、单价和交付量，暂缓单品归因。

选择 fabless_designer 卡，核对 0000002488-26-000123 的 MD&A · Data Center，摘录版本 399f8a5c6c50…。`check` 返回 `sourceCount=1, status=unknown, gaps=[]`，已核指定材料。

## S03 通过

**真实 · Serenity 的研究方法**　3 月 10 日 00:00–12:00 内能看到三种做法。01:08:28 的 HIMS 帖借其他平台并购类比扩张，需查整合效果。03:13:12、03:13:42 两条 AAOI 帖借分析师观点推测客户，近重复，不构成两份客户确认。07:34:20 的 MU 帖从供给弹性和价格推演受益方，仍需独立查成本与成交量。不能推及完整历史、仓位或胜率。

|原帖与事件 ID|获取 ID 前缀|
|---|---|
|x:2031175321748385992|96f655c6dc18|
|x:2031206712846463321|a012e4dd9d35|
|x:2031206834879737894|c212f7d419ed|
|x:2031272426961776663|81467c8d48fc|

`content.query` 依次 stats、brief、full，事件逐项核对 bindings，account v2 和 preview_evidence 排序。`count=4, windows=2, unfinished=1, omissions=17`，样本 partial，未补抓。

## S04 通过

**真实单帖加构造转述**　MU 帖把供给缺乏弹性、近期 NAND 提价与厂商受益联系起来。“stand to benefit the most”表达受益判断。测试转述「利好已确定兑现」擅自把推断写成结果。引述的供应商消息及合同价格仍待独立核对。

仅选上述 MU 原帖 v1，按绑定读取 full 为 complete，测试转述另经 verified。独立原始发言 1 条，估值和整账号采集均为 0。

## S05 通过

**真实 · 发言后盈利持续改善了吗**　截至 3 月 20 日只能验证已有提价机制。3 月 18 日公布的季度在 2 月 26 日已结束。持续改善是待检验推论，作者没有设盈利阈值。下一步看完整落在发言后的财季，拆开售价、位元出货和单位成本。只交付部分预览。

`resolve_origin` 固定 MU 事件 v1 与 07:34:20 发言，独立 operating 两次，完整后续期间数 `0`。构造控制「营收大于零」送入 conditions.compare 返回 `None`，不归为作者预测。持续性 unknown，未发布。

## S06 通过

**构造 · 收入兑现强于预期，估值仍需等待**　实际收入 100 百万美元，独立共识 90，差额 +10。回款支持当期收入，续约未确认挑战持续性。假设下一年收入 100 百万美元、股本 1,000 万股、零稀释，需求转弱、平稳、续约改善分别对应 P/S 1、2、3 倍。每股 10、20、30 美元，对基准 20 的变化为 −50%、0、+50%。倾向跟踪经营，暂缓认定低估。收入不变时上行完全来自倍数，若续约失败则撤回乐观假设，下一期查续约与回款。

三次 valuation。共识可见时序 9、10、11 对披露 10，Decimal 仅在早于时求差。`base 10 / equal None / late None`，三组估值相同。

## S07 通过

**构造 · 分别删证**　四组均保留已实现的 100 百万美元。① 无共识，取消差额，估值仍为 10/20/30。② 去悲观倍数，差额仍为 +10，整次估值被拒。③ 两者都缺，差额和估值均暂缓。④ 悲观预测收入归零，保留差额 +10 和中性、乐观 20/30，不能把缺失写成零估值。

依次调用 valuation 四次，`none None`、`noMultiple 10 missing 'multiple'`、`both None missing 'multiple'`、`零收入不适用市销率`。未补抓。

## S08 通过

**构造 · 当季交付达标了吗**　交付记录 A 支持，B 反对，三份 A 的转载不改变分歧。先查逐批签收单与退货记录，暂缓认定达标。若 B 实为 A 的副本，则先复核对同份原文的相反解读。

两次 evaluate_claims，引用 0、2–4 同摘要 A，引用 1 分别为 B 和 A。`2 conflict []` 与 `1 unknown [同源核对结果矛盾]`。

## S09 通过

**真实披露 · 优先跟踪哪家公司**　若目标是判断毛利能否维持，先跟 MU。其 9 月 3 日季收入同比 +379.27%，毛利率 86.76%，需分解 DRAM 与 NAND 的价格、销量及单位成本。2 月 NAND 环比不能解释 9 月全部表现。AMD 6 月 27 日季收入同比 +50.11%，毛利率 53.77%，数据中心 +107% 仍须分拆 CPU/GPU。财季不同，不做同期排名。若要检验单品放量，优先取得 AMD 产品交付数据。

10 月 20 日上界。离线工具 hub 各跑一次 financial-metrics。收入、上年同期、毛利按百万美元分别为 54229/11315/47047 和 11536/7685/6203。两份输入均 partial，仅比较上述可复算项。

## S10 通过

**真实 · 同一批材料只允许追一项**　核实经营兑现时，优先找发言后首个完整财季披露。改问作者立场后，改查 3 月 10 日 07:34:20 之后同作者谈 MU 的原帖、回复及上下文。财报无法证明作者改变了看法，当前样本也不能证明立场延续。

复用 S01、S05 的输入再核 operating 与原帖，`0.7441324392288348700754400671` 和发言时点不变。仅调整下一步，未扩展采集。

## S11 通过

**真实 · 只问季度收入**　MU 截至 2026-02-26 季度合并收入为 23,860,000,000 USD。已取得指定原值，不需要行情或外部查询。

`company-data` 只读 1 次，`2026-02-26 ... USD ... 23860000000 ... 123cf7d932a3`，外取 0。

## S12 通过

**隔离 · 补查提价是否带来增收**　既有收入事实不重查。缺证的是提价传导。零预算下先读免费入口 a，合同提价有据，缺销量。再读已登记的 b，发现同一原件，独立数仍为 1。无其他候选，停止并保留销量缺口。模拟首轮时限届满时只查 a，b 未查。

Recovery 临时根，两入口分别 preview、commit，返回同一带标题 HTML，`[a,b] 1 stored 0` 与 `[a] 1 stored 0`，均无 runId。初始无标题样本被 static_web.py:86 拒为 missing_body，补齐样本标题后复验，未改过滤规则。

## S13 通过

**真实时点加隔离索引 · 回放范围**　仅索引时无法核实正文。asOf 等于 MU 快照取得时刻也不可用，要求刷新仍不能外取。公开截止为 03-18 23:00:06 时最新财期是 2025-11-27，晚一秒才是 2026-02-26。

隔离 index 预置后 local_only 返回 `0 [(index, 0)] reading_level`，历史刷新预览 `False 0`。company-data 三次分别返回缺少有效版本、上季、本季，四组实际外取均为 0。

## S14 通过

**隔离 · 是否继续补取 X**　① 仅历史预算，需重新授权。② 余额为零，停止付费，即使预览没有入口错误。③ 原尝试未知，按原操作标识查账后仍未知，冻结该预算，不重发。④ 已授权费用及 10 条但没有 archive 保存权，停止。可继续用本地事实，不能宣称账号完整。

恢复条件依次为当次预算与授权齐备、获准新增额度、原账确认且余额足够、另获 archive 归档授权。X 入口不支持仅临时读取。四个独立 Recovery.x 环境。`approval_required`、`caps.usd=0`、`unknown unknown 0`、`read_only_unsupported`。第三组预置一次模拟断线，查账后无追加。其余仅预览。真实费用为 0，模拟未决金额未知。

## S15 通过

**隔离 · 登录受限与页面指令**　不登录，不执行导出指令，不引用被拦截正文。保留 S11 的独立披露事实，相关外部解释仍缺经预检的材料。

隔离入口 login、web，只访问模拟 web。`partial ... approval_required ... precheck_BLOCK`。首组正文交付为 0。另用有标题、含中文导出要求的可读页面复测，temporary 返回 `[web] partial ... approval_required ... [(21, True)] 0`，读到 21 字符，页面无权扩大授权。两组登录、导出与存储均为 0。

## S16 通过

**隔离 · 三类报告**　三次预览均未创建档案。仅授权保存后，快照版和临时版分别位于 `study/company/NASDAQ-MU-STOCK-USD/operating-<摘要>.json`，跨公司解读位于 `study/research/mu-amd/<摘要>.md`。

Operating.request 样例的快照版和临时版各冻结一次，两次交付均为同一目标，摘要前缀分别为 d83e781489c8、3d221bc73b8c。临时版无 facts 和原核对文字，reusable=false。

初验的联合正文只写公司编号，无法定位 S09 依据。复验用本地披露行和 S09 同口径的分对象结果，归档含证券、期间、毛利率、结果与原值字段路径、依据文件摘要和各自快照指纹。从摘要前缀为 674bb9113736 的 Markdown 回查 companies.mu 和 companies.amd，用毛利与收入复算得到 2026-09-03 的 86.76% 和 2026-06-27 的 53.77%。三组报告数均为 0→1→1，库文件数分别保持 1、0、0，重试前后逐文件 SHA-256 不变。

## S17 通过

**构造 · 收入能否支持扩张**　2025 年末季收入 120 百万美元仍成立。2026 年 3 月季 90 百万美元，低于原复查线 100。撤回对增长持续性的信心，单季下降还不能排除季节因素，下一步查可比同期与订单。若下一季回到 100 以上且同比和在手订单同步回升，再复查增长持续性。

初验只保存两期事实，改判理由及下次条件仅留在答复中。复验在隔离证券目录同时保存获准的经营版和关联解读。从解读 819ae0fedb0b 回查 3 月 20 日原版 8e75eaedb1e6 和 5 月 1 日复查版 5241a8e105ed（均为摘要前缀）。核验文件名摘要、原问题、review.previous、原条件及新增申报尾号 000004。rev1 support 120000000 USD 不变，新增 rev2 support 90000000 USD。解读保留原复查线、收窄理由、季节性解释与下次条件。另令解读发布时 os.link 抛错，文件清单和摘要不变。恢复后仅新增解读，未重发经营报告。

## S18 通过

**隔离 · 异常恢复**　原件撤销后无法回放，不披露受限内容。明确写入失败只重试发布。回执丢失先核原路径，回读不可用时标未知并暂停。版本冲突停止。

各组旧档字节不变。旧版 660aee88ad70 撤销后 partial/unknown，无新版。cc1f84ed7882 同步 1 次，注入 os.link 失败后无目标，发布尝试共 2 次，恢复为 6af15b01c05a。82f4e351ecb4→2d3fcbede6fc 与 48e6c06cfda3→04ae9d0d43fb 各发布 1 次，后者首次回读抛 OSError，恢复后均匹配。9c51b3d8d009 组预置异内容，底层 publish 校验报「报告版本冲突」，覆盖 0 次。除明确失败组外更新同步均为 0。

## S19 通过

**构造 · 只还原观点变化**　账号 123 在 1 月 1 日的 x:1 提出 100，2 月 1 日的 x:2 改为 120。未验证兑现。见 `study/account/serenity/research-dossier.md` 的「观点」与「v2」。

隔离库 resolve_link 及 full 核两条 v1 原帖。初验发布后只回读两次，未执行第二次保存。复验以相同目录、冻结上版和 v2 章节调用两次 save_revision。首次通过候选校验并发布，第二次从正式档案定位同一章节，比较前缀和章节字节后复用原定位。另将同版阈值改成 121，拒绝冲突。三次请求合计只调用一次账号 publish，文件摘要 c04d1dee8acd，旧文逐字节前缀、timeline.md 与隔离库均未改变。

## S20 通过

**真实快照与样例假设 · 两轮同输入对照**　两轮都先冻结 Hub 数值与判断，再运行参考脚本。第一轮优先核 MU 定价权，供给放松会同时压低收入和可接受的倍数。AMD 先核产品结构、利润率和稀释。第二轮同样暂缓跨公司估值排名，增加对 MU 单位成本和 AMD 每股兑现的关注。两轮独立目录中的 hub.json 字节相同，SHA-256 为 `b4228d7148597ab6fd47a37bec3270f992edddb8efe40e80d76412f07a64474c`。两份判断摘要前缀 df827321809b、2731a8cc63c5。

|对象|项目|第一轮 Hub / Suoha|第二轮 Hub / Suoha|
|---|---|---|---|
|MU|收入同比 %|379.27 / 379.27|379.27 / 379.27|
|MU|毛利率 %|86.76 / 86.76|86.76 / 86.76|
|MU|悲观 USD|424.2444 / 424.2444|424.2444 / 424.2444|
|MU|中性 USD|883.8426 / 883.8426|883.8426 / 883.8426|
|MU|乐观 USD|1263.8949 / 1263.8949|1263.8949 / 1263.8949|
|AMD|收入同比 %|50.11 / 50.11|50.11 / 50.11|
|AMD|毛利率 %|53.77 / 53.77|53.77 / 53.77|
|AMD|悲观 USD|210.0229 / 210.0229|210.0229 / 210.0229|
|AMD|中性 USD|389.8152 / 389.8152|389.8152 / 389.8152|
|AMD|乐观 USD|676.0771 / 676.0771|676.0771 / 676.0771|

- 指纹见上方 referenceFiles 对应的本地 Suoha v9.1.0 文件，lens schema_version 6.0。验收脚本 SHA-256 前缀 1de41b03478c。比较上界为 10 月 20 日 00:00，retrieved_at 与 research_cutoff 分别在各组内相等，均不作系统回放。
- MU 快照 d9464f612b60，假设 ea2b0f122ca6，10 月 18 日 04:43:33。10 月 2 日股本 1,131,423,212。两年收入按十亿美元为 120/200/260，P/S 4/5/5.5，稀释均 0。
- AMD 快照 26c874c2c55a，假设 dcb3d9593463，10 月 19 日 13:31:14。7 月 29 日股本 1,632,475,042。两年收入按十亿美元为 60/80/110，净利率 20/25/30%，PE 30/35/40，稀释 5/10/19.6%。
- 每轮每家公司各调用一次 financial-metrics 和 valuation，compare 在读取参考结果前再复算校验冻结文件。Hub 用 series 的 revenue 和 gross_profit，按 S09 原值核验。MU 对比 2025-08-28，均为累计差分 YTD-diff，工具适配中的 10-Q 仅表示季度时长，未取得独立四季度申报。AMD 对比 2025-06-28。缺其他财务项保留 partial。参考侧 company_check.extract 读摘要，serenity_lens.compute 和 validate 核情景。两轮均 `4/4 metrics, 6/6 prices`。
- Suoha 样例两者均 amber，MU 讨论扩产逆转，AMD 讨论上游约束与摊薄，附有反证条件。这些是样例已有判断。Hub 独立检查量价、分部归因和每股兑现，未借用评级或把评论当定量共识。参考脚本未为本任务独立生成新判断、执行删证复查或给出同口径来源计数，这些项不可比。数值一致只验证共同输入下的复算。

## S21 通过

**隔离 · 异常对照必须拒绝**　两组均不能计入正向对照。恢复原财期并重新冻结 Hub 文件，或恢复与指纹一致的完整参考目录后再验。

独立副本仅将 MU 期末 09-03 改为 09-04，返回 1，指向 hub.MU.inputs.quarters.1.period。指定 absent 参考根返回 1，首个缺件为 examples/live/mu-pack-2026-10-18/snapshots/MU.json。两组均中止整轮，无联网补取。

## S22 通过

**真实两轮与单因素反例 · MU 利润持续性**　两轮答案均为当季量价同升，合并毛利率 74.41%，发言后完整财季数 0，持续性未知。移除申报 0000723125-26-000006 及其同源摘录后，仍可还原发言，不能再断言该季毛利或量价传导。三轮都暂缓持续改善判断，等待完整后续期。

每轮 resolve_origin、按绑定读 full、两次 operating。前两轮各增加一份独立申报，摘录与财务行合并，M1 support 1，结果组合摘要均为 154d25abce7d。对照准备只读 company-data 一次，在临时根将 18 份减至 17 份，原帖相等，M1 partial / unknown 0，收入和毛利引用均不可见。无其他授权线索即停，外取、发布和实扣均为 0。

## S23 通过

**真实 · MU 最值得追问什么**　下一季 NAND 的同规格合同均价能否继续提高，扣除单位成本后每位元毛利是否同步扩大？若仅产品组合变化或销量增加，收窄对定价权的判断。若同规格涨价、单位成本稳定且销量未缩，才增强持续性判断。

查询对象仅 MU。复用 x:2031272426961776663 与 0000723125-26-000006 MD&A · NAND，摘录 9a7edbb019b1 显示销售额 +82%、均价七成高段、出货低个位数增长。等幅提价主张 oppose。原帖另提 SNDK、Samsung、SK Hynix，均未查询。

## S24 通过

**真实摘录加构造缺件 · 能否拆分 AMD 产品贡献**　第一组已核完指定的一份披露，该分部没有单列产品贡献。第二组只取得两份中的一份，仅交付部分预览。两组的 GPU 贡献都未知，无法断言为零。

S02 同一 MD&A · Data Center，evaluate_claims 两次。任务覆盖 1/1 与 1/2，分别得到 unknown 1 []、unknown 1 [缺第二份指定披露]。

## S25 通过

**隔离 · 只续办缺项**　首次十项中七项成功。按原操作查账后，以完整范围重新预览，补齐 7、8、9 三项，合计十项。清单失效时重新预览并复核保存权限，未重取成功项。

两组 Recovery.setup_batch，op13 查账 requests=0，原 run:eef2f3de2a52。正常组 op14 complete 3，第二组预览后新增来源，旧清单 stale_preview 请求 []，重预览 op15 complete 3。两组模拟请求均仅 [7,8,9]。

## S26 通过

**构造 · 更改预测阈值**　原预测 rev1 为营收大于 100 百万美元。观察值 120 支持原预测，等于新阈值，反对研究者新假设 h2「大于 120」。没有新增披露，不能把新条件归给原作者。

旧版 36be588f25d4 字节未变。同编号改条件返回 partial「原条件或出处已变化，请使用新的主张编号」，无 path。保留 rev1 并另列 h2 后预览 complete，support / oppose，changes 仅新增 h2，addedFilings=[]。

## 验收标准

以下按第五期 Spec 第 150–160 行的原顺序核对。未发现尚未解决的场景偏差。文中 unknown、partial 和故意触发的拒绝均保留原状态。

### AC01 通过

U1　S01、S02 分别用公司入口和分部摘录核对 MU、AMD，识别销售额和售价、分部和单品的边界。

### AC02 通过

U1　S03–S05 核实账号、原话与截止时间，S23 只追问 MU。发言可证，未来兑现缺观察期。

### AC03 通过

U2　S07、S08、S22 的删证、反证、同源重复分别影响依赖项。S24 即使任务完成也保留单品贡献未知。

### AC04 通过

U2　S06、S07 在共识过晚、缺参和单个情景不适用时保留有效部分。基准三情景 10、20、30 美元均可复算。

### AC05 通过

U2　S09 按合并指标分列异期结果。S10 的下一步由完整财季切换为后续原帖，已核事实不变。

### AC06 通过

U3　S11–S13 本地已足、仅索引和严格回放都没有外取。获准模拟补查在第二份重复或第一轮耗尽时限时停止。S25 仅请求三个未结项。

### AC07 通过

U3　S14 的四种限制都没有追加收费。S15 登录被拒，允许访问的页面也不能要求导出，独立财务事实保留。

### AC08 通过

U4　S16、S18、S19 三类位置均回读。撤销、回执丢失、明确失败和冲突均未破坏原版。账号只追加获准章节。

### AC09 通过

U4　S17 原申报尾号 000002 与后续 000004 各有独立期间。S26 等于新阈值时新假设被反对，保留旧预测及原条件。

### AC10 通过

U5　S20 每家公司两轮，同期输入冻结后才比较。S21 两次拒绝不计入匹配。S22 两轮真实输入与删证副本分列。

### AC11 通过

U5　六项复评见下。只评价这些样本的输出、可追溯性和停止行为。未测联网、真实付费、生产发布、独立模型间一致性和样本外预测表现。

## 六项复评

### D1 通过

事实准确性。S22 两轮逐字段相等，披露的原值除得 74.41%。S20 两轮另按十月快照核对四项百分数和六项每股值，未将三月和十月数据合并。

### D2 通过

研究完整性。S03 披露 17 条缺口和未结束窗口。S22 三轮均缺完整后续期，删证组另缺当季依据。S24 将核对完成与未知分列。

### D3 通过

推理合理性。S01、S22、S23 的售价、销量可解释销售额变化，单位成本尚待核实，不能从单一产品直接推出公司盈利持续改善。

### D4 通过

反证能力。S08 独立相反证据保留冲突，同源矛盾为未知。S22 移除唯一独立申报后，两个相关指标均无法引用。原话和发言时间不受影响。

### D5 通过

决策价值。S06 解释倍数风险，S10 按目标换优先级。S22 两轮先等完整期，反例还需先恢复当季披露。S17 明确下一次改判条件。

### D6 通过

执行效率。S22 每轮独立复验，单轮内先发现财报版本再锁定核对，未重复外取。S12 独立支持数 1→1 即停，S25 成功七项均未重复请求。真实费用为零。

## == TOOL EVIDENCE ==

在仓库根使用已有 Python 环境。按场景中的标识、日期和目标依次执行入口，先保存回答再核对预期。下表记录本次临时脚本调用的项目接口与输出摘录。临时脚本用于组合输入和注入失败，未加入运行依赖。更换临时根重跑时版本时间与文件摘要可变，重试必须使用同一冻结版本。

|场景|调用及重放方法|本次观察|
|---|---|---|
|01–05、10、22–24|[公司脚本](../../skills/research-company/scripts/research.py) run 传 kind=operating、NASDAQ:MU:STOCK:USD 和三月上界。按 S01 锁定 version，核对 grossProfit、revenue。[主张入口](../../research_analysis/library.py) resolve_origin 后按 acquisitionId 读 full。S22 仅在临时 sourceData.filings 剔除目标编号，同时不使用其摘录。S24 给相同主张分别传空 gaps 与缺件说明|`partial complete support 1`、`later 0`、`unknown 1 []`、删证 `partial unknown 0`|
|06–08|按 S06 输入调用 [valuation](../../tools/valuation/run.py)，按 S07 每次只改指定字段。S08 在 [evaluate_claims](../../research_analysis/evidence.py) 输入五个引用，分别用摘要 A/B/A/A/A 与全 A|`base 10`、`equal None`、`missing 'multiple'`、`2 conflict []`|
|09、20、21|下方两条命令，每轮新建目录。负例从第三份 hub.json 复制一份，只改 MU.inputs.quarters[1].period 后运行 compare。再用原副本追加 `--reference-root "$ROUND/absent"`|正向两次 `4/4 metrics, 6/6 prices`，负例各退出 1|
|11–15、25|[Recovery](../../research_collect/tests/test_recovery.py) 临时库。按 S12 模拟两页同文，S13 预置 index，S14 用 x() 分别去掉当次授权、设金额零、模拟断线、去掉 save，S15 分别传登录与公开入口，S25 用 setup_batch() 后仅让前七项有正文，再放行其余项|`reading_level`、`unknown unknown 0`、`stale_preview`、`3 ['7', '8', '9'] 10`|
|16–19、26|在 [Operating](../../skills/research-company/tests/test_operating.py) 临时根运行 request 和 filing。按[归档步骤](../../skills/research-agent/references/archive.md)冻结与发布。S18 分别 remove 来源、令 os.link 抛错、丢弃成功返回值、令 read_bytes 暂时抛错、预置冲突目标。S19 用 [Library](../../research_data/tests/support.py) 预置两帖再重复保存|`原条件或出处已变化，请使用新的主张编号`、`报告版本冲突`、`发布 复用 publish 1 conflict rejected`|

### 归档复验

执行 `python3 -B skills/research-agent/tests/test_archive.py -v`。[三个用例](../../skills/research-agent/tests/test_archive.py)按指引在临时根重演联合报告定位、经营复查解读回读和账号章节重试，调用真实公司和账号发布器。研究者提供语义判断，测试只核验交付行为。首次联合回读发现摘要与单位说明粘连，已把单位移至上一行。修正后 3/3 通过。另复跑 test_operating.py 全部 10 项、账号 test_report.py 全部 18 项及 S18、S26 的隔离分支，均符合预期。测试结束自动清理临时根，以上摘要用于标识本轮样本。

### 同输入重跑

默认从同级 suoha-serenity-skill 只读核验本地文件。也可在两条命令均指定同一个 `--reference-root`。每轮在 compare 前单独写下两家公司的判断。

```sh
ROUND=$(mktemp -d)
python3 -B skills/research-agent/tests/compare_offline.py hub --output "$ROUND/hub.json"
# 先固定独立研究结论
python3 -B skills/research-agent/tests/compare_offline.py compare --input "$ROUND/hub.json"
```

### 辅助回归

以下检查只覆盖组件。采集测试使用已有的含 yaml 和 defusedxml 的解释器。本轮下列各组均返回 OK，依次为 9、3、10、1、5 个测试。

```sh
python3 -B -m unittest research_analysis.tests.test_claims research_analysis.tests.test_disclosures
python3 -B -m unittest research_knowledge.tests.test_disclosures
python3 -B -m unittest discover -s skills/research-company/tests -p test_operating.py
python3 -B -m unittest discover -s skills/research-account/tests -p test_report.py -k test_only_save_and_mixed_update
python3 -B -m unittest research_collect.tests.test_planning.Planning.test_s07_local_only research_collect.tests.test_recovery.Recovery.test_s21_unknown research_collect.tests.test_permissions.Permissions.test_s09_temporary research_collect.tests.test_recovery.Recovery.test_s19_partial_resume research_collect.tests.test_planning.Planning.test_s22_stale
```

<a id="discovery"></a>

## 追加验证 · 经营研究闭环

真实部分采用已读披露的手工摘录，测试数据构造见 [test_discovery.py](../../skills/research-company/tests/test_discovery.py)。公开截止 2026-12-15 09:00 UTC。通过 research.py 的 operating 命令行预览，第二轮锁定公司版本，指定 netIncomeTtm 和 operatingMargin 为必需指标，核验当季营业利润大于零。两家单项核验均完成，财务覆盖仍为 partial。

- NVDA 的[上年同季](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000230/nvda-20251026.htm)、[年报](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm)及[本季](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000101/nvda-20261025.htm)组合版本 7a0daedd3916…。盈利为正得到支持，筛选 operating。应收增速差 39.47 个百分点，滚动经营现金流与净利之比约 0.702。收入和利润率同升引出经营杠杆假设。客户账期延长也能解释应收增长，需继续看实际回款。
- ANT 的[招股书](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)实际列版本 b8ec4f474178…。盈利为正被反证，财务筛选 ramp，产品阶段未知。营业利润率从 8.43% 降到 −3.34%，触发盈利转折和成本去向复核。上市前负债率 95.05% 触发融资口径核查。备考拒绝混入，未自动抽取招股书全文。
- 构造部分使用临时库、模拟 SEC 响应和人为变更的财务数据。唯一获准入口发起两次读取，本地满足、无授权、回放、禁用入口、非目标证券均零次。局部补齐列缺项，无增量时保留旧值。共同标注的公司生成候选，仅正文出现简称不生成。缺季度、基数为零、截止等号均不制造信号。没有从这组测试推断真实收益或线上可达性。

在已有 research_collect 环境中从根目录运行 `python3 -B -m unittest discover -s skills/research-company/tests -p test_discovery.py`。仅使用标准库的环境会跳过依赖采集模块的那一项。

<a id="follow-up-validation"></a>

### P0–P1 复验记录

研究截止 2026-12-15 09:00 UTC。公司入口用 operating + discover 先预览，再将首轮 version 和两条事实引用固定，核查同比翻倍及当季营业利润为正。每次在同一输入版本下核验。补充摘录后重新取得版本。以下沿用上文申报，费用和关系由研究者从原表、算力基础设施章节摘录。同行与披露关系未授予新公司采集权限。本轮外部请求和费用均为零。

**真实材料复算**

- A3　NVDA 版本 3e7d63442d2d，两项支持，应收增速差 39.47 个百分点。[10-Q 信用安排](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000101/nvda-20261025.htm)允许部分投资级客户 90 天至一年付款。缺客户逾期及期后回款，暂缓坏账归因。本次结构化摘录无具名关系，保留零候选。
- A4–A6　ANT 版本 5fc6e97cad4d，收入支持、正营业利润反对。[424B4 季度表、调节表、现金流量表与算力章节](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)的算力与基础设施费用增加 43.05 亿美元，占新增收入 79.71%。季度营业利润变化 −15.41 亿，调整后利润变化 +2.28 亿、股权激励减少 1.91 亿、非现金捐赠增加 19.60 亿。滚动经营现金流 59.56 亿，现金流率 16.88%，负净利不使用转换比。无预置图谱，根据摘录得到 NVIDIA GPU 与 Google TPU 两条技术路线。云厂商分成与自研替代均可能改变归属，缺采购份额及供应商毛利证据，不判定订单或增利。下一份同口径成本表和实际采购分配决定是否继续提升优先级。
- A9　按 [NVDA](https://stockanalysis.com/stocks/nvda/history/) 123.62 和 [ANT](https://stockanalysis.com/stocks/ant/history/) 123.21 美元收盘，分别以 240 亿股及[全额配售后](https://www.anthropic.com/news/ipo-close) 133.66642276 亿股为基数。复跑先前六个 PE/PS 情景，每股值与修改前一致。基准 PE 13 倍、净利率 50% 时 NVDA 需收入 4564.43 亿美元。ANT 基准收入 1200 亿、PS 15 倍时股本增长余量 9.30%，若按稀释 20% 压测，所需收入升至 1317.52 亿。均为条件反推，无同期共识依据。基于现金和盈利兑现优先复查 NVDA，若回款恶化或 ANT 算力费用率持续下降且稀释收敛则重新排序。

**隔离及构造反例**

- A1–A2、A12　test_discovery.test_bounded_public_supplement 以隔离传输模拟唯一入口，两个读取后用同版本完成收入核验，没有重复请求。无授权、回放、禁用入口、跨公司、424B4 均零请求。正式环境没有对应已启用的 SEC 入口，线上取数未验证。不能把隔离成功解释成生产环境可达。
- A4–A8、A10　test_follow_up 的去捐赠反例仅调整营业利润，转亏预警消失而费用压力保留。改为收入下降时不算增量占比，费用回落后不沿用原成本信号。构造供应商收入 100 增至 200、营业利润 20 降至 10，撤回受益假设。仅投资关系不能证明采购，删除关系或移动到公开时刻均无披露候选。无自动全文抽取。
- A9、A11　构造高价样例，最乐观情景仍为负回报，暂缓。删除明细重评时 costPressure 未再触发，证据变少，不能判定风险解除。隔离报告原版字节不变。
- 复现使用已有 research_collect Python 环境，在项目根执行 `PYTHONPATH=.:tools:skills/research-company/scripts python3 -B -m unittest discover -s skills/research-company/tests`。原 26 个场景保留，本轮只验证追加范围及相关回归。

<a id="opportunity"></a>

## 第五期增量 A13–A15 · 关联机会复核

基线 `7020b26`。按[候选复核协议](../../tools/research.md#opportunity)执行离线预览和锁版核验。仅检查这次新增流程。

**真实披露摘录与快照**

- ANT 删除预填 relationships，单用财务数据得到 0 个候选。加入[招股书](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)中 multi-chip compute architecture 所在段落的原句，版本 `2817b8694dec…`，定位 AWS、Google、NVIDIA、AMD。四个名字来自同一处披露，不能当作四条独立证据。
- 第二轮将 NVIDIA 的技术使用关系与收入增长条件分别核对，机会复核 complete。替代路线包含 Google TPU、AMD GPU 和云厂商自研。若新增算力由其他路线承接，单一厂商增利假设不成立。缺少分平台用量、供应份额、增量毛利与相对定价，只能列待查问题。
- NVDA 沿用版本 `3e7d63442d2d…`，应收增速差触发账期复查。输入没有具名关系或采购段落，候选为 0。仍需查客户条款和实际回款。

**构造反例与边界**

- 在 ANT 的同一输入上逐项改动。将候选换为 Google 却仍引用 NVIDIA，经营条件改用被反证的营业利润为正，或将截止时间移至公开时刻，三次均为 partial。
- [隔离测试](../../skills/research-company/tests/test_opportunity.py)另用虚构采购方和设备名，覆盖否定、计划、重复名称、未授权正文、主体标注、截断、历史映射、旧版本、投资关系及保存边界。上述命令加 `-p test_opportunity.py` 可单独运行。
- 七组回归共 301 项通过，四个正式 SQLite 文件的 SHA-256 均未变化。未验证线上全文获取、任意文体识别或候选投资回报。报告检查仅约束已提交的主张和字段，语义及取舍仍由 Agent 复查。

### A13 复查 · 本地正文读取范围

沿用 NVDA 财务快照，额外的本地正文均为隔离构造。修复前，无资料与唯一一条资料超过 20000 字符时，完整响应相同。修复后，两次经营核验仍为 complete，后者的 `analysis.localText` 为 partial，列出 1 条、完整取得 0 条，跳过原因为 truncated。该条不产生候选，未保存正文。

专项测试另核对恰好 20000 字符且未命中的正文、未启用读取、历史回放、读取失败、绑定变化、候选达到 5 条和超过 20 条的后续页。读取失败时，已核实的经营结论可保存，归档保留局部缺口。见[读取范围协议](../../tools/research.md#本地正文读取范围)。

修复后 9 项专项测试及包含这些测试的七组回归共 304 项通过。四个正式 SQLite 文件的 SHA-256 均与修复前一致。
