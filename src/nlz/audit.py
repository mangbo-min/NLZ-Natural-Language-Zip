"""audit()：对产物做「事实校验」—— map.json 记的来源，和磁盘上的文件对得上吗？

不重新展开，只核三件事：
1. 每个产物文件的行数与 map.json 记录的行数一致（漏行/多行都算篡改）；
2. 每条「说明书行号」都能在 map.json 的 nlz_lines 里找到原文；
3. 产物目录里的文件都在 map 里有记录（多了文件 = 有人手改过产物）。

模板固定行（nlz=null）不算问题，覆盖率单独报。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .errors import NlzError


@dataclass
class AuditResult:
    files: int = 0
    lines: int = 0
    mapped: int = 0
    fixed: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def coverage(self) -> float:
        return self.mapped / self.lines if self.lines else 1.0

    def text(self) -> str:
        head = (
            f"{'ok' if self.ok else 'FAIL'}: {self.files} 个文件 / {self.lines} 行，"
            f"可追溯 {self.mapped} 行（{self.coverage:.1%}），模板固定行 {self.fixed}"
        )
        if not self.problems:
            return head
        return head + "\n" + "\n".join("  " + problem for problem in self.problems)


def load_map(out_dir: Path) -> dict:
    path = Path(out_dir) / "map.json"
    if not path.is_file():
        raise NlzError("E_MAP", f"产物里没有 map.json：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise NlzError("E_MAP", f"map.json 不是合法 JSON：{path}（{error}）") from None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise NlzError("E_MAP", f"map.json 结构不对：{path}")
    return data


def audit(out_dir: Path, sample: int = 0) -> AuditResult:
    out_dir = Path(out_dir)
    data = load_map(out_dir)
    nlz_lines = data.get("nlz_lines") or {}
    result = AuditResult()

    mapped_files = data["files"]
    for relative, entry in sorted(mapped_files.items()):
        file_path = out_dir / relative
        if not file_path.is_file():
            result.problems.append(f"map.json 记了 {relative}，但产物里没有这个文件")
            continue
        actual_lines = file_path.read_text(encoding="utf-8").count("\n")
        recorded = entry.get("lines") or []
        if len(recorded) != actual_lines:
            result.problems.append(
                f"{relative} 实际 {actual_lines} 行，map.json 记了 {len(recorded)} 行（被手改过？）"
            )
        result.files += 1
        result.lines += len(recorded)
        for index, prov in enumerate(recorded, start=1):
            nlz = prov.get("nlz")
            if nlz is None:
                result.fixed += 1
                continue
            if str(nlz) not in nlz_lines:
                result.problems.append(f"{relative}:{index} 指向说明书第 {nlz} 行，但 map 里没有这行原文")
                continue
            result.mapped += 1

    for file_path in sorted(out_dir.rglob("*")):
        if not file_path.is_file() or file_path.name in ("map.json",):
            continue
        relative = file_path.relative_to(out_dir).as_posix()
        if relative not in mapped_files:
            result.problems.append(f"产物里有 {relative}，但 map.json 没有记录（来源不明）")

    if sample > 0:
        result.problems.extend(_spot_check(out_dir, mapped_files, nlz_lines, sample))
    return result


def _spot_check(out_dir: Path, mapped_files: dict, nlz_lines: dict, sample: int) -> list[str]:
    """确定性地抽若干行，核对「文件第 N 行」确实落在记录的来源文件里。"""
    problems: list[str] = []
    candidates = []
    for relative, entry in sorted(mapped_files.items()):
        recorded = entry.get("lines") or []
        step = max(1, len(recorded) // max(1, sample))
        for index in range(0, len(recorded), step):
            candidates.append((relative, index))
            if len(candidates) >= sample:
                break
        if len(candidates) >= sample:
            break
    for relative, index in candidates:
        file_path = out_dir / relative
        if not file_path.is_file():
            continue
        lines = file_path.read_text(encoding="utf-8").split("\n")
        if index >= len(lines):
            problems.append(f"抽样越界：{relative}:{index + 1}")
            continue
        prov = mapped_files[relative]["lines"][index]
        if prov.get("nlz") is not None and str(prov["nlz"]) not in nlz_lines:
            problems.append(f"抽样不命中：{relative}:{index + 1} 的来源不在 map 里")
    return problems
