# 网页创建、运行与维护

本项目只需要一个 GitHub 仓库，使用自带的 `GITHUB_TOKEN`。不需要个人 Token、大模型 Key、服务器、数据库或独立网站。本次仅交付本地文件；不会替你创建远程仓库、提交、推送或启动远程 Actions。

## 1. 在 GitHub 网页创建仓库

1. 登录 GitHub，右上角 **+ → New repository**，名称填写 `github-trending-daily`，建议选择 **Public**。创建仓库时可以勾选初始化 README。
2. 将下文列出的文件提交到默认分支，通常是 `main`。仓库名称也可以不同，但所有添加收藏链接应同步修改。
3. 在仓库页面选择 **Add file → Create new file**，在文件名框填写完整路径，例如 `.github/workflows/update-trending.yml`，GitHub 会自动创建中间目录。复制交付文件的完整内容，选择 **Commit changes → Commit directly to the main branch**。如果分支名称不是 main，就选择实际默认分支。
4. 重复创建必要文件。`.github` 前面的点不能省略，收藏统一放在 `collections/README.md`。已有根 README 则使用铅笔按钮编辑并替换为交付的初始 README。
5. 也可以解压交付压缩包后，使用 **Add file → Upload files** 上传文件及目录。确认隐藏的 `.github` 目录也已经上传；如果浏览器没有上传隐藏目录，按第 3 步分别创建它的三个文件。上传压缩包本身不会自动解压或启用工作流。

必须手动提交的运行文件：

```text
README.md
SETUP.md
requirements.txt
.gitignore
collections/README.md
scripts/common.py
scripts/update_trending.py
scripts/add_collection.py
.github/ISSUE_TEMPLATE/collect-repo.yml
.github/workflows/update-trending.yml
.github/workflows/add-collection.yml
```

`tests/test_project.py`、`VALIDATION.md` 建议一起提交，便于之后验证和维护。首次成功运行前，可以一并提交交付中的 `trending/README.md`、`trending/data/latest.json`、`trending/history/.gitkeep`；它们不是运行前置条件。首次运行会生成或更新前三类 Trending 输出：完整榜单、最新 JSON、当天历史。首页 README 必须预先存在并带合法标记。

## 2. 设置“添加收藏”链接

本地仓库已有远程地址 `https://github.com/leach-chen/github-trending-daily.git`，所以交付 README 使用真实入口：

```text
https://github.com/leach-chen/github-trending-daily/issues/new?template=collect-repo.yml
```

如果你创建在其他账号或组织下，把根 README 和 `collections/README.md` 中的 `leach-chen/github-trending-daily` 替换为实际的 `所有者/仓库名`。链接只有在对应仓库已创建、启用 Issues、且表单文件已提交到默认分支后才可用。不要把示意文字 `所有者/仓库名` 直接作为链接。脚本和工作流从 GitHub 环境读取当前仓库名，不需要填写用户名。

## 3. 启用 Issues、Actions 和写权限

1. **Settings → General → Features**，勾选 **Issues**。
2. 进入 **Actions**，如出现启用提示，点击允许运行；组织仓库还需要组织策略允许 GitHub Actions 和 `actions/checkout`、`actions/setup-python`。
3. **Settings → Actions → General → Workflow permissions**，允许 **Read and write permissions** 并保存。工作流分别显式申请 `contents: write`、`contents: write + issues: write`。组织策略不能禁止这些权限。
4. **Settings → Branches / Rules → Rulesets** 检查默认分支是否允许 Actions 的提交。项目直接写默认分支；强制 PR、签名提交、必需检查或禁止 GitHub Actions 推进分支的规则可能阻止写入。按自己的仓库策略配置允许的例外；本项目不会绕过保护规则。

## 4. 首次生成热门榜

1. **Actions → Update Trending → Run workflow**，选择默认分支后运行。
2. 等待绿色成功状态，刷新根 README：自动区域应出现最多 10 个推荐仓库；完整榜单最多 25 个；历史目录中的当月文件会新增当天记录。
3. 展开日志可以看到来源 URL、解析数量和提交结果。没有差异不创建空提交。

抓取的是 `https://github.com/trending?since=daily`，不是按累计 Stars 排序的搜索结果。保留官方页面的顺序，去重后重新编号；不足配置数量时展示实际数量。简介不翻译，可选字段缺失显示 `—`。JSON 中缺失字段为 `null`，Stars 是官方显示的字符串（可能包含千位逗号或缩写），不是精确的 API 计数。仓库链接、名称、非空结果和已出现的数值格式属于关键校验；校验失败不会覆盖旧榜单。

首页、完整榜单和历史页都保留两类 Stars 显示，互不替代：

- **累计 Stars（抓取时）与本期新增 Stars**：抓取 Trending 页面时保存的数字，徽章加载慢时也能直接查看；排名及这些数字随工作流成功抓取更新。
- **动态 Stars**：独立一列的 shields.io 徽章，打开历史页也会展示服务当前可提供的计数。徽章不需要工作流刷新，但受 shields.io、GitHub 图片代理和浏览器缓存影响，并非秒级实时；可能显示 `k` 等缩写，也可能暂时加载失败。

历史页的动态徽章会变化，但该页的排名、累计 Stars 抓取值、本期新增 Stars 以及抓取时间保持历史记录。`latest.json` 继续保存抓取到的字符串，不读取徽章计数，也不使用动态徽章重新计算增量或排名。徽章生成只写入图片链接，不增加 GitHub Token 或定时任务。热门榜和精选收藏的徽章统一使用 `https://img.shields.io/github/stars/所有者/仓库` 默认样式，不附加样式参数。

### 相邻两天去重

按 UTC 日期对比昨天同周期、同语言的完整快照，仓库全名忽略大小写。首页优先展示新项目，默认不足 10 个时依次从同语言周榜、月榜补选，排除当天主榜和昨日已收录的仓库。各组保留来源排名与对应周期的新增 Stars。仍不足时才用连续上榜项目补位，候选总数不足时按实际数量展示。补选内容记录在 JSON 的 `homepage_supplements` 和历史页隐藏标记中，次日也参与去重。补充来源抓取失败时保留旧版。完整榜单和历史页把连续上榜项目折叠保存，第二天仍会参与对比。当天重跑仍与昨天比较。没有匹配的昨日快照时展示原榜单，快照损坏时停止更新。

JSON 第 2 版中，`repositories` 为新上榜项目，`returning_repositories` 为连续上榜项目。合并后按 `rank` 升序可恢复完整榜单。`compared_with` 为对比日期，值为 null 时未做跨日过滤。全部重复时新项目列表可以为空，官方抓取为空仍视为错误。

## 5. 通过表单收藏

1. 使用拥有本仓库 **Write、Maintain 或 Admin** 权限的账号，点击首页 **添加收藏**，或者 **Issues → New issue → 收藏仓库**。
2. 填写仓库首页，例如 `https://github.com/docsifyjs/docsify`，选择分类。功能说明和个人备注可以留空。标题保留 `[收藏]` 前缀；不要改动自动生成的四个字段标题。
3. 提交后查看 **Actions → Add Collection**。程序检查 Issue 作者、本次新建或正文编辑者的实际仓库权限；公开仓库普通访客即使可以提交 Issue，也不能触发自动写入。
4. 成功后 `collections/README.md` 的对应分类分区新增一行，Issue 回复文件内的分类链接并自动关闭。所有收藏集中在一个文件；已有收藏会回复原位置并关闭，不移动分类、不覆盖旧备注。
5. 失败时 Issue 保持打开，并尽量回复具体原因。修正正文后保存会再次触发；只有改标题不会触发写入。也可以在 Actions 中重跑失败任务；若原事件正文已过期，请重新编辑正文触发新事件。

链接必须使用 HTTPS、域名 `github.com`、两段仓库路径。可以有末尾 `/`，不能附加 `.git`、子页面、查询参数、片段、端口或账号密码。API 必须确认目标公开。旧名称跳转由 GitHub 官方仓库 API 返回规范名称，新条目保存规范名称及稳定仓库 ID。API 失败时不会猜测仓库信息。

表单不依赖任何 label，不需要提前创建标签。功能说明优先使用表单内容，否则采用 API 简介；两者都空则显示 `—`。个人备注可以为空。Markdown 特殊字符自动转义，换行显示为 `<br>`。

如果文件已成功提交、但回复或关闭失败，重跑会识别已有条目，不重复写入。成功回复有隐藏标记，通常也不会重复回复；极端同时重跑仍可能产生重复回复，但不会产生重复收藏。关闭前再次检查 Issue 是否被修改；如果在处理期间编辑了正文，旧任务停止，新的正文编辑事件负责重试。

## 6. 网页编辑精选文件

进入唯一的收藏文件 `collections/README.md`，点击铅笔图标，直接修改功能说明、备注，或删除整条记录，提交到默认分支即可。大模型、深度学习、学习资源、资源合集、通用工具、网络与代理、股票、其它是同一文件内的八个二级标题分区，顺序与表单一致。新录入的收藏插入所选分区表格的第一条数据行（表头和分隔线之后），因此新收藏显示在前面；已有条目的相对顺序和原有字节保留；其他分区、文首介绍和表格之后的说明也会保留。收藏工作流不会修改根 README。

当前已录入你提供的 docsify（通用工具）、clash 和 clashmi（网络与代理），以及截图中的 UVCCamera（其它）。原有简介保留，UVCCamera 的规范名称及仓库 ID 已经官方 API 核验；其余分类先保留空表格。个人备注列仍可使用，未填写时显示 `—`。

分类按项目的主要用途选择，一个项目只放一处。学习资源用于跟着学的教程、课程、书籍和学习路线；资源合集专门收藏别人整理的 GitHub 项目清单、Awesome 列表及开源资源导航，即使合集主题是大模型，也归入资源合集，并在备注注明主题。细分技术方向放在个人备注中，避免不断新增分类。

表格必须保持这五列和顺序，每行以 `|` 开始并以 `|` 结束：

```markdown
| 名称 | 链接 | Stars | 功能说明 | 个人备注 |
| --- | --- | --- | --- | --- |
```

每个分类表格都有一组独占一行的隐藏标记，例如通用工具分区：

```html
<!-- COLLECTION:tools:START -->
<!-- COLLECTION:tools:END -->
```

表格和条目放在标记之间。大模型使用 `llm`，深度学习使用 `deep-learning`，学习资源使用 `learning`，资源合集使用 `bundles`，通用工具使用 `tools`，网络与代理使用 `network`，股票使用 `stocks`，其它使用 `other`。每组标记必须唯一、顺序正确且不嵌套；不要删除标记。每个分区只放一张五列表格，标记之外可以自由写介绍和备注，但不另建表格。标记英文标识用于脚本定位；网页跳转使用实际标题，例如 `#通用工具`，两者不要混淆。

自动录入的名称列只显示仓库名，例如 `UVCCamera`；链接列显示完整名称，例如 `[saki4510t/UVCCamera](https://github.com/saki4510t/UVCCamera)`。实际 URL、去重和稳定仓库 ID 仍按 API 返回的规范仓库身份处理。手动添加时也建议使用此格式；旧行的 `[打开](https://github.com/所有者/仓库)` 格式仍可识别，不会影响去重。

单元格内的竖线写作 `\|`，换行使用 `<br>`。条目行之间不要插入空行。标记或表格结构无法识别时任务停止，绝不重建整个收藏文件。去重会检查同一文件内的所有分类分区。脚本不会在后续添加时自动重写已有行；如果旧条目的名称显示为 `所有者/仓库`、链接显示为“打开”，可直接在收藏文件中修改这两个单元格，并保留隐藏仓库 ID、简介和备注。

程序生成名称列中的 `<!-- github-repo-id:数字 -->` 用于仓库重命名后的去重，建议保留。对于手动添加、没有 ID 的旧行，脚本会调用官方 API 解析其规范仓库身份；这些查询消耗 API 配额。若旧仓库已经删除、转私有或不可访问，会停止本次添加并提示 API 错误，请先手动整理该行。人工故意修改错误 ID 可能影响去重，应与条目的真实仓库保持一致。

<a id="add-category"></a>

## 7. 添加新分类

新增分类需要同步修改 **3 处**：收藏文件中的分区、表单选项、脚本分类映射。所有收藏仍维护在同一个 `collections/README.md` 中，不需要创建新的分类文件或修改工作流。

下面以新增“开发框架”为例，作为以后添加分类时的参考；交付文件中没有预先启用这个示例分类。

**第一步：在收藏文件增加分区。** 编辑 [collections/README.md](collections/README.md)，在现有分类标记之外添加：

```markdown
## 开发框架

<!-- COLLECTION:frameworks:START -->

| 名称 | 链接 | Stars | 功能说明 | 个人备注 |
| --- | --- | --- | --- | --- |

<!-- COLLECTION:frameworks:END -->
```

`frameworks` 是分类的英文标识，应唯一，使用小写字母、数字和连字符。开始与结束标记必须配对、各自独占一行，不得嵌套进已有分区。中文标题用于网页显示和分类跳转，建议与表单选项保持一致。

**第二步：在表单增加选项。** 编辑 [.github/ISSUE_TEMPLATE/collect-repo.yml](.github/ISSUE_TEMPLATE/collect-repo.yml)，找到分类字段的 `options`，保持原有缩进，增加一项：

```yaml
      options:
        - 大模型
        - 深度学习
        - 学习资源
        - 资源合集
        - 通用工具
        - 网络与代理
        - 股票
        - 其它
        - 开发框架
```

**第三步：在脚本增加映射。** 编辑 [scripts/add_collection.py](scripts/add_collection.py)，将 `CATEGORIES` 改为：

```python
CATEGORIES = {
    "大模型": "llm",
    "深度学习": "deep-learning",
    "学习资源": "learning",
    "资源合集": "bundles",
    "通用工具": "tools",
    "网络与代理": "network",
    "股票": "stocks",
    "其它": "other",
    "开发框架": "frameworks",
}
```

左边的分类名称必须与表单选项完全一致，右边的英文标识必须与分区标记完全一致。未知分类提示会自动从 `CATEGORIES` 生成，不需要额外修改提示文字。`COLLECTION_FILE` 继续固定为 `collections/README.md`，不需要修改。

**可选：补充快捷入口。** 在根 README 的自动区域之外，以及收藏文件顶部的分类导航中，分别增加链接：

```markdown
<!-- 根 README 中使用 -->
[开发框架](collections/README.md#开发框架)

<!-- collections/README.md 顶部使用 -->
[开发框架](#开发框架)
```

**提交与检查。** 建议在 GitHub 仓库页面按 `.` 打开网页编辑器，改完上述文件后，在左侧 Source Control（源代码管理）中一次提交到默认分支，避免只改一部分时任务因配置不一致而失败。若仓库要求 PR，则按仓库规则合并到默认分支。随后打开一个新的收藏表单，确认下拉框出现“开发框架”，选择一个尚未收藏的公开仓库提交，检查是否添加到新分区并收到成功回复。

以后新增其他分类时，照此替换中文名称和英文标识即可。只添加二级标题而没有同步配置表单与脚本，不会启用自动录入；如标记缺失或表格异常，任务会停止并保留原内容。

本次已将最初三个空分类模板合并为一个文件。如果你已经把旧版部署到 GitHub，先更新脚本与首页链接、创建单文件模板，再将旧表格中的条目行逐字移入新文件的对应标记内，保留仓库 ID 和备注；核对无误后删除旧分类文件。新版脚本只读取新文件，不会扫描遗留的旧文件，不要同时维护两套收藏。

## 8. 修改周期、语言、数量、时间

编辑 `.github/workflows/update-trending.yml` 的 `env`：

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `TRENDING_PERIOD` | `daily` | 可选 `daily`、`weekly`、`monthly`，标题及新增 Stars 列名同步变化 |
| `TRENDING_LANGUAGE` | `''` | 空串为全部语言，或 `python`、`typescript`、`c++` 等官方 Trending 语言标识 |
| `TRENDING_LIMIT` | `'25'` | 完整榜单上限，1–25；官方通常最多提供 25 条，不会虚构补足 |
| `TRENDING_HOME_LIMIT` | `'10'` | 首页数量，1–25；最多展示实际获取到的结果 |

语言会改变真实请求路径，例如 `https://github.com/trending/python?since=weekly`，不会只在本地过滤语言。周期和语言的修改不会自动触发更新，提交后手动运行一次即可。

每月使用一个 `trending/history/YYYY-MM.md` 文件，按 UTC 日期从新到旧排列。首页和完整榜单可直接打开本月历史，文件顶部可跳到任意已收录日期。同日重跑或改变配置只替换当天内容，旧版本可查 Git History。月初自动创建新文件，并读取上月最后一天的记录去重。月度文件由脚本维护，若结构损坏，任务会停止以保护其他日期。

从旧版升级时，请同时提交更新脚本和合并后的月度文件。12 月 28 日、29 日已合并，确认远程没有额外记录后可删除对应的两个旧文件。工作流不会自动删除旧文件。

修改 `schedule.cron` 调整时间，默认 `'17 1 * * *'` 为每天 **UTC 01:17，即北京时间 09:17**。GitHub 定时任务可能排队、延迟，负载高时还可能丢弃调度，不保证准点。定时工作流只从默认分支运行；公开仓库长期无活动（GitHub 当前规则通常为 60 天）可能被停用，在 Actions 页面重新启用。修改 cron 后注意夏令时地区与 UTC 的换算，北京时间无夏令时。

## 9. 写入、并发与安全边界

两条工作流均从当前默认分支检出受信脚本，不检出 Issue 作者提供的分支。Issue 文本只作为 JSON 输入读取，不进入 shell 命令。仅 `issues: opened/edited` 可以进入收藏处理，没有 `pull_request_target`。

提交使用 GitHub 官方 Git Data API：读取最新默认分支 SHA 和文件，完整生成并校验所有输出，基于该提交创建树和提交，再以 `force: false` 更新引用。所有文件在一次引用推进中同时可见；失败时可能留下不可达的 blob/tree/commit，但不会留下部分可见输出。分支被其他任务抢先更新时，最多重新读取、重新生成和去重 5 次。不强推、不覆盖别人的最新文件，也不创建空提交。

没有配置会替换待执行任务的并发分组，因此多个收藏事件均保留自己的任务。热门榜修改范围为根 README 的两标记之间和 `trending/`；收藏只写固定文件 `collections/README.md`，分类通过 `CATEGORIES` 显式映射到分区标记。基于最新树的局部修改会保留另一任务、同文件的其他分类以及人工编辑。两条工作流均不修改脚本、工作流、SETUP。

根 README 必须恰好包含一组下列标记，且开始标记在结束标记之前：

```html
<!-- TRENDING:START -->
<!-- TRENDING:END -->
```

标记本身及其之外的字节原样保留。缺失、重复、逆序或首页不存在时，不生成任何热门榜输出。新建内容、网络抓取、表格解析和授权均先校验，再提交。默认分支保护规则和管理员的人工修改仍是外部边界；API 的“检查 Issue 正文”与“提交 Git 引用”之间没有跨资源事务，最后一次校验之后的极短窗口无法绝对消除，程序会在回复和关闭前再次校验。

## 10. 故障排查与本地验证

- **403 / 权限不足**：检查 Actions 写权限、组织策略；收藏还要求 Issue 作者和本次编辑者都有仓库写权限。只有 Read/Triage 不够。API 配额耗尽也可能返回 403。
- **429 / 限流**：稍后重试。读取请求有 30 秒超时和最多 3 次有限重试；写请求不盲目重试，避免重复副作用。
- **404**：检查 URL、仓库是否公开、旧条目是否删除或转私有、仓库是否启用 Issues，以及 Token 对资源的权限。
- **提交失败 / 409 / 422**：检查分支保护、Ruleset、必需签名/检查、Actions 权限。并发冲突自动重试，5 次仍冲突时明确失败，可重新运行。
- **首页标记错误**：在 README 原位恢复唯一一组有序标记，再运行。不要删除旧榜单来尝试修复。
- **解析错误 / 空榜单**：GitHub Trending 没有官方公开 API，HTML 结构变化、错误页面或访问限制都可能导致失败。查看 Actions 日志及来源页面，调整解析器并运行测试。不会用搜索 API 替代 Trending，不会用空结果覆盖旧榜单；不会绕过登录、验证码或访问限制。
- **无法回复或关闭 Issue**：检查 `issues: write`。收藏文件可能已经成功写入，重跑会去重；不需要先删除新条目。
- **非收藏 Issue**：缺少 `[收藏]` 前缀、已关闭、PR 或只改标题时不处理。表单字段异常时保留 Issue 打开并提示。

可选本地运行（Python 3.10+，推荐 3.12）：

```text
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/update_trending.py
python scripts/update_trending.py --period weekly --language python --limit 15 --home-limit 5
```

不加 `--publish` 时只更新本地 Trending 文件；先完成全部生成，再用临时文件替换，普通 I/O 错误会尝试回滚。进程被强行终止或磁盘硬件故障无法提供多文件事务保证；Actions 的 API 提交模式提供原子的可见结果。收藏入口需要真实 Issue 事件与 `GITHUB_TOKEN`，不支持绕过授权的本地直写模式。测试使用独立临时目录和模拟 API，不访问真实 Issue、不提交远程文件。

验证结果及真实联网验证与样例测试的区别见 [VALIDATION.md](VALIDATION.md)。
