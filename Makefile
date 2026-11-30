# 便捷入口。Windows 没装 GNU make 时，直接用 `python scripts/run_all.py`。
PY ?= python

.PHONY: help all collect link dataset analyze validate clean

help:
	@echo "make all        全流程：采集 -> 关联 -> 建表 -> 校验 -> 出图"
	@echo "make collect    仅采集（issue / timeline / git），需要 .env 中的 GITHUB_TOKEN"
	@echo "make link       仅做 issue -> 修复提交 -> 发布版本 关联"
	@echo "make dataset    仅重建 processed 表"
	@echo "make analyze    仅出图"
	@echo "make validate   结题自检（--strict）"
	@echo "make clean      清空 data/interim"

all:
	$(PY) scripts/run_all.py

collect:
	$(PY) -m scripts.collect_issues
	$(PY) -m scripts.collect_timeline
	$(PY) -m scripts.collect_git

link:
	$(PY) -m scripts.link_issue_to_release

dataset:
	$(PY) -m scripts.build_dataset

analyze:
	$(PY) analysis/01_overview.py
	$(PY) analysis/02_release_event_study.py
	$(PY) analysis/03_lifecycle_survival.py

validate:
	$(PY) -m scripts.validate --strict

clean:
	$(PY) -c "import shutil,pathlib; shutil.rmtree(pathlib.Path('data/interim'), ignore_errors=True)"
