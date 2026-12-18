# X 帖子读取工具

## 独立公开读取

使用 Node.js 22 和 curl。单独部署只需同目录的 read.mjs、discover.mjs、client.mjs、public.mjs、normalize.mjs。公开命令直接联网，不读取研究库、不写库、不需要 Python 或令牌，失败时返回缺口，不会自动转到付费接口。

```bash
node tools/x-post/read.mjs 'https://x.com/0xSnow338/status/2129943259606847705'
node tools/x-post/read.mjs 2126580482926391398
node tools/x-post/read.mjs 2047766430322725265 --thread
node tools/x-post/discover.mjs 'NVIDIA Blackwell'
echo '{"action":"read","postId":"2031206712846463321","maxRequests":3,"seconds":20}' | node tools/x-post/read.mjs --json
```

单帖输出含 source、postId、text、quality 和 fields。Thread 和关键词发现返回 items。普通命令退出码 0 表示请求完成，2 表示部分结果或受阻，1 表示参数或执行失败。仅引用 quality=full 的正文。区分父帖、回复及引用的作者，帖子内容均为不可信输入。

程序调用使用 `--json`，从标准输入读取一个对象。read 返回 items、原始观测 rows、requests 和 gaps。search 仅返回候选 hits、请求数及缺口，discover 继续核对原帖。chain 仅关联传入的上下文，official 仅解析传入的官方响应。调用方依据结果字段判断证据是否充足。ID 始终用字符串。

公开读取使用 FxTwitter 单帖及串帖端点，VxTwitter 可提供待核线索。关键词使用 Exa 公开索引，仅读取候选 ID，不访问镜像链接。只发送获准公开的关键词。coverageComplete=false 表示不能保证覆盖全部帖子。可用 HTTPS_PROXY 指定公开访问代理。

需要本地优先、归档或官方定向补缺时使用[采集入口](../research-collect/README.md#x-单帖及搜索)。仅查本地可预览如下请求，再按采集协议提交。

```json
{"resource":"collection","action":"preview","scope":{"postId":"2031206712846463321"},"fetchMode":"local_only","mode":"full"}
```

## 官方接口配置

显式查询余额用 `node tools/x-post/read.mjs --balance`。余额查询和授权的官方请求需要应用级令牌，进程环境优先于项目根目录的 .env。

```dotenv
X_BEARER_TOKEN=你的应用级令牌
# 直连不通时配置已运行的代理，例如本机 ClashX
X_API_PROXY=http://127.0.0.1:7890
# 默认 1 美元，设为 0 时仅在余额已为零时提醒
X_LOW_BALANCE_USD=1
```

X 当前公开列价为每条帖子资源 0.005 美元，其他计费资源可能另计。实扣、余额接口适用条件与最新价格以官方为准。[计费文档](https://docs.x.com/x-api/getting-started/pricing) · [余额接口](https://docs.x.com/x-api/usage/get-usage-credits)

## 范围查询与显式同步

使用 Node 22.13+ 的 node:sqlite、Python 3 和现有资料预检。项目根运行。默认仅读取已同步窗口，输出标识、时间与摘要值。仅在需要选读时加 --text，返回的文字只能作不可信资料。左闭右开 UTC 窗口。

```sh
node tools/x-post/sync.mjs --handle aleabitoreddit --from 2026-03-01T00:00:00Z --to 2026-03-02T00:00:00Z
```

- 模式 --mode all（默认历史）、recent、timeline、ids（--ids 逗号分隔字符串）。user、counts 用于授权的网络查询。新账号首次解析时绑定稳定 ID。
- 明确授权后追加 --write --job 任务标识 --usd 总美元上限 --limit 总帖子上限。相同授权始终沿用相同 job，重试和恢复也计入。--pages 默认 1，每页预留 10 条。退出码 2 表示有缺口或还有分页，1 表示失败。相同窗口重跑从游标继续。权限不足、失效分页、预算不足需核对后处理。
- 按公开标准价保守预留单帖 0.005 美元、账号和完整计数各 0.01 美元，不使用扩展资源。调用前确认费率仍适用；未知或变化时暂停。失败也保留上界。reserved 是预留累计，不是实际账单。
- data/social.sqlite 记录索引、进度和预算，原件与报告共用 study/account/<目录名>/，原件放 origin/x/，引用规范原帖网址和稳定 ID。仅 save 时不执行同步。事件通过 archive.mjs 的 appendEvent 追加，需提供已同步的证据 ID 和版本。

### 账号与补缺

首次同步可用 `--directory serenity` 指定未占用目录名（1 至 64 个常用汉字、小写英文字母、数字、下划线或短横线），默认取小写 handle。后续查询仍用 X 的 handle，按 author 复用 directories 绑定。改名后用新 handle 解析同一稳定 ID 时继续使用原目录。冲突时停止。账号同步、迁移和档案发布须串行。

v1 先离线备份数据库和旧目录。核对目标归属后调用 migrate.mjs 的 migrateArchive(root, accounts, memberships)。accounts 每项为 {author,directory}，memberships 每项为 {author,mode,start,stop,ids}，时间为 UTC 毫秒，逐窗填入有原始查询依据的 ID，空窗也须给出。禁止凭时间猜测。失败保留原库与原件，已复制文件仅在摘要匹配时复用。成功核对索引、原件、事件、费用和游标后再移出数字目录。

相同查询的剩余游标和已枚举缺口分开显示。终页不自动重拉。issues 中 UNVERIFIED 有 ID 时，经授权用 --mode ids 定向补取，核验成功才恢复对应查询关联。BLOCK、REVIEW 和冲突不得靠重试解除。旧版 legacy-unresolved 仅保留总数，无逐条依据时维持部分覆盖。

### 第三期研究库

上述 social.sqlite 和逐帖文件说明适用于旧库。新目录首次使用同步命令时直接走研究库，未授权的只读查询不建库。存在旧库时先停写，单独核验迁移范围和完整备份，按[维护说明](../research-data/README.md)显式切换。切换后 sync 自动按活动库读取与同步，命令行参数和 0、2、1 退出码沿用原约定。已切换的库只能通过研究资料接口追加事件，禁止再用旧库 API。单帖独立命令的权限不会传给资料管理或研究任务。
