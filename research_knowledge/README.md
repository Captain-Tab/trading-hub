# 研究方法库 v2

适用日期从 2026-12-15 开始。公司、行业、ETF 和账号研究共用这个本地模块。它读取随仓库发布的 Markdown，返回待核问题、需要的材料、反例和缺口处理办法。它不会读取公司或账号库、获取新资料、生成评级或写入报告。

## 1. 调用

在仓库根目录用 Python 3.11+ 执行。结果以 JSON 输出，不需要联网或额外依赖。

```bash
python3 -B -m research_knowledge company --business memory --stage mature
python3 -B -m research_knowledge company --business memory --stage certification
python3 -B -m research_knowledge company --business equipment --stage ramp
python3 -B -m research_knowledge company --business fabless_designer --stage volume_ramp --sic 3674
python3 -B -m research_knowledge company --sic 6021
python3 -B -m research_knowledge company --business upstream_material --stage sampling --indicators '{"profit_ttm":-1,"growth_pct":25}'
python3 -B -m research_knowledge industry
python3 -B -m research_knowledge etf
python3 -B -m research_knowledge account
python3 -B -m research_knowledge company --version v1 --business memory --stage ramp
```

Python 入口为 `from research_knowledge import checklist`。参数名同命令行，`as_of` 接受日历日期 `datetime.date`。结果的 `version`、`effective`、`cards[].id` 用于引用方法。每张卡片的 `checks` 包含 `question`、`evidence`、`counterexample` 和 `missing`。这些字段描述要查什么，不含已验证的公司事实。

## 2. 选择和组合

v2 含 62 张卡、116 个问题。各参数的完整取值见 [routing.py](routing.py) 或命令帮助。多业务公司按产品线分别核对。没有依据时省略标签。标签来自外部样例时须标明来源，不能再用选中的问题反过来证明该标签。

| 条件 | 选择方法 | 限制 |
|---|---|---|
| `account`、`industry`、`etf` | [发言与方法提炼](v1/account.md)、[行业与基金](v2/audit.md) | 仅行业另加供应链和反证。不接受公司参数 |
| `company` | 身份、时点、财务类型和反证。一般企业另查[经营机制](v1/company.md)和[融资](v2/audit.md) | 无行业代码或显式类型时按通用口径，`financialBasis=default` |
| `--sic`、`--financial` | [财务类型](v2/finance.md)决定专项问题。两项冲突时报错 | 银行、保险、券商和其他金融主体跳过实业产品与财务筛选 |
| `--business`、`--stage` | [业务](v2/business.md)、[供应约束](v2/supply.md)与产品阶段。认证、爬坡、成熟分别兼容 certification、ramp、mature | memory 早期先查零部件资质，放量后加入[存储量价](v1/memory.md)。未指明业务不会自动识别股票 |
| `--bottleneck`、`--role`、`--risk` | 追加[约束](v2/supply.md)、[角色和风险](v2/context.md)问题 | 提供待核假设。unknown 瓶颈不追加状态判断 |

`--indicators` 的 `profit_ttm` 是过去十二个月净利润，`growth_pct` 是收入同比百分数，25 表示增长 25%。任一缺失时 `screen=unknown`。利润非正时按增速低于 10%、10% 至不足 25%、至少 25% 选择低增长、过渡或放量核查。盈利时仅在 0 < `pe_ttm` ≤ 12 且净利润同比 `profit_growth_pct` ≥ 100 时追加周期高利润核查，其余使用经营口径。阈值用于分派问题，未做收益校准。示例中的送样企业即使触发 `screen=ramp`，其 `productStage` 仍为 sampling。

## 3. 如何使用清单

1. 先写清研究问题、对象、证据截止时间和业务阶段的依据。选择适用卡片，挑出与问题相关的条目。
2. 通过现有 Skill 查证。逐项区分原始资料、转述、假设和未知。记录来源、版本、公开时间、报告期间和数值单位。多篇转载回溯到同一个源头。
3. 对每个核心主张先写出能推翻它的观察、核对日期与所需具体资料。数据未取得时按缺口处理，不填零值。
4. 保存研究结果时注明方法版本、卡片 ID 和证据版本。修订方法时保留旧版，记录修改依据和反例。外部资料不自动写入方法库。

`--as-of YYYY-MM-DD` 只限制当日可用的方法版本。两版同日生效，回放旧版需显式指定 `--version v1`。严格重现 2026-03-10 的流程时，v1 尚未发布，命令会报错。若用今天的方法复看 3 月材料，省略此参数并在报告标明“事后重评”。公开时点 `cutoff` 与系统取得时间 `asOf` 仍由资料查询独立限制。

## 4. 维护与复核

[案例与来源](cases.md)记录设计取舍和反例。[v2 实测报告](../docs/trading-hub/2026-12-15-trading-hub-method-validation.md)列出独立核查和未覆盖项。问题清单由本项目编写，未经过外部人工认证。未引入外部 Skill、索引、历史标签或脚本。独立分析判断和综合决策以后再接入。

```bash
python3 -B -m unittest discover -s research_knowledge/tests
```
