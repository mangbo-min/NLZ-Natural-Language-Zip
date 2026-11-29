"""explain()：读产物里的 map.json，回答「这行代码是从说明书哪一行来的」。"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path

from .errors import NlzError


@dataclass(frozen=True)
class Explanation:
    file: str
    line: int
    tpl: str
    tpl_line: int
    nlz: int | None
    nlz_text: str
    slots: dict

    def render(self) -> str:
        head = f"{self.file}:{self.line} ← 模板 {self.tpl}:{self.tpl_line}"
        if self.nlz is None:
            head += " ← 说明书：无直接来源（模板固定行）"
        else:
            head += f" ← 说明书第 {self.nlz} 行：{self.nlz_text.strip()}"
        if self.slots:
            head += "\n    槽位：" + "，".join(f"{name}={value}" for name, value in self.slots.items())
        return head


def load_map(out_dir: Path) -> dict:
    path = Path(out_dir) / "map.json"
    if not path.is_file():
        raise NlzError("E_MAP", f"产物里没有 map.json：{path}（不是 nlz build 出的目录？）")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise NlzError("E_MAP", f"map.json 不是合法 JSON：{path}（{error}）") from None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise NlzError("E_MAP", f"map.json 结构不对：{path}")
    return data


def explain(out_dir: Path, target: str, line: int) -> Explanation:
    out = Path(out_dir).resolve()
    path = Path(target).resolve()
    if path != out and out not in path.parents:
        raise NlzError("E_MAP", f"{target} 不在产物目录里：{out}")
    key = path.relative_to(out).as_posix()
    data = load_map(out)
    entry = data["files"].get(key)
    if entry is None:
        patterns = [item for item in (data.get("build_outputs") or []) if isinstance(item, str)]
        if any(fnmatch.fnmatch(key, pattern) for pattern in patterns):
            raise NlzError(
                "E_MAP",
                f"{key} 是门禁生成的编译产物（{', '.join(patterns)}），没有逐行来源；"
                "溯源只覆盖模板展开出来的文件",
            )
        raise NlzError("E_MAP", f"map.json 里没有 {key}（产物里也没有这行来源）")
    lines = entry.get("lines") or []
    if line < 1 or line > len(lines):
        raise NlzError("E_MAP", f"{key} 只有 {len(lines)} 行，问的是第 {line} 行")
    prov = lines[line - 1]
    nlz = prov.get("nlz")
    nlz_text = ""
    if nlz is not None:
        nlz_text = (data.get("nlz_lines") or {}).get(str(nlz), "")
    return Explanation(
        file=key,
        line=line,
        tpl=str(prov.get("tpl", "")),
        tpl_line=int(prov.get("tpl_line") or 0),
        nlz=nlz,
        nlz_text=nlz_text,
        slots=prov.get("slot") or {},
    )
