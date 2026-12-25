# 课程要求实体名

项目课程要求的 `qwerty` 实体已经在 `analysis/rq2/qwerty.py` 中实现，并由 RQ2 专项测试覆盖。RQ4 保持该公共课程实体不变，避免在生命周期模块中复制同名类。可以从仓库根目录运行 `python -m unittest tests.rq2.test_qwerty tests.rq2.test_validation -q` 检查。

# RQ4 数据采集与质量检查

在仓库根目录运行。使用 `requirements-dev.txt`，工作目录使用单独的本地目录。认证沿用已设置的 `GITHUB_TOKEN` 或仓库本地 `.env`。匿名 API 额度适合验证少量数据。

```powershell
$work = 'D:/path/to/rq4-snapshot'
python -m analysis.rq4.collect --work-dir $work git
python -m analysis.rq4.collect --work-dir $work issues
python -m analysis.rq4.collect --work-dir $work timeline --limit 5
python -m analysis.rq4.collect --work-dir $work timeline
python -m analysis.rq4.collect --work-dir $work check
python -m unittest discover -s tests/rq4 -v
```

- Issue 列表以采集开始时间限制创建时间，按 GitHub 返回的游标继续翻页。Issue 状态、标签和 Timeline 在各自请求时读取，跨请求快照可能存在时间差。
- 达到限流或被中断后，用同一目录重跑原命令。缓存分别保存每页响应和续页链接，Timeline 每条 Issue 成功翻完全部页后保存检查点。用新目录采集新的快照。按需使用 `--workers` 提高 Timeline 采集速度，同一快照同时只运行一个 Timeline 命令。
- Git 抽取复用项目的 Git 采集函数，从本地完整克隆可见的所有引用和标签导出提交。对照 `rev-list --count --all` 校验，并检查父提交和标签目标、运行 `git fsck`。正式 tag 仅包含 `x.y` 和 `x.y.z`，annotated tag 使用打标签时间，lightweight tag 使用目标提交时间。
- `MANIFEST.json` 记录 Issue/PR 请求窗口、上游 Git HEAD 和 Timeline 覆盖。详细计数、异常时间和记录示例见 `quality.json`。Timeline 覆盖按去重后的真实 Issue 编号计数，成功查询且无保留事件的 Issue 也计入覆盖。
- 后续阶段从该目录读取 `issues.jsonl`、`timeline.jsonl`、`git_commits.csv`、`git_tags.csv` 和 `upstream/`。数据、缓存和上游仓库均留在工作目录。

## Issue → 修复提交关联

```powershell
python -m analysis.rq4.linkage --work-dir $work
```

若本地还没有被 Timeline 引用的 PR 详情，可配置只读 `GITHUB_TOKEN` 后运行：

```powershell
python -m analysis.rq4.linkage --work-dir $work --fetch-pr-details
```

只补采被引用 PR 的状态、合并 SHA、目标仓库和从 PR 正文解析出的关闭 Issue 编号，不保存正文或用户信息。分析输出写入 `data/processed/rq4/`。缺少 P2 正式缺陷编号时，范围为探索性全体非 PR Issue；接入正式缺陷编号时使用 JSON 数组运行：

```powershell
python -m analysis.rq4.linkage --work-dir $work --defects-file path/to/defect_issue_numbers.json
```

候选表保留所有证据和 SHA 验证状态。最终表对多项不同的高可信 SHA 标记歧义，且不选择 Issue 当前仍打开或重新打开后缺少新修复证据的旧候选。

`candidate_status` 区分 `invalid_or_missing_sha`（未提供 SHA）、`invalid_sha_format`（提供但格式无效）、`sha_absent_from_upstream_history`（格式有效但上游历史中不存在）、`verified_upstream_commit`（已通过 Git 对象检查）以及 PR 详情缺失、未合并或外仓引用。`reason` 始终对应最终状态。最终链接在存在多个候选时按状态、证据优先级、时间和 SHA 稳定选择解释，不依赖输入行顺序。

## 修复提交 → 首次正式发布

```powershell
python -m analysis.rq4.release --work-dir $work
```

程序读取 `issue_fix_links.csv` 和快照内的 `git_tags.csv`，仅用完整上游 Git 历史验证 SHA 对 tag 的可达性。正式版本按 `x.y` / `x.y.z` 筛选，预发布版本排除。首次版本按 UTC 发布时间排序。Annotated tag 使用 tagger 时间；lightweight tag 使用目标提交时间作为代理。映射写入 `data/processed/rq4/issue_release_mapping.csv`，可达 tag 候选和汇总分别写入 `release_candidates.csv` 与 `release_mapping_summary.json`。

## RQ4 生命周期数据集

从同一独立快照依次运行采集关联、发布映射和生命周期构建：

```powershell
python -m analysis.rq4.linkage --work-dir $work
python -m analysis.rq4.release --work-dir $work
python -m analysis.rq4.lifecycle --work-dir $work
```

生命周期结果写入 `data/processed/rq4/lifecycle.csv`，筛选和观察截止统计写入 `lifecycle_summary.json`，样本流程计数写入 `linkage_summary.csv`。截止时间从 Issue、Git 和 Timeline 完整快照时间取最早值。本层保留全部非 PR Issue，缺陷筛选在生存分析入口按 P2 分类进行。

## 从冻结快照复现 RQ4

在项目根目录激活 Python 3.11 环境，运行 `python -m pip install -r requirements-dev.txt`。绘图需安装微软雅黑、黑体或 Noto Sans CJK SC。以下 PowerShell 示例中，$work 指向已有的独立快照目录，$out 指向一个全新目录。省略输出参数时仍使用仓库默认路径。

### 只用仓库内的派生表

```powershell
$out = Join-Path $env:TEMP ("rq4-" + [guid]::NewGuid())
$d = Join-Path $out tables
$f = Join-Path $out figures
python -m analysis.04_lifecycle_survival --output-dir $d --figure-dir $f
python -m analysis.rq4.coverage --input-dir data/processed/rq4 --output-dir $d --figure-dir $f
python -m analysis.rq4.evidence_survival --input-dir data/processed/rq4 --output-dir $d --figure-dir $f
python -m analysis.rq4.reporter_groups --input-dir data/processed/rq4 --output-dir $d
python -m unittest discover -s tests/rq4 -q
```

这一步从已提交的 lifecycle.csv、lifecycle_summary.json 和上一级 issues.csv 重算队列、KM 与分布图，并从仓库内对应版本的关联表、生命周期表和生存队列复算覆盖率。全程离线。已有的 Cox 与 AST 输出可直接检查，重建它们另需标签表和上游 Git 对象库。

### 从本地快照重建全部表和图

另起一个空输出目录。可先设置 PowerShell 7 的终止策略，任一步失败即停止。准备 issues.jsonl、issues_snapshot.json、timeline.jsonl、pull_requests.jsonl、git_commits.csv、git_tags.csv、git_meta.json、MANIFEST.json 及完整 upstream/。首次采集需要 Git、网络和足够的 GitHub API 配额，按本文开头运行 git、issues、timeline 和 check，再用 linkage 的 --fetch-pr-details 补采 PR 详情，同时指定独立 --output-dir。已冻结快照不要重复联网更新。分类表沿用同一仓库版本的 data/processed/issues.csv。

```powershell
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$work = Read-Host "已有快照目录"
$out = Join-Path $work ("replay-" + [guid]::NewGuid())
$d = Join-Path $out tables
$f = Join-Path $out figures
foreach ($m in 'linkage','release','lifecycle') {
    python -m analysis.rq4.$m --work-dir $work --output-dir $d
    if ($LASTEXITCODE) { throw $m }
}
python -m analysis.04_lifecycle_survival --lifecycle "$d/lifecycle.csv" --issues data/processed/issues.csv --output-dir $d --figure-dir $f
if ($LASTEXITCODE) { throw 'survival' }
python -m analysis.rq4.coverage --issues data/processed/issues.csv --input-dir $d --output-dir $d --figure-dir $f
if ($LASTEXITCODE) { throw 'coverage' }
python -m analysis.rq4.factors --tags "$work/git_tags.csv" --cohort "$d/survival_cohort.csv" --links "$d/issue_fix_links.csv" --output-dir $d --figure-dir $f
python -m analysis.rq4.ast_metrics --work-dir $work --cohort "$d/survival_cohort.csv" --lifecycle "$d/lifecycle.csv" --output "$d/ast_summary.csv" --figure-dir $f
python -m analysis.rq4.evidence_survival --input-dir $d --output-dir $d --figure-dir $f
python -m analysis.rq4.reporter_groups --issues data/processed/issues.csv --input-dir $d --output-dir $d
python -m analysis.rq4.case_audit --work-dir $work --issues data/processed/issues.csv --input-dir $d --output-dir $d
```

对照 data/processed/rq4 和 figures/rq4。CSV 统一换行比较，JSON 只去掉顶层 generated_at 后比较，PNG 同环境可比 SHA-256，异机还要检查字体和坐标。联表前按 2,782 条 Issue 保留排除原因，联表后应得到 67 条记录、64 次发布、3 条删失。重新采集会改变历史状态和可见引用，不能保证复原冻结快照。

## 规则缺陷筛选与年度覆盖率

`python -m analysis.rq4.coverage` 以共享 `issues.csv` 中 `kind=issue` 且 `is_bug=True` 的唯一 Issue 为分母，从左表按编号寻找关联和生命周期记录。缺行留在分母并进入 `unmatched`，重复键、非法状态或与生存队列的成员和事件对不上时会报错。

- `coverage_screening.csv` 每个互斥结果一行。发布、右删失和各类排除条数合计为分母。
- `coverage_by_year.csv` 按分类表 `created_at` 转 UTC 后取上报年。队列数为发布数加右删失数，覆盖率为队列数除以当年缺陷数。无分母时比例留空。时间无法解析时上报年留空。共同观察截止所在年标记为不完整年度，本快照为 2026 年。
- `coverage_missing_evidence.csv` 只统计筛选结果为 `missing_data` 的缺陷。每个候选状态按 Issue 编号去重，同一 Issue 可以出现在多个状态。两个汇总行分别给出至少有一种、至少有两种未验证状态的缺陷数。
- `coverage_unmatched.csv` 按 Issue 标记缺关联行、缺生命周期行或两者都缺。原始快照没有此类记录，文件仅含表头。
- `coverage_by_year.png` 用上下两栏展示年度分母和队列纳入比例。CSV 比例均以 0 到 1 表示。

## 分组分析与案例核验

- `evidence_survival` 将正式队列逐编号连到最终修复关联，校验高可信状态及 SHA。终点仍是首次正式发布，绘图使用 lifelines KM，使用风险集乘积精确判断何时首次到达 0.5。超出该组随访范围的 90/365 天概率留空。图中风险人数含该时点发生事件或删失的记录。
- `reporter_groups` 对规则缺陷使用分类快照中的上报者字段。显式解析布尔值，缺失或未知身份单列。输出匿名计数，不在小样本中拟合速度差异。
- `case_audit` 用冻结 Issue、Timeline 和 PR 缓存回查案例。独立对全部队列执行 `git cat-file`、`git tag --contains`，核验正式标签时间及观察时长。此模块需冻结快照。其余两个入口只需要已提交的派生表和分类表。
