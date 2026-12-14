# 二期验收记录 · 2026-12-14

[独立研究与事件复查](../../study/company/NASDAQ-MU-STOCK-USD/research.md) · [工具输入与口径](../../tools/research.md) · [一期证据](2026-12-14-account-validation.md)

## 真实数据与限制

采用历史公开截止点 2026-03-20T00:00:00Z。先独立运行公司研究，再读 social.sqlite 里的事件 x:2031272426961776663 v1。实际采集晚于研究截止点，复算公开历史时不启用系统回放 asOf。

- 证券标识为 NASDAQ:MU:STOCK:USD，基准为 NASDAQ:QQQ:ETF:USD。Yahoo 请求被拒绝，Nasdaq 历史接口未返回数据，Stock Analysis 默认窗口不含三月。Quiver 直连超时，改从网页历史表提取两只证券各 8 条日线。输入与页面 Close 核对，不将 Adj. Close 混入。日历参照 [Nasdaq](https://www.nasdaq.com/market-activity/stock-market-holiday-schedule)。网页读取及离线导入已验证，命令行直连采集未验证成功。可重放样本保存在公司目录 origin 下。
- SEC 的 [Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000723125.json) 和 [Submissions](https://data.sec.gov/submissions/CIK0000723125.json) 按 CIK、申报号和期间关联。采集文件交由 company-data/collect.py 选列并通过 source-check。范围为 2025-03-01 到研究截止时刻，18 份披露索引。复核 0000723125-26-000006、0000723125-25-000009 和 0000723125-26-000004。业务说明另选读 10-Q 的管理层讨论。机构一致预期未取得。
- 两次真实请求均显式 sync + save。独立结果版本前缀 0a01990d，市场表现 f273d045，对照报告 325c0c5e。两份报告的完整摘要见文件名，输入版本见 JSON。公司库版本 123cf7d932，行情版本 MU b0c0fbdeb6 和 QQQ c4a828a8dc。版本均重新核对 SHA-256。三库 integrity_check 均为 ok，social.sqlite 前后文件摘要一致，未向 X 发起网络请求。

## 可重放流程

从项目根运行。第一条只预览，第二条示例使用临时根目录，只在该目录写入两座新库和报告。真实比较还需本地已核验的账号事件、原件和一期 X 工具。缺少这些资料时，仍可独立复算公司数据。

```bash
python3 -B skills/research-company/scripts/research.py < study/company/NASDAQ-MU-STOCK-USD/origin/preview.json
python3 -B - <<'PY'
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, "skills/research-company/scripts")
from research import run
p = Path("study/company/NASDAQ-MU-STOCK-USD")
req = json.loads((p/"origin/preview.json").read_text())
with tempfile.TemporaryDirectory() as folder:
    result = run(dict(req, sync=True, save=True), Path(folder))
    assert result["path"] == str(next(p.glob("company-*.json")))
    print(result["path"])
PY
```

在已完成本地同步的本机复验比较报告时，将以下 JSON 经标准输入传给同一个 research.py。显式指定归档版本可避免使用后来的快照。添加 sync 与 save 后会进行版本核对及幂等保存。

```json
{
  "instrument": "NASDAQ:MU:STOCK:USD",
  "cutoff": "2026-03-20T00:00:00Z",
  "kind": "comparison",
  "benchmark": "NASDAQ:QQQ:ETF:USD",
  "eventId": "x:2031272426961776663",
  "eventVersion": 1,
  "sessions": 7,
  "inputs": {
    "NASDAQ:MU:STOCK:USD": {
      "market": {
        "version": "b0c0fbdeb62192b321e66837db03ecb82a257e45aca88c90eea1e9d5d72eca81"
      },
      "company": {
        "version": "123cf7d932a35aa4a22da45e6c38742f6120973c5df2a4a402582e6e3ba3d412"
      }
    },
    "NASDAQ:QQQ:ETF:USD": {
      "market": {
        "version": "c4a828a8dc0988c7cafb04c28892948a358771b36a22bcad09db69a36d72d71a"
      }
    }
  }
}
```

## == TOOL EVIDENCE ==

总纲 7 个、一期 16 个、二期 12 个，共 35 个场景。初始步骤规划 33 个，另两项为一期修订加入的场景 15、16，分别由迁移回滚和反例测试覆盖。历史真实联调未重复付费。

`python3 -B -m unittest discover -s skills/research-company/tests -v` 的逐项结果如下。每个 test_sNN 对应二期同号场景，test_overview01 对应总纲场景 1。离线模拟 7、8 与实际独立运行分开记录。

```text
test_market (test_company.Research.test_market) ... ok
test_s01 (test_company.Research.test_s01) ... ok
test_s02 (test_company.Research.test_s02) ... ok
test_s03 (test_company.Research.test_s03) ... ok
test_s04 (test_company.Research.test_s04) ... ok
test_s05 (test_company.Research.test_s05) ... ok
test_s06 (test_company.Research.test_s06) ... ok
test_s09 (test_company.Research.test_s09) ... ok
test_s10 (test_company.Research.test_s10) ... ok
test_s11 (test_company.Research.test_s11) ... ok
test_s12 (test_company.Research.test_s12) ... ok
test_sources (test_company.Research.test_sources) ... ok
test_independent_cli (test_integration.Entrypoints.test_independent_cli) ... ok
test_overview01 (test_integration.Integration.test_overview01) ... ok
test_s07 (test_integration.Integration.test_s07) ... ok
test_s08 (test_integration.Integration.test_s08) ... ok
test_save_only (test_integration.Integration.test_save_only) ... ok

----------------------------------------------------------------------
Ran 17 tests in 0.658s

OK
```

真实场景 7、8 分别执行 `python3 -B skills/research-company/scripts/research.py`，另从 SQLite 读取指定版本并独立计算。校验摘要、起止日、公开时间、分母和报告引用后输出如下。

```text
MU verified: revenue +196.2871%, SMA3 455.8967, PE base 373.2791, 8 sessions, 18 filings
8 common closes, MU +10.2106%, QQQ -2.4269%, excess +12.6375 pp, max drawdown 3.7814%
data/social.sqlite: OK
```

在独立临时目录只复制项目的 tools、三个研究 Skill、一期账号档案及 social.sqlite 备份，去掉同级仓库、行情库、财报库和项目凭据，分别重放上述样本，两个输出与原结果逐字节一致。以下根目录命令和隔离副本命令均退出 0。Swift 文档识别测试使用获准的系统环境。

| 一期回归 | 实测输出 |
|---|---|
| `python3 -B -m unittest discover -s skills/research-account/tests` | Ran 22 tests · OK |
| `python3 -B -m unittest discover -s tools/source-check/tests` | Ran 36 tests · OK |
| `node --test tools/x-post/tests/*.test.mjs` | # pass 23 / # fail 0 |
| `python3 -B skills/research-account/scripts/check_references.py study/account/老恶魔` | 退出 0 |
| `python3 -B skills/research-account/scripts/check_references.py study/account/serenity` | 项目根退出 0 |

公司入口仅保存预览时的首次测试发现未使用的 QQQ 输入也被登记。已按实际入口选择引用，独立研究只登记 MU 的两项来源，test_save_only 现已通过。二期未新增第三方软件依赖。

## 边界复验

本次仅离线复算与临时目录测试。MU 的三日均线 455.896667、毛利率 74.4132%、七日相对基准收益 12.6375 个百分点保持一致。变体使用合成输入，不代表 MU 披露数据。

| 输入变化 | 验收结果 |
|---|---|
| 将半年毛利与季度营收混用 | 对应比率缺失，其他可比科目保留 |
| 删除最近三日中间一根日线 | 缺一根时不出均线，声明为休市日则按交易日回溯 |
| 两端同时将 close 改称 adjusted | 拒绝发布与归档版本不符的表现 |
| 证据在系统回放上界才取得，或跨作者引用 | 拒绝复查，作者唯一的旧事件仍可读取 |
| 行情版本冒充共识、同一 URI 增加片段、非法证伪运算符 | 不给绿灯。独立共识、有效证据与足够条件才可通过 |
| 仅保存且新增共识 | 保存引用、摘要、核验时间及不可复用标记，不收录外部记录 |

参照 suoha-serenity-skill 的 scripts/serenity_lens.py 对共识来源的核对，以及 trade-analysis 的 packages/intelligence-core/src/scoring/score-evidence.ts 按发布者区分佐证的做法。仅静态阅读。这里的离线校验不能证明两个不同地址背后的所有者独立，仍需核对发布者和原文。中文目录测试使用临时库，不曾将真实老恶魔档案绑定到推测的 X 账号。

## 第三期离线复验补充

本文原始证据使用旧库。切换后复制完整运行包时须包含 research_data/、tools/、skills/ 和相应研究库、活动标记及附件。按[维护说明](../../tools/research-data/README.md)隔离恢复，不得混入旧快照。使用 `python3 -B -m unittest -v research_data.tests.test_migration.Scenarios.test_case_03`，核对合成事件原件与本文保留的七个交易日实测行情复算结果。
