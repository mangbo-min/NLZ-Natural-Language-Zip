"""片段宿主回归：多模块拆分后 `_check_<实体>` 长在 routes.py 里，不是 main.py。

背景：探针（scripts/frag_probe.py）用「渲染产物 -> 在宿主函数体里注入片段 -> 过门禁」
当执行过滤器。拆分模块时宿主从 main.py 挪到 routes.py，旧实现硬编码 main.py 的
`def _check(payload: dict)`，于是整套探针在拆分后静默失效（一跑就 RuntimeError）。
这里把「按内容找宿主」的契约钉住：宿主必须唯一、必须在 routes.py、注入只换函数体。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import frag_dataset as fd  # noqa: E402  （必须在 sys.path 补好之后）


def test_host_is_routes_after_module_split():
    status = fd.render_status(fd.HELDOUT_QUESTIONS[0])
    assert status["host"] == "src/routes.py"
    assert status["gates"] == ["compile", "test", "lint"]


def test_inject_only_replaces_check_body():
    files = fd._render(fd.HELDOUT_QUESTIONS[0])
    host = fd._check_host(files)
    assert host is not None
    relative, text = host
    injected = fd.inject_fragment(text, 'raise HTTPException(400, "自检")')
    assert 'raise HTTPException(400, "自检")' in injected
    assert injected.count("def _check_") == text.count("def _check_") == 1
    # 注入不改变外层结构：装饰器与普通函数都还在。
    assert injected.count("@router_") == text.count("@router_")
    assert "def create_" in injected


def test_two_hosts_are_rejected():
    files = {
        "src/routes.py": "def _check_a(payload: dict) -> None:\n    return None\n",
        "src/other.py": "def _check_b(payload: dict) -> None:\n    return None\n",
    }
    try:
        fd._check_host(files)
    except RuntimeError as error:
        assert "2 个片段宿主" in str(error)
    else:  # pragma: no cover - 契约被破坏时必须响
        raise AssertionError("多个宿主应当直接报错")
