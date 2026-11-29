"""交接样例（examples/handoff）：说明书 → 决策 → 真 build → map.json 可追溯。

三条约束一次验证：
1. 三个 `<名>.nlz` 都能通过门禁（build 返回即代表 compile/pytest/ruff 全过）；
2. 产物文件真的在（不是空壳目录）；
3. map.json 能被 explain 用来回答「这行代码从说明书哪一行来」。
"""

import json
from pathlib import Path

import pytest

from nlz.lock import write_lock
from nlz.mapfile import explain
from nlz.parse import parse
from nlz.slots import load_decisions
from nlz.write import build

ROOT = Path(__file__).resolve().parents[1]
HANDOFF = ROOT / "examples" / "handoff"

# 每个样例的意图：ledger 用字母委托路由，books 全部写死，readings 用字母委托错误语言。
CASES = {
    "ledger": {"路由": "/items", "错误语言": "zh"},
    "books": {"路由": "/items", "错误语言": "en"},
    "readings": {"路由": "/items", "错误语言": "en"},
}

PRODUCTS = (
    "src/main.py",
    "src/models.py",
    "src/routes.py",
    "src/db.py",
    "src/__init__.py",
    "tests/test_api.py",
    "pyproject.toml",
)


@pytest.mark.parametrize("name", sorted(CASES))
def test_handoff_example_builds(name, templates_root, tmp_path):
    source = HANDOFF / name / f"{name}.nlz"
    decisions_path = HANDOFF / name / f"{name}.decisions.json"
    spec = parse(source.read_text(encoding="utf-8"), str(source))
    decisions = load_decisions(decisions_path)

    # build 只从 cwd 找锁：在临时目录写一份锁，仓库根的 templates.lock 不参与。
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(spec, "out", tmp_path, templates_root=templates_root, decisions=decisions)

    assert target == tmp_path / "out"
    for relative in PRODUCTS + ("manifest.json", "map.json"):
        assert (target / relative).is_file(), f"缺少产物 {relative}"

    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["package"] == name
    assert manifest["stack"] == "py/fastapi/sqlite"

    # 决策真的落进了产物：map.json 记下实际生效的槽位值。
    map_data = json.loads((target / "map.json").read_text(encoding="utf-8"))
    for slot, value in CASES[name].items():
        assert map_data["slots"][slot] == value

    routes_py = (target / "src" / "routes.py").read_text(encoding="utf-8")
    assert f'post("{CASES[name]["路由"]}"' in routes_py

    # 源映射可用：第 1 行来自说明书里的「包」语句（样例第 2 行）。
    explanation = explain(target, str(target / "src" / "main.py"), 1)
    assert explanation.nlz is not None
    assert explanation.nlz_text.strip().startswith("包 ")
    assert explanation.tpl == "main.py.tpl"
