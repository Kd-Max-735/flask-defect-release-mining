# analysis/

每个脚本对应一个研究问题，输出图到 `figures/`、表到 `data/processed/`。

| 脚本 | 研究问题 | 输出 |
|---|---|---|
| `01_overview.py` | RQ1 上报率演化 + 变点 | `rq1_monthly_activity.png`、`rq1_monthly.csv` |
| `02_release_event_study.py` | RQ2 发布事件窗口 | `rq2_event_window.png`、`rq2_event_windows.csv` |
| `03_release_type_compare.py` | RQ3 发布类型异质性（D6 周对齐曲线初稿，仅点估计） | `rq3_release_type_profiles.png`、`rq3_release_type_profiles.csv`、`rq3_release_type_profiles_meta.json` |
| `03_lifecycle_survival.py` | RQ3 缺陷到发布的时延（旧编号，待迁移 RQ4） | `rq3_km.png`、`rq3_survival_input.csv`、`rq3_cox_summary.csv` |

## 为什么用 .py 而不是 .ipynb

1. **diff 干净**：notebook 的 JSON 里混着输出和 base64 图片，一次执行就是几百行 diff，review 基本没法看。
2. **能直接进 CI**：`python analysis/01_overview.py` 可以在无界面环境跑，notebook 要额外套 nbconvert。
3. **复现明确**：脚本从读表到出图是一条直线，不会出现"第 7 个单元格用了第 3 个单元格的旧变量"。

想交互式探索时，两种方式都行：

- VS Code 打开 `.py`，用 Interactive Window（按 `# %%` 分单元格）；
- 或转成 notebook：`jupytext --to ipynb analysis/01_overview.py`（记得把 `.ipynb` 加回 `.gitignore`，或只提交清空输出的版本）。

## 约定

- 每个脚本都必须能**独立运行**，不依赖别的脚本留下的内存状态。
- 图必须自解释：标题、坐标轴单位、样本量、口径说明（用 `common.footnote`）。
- 改分析口径时，同步更新 `docs/methodology.md`；改字段时同步 `docs/data-dictionary.md`。
- 阶段结论先写进 `docs/findings.md`（自建），再润色进报告——避免"结论只存在于某人脑子里"。
