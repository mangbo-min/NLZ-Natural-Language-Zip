"""setuptools 构建钩子：把仓库根的 `templates/` 拷进 wheel 的 `nlz/_templates/templates`。

仓库里模板是一等公民（可读、可 diff、可被 `nlz lock` 锁住），不放进 `src/` 免得开发时
要维护两份；但 `pip install` 出来的包必须自带模板，否则装完即坏。这里在 build_py 之后
做一次复制，产物里同时有代码和数据。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools.command.build_py import build_py as _build_py


class build_py(_build_py):
    def run(self) -> None:
        super().run()
        source = Path(__file__).resolve().parents[1] / "templates"
        if not source.is_dir():
            raise RuntimeError(f"仓库里缺少模板目录：{source}")
        target = Path(self.build_lib) / "nlz" / "_templates" / "templates"
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
