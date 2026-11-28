"""templates.lock：没有它，「确定性」只在当前这版模板里成立。"""

import shutil

import pytest

from nlz.errors import NlzError
from nlz.lock import compute, load, verify, write_lock


@pytest.fixture()
def locked(tmp_path, templates_root):
    target = tmp_path / "templates.lock"
    data = write_lock(templates_root, target)
    return templates_root, target, data


def test_lock_lists_every_template_file(locked):
    root, _, data = locked
    assert "py-fastapi/main.py.tpl" in data["templates"]
    assert "py-fastapi/meta.json" in data["templates"]
    assert all(value.startswith("sha256:") for value in data["templates"].values())


def test_lock_is_stable_across_runs(locked, tmp_path, templates_root):
    root, target, _ = locked
    second = tmp_path / "again.lock"
    write_lock(templates_root, second)
    assert target.read_bytes() == second.read_bytes()


def test_verify_passes_on_clean_tree(locked):
    root, target, _ = locked
    verify(root / "py-fastapi", root, load(target))


def test_verify_fails_when_template_changes(locked, tmp_path):
    root, target, _ = locked
    copy = tmp_path / "templates"
    shutil.copytree(root, copy)
    with (copy / "py-fastapi" / "main.py.tpl").open("a", encoding="utf-8") as handle:
        handle.write("# tampered\n")
    with pytest.raises(NlzError) as caught:
        verify(copy / "py-fastapi", copy, load(target))
    assert caught.value.code == "E_LOCK"
    assert "main.py.tpl" in caught.value.message


def test_verify_fails_when_file_added(locked, tmp_path):
    root, target, _ = locked
    copy = tmp_path / "templates"
    shutil.copytree(root, copy)
    (copy / "py-fastapi" / "extra.tpl").write_text("x\n", encoding="utf-8")
    with pytest.raises(NlzError) as caught:
        verify(copy / "py-fastapi", copy, load(target))
    assert "extra.tpl" in caught.value.message


def test_missing_lock_is_error(tmp_path):
    with pytest.raises(NlzError) as caught:
        load(tmp_path / "nope.lock")
    assert caught.value.code == "E_LOCK"


def test_compute_is_sorted(templates_root):
    data = compute(templates_root)
    keys = list(data["templates"])
    assert keys == sorted(keys)
