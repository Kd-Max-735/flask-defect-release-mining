# 便捷入口；Windows 没有 GNU make 时直接运行 scripts/run_all.py。
PY ?= python

.PHONY: help all analyze validate clean

help:
	@echo "make all       从冻结输入离线重放当前 RQ1-RQ4 主链并严格自检"
	@echo "make analyze   重放全部分析阶段（不含最后 validate）"
	@echo "make validate  严格文档/仓库/跨 RQ 自检"
	@echo "make clean     仅清空 data/interim（不删除冻结输入或产物）"

all:
	$(PY) scripts/run_all.py

analyze:
	$(PY) scripts/run_all.py --to rq4-reporters

validate:
	$(PY) -m scripts.validate --strict

clean:
	$(PY) -c "import shutil,pathlib; shutil.rmtree(pathlib.Path('data/interim'), ignore_errors=True)"
