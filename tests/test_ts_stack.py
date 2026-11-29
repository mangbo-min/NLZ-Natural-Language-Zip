"""第二栈 ts/canvas：模板 + 门禁要解出真能玩的俄罗斯方块，且两次展开逐字节一致。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from nlz.lock import write_lock
from nlz.parse import parse
from nlz.write import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "tetris.nlz"


def _spec():
    return parse(EXAMPLE.read_text(encoding="utf-8"), "examples/tetris.nlz")


def _locked(tmp_path, templates_root):
    write_lock(templates_root, tmp_path / "templates.lock")
    return tmp_path


def test_build_ts_stack_produces_runnable_tetris(tmp_path, templates_root):
    root = _locked(tmp_path, templates_root)
    target = build(_spec(), "out", root, templates_root=templates_root)

    assert (target / "src" / "tetris.ts").is_file()
    assert (target / "dist" / "tetris.js").is_file(), "build 门禁必须真的编译出 dist/tetris.js"
    assert (target / "tests" / "tetris.test.mjs").is_file()
    assert (target / "index.html").is_file()
    assert (target / "map.json").is_file()
    assert "./dist/tetris.js" in (target / "index.html").read_text(encoding="utf-8")

    completed = subprocess.run(
        ["node", "--test", "tests/tetris.test.mjs"],
        cwd=target,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_two_ts_builds_are_byte_identical(tmp_path, templates_root):
    root = _locked(tmp_path, templates_root)
    first = build(_spec(), "a", root, templates_root=templates_root)
    second = build(_spec(), "b", root, templates_root=templates_root)

    for path in sorted(first.rglob("*")):
        if path.is_dir():
            continue
        other = second / path.relative_to(first)
        assert other.is_file(), f"第二次展开缺少 {path.relative_to(first).as_posix()}"
        assert path.read_bytes() == other.read_bytes(), path.relative_to(first).as_posix()


def test_slot_value_reaches_generated_code_and_map(tmp_path, templates_root):
    root = _locked(tmp_path, templates_root)
    spec = parse("包 tetris\n栈 ts/canvas\n槽 board.w = 12\n", "inline.nlz")
    target = build(spec, "out", root, templates_root=templates_root)

    source = (target / "src" / "tetris.ts").read_text(encoding="utf-8")
    assert "export const BOARD_W = 12;" in source
    line_number = source.splitlines().index("export const BOARD_W = 12;") + 1

    map_data = json.loads((target / "map.json").read_text(encoding="utf-8"))
    assert map_data["template"] == "ts-canvas"
    entries = map_data["files"]["src/tetris.ts"]["lines"]
    traced = [entry for entry in entries if entry["slot"] == {"board.w": "12"}]
    assert traced, "map.json 里 board.w 的行必须带槽位决策来源"
    assert any(entry["n"] == line_number for entry in traced), "board.w 决策要指向真正生成的那一行"
    assert all(entry["nlz"] == 3 for entry in traced if entry["n"] == line_number)


def test_audit_accepts_compiler_artifact_but_not_unknown_files(tmp_path, templates_root):
    """dist/tetris.js 是 tsc 门禁生成的，没有逐行来源——audit 要认它，但不能放过别的野文件。"""
    import pytest

    from nlz.audit import audit
    from nlz.errors import NlzError
    from nlz.mapfile import explain

    root = _locked(tmp_path, templates_root)
    target = build(_spec(), "out", root, templates_root=templates_root)

    result = audit(target)
    assert result.ok, result.problems
    assert result.coverage == 1.0
    assert result.compiled == 1, "dist/tetris.js 应被记成编译器产物"

    (target / "handwritten.txt").write_text("x = 1\n", encoding="utf-8")
    dirty = audit(target)
    assert not dirty.ok
    assert any("handwritten.txt" in problem for problem in dirty.problems)

    with pytest.raises(NlzError) as caught:
        explain(target, str(target / "dist" / "tetris.js"), 1)
    assert "编译产物" in str(caught.value)
