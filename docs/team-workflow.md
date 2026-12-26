# 团队开工与提交流程

> 本文档是协作流程的完整说明，README 第 7 节是摘要。两者不一致时以本文档为准。
> 第一次开工前请完整读一遍，之后可以只看第 9 节的速查表。

**仓库**：`Kd-Max-735/flask-defect-release-mining`
**当前规则**：`main` 已开分支保护 —— 必须通过 PR 合并，但**不需要任何人批准**，作者自己点 Merge 即可。

---

## 0. 一句话版本

```
同步 main → 建分支 → 干活 → commit → push → 开 PR → CI 绿 → 自己合 → 删分支
```

---

## 1. 一次性配置（每人只做一次）

```powershell
git clone https://github.com/Kd-Max-735/flask-defect-release-mining.git
cd flask-defect-release-mining

git config user.name "张三"
git config user.email "GitHub绑定邮箱"

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env
notepad .env      # 填自己的 token，不要用别人的
```

### 两个不能错的地方

| 项目 | 要求 | 错了会怎样 |
|---|---|---|
| `user.email` | 必须是 GitHub 账号绑定的邮箱 | 提交不计入 Insights Contributors，等于白干 |
| `.env` | 每人自己的 token | 共用 token 有泄露风险，且没必要（采集只要读权限） |

不想暴露真实邮箱时，可以用 GitHub 的 noreply 地址（Settings → Emails 里能看到，形如
`12345678+username@users.noreply.github.com`）。

配置完验证一下环境：

```powershell
python -m scripts.validate
```

当前仓库已带入库派生表，预期严格模式 `python -m scripts.validate --strict` 输出“失败 0 项，警告 0 项”；若缺表或字段/跨 RQ 对账不一致会直接失败，不再是脚手架时期可忽略的警告。

---

## 2. 每天开工：先同步 main

```powershell
git checkout main
git pull --rebase origin main
```

**这一步不能省。** 你昨天收工后别人可能已经合了新东西；基于旧的 main 开分支，
后面合并必然冲突。

顺带确认一下自己在哪个分支：

```powershell
git branch --show-current
```

---

## 3. 建分支：一个任务一个分支

```powershell
git checkout -b feat/p3-rq1-monthly
git push -u origin feat/p3-rq1-monthly
```

- `-u` 只需要第一次，作用是把本地分支和远程关联，之后 `git push` 就行
- 分支名建议带上负责人的代号，`feat/p3-rq1-monthly` 比 `feat/rq1` 更容易认

### 分支命名约定

| 前缀 | 用于 | 例子 |
|---|---|---|
| `feat/` | 新功能、新分析 | `feat/p3-rq2-event-study` |
| `fix/` | 修 bug | `fix/p1-tag-date-field` |
| `data/` | 数据相关 | `data/p2-label-sample` |
| `docs/` | 文档 | `docs/p2-methodology` |

**分支要短命：最多一两天就合并一次。** 别搞"我这个模块一个月都在一个分支上"，
分支活得越久，冲突越大。

---

## 4. 干活、提交

```powershell
git status                 # 先看清自己改了什么、在哪个分支
git add .
git commit -m "feat(analysis): 增加 RQ1 月度上报量序列"
git push
```

一天推很多次都没问题，PR 会自动包含所有提交。**不要攒到最后一刻才推**——
中途电脑坏了就全没了。

### 提交信息格式

```
类型(范围): 说明
```

| 例子 | 用途 |
|---|---|
| `feat(analysis): RQ1 月度序列` | 新功能 |
| `fix(scripts): 修正 tag 日期取错字段` | 修 bug |
| `data: 更新关联率统计口径` | 数据 |
| `docs: 补充效度威胁第 3 节` | 文档 |
| `chore: 更新 gitignore` | 杂项 |

### 提交前自查

```powershell
git status                                          # 确认没有 .env、没有 data/raw
git diff --stat                                     # 看一眼改了哪些文件
git ls-files | Select-String -Pattern '^\.env$'     # 应该没有任何输出
```

---

## 5. 开 PR

推完回到仓库首页，顶部会出现黄色横幅：

> `feat/p3-rq1-monthly` had recent pushes — **[Compare & pull request]**

点它。如果错过了横幅，还有第二条路：

**Pull requests 标签页 → 绿色 New pull request → base 选 `main`，compare 选你的分支**

然后填写：

- **标题**：一句话说清做了什么，例 `RQ1：月度上报量序列与变点检测`
- **描述**：会自动带出 `.github/pull_request_template.md` 的模板，照着填，
  勾选框改成 `[x]`

```markdown
## 这个 PR 做了什么
增加 RQ1 的月度序列脚本，输出 figures/rq1_monthly_activity.png

## 关联 Issue
Closes #3

## 自查清单
- [x] 代码能跑通（python analysis/01_overview.py）
- [x] 没提交 .env / data/raw
- [x] 没有字段变更（或已同步 data-dictionary.md）
```

**把图直接拖进描述框**，GitHub 会渲染出来，队友不用下载代码就能看到你的图。

点 **Create pull request**。

---

## 6. 等 CI，然后自己合并

PR 页面往下拉看检查状态：

| 状态 | 含义 | 动作 |
|---|---|---|
| 转圈 | 还在跑 | 等几十秒 |
| 绿勾 `All checks have passed` | 通过 | 可以合并 |
| 红叉 `Some checks have failed` | 有错误 | **不要合**，点 Details 看哪一步红了 |

CI 红了，修好再推就行，PR 会自动更新：

```powershell
git add .
git commit -m "fix: 修正 lint 报错"
git push
```

绿了之后，页面底部出现绿色按钮：

**Merge pull request** → **Confirm merge**

> 合并方式统一用第一个 `Create a merge commit`。
> 不要用 Squash（会把你的多个提交压成一个，贡献粒度丢失），也不要用 Rebase。

---

## 7. 合并后：删分支、回本地同步

网页上点 **Delete branch**。

本地：

```powershell
git checkout main
git pull --rebase origin main
git branch -d feat/p3-rq1-monthly
```

本地分支不删也行，但**不回同步 main 一定会出问题**——下次建分支还是基于旧代码。

---

## 8. 三个必会的情况

### 情况 A：忘了建分支，直接在 main 上提交了

现在 main 有保护，push 会被拒：

```
remote: error: GH006: Protected branch update failed for refs/heads/main.
```

**不要强行推，也不要重写历史。** 把提交挪到新分支：

```powershell
git branch feat/我的任务          # 把这笔提交复制到新分支
git reset --hard origin/main      # main 退回远程状态（提交仍在 feat/我的任务 里）
git checkout feat/我的任务
git push -u origin feat/我的任务
```

然后正常开 PR。

### 情况 B：PR 提示有冲突

> **This branch has conflicts that must be resolved**

点 **Resolve conflicts**，网页编辑器里会看到：

```
<<<<<<< feat/p3-rq1-monthly
你的版本
=======
main 上的版本
>>>>>>> main
```

改完把 `<<<<<<<`、`=======`、`>>>>>>>` 这三行标记删掉 →
**Mark as resolved** → **Commit merge**，Merge 按钮就出来了。

这也是推荐走网页 PR 而不是本地 merge 的主要原因：冲突在网页上看得见、改得动。

### 情况 C：PR 提示分支落后

> **This branch is out-of-date with the base branch**

点 **Update branch**，GitHub 会把 main 合进来，再等 CI 跑一遍。

---

## 9. 四条铁律

1. **不要在 main 上写代码。** 开工第一件事是 `git checkout -b`。
2. **CI 红了不许合并。**
3. **永远不要 `git push -f`。** push 被拒时唯一正确的做法是
   `git pull --rebase origin main` 再推。
4. **一个 PR 只做一件事。** 改图、改脚本、改文档混在一个 PR 里，
   出问题不好回滚，也 review 不了。

---

## 10. 报错对照表

| 报错 | 原因 | 解决 |
|---|---|---|
| `GH006: Protected branch update failed` | 在 main 上直接推 | 见情况 A |
| `rejected (fetch first)` | 别人先推了 | `git pull --rebase origin main` 再推 |
| `Your local changes would be overwritten` | 有未提交改动 | 先 `git commit` 或 `git stash` |
| `Author identity unknown` | 没配 user.name / user.email | `git config user.name "..."` |
| `src refspec ... does not match any` | 还没 commit | 先 `git add .` + `git commit` |
| `fatal: not a git repository` | 不在仓库目录里 | `cd` 到项目根目录 |
| 推上去但 Contributors 没有他 | 邮箱和账号不一致 | 改 `git config user.email`，之后的提交才算 |

---

## 11. 每日速查表

收工时对一遍：

- [ ] 今天的代码在自己的分支上，不在 main
- [ ] 已经 `git push` 过（不是只 commit）
- [ ] 如果做完了：开了 PR、CI 绿了、合了、删了分支
- [ ] 如果没做完：分支推上去了，明天接着推

开工时对一遍：

- [ ] `git checkout main && git pull --rebase origin main`
- [ ] `git checkout -b feat/xxx`（不要在 main 上写代码）
- [ ] `git branch --show-current` 确认分支名对了

---

## 相关文档

- [`README.md`](../README.md) —— 研究问题、复现步骤、分工摘要
- [`data-dictionary.md`](data-dictionary.md) —— 字段定义，改字段必须同步
- [`methodology.md`](methodology.md) —— 数据口径与分析参数
- [`contributions.md`](contributions.md) —— 分工与贡献记录，合完 PR 记得补一行
