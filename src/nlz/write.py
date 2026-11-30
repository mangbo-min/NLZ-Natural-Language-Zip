"""build()：唯一写入口。

顺序是硬的：解析 → 锁校验 → 展开 → 临时目录 → 门禁 → map.json → 搬运。
门禁不过：临时目录连盘子都删掉，目标路径根本不存在。这是项目唯一能兑现的硬保证。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from .errors import NlzError
from .expand import build_map, expand, resolve
from .gate import gate
from .lock import LOCK_NAME, load as load_lock, verify as verify_lock
from .parse import Spec
from .paths import templates_root

TEMPLATES_ROOT = templates_root()
STAGING_PREFIX = ".nlz-"


def _humanize(text: str, staging: Path, out_dir: str) -> str:
    """把临时目录路径换成人看得懂的目标路径（编译器的窗台路径会带转义反斜杠）。"""
    plain = str(staging)
    base = out_dir.rstrip("/\\")
    return text.replace(plain.replace("\\", "\\\\"), base).replace(plain, base)


def _drop_caches(directory: Path) -> None:
    """门禁跑起来会留 .pyc / pytest 缓存，不能跟着产物走。

    `pytest-of-*` 是 pytest 的 basetemp：正常情况下它落在系统临时目录，但如果临时目录
    不可写（受限 CI、沙箱），pytest 会退回到 cwd——也就是 staging，不清理就会污染产物。
    """
    for name in ("__pycache__", ".pytest_cache", ".ruff_cache"):
        for cache in list(directory.rglob(name)):
            shutil.rmtree(cache, ignore_errors=True)
    for leftover in list(directory.rglob("pytest-of-*")):
        shutil.rmtree(leftover, ignore_errors=True)


def build(
    spec: Spec,
    out_dir: str,
    cwd: Path,
    templates_root: Path | None = None,
    decisions: dict | None = None,
) -> Path:
    root = (Path(templates_root) if templates_root else TEMPLATES_ROOT).resolve()
    cwd = Path(cwd).resolve()
    template_dir = resolve(spec.stack, root)

    target = (cwd / out_dir).resolve()
    if target != cwd and cwd not in target.parents:
        raise NlzError("E_WRITE", f"-o 必须在当前目录下：{out_dir}")
    if target.exists():
        raise NlzError("E_WRITE", f"输出目录已存在，先删掉或换一个：{target}")

    lock_path = cwd / LOCK_NAME
    lock = load_lock(lock_path)
    verify_lock(template_dir, root, lock)
    # 模板锁指纹：写进每个生成文件，作为「出自哪一版模板」的水印
    lock_id = hashlib.sha256(lock_path.read_bytes()).hexdigest()[:12]

    expanded = expand(spec, template_dir, decisions, lock_id=lock_id)
    map_data = build_map(spec, expanded, template_dir.relative_to(root).as_posix())

    staging = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=str(cwd)))
    try:
        for relative, rendered in expanded.files.items():
            path = staging / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered.text, encoding="utf-8", newline="\n")
        (staging / "map.json").write_text(
            json.dumps(map_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        result = gate(staging, gates=expanded.gates)
        if not result.ok:
            raise NlzError(
                "E_GATE",
                "生成物没通过门禁（未落盘）。\n" + _humanize(result.text(), staging, out_dir),
            )

        _drop_caches(staging)
        # `-o a/b` 这种父目录还不存在的写法：建出来，失败再统一转成 E_WRITE。
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            staging.rename(target)
        except FileExistsError:
            raise NlzError("E_WRITE", f"输出目录已存在（并发构建？）：{target}") from None
        except OSError as error:
            raise NlzError("E_WRITE", f"搬运产物失败：{target}（{error}）") from None
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
