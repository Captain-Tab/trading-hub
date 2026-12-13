# 老恶魔资料来源

归档日期为 2026-12-11。主报告见[交易档案](../trading-dossier.md)。

| 材料 | 版本或范围 | 用途 |
|---|---|---|
| [《老恶魔谈合约》高清重排版](老恶魔谈合约_高清重排版.pdf) | 梭哈.AI 整理，14 页，正文署名日期为 2025-03-28 | 核对作者对资金管理、进出场、滚仓、心态和交易成本的公开说明。末尾问答为整理材料。 |
| [Trader-Archives 交易回放](https://suoha888.github.io/Trader-Archives/laoemo/trades/) | 「第七次出发」档案，逐笔数据版本为 `v2-enriched` | 核对成交与同期行情。逐笔数据含截图转录及推断字段。 |
| [Trader-Archives 原始数据](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/trades/data/trades.json) | Git blob `5c59a1cd91a27c87a8b99da0823150c1aedcfa3c` | 上游 JSON 原样保存在[逐笔数据](../data/seventh-run-trades.json)，另附[复算统计](../data/seventh-run-summary.json)。 |
| [投机实验室长文](https://x.com/labspeculation/status/2126580482926391398)与[配套视频](https://www.youtube.com/watch?v=XpWudHbJir8) | 会话提供全文，后经官方 API 取得同 ID 的 Article 正文 | 补充具体波段的操作叙述。配套视频注明访谈为根据公开材料改写的演绎。 |
| [XtradingTime 帖文](https://x.com/0xsnow338/status/2129943259606847705)及[同 ID 镜像](https://www.xitter.gq/0xSnow338/status/2129943259606847705) | 2026-12-07，正文经官方 API 核对 | 对照资金分份、持仓和分级退出的第三方解读。 |

## 2026-12-13 补充复盘

本轮复用前次归档的两篇帖文材料，逐笔 JSON 与本地 Trader-Archives 副本逐字节一致。以下链接指向上游，具体输入的 SHA-256 见[行情复算](../data/market-review.json)。

| 材料 | 复核范围 |
|---|---|
| [kl · 行情](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/trades/data/klines.json) 和 [vol · 对应成交量](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/trades/data/volumes.json) | 按品种和周期对齐。开仓前取截至汇总开仓时间已收盘的 K 线。15 分钟收盘价回看 24 小时，小时量对比此前 24 根中位数。固定仓位区间保留双币同步收盘序列。 |
| [profile · 人物档案与补充原话](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/data/老恶魔_人物档案与补充原话.md) | 核对上一轮回撤自述、公开展示结束时间和交割单补充。该档案与交易回放有共同来源。 |
| [署名文章文字版](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/data/老恶魔谈合约_完整全文.md) 和 [明细表](https://github.com/suoha888/Trader-Archives/blob/main/laoemo/data/老恶魔_15笔实盘明细.csv) | 辅助定位原文及核对汇总，和 PDF、逐笔数据分别去重。 |
