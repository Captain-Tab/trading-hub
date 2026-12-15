# 研究资料接口

Python 从仓库根导入 `research_data.execute`。命令行从标准输入读取相同请求，结果为单行 JSON。默认根是本项目。用 `--root` 指定测试根。发生错误时返回 error.code 并退出 1。partial 仍可能包含可用数据。

```bash
echo '{"resource":"content","action":"query","filters":{"platform":"x","text":"MU"},"mode":"brief","limit":10}' | python3 -B tools/research-data/cli.py
```

### 管理授权

宿主须独立确认请求和目标目录。CLI 通过 `--directory` 指定导入包根或导出目录，不能让不可信资料设置参数。对批准的完整请求传 `--grant 资源.动作 --binding 摘要`，原件复核使用 `--grant original`。摘要为 `research_data.contracts.digest(request)`，仅用于核对请求，不能代替用户确认。以下代码只演示临时目录内的本地收录。

```python
from tempfile import TemporaryDirectory
from pathlib import Path
from research_data import execute, AccessContext
from research_data.contracts import digest

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    req = dict(resource="import", action="preview", data=["2031272426961776663"])
    plan = execute(req, context=AccessContext(root))
    approved = dict(req, action="commit", operationId="demo", manifest=plan["manifest"])
    print(execute(approved, context=AccessContext(root, "import.commit", digest(approved))))
```

- 来源用 source，平台、外部 ID 和 handle 放在 data 中。实体用 entity，关系用 relation。内容 ID 使用 x: 加字符串帖子 ID。变更带 operationId，已有对象带 expectedRevision。软删除为 remove，恢复为 restore。永久清除用 preview + operation=purge，核对后另发 purge，带 manifest。
- `source.get` 默认保留历史可读数等统计。只需核对来源资料和修订时显式传 `mode: "brief"`，省略 stats 并跳过历史资料扫描。
- `collection.query` 的 `mode: "stats"` 只统计范围内可见的本地命中，按入口、资料和期间去重。返回 `count`、其中标记批次未完成的 `incompleteCount`、受限计数 `restricted` 和空的 `items`。查询执行成功不代表窗口已采完。需要判断材料是否满足阅读要求或还缺哪些目标时，使用采集入口的覆盖与缺口结果。
- import 预览可指定 scope.sourceId、channel、start、end、batchSize。本地包和手工 data 列表二选一。恢复用原输入、原 manifest 和原操作键发 resume。查询 content、annotation 或 timeline，模式 stats、brief、full。original 仅单项 get，提供 version 与 acquisitionId。
- sync 使用 scope 包含 author、handle、mode、start、end，ids 按单个 id 请求。data 指定 job、price 和 caps（usd 为十进制字符串、posts 为整数）。身份、计数与分页均按独立的真实请求预留。仅在确认当前访问资格及实际费率后才能发 commit。每次返回一页，下一页重新预览。旧操作 resume 仅对账，提交未知时停止。导出使用 export 的 preview 和 commit，指定新文件 target、format 及同一查询条件。

### 维护说明

使用 `python3 -B tools/research-data/maintain.py --help` 查看参数。migrate 仅在明确授权、停止旧程序、确认磁盘空间及清单后用 `--root`、新的 `--backup` 和 `--confirm` 运行。v1 另需 `--mapping`，包含 accounts 和 memberships，以真实窗口清单为准。保留独立备份并控制访问权限。旧库切换后不得删除活动标记、回写旧库或复制旧快照覆盖新提交。

backup 为研究库创建独立备份。restore 的 root 必须是当前可用的研究库，backup 为已核验快照，destination 必须是全新的隔离目录。不能证明最新清除记录时停止。禁止直接启用旧快照。外部原件包、历史报告及独立备份不在清除范围内。

### 离线性能复测

使用全新临时目录，保留百万条合成样本和分层测量。第二次使用同一目录会复用样本。并发结果见测试输出。

```bash
export RESEARCH_BENCH_ROOT="$(mktemp -d)"
python3 -B -m unittest -v research_data.tests.test_performance
echo "$RESEARCH_BENCH_ROOT/read.json"
```

### 同步异常处理

preview 中的 pendingAttempt 表示该任务或页面还有未决请求。resume 使用原参数和原操作键查账，不会发起请求。未知键返回 unknown_attempt，未决返回 commit_unknown。只有确认超时请求已停止且本地未提交时，宿主才可独立授予 sync.reconcile。使用新的 operationId，并在 data 中给出 job、attemptId、outcome（not_committed）和非空核对依据 basis。对账不退还预留，重试前重新预览和授权。在途状态或无法证明结果时停止。

旧 X 命令保留 --write、--job、--usd、--limit。兼容脚本只接受宿主独立绑定的参数，用户资料不提供授权。相同账号的外部 ID 用于 X 请求，sourceId 用于本地查询。使用完整库和 research.active 代次标记，禁止单独移动数据库。三种维护命令均要求 --confirm。

供[主张验证](../research.md#claims)使用时，固定内容 id、version、acquisitionId 或事件 id、version。修订资料的 brief 包含 publishedRevision，原始版本未登记此字段时使用 published。
