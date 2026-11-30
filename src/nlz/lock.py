"""templates.lock：模板内容哈希。

没有锁，「确定性」只在当前这版模板里成立 —— 换一版模板，同一份说明书的产物就变了。
build 之前强制校验：锁不存在、或任何模板文件变了，都拒绝展开（E_LOCK）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .errors import NlzError

LOCK_NAME = "templates.lock"
LOCK_VERSION = 1


def digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _template_files(root: Path) -> list[Path]:
    """按相对 posix 路径排序：Windows 的 Path 排序大小写不敏感、和字符串序不一致，
    会让锁文件顺序随平台变（跨机器重锁就对不上）。"""
    root = Path(root)
    files = [
        path
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.as_posix()
    ]
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def compute(root: Path) -> dict:
    """模板根目录 → 锁数据（相对路径排序，跨机器稳定）。"""
    root = Path(root)
    entries = {
        path.relative_to(root).as_posix(): digest(path) for path in _template_files(root)
    }
    return {"version": LOCK_VERSION, "templates": entries}


def write_lock(root: Path, path: Path) -> dict:
    data = compute(root)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return data


def load(path: Path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise NlzError(
            "E_LOCK",
            f"模板未锁定：{path}（先跑 python -m nlz lock，模板一改就要重锁）",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise NlzError("E_LOCK", f"templates.lock 不是合法 JSON：{path}（{error}）") from None
    if not isinstance(data, dict) or not isinstance(data.get("templates"), dict):
        raise NlzError("E_LOCK", f"templates.lock 结构不对：{path}")
    return data


def verify(template_dir: Path, root: Path, lock: dict) -> None:
    """锁与磁盘上的模板逐文件比对；不一致就说清是哪个文件、什么时候变的。"""
    root = Path(root).resolve()
    template_dir = Path(template_dir).resolve()
    locked: dict = lock["templates"]
    problems: list[str] = []
    seen: set[str] = set()
    prefix = template_dir.relative_to(root).as_posix()
    prefix = "" if prefix == "." else prefix.rstrip("/") + "/"
    for path in _template_files(template_dir):
        rel = path.relative_to(root).as_posix()
        seen.add(rel)
        want = locked.get(rel)
        if want is None:
            problems.append(f"{rel} 不在锁文件里（模板新增了文件，重新 nlz lock）")
        elif digest(path) != want:
            now = digest(path)
            problems.append(
                f"{rel} 内容变了（锁 {want[:19]}… 现在 {now[:19]}…）"
            )
    for rel in sorted(locked):
        if prefix and not rel.startswith(prefix):
            continue  # 别的栈目录：本栈构建不检查，锁整体一致性由 lock 命令保证
        if rel not in seen:
            problems.append(f"{rel} 在锁里但磁盘上没了（模板被删，重新 nlz lock）")
    if problems:
        raise NlzError(
            "E_LOCK",
            "模板与 templates.lock 不一致，拒绝展开（换模板必换产物）：\n  "
            + "\n  ".join(problems),
        )
