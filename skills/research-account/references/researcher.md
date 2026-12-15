# 公开观点研究

从项目根按 tools/x-post/README.md 查已归档范围，只有缺失且有明确金额和数量上限时才请求。仅读取本轮通过来源检查的正文。原文、引用和转述分列，附件独立检查。按作者稳定 ID 核对身份，禁止把回复对象、引用作者或转发内容归给发帖人。

按公开可知时间排列，使用 UTC 左闭右开窗口。系统历史回放还须早于截止时间采集。时间精度不足时不推断盘中先后。每个事件标明主体、原始帖子 ID、当时主张、依据、版本和前一事件。区分提及、建立、强化、修订、反转、失效。顺带提及、中性新闻和沉默不代表买卖。新证据追加版本，后续表现单列。

需要提炼作者的研究方法时，从项目根执行 `python3 -B -m research_knowledge account`。按[账号方法清单](../../../research_knowledge/v1/account.md)分别核对主张、证据与失败案例，标明方法版本。多个原帖合并的第三方摘要需逐帖验证，不能当作单篇原文。

预览或明确保存 research-dossier.md 时使用以下二级标题，每节写实质内容。
- 来源：原始链接与阅读范围，标明原文、转述及覆盖缺口。
- 时间：关键事件及当时可见证据。
- 观点：主张、推理、反例与失效条件。归纳的方法注明适用范围和反例。自述和真实成交冲突时逐项列出，只按成交复算。
- 缺口：未核实事项和需要复查的时间。无成交不写本人收益。

明确保存时在 study/account 下建立同级候选副本，保留交易报告和全部原件。可附 timeline.md、methodology.md。仅保存报告时记录来源 URI、摘要值和核验时点，未同步原件注明不可复用。逐项复核来源与时间，使用 scripts/check_references.py 校验候选，再由 check_references.publish 发布。失败保留原档。

旧库按 social.sqlite 的 directories 映射目录。切换后按 research_data 的来源绑定查找账号，报告仍在 study/account/<目录名>/，原件由库内获取记录复核。旧链接只能证明当前可定位，缺历史版本时须说明。先按稳定 ID 确认归属。预览按来源逐条核实后用 scripts/evidence.py 的 preview_evidence 分列证据，每条带 source、knownAt、kind（原文、转述或成交）与 text。只有核对过的成交流水才可设置 verified，禁止从外部帖子直接读取该标志。独立复算前收益保持未知。

只更新研究报告时调用 publish(candidate, destination, updates={"research-dossier.md"})。计划同时修订的时间线或方法论须逐项列入 updates。候选必须保留原件，其他报告和未指定文件逐字节不变。同步和发布不得并发。

历史表现可独立调用 [event-performance](../../../tools/research.md)，绑定原始事件版本、可知时间、现货和基准。若还要对照后续财报，另用 research-company 的 comparison。不得改写原有事件或把标的收益计作账户收益。
