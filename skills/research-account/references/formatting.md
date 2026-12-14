# 交付前格式与引用

逐项检查 [模板](../templates/trading-dossier.md) 中已有资料支持的要素。可比较数据必须有表格，无数据不造表。学习章节和核心总结各一次，核心总结最后，结论有案例和反例。

- 预览把 UTF-8 草稿从标准输入传给 `python3 skills/research-account/scripts/check_report.py -`，不创建档案。
- 保存或更新先执行 `python3 skills/research-account/scripts/check_report.py 候选主报告路径`，再执行 `python3 skills/research-account/scripts/check_references.py 候选目录`。失败先修订，重新核对事实与格式。
- 仅在用户要求保存、事实通过且两项命令均成功时，从 scripts/check_references.py 调用 publish(候选目录, 正式目录)，参数为同级 Path。混合档案必须通过 updates 显式列出本次更新的报告和成交数据相对路径，保持研究者材料不变。成功更新后旧版留在候选位置供核对，移出正式研究目录。发布后复查正式路径。独立检查只读，不发布。

同一交易员一次只允许一个写入者，核验完成后保持候选内容不变。已有档案在 macOS 或 Linux 上通过一次系统调用交换同级目录。交换失败或环境不支持时保留两边路径，禁止多步移动或先删旧档。若发布进程中断，先核对正式与候选版本，禁止直接重试交换，以免把旧档换回。首次发布仅把已核验的完整目录移到不存在的正式路径。
