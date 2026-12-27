# 安全与数据合规说明

## 凭据

- 只做冻结数据重放时不需要 GitHub token；不要在本地或 CI 为离线分析配置凭据。
- 采集脚本需要访问公开仓库时，优先使用只授予必要仓库只读权限的 fine-grained PAT。classic PAT 的 `public_repo` scope 包含公开仓库写权限，不是只读凭证。
- token 只能放在本地 `.env`、进程环境变量或受管密钥存储中，不写入报告、日志、缓存文件名或提交。`.env` 与 `.env.*` 已忽略，`.env.example` 只有占位符。
- CI 只使用只读的 `contents: read` 权限；第三方 action 固定到提交 SHA。

## 本地原始数据

- `data/raw/`、RQ4 的独立快照目录和 HTTP 缓存可能包含 issue 标题、正文、用户信息，不应提交或上传。`scripts/run_all.py` 不读取这些目录，也不联网。
- RQ4 `--work-dir` 应放在仓库与共享 `data/` 之外，并按敏感工作数据处理；不要用 `git add -f` 加入仓库。

## 旧标注数据的历史清理

2026-12-27 已用 `git filter-repo --invert-paths` 重写所有本地分支历史，删除旧 GitLab Runner 缓存、带正文表、标注包、旧 Word 报告及相关图，并把清理后的 21 个分支以 `--force-with-lease` 推送到远端。推送期间临时停用了 `protect-main` ruleset，推送完成后已恢复为 active（`non_fast_forward` / `pull_request`）。所有旧提交哈希均已变化，其他协作者必须重新克隆，不能继续使用旧克隆。

重写后的本地分支历史中已查不到上述路径（`git rev-list --objects --all` 无匹配）。**GitHub 仍可能通过旧 SHA、PR 引用或缓存视图保留旧对象**：清理后使用 GitHub API 按旧提交 SHA 查询仍可得到对象。普通 Git 强推无法清空服务端缓存或 PR refs；如需彻底清除，应由仓库所有者在必要时删除并重建仓库，或联系 GitHub Support 请求清理。清理前的完整本地备份仅保存在当前机器临时目录，不应上传或再次推送。

## 报告问题

若发现凭据或不应公开的数据，请先撤销/轮换凭据，再清理历史和远端副本，不要在公开 issue 中粘贴真实 token、私有正文或个人信息。
