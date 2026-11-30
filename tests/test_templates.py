"""模板管理：清单 / 校验 / 指纹 / 查重 / 脚手架 / 从 git 安装。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import nlz.templates as templates
from nlz.lock import write_lock

ROOT = Path(__file__).resolve().parents[1]


def _copy_templates(tmp_path: Path) -> Path:
    import shutil

    target = tmp_path / "templates"
    shutil.copytree(ROOT / "templates", target)
    return target


def test_list_stacks_reports_lock_and_fingerprint(tmp_path, monkeypatch):
    root = _copy_templates(tmp_path)
    write_lock(root, tmp_path / "templates.lock")
    monkeypatch.chdir(tmp_path)
    rows = templates.list_stacks(root)
    names = {row["stack"] for row in rows}
    assert "py/fastapi/sqlite" in names and "rust/std" in names
    assert all(row["lock_ok"] for row in rows)
    assert len({row["fingerprint"] for row in rows}) == len(rows)


def test_verify_detects_changed_template(tmp_path, monkeypatch):
    root = _copy_templates(tmp_path)
    write_lock(root, tmp_path / "templates.lock")
    monkeypatch.chdir(tmp_path)
    assert templates.verify(root)["ok"] is True

    target = root / "py-fastapi" / "main.py.tpl"
    target.write_text(target.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")
    result = templates.verify(root)
    assert result["ok"] is False
    assert any("main.py.tpl" in name for name in result["changed"])


def test_fingerprint_is_stable_and_sensitive(tmp_path):
    root = _copy_templates(tmp_path)
    first = templates._fingerprint(root / "py-fastapi")
    assert first == templates._fingerprint(root / "py-fastapi")
    target = root / "py-fastapi" / "main.py.tpl"
    target.write_text(target.read_text(encoding="utf-8") + "\n# x\n", encoding="utf-8")
    assert templates._fingerprint(root / "py-fastapi") != first


def test_dups_finds_similar_and_identical(tmp_path, monkeypatch):
    root = tmp_path / "templates"
    a = root / "stack-a"
    b = root / "stack-b"
    for directory in (a, b):
        directory.mkdir(parents=True)
        (directory / "meta.json").write_text("{}", encoding="utf-8")
        (directory / "same.tpl").write_text("line one\nline two\n", encoding="utf-8")
    (a / "main.tpl").write_text("\n".join(f"shared {i}" for i in range(10)) + "\n", encoding="utf-8")
    (b / "main.tpl").write_text("\n".join(f"shared {i}" for i in range(10)) + "\nother\n", encoding="utf-8")
    monkeypatch.setattr(templates, "STACKS", {"x/a": "stack-a", "x/b": "stack-b"})
    result = templates.dups(root, threshold=0.5)
    assert result["pairs"], "相似模板应被查重发现"
    assert result["pairs"][0]["jaccard"] > 0.5
    assert result["duplicate_files"], "完全相同的文件应被列出"


def test_new_scaffold_writes_buildable_skeleton(tmp_path):
    target = tmp_path / "templates" / "x-plain"
    paths = templates.new(str(target), "x/plain", "demo", root=tmp_path)
    assert (target / "meta.json").is_file()
    meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    assert meta["outputs"][0]["to"] == "src/main.txt"
    assert set(meta) >= {"stack", "outputs", "gates", "slots"}
    for path in paths:
        assert path.exists()
    assert (tmp_path / "examples" / "demo.nlz").is_file()
    assert (tmp_path / "scripts" / "accept_demo.sh").is_file()


def test_install_from_local_git(tmp_path):
    repo = tmp_path / "repo"
    stack = repo / "templates" / "x-remote"
    stack.mkdir(parents=True)
    (stack / "meta.json").write_text('{"outputs": []}', encoding="utf-8")
    (stack / "main.tpl").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "templates"], cwd=repo, check=True)

    dest = tmp_path / "target-templates"
    copied = templates.install(str(repo), dest=str(dest), only="x-remote")
    assert copied == ["x-remote"]
    assert (dest / "x-remote" / "meta.json").is_file()
    assert (dest / "x-remote" / "main.tpl").read_text(encoding="utf-8") == "hello\n"

    with pytest.raises(Exception):
        templates.install(str(repo), dest=str(dest), only="x-remote")
