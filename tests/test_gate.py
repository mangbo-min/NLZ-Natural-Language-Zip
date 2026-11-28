"""门禁命令解析：Windows 的 .cmd 垫片由引擎处理，模板只写可移植命令名。"""

import sys

from nlz.gate import _materialize


def test_python_maps_to_current_interpreter():
    argv = _materialize(["python", "-m", "compileall", "-q", "."])
    assert argv[0] == sys.executable


def test_python3_also_maps():
    assert _materialize(["python3", "-c", "print(1)"])[0] == sys.executable


def test_pytest_maps_to_module_invocation():
    argv = _materialize(["pytest", "-q", "tests"])
    assert argv[:3] == [sys.executable, "-m", "pytest"]
    assert argv[3:] == ["-q", "tests"]


def test_unknown_command_is_left_alone():
    argv = _materialize(["definitely-not-a-command", "x"])
    assert argv == ["definitely-not-a-command", "x"]


def test_tsc_still_points_at_a_tsc():
    argv = _materialize(["tsc", "--version"])
    assert "tsc" in argv[0].lower()
