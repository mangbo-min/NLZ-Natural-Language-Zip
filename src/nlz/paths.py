"""模板根目录解析：开发态在仓库根，安装态在包内 `_templates/`。

三种位置，按优先级：
1. 环境变量 `NLZ_TEMPLATES`（CI / 自定义模板集）；
2. 安装态：`<site-packages>/nlz/_templates/templates`（build 时由 build_support.py 拷入）；
3. 开发态：仓库根 `templates/`（`src/nlz/../../templates`）。
"""

from __future__ import annotations

import os
from pathlib import Path


def templates_root() -> Path:
    override = os.environ.get("NLZ_TEMPLATES")
    if override:
        return Path(override).expanduser().resolve()
    packaged = Path(__file__).resolve().parent / "_templates" / "templates"
    if packaged.is_dir():
        return packaged
    return Path(__file__).resolve().parents[2] / "templates"
