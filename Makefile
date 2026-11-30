# NLZ 常用命令（Windows 的 make 可用 `mingw32-make`，或直接看 scripts/）
.PHONY: help install demo test accept lock version

help:
	@echo "make install   # 开发依赖（pip install -e .[dev]）"
	@echo "make demo      # 12 行说明书 -> 构建 -> 审计 -> 跑产物测试"
	@echo "make test      # 全部测试（259）"
	@echo "make accept    # 13 套端到端验收（需要各栈工具链）"
	@echo "make lock      # 模板改动后重锁 templates.lock"

install:
	python -m pip install -e ".[dev]"

demo:
	bash scripts/demo.sh

test:
	python -m pytest -q

accept:
	bash scripts/accept_stacks.sh

lock:
	python -m nlz lock

version:
	python -m nlz --version
