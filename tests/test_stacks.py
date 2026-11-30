"""多栈接入回归：每个栈的示例说明书都要真构建（含门禁）+ 100% 可追溯。

这些模板由子代理并行产出；这个测试只钉三件事：
1. 示例说明书在本机工具链下能过门禁（构建返回即代表 gates 全过）；
2. 产物逐行可追溯到说明书（audit 100%）；
3. 工具链缺失时 skip（不把环境缺失伪装成模板失败），而不是 fail。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from nlz.audit import audit
from nlz.lock import write_lock
from nlz.parse import parse
from nlz.write import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"

# 第二批栈的工具链不在系统 PATH 里，装在 D:/tools（缺了就 skip，不误报）
for _directory in (
    Path("D:/tools/go1.27.4/bin"),
    Path("D:/tools/jdk-21.0.13.1+2/bin"),
    Path("D:/tools/mingw64/bin"),
    Path("D:/tools/dotnet"),
):
    if _directory.is_dir():
        os.environ["PATH"] = str(_directory) + os.pathsep + os.environ.get("PATH", "")

# (示例说明书, 期望的产物文件, 需要的工具；None = 用系统已有工具链)
CASES = [
    ("flask.nlz", "app/routes.py", None),
    ("flask-multi.nlz", "app/models.py", None),
    ("node.nlz", "src/routes.mjs", None),
    ("node-multi.nlz", "src/routes.mjs", None),
    ("tsnode.nlz", "src/routes.ts", None),
    ("tsnode-multi.nlz", "src/types.ts", None),
    ("rust.nlz", "src/routes.rs", "cargo"),
    ("rust-multi.nlz", "src/routes.rs", "cargo"),
    ("go.nlz", "routes.go", "go"),
    ("java.nlz", "src/nlz/Routes.java", "javac"),
    ("dotnet.nlz", "Routes.cs", "dotnet"),
    ("c.nlz", "src/routes.c", "gcc"),
    ("cpp.nlz", "src/routes.cpp", "g++"),
    ("cdll.nlz", "src/dll.c", "gcc"),
    ("cppdll.nlz", "src/dll.cpp", "g++"),
    ("dotnetlib.nlz", "Routes.cs", "dotnet"),
]


@pytest.fixture()
def locked(tmp_path, templates_root):
    write_lock(templates_root, tmp_path / "templates.lock")
    return tmp_path


@pytest.mark.parametrize("example,product,tool", CASES)
def test_example_builds_and_audits(example, product, tool, locked, templates_root):
    if tool and shutil.which(tool) is None:
        pytest.skip(f"本机没有 {tool}，跳过 {example}")
    spec_path = EXAMPLES / example
    spec = parse(spec_path.read_text(encoding="utf-8"), f"examples/{example}")
    target = build(spec, "out", locked, templates_root=templates_root)

    assert (target / product).is_file(), f"{example} 没产出 {product}"
    result = audit(target)
    assert result.ok, result.problems
    assert result.coverage == 1.0, f"{example} 溯源 {result.coverage:.1%}"


def test_node_example_tests_are_generated(locked, templates_root):
    """测试条数要和说明书里的「测试」语句一致：模板不能少生成用例。"""
    spec_path = EXAMPLES / "node.nlz"
    spec = parse(spec_path.read_text(encoding="utf-8"), "examples/node.nlz")
    target = build(spec, "out", locked, templates_root=templates_root)
    text = (target / "tests" / "api.test.mjs").read_text(encoding="utf-8")
    assert text.count("test(") >= len(spec.tests)


def test_rust_compiles_offline(locked, templates_root):
    """rust 栈的门禁是 cargo test --offline：产物必须真的能编译、能跑用例。"""
    if shutil.which("cargo") is None:
        pytest.skip("本机没有 cargo")
    spec_path = EXAMPLES / "rust.nlz"
    spec = parse(spec_path.read_text(encoding="utf-8"), "examples/rust.nlz")
    target = build(spec, "out", locked, templates_root=templates_root)
    manifest = json.loads((target / "map.json").read_text(encoding="utf-8"))
    assert "Cargo.toml" in manifest["files"]
    assert not (target / "target").exists(), "cargo clean 门禁必须把 target/ 清掉"


PUT_SPEC = """包 put
栈 {stack}
实体 任务: id:int, title:str, done:bool=false
路由 任务 = /todos
测试 POST /todos 带 title="a" 期望 201
测试 PUT /todos/999 带 title="c" 期望 404
测试 PUT /todos/1 带 done=true 期望 422
"""


@pytest.mark.parametrize("stack,tool", [("py/fastapi/sqlite", None), ("py/flask/sqlite", None), ("ts/node", "tsc")])
def test_put_is_supported_everywhere(stack, tool, locked, templates_root):
    """PUT 是说明书语法里的合法方法；这三个栈以前只实现 PATCH，PUT 会 405。"""
    if tool and shutil.which(tool) is None:
        pytest.skip(f"本机没有 {tool}")
    spec = parse(PUT_SPEC.format(stack=stack), "put.nlz")
    target = build(spec, "out", locked, templates_root=templates_root)
    assert (target / "manifest.json").is_file()
    assert audit(target).ok
