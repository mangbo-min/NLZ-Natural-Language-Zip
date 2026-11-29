"""audit()：对产物做「事实校验」—— map.json 记的来源，和磁盘上的文件对得上吗？

不重新展开，只核三件事：
1. 每个产物文件的行数与 map.json 记录的行数一致（漏行/多行都算篡改）；
2. 每条「说明书行号」都能在 map.json 的 nlz_lines 里找到原文；
3. 产物目录里的文件都在 map 里有记录（多了文件 = 有人手改过产物）。

模板固定行（nlz=null）不算问题，覆盖率单独报。
"""

from __future__ import annotations

import fnmatch
import hashlib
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
    compiled: int = 0  # 门禁生成的编译产物（meta.json 的 build_outputs），不参与逐行溯源
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def coverage(self) -> float:
        return self.mapped / self.lines if self.lines else 1.0

    def text(self) -> str:
        compiled = f"，编译器产物 {self.compiled}" if self.compiled else ""
        head = (
            f"{'ok' if self.ok else 'FAIL'}: {self.files} 个文件 / {self.lines} 行，"
            f"可追溯 {self.mapped} 行（{self.coverage:.1%}），模板固定行 {self.fixed}{compiled}"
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
    result.problems.extend(_check_manifest(out_dir, data))
    for relative, entry in sorted(mapped_files.items()):
        if not isinstance(entry, dict) or not isinstance(entry.get("lines") or [], list):
            result.problems.append(f"map.json 里 {relative} 的记录结构不对")
            continue
        file_path = out_dir / relative
        if not file_path.is_file():
            result.problems.append(f"map.json 记了 {relative}，但产物里没有这个文件")
            continue
        try:
            raw = file_path.read_bytes()
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            result.problems.append(f"{relative} 不是 UTF-8 文本（被改过编码？）")
            continue
        recorded = entry.get("lines") or []
        actual_lines = text.count("\n")
        if len(recorded) != actual_lines:
            result.problems.append(
                f"{relative} 实际 {actual_lines} 行，map.json 记了 {len(recorded)} 行（被手改过？）"
            )
        digest = entry.get("sha256")
        if not digest:
            result.problems.append(f"{relative} 的 map 记录里没有 sha256（旧版产物，重新 build）")
        elif hashlib.sha256(raw).hexdigest() != digest:
            # 行数没变但内容被改（改状态码 / CRLF / BOM）：只有整文件哈希能抓。
            result.problems.append(f"{relative} 内容和 map.json 记的 sha256 不符（被手改过？）")
        result.files += 1
        result.lines += len(recorded)
        for index, prov in enumerate(recorded, start=1):
            if not isinstance(prov, dict):
                result.problems.append(f"{relative}:{index} 的来源记录不是对象")
                continue
            nlz = prov.get("nlz")
            if nlz is None:
                result.fixed += 1
                continue
            if str(nlz) not in nlz_lines:
                result.problems.append(f"{relative}:{index} 指向说明书第 {nlz} 行，但 map 里没有这行原文")
                continue
            result.mapped += 1

    patterns = [item for item in (data.get("build_outputs") or []) if isinstance(item, str)]

    def is_build_output(relative: str) -> bool:
        return any(fnmatch.fnmatch(relative, pattern) for pattern in patterns)

    for file_path in sorted(out_dir.rglob("*")):
        if not file_path.is_file():
            continue
        relative = file_path.relative_to(out_dir).as_posix()
        if relative == "map.json":
            continue
        if relative in mapped_files:
            continue
        if is_build_output(relative):
            # tsc --outDir dist 这类门禁产物：不是模板展开的，没有逐行来源，单独计数。
            result.compiled += 1
            continue
        result.problems.append(f"产物里有 {relative}，但 map.json 没有记录（来源不明）")

    if sample > 0:
        result.problems.extend(_spot_check(out_dir, mapped_files, nlz_lines, sample))
    return result


def _check_manifest(out_dir: Path, data: dict) -> list[str]:
    """manifest.json 和 map.json 必须自洽：手改其中一个都要被抓。

    map 是「逐行溯源」的事实源，manifest 是「这次构建产出了什么」的清单；
    两者都随产物落盘，所以互相能对上的前提是它们都被模板锁水印覆盖。
    """
    path = Path(out_dir) / "manifest.json"
    if not path.is_file():
        return ["产物里没有 manifest.json"]
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return [f"manifest.json 读不了或不是合法 JSON（{error}）"]
    problems: list[str] = []
    listed = manifest.get("files")
    if not isinstance(listed, list):
        return ["manifest.json 缺少 files 列表"]
    recorded = set(data.get("files") or {})
    if set(listed) != recorded:
        problems.append(
            "manifest.json 的文件清单和 map.json 不一致（多："
            + ", ".join(sorted(set(listed) - recorded) or ["无"])
            + "；少："
            + ", ".join(sorted(recorded - set(listed)) or ["无"])
            + "）"
        )
    map_outputs = sorted(item for item in (data.get("build_outputs") or []) if isinstance(item, str))
    manifest_outputs = sorted(item for item in (manifest.get("build_outputs") or []) if isinstance(item, str))
    if map_outputs != manifest_outputs:
        problems.append("map.json 的 build_outputs 和 manifest.json 不一致（手改过？）")
    return problems


def _spot_check(out_dir: Path, mapped_files: dict, nlz_lines: dict, sample: int) -> list[str]:
    """确定性地抽若干行，核对「文件第 N 行」确实落在记录的来源文件里。"""
    problems: list[str] = []
    candidates = []
    for relative, entry in sorted(mapped_files.items()):
        if not isinstance(entry, dict):
            continue
        recorded = entry.get("lines") or []
        if not isinstance(recorded, list):
            continue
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
        try:
            lines = file_path.read_text(encoding="utf-8").split("\n")
        except (OSError, UnicodeDecodeError):
            continue
        if index >= len(lines):
            problems.append(f"抽样越界：{relative}:{index + 1}")
            continue
        prov = mapped_files[relative]["lines"][index]
        if not isinstance(prov, dict):
            continue
        if prov.get("nlz") is not None and str(prov["nlz"]) not in nlz_lines:
            problems.append(f"抽样不命中：{relative}:{index + 1} 的来源不在 map 里")
    return problems
