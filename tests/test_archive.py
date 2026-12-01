"""程序 zip（nlz-archive）：打包 → 解包重建 → 逐字节比对。"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from nlz.archive import DECISIONS, MANIFEST, SPEC, info, pack, unpack
from nlz.lock import write_lock

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture()
def workdir(tmp_path, templates_root, monkeypatch):
    """在临时目录里准备：templates.lock + 说明书 + 决策。"""
    write_lock(templates_root, tmp_path / "templates.lock")
    (tmp_path / "todo.nlz").write_bytes((EXAMPLES / "todo.nlz").read_bytes())
    (tmp_path / "decisions.json").write_bytes((EXAMPLES / "decisions.json").read_bytes())
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_pack_unpack_roundtrip_is_byte_identical(workdir, templates_root):
    manifest = pack(
        workdir / "todo.nlz",
        workdir / "todo.nlzpkg",
        workdir / "decisions.json",
        templates_root,
    )
    assert manifest["outputs"], "pack 默认要记录产物哈希"
    assert manifest["archive_bytes"] > 0

    result = unpack(workdir / "todo.nlzpkg", workdir / "out", templates_root)
    assert result["byte_identical"] is True
    assert (workdir / "out" / "src" / "routes.py").is_file()

    # 归档里要能读出说明书 / 决策 / 锁 / 清单
    with zipfile.ZipFile(workdir / "todo.nlzpkg") as zf:
        names = set(zf.namelist())
    assert {SPEC, DECISIONS, "templates.lock", MANIFEST} <= names
    assert info(workdir / "todo.nlzpkg")["stack"] == "py/fastapi/sqlite"


def test_archive_detects_tampering(workdir, templates_root):
    pack(workdir / "todo.nlz", workdir / "todo.nlzpkg", workdir / "decisions.json", templates_root)
    tampered = workdir / "tampered.nlzpkg"
    with zipfile.ZipFile(workdir / "todo.nlzpkg") as zin, zipfile.ZipFile(
        tampered, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == SPEC:
                data = data.replace(b"/tasks", b"/taskss")
            zout.writestr(item, data)

    from nlz.errors import NlzError

    with pytest.raises(NlzError) as caught:
        unpack(tampered, workdir / "out", templates_root)
    assert "sha256" in str(caught.value)


def test_embedded_templates_make_archive_self_contained(workdir, templates_root, tmp_path):
    pack(
        workdir / "todo.nlz",
        workdir / "embed.nlzpkg",
        workdir / "decisions.json",
        templates_root,
        embed_templates=True,
    )
    empty = tmp_path / "empty-templates"
    empty.mkdir()
    result = unpack(workdir / "embed.nlzpkg", workdir / "out", empty)
    assert result["byte_identical"] is True
    assert result["manifest"]["template_embedded"] is True


def test_pack_rejects_non_nlz_input(workdir, templates_root, capsys):
    """把任意文件当说明书必须干净报错（不能 traceback）。"""
    (workdir / "not-nlz.json").write_text('{"a": 1}\n', encoding="utf-8")
    from nlz.archive import main as archive_main

    code = archive_main(["pack", "not-nlz.json", "-o", "x.nlzpkg"])
    assert code == 1
    captured = capsys.readouterr()
    assert "未知语句" in captured.err


def test_no_build_archive_can_be_unpacked_but_has_no_output_hashes(workdir, templates_root):
    manifest = pack(
        workdir / "todo.nlz",
        workdir / "nobuild.nlzpkg",
        workdir / "decisions.json",
        templates_root,
        do_build=False,
    )
    assert manifest["outputs"] == []
    result = unpack(workdir / "nobuild.nlzpkg", workdir / "out", templates_root)
    assert result["byte_identical"] is False
    assert (workdir / "out" / "src" / "main.py").is_file()
