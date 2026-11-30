"""打包相关：模板根解析（开发态 / 安装态 / 环境变量）。"""

from __future__ import annotations

from pathlib import Path

from nlz.paths import templates_root

ROOT = Path(__file__).resolve().parents[1]


def test_dev_templates_root_is_repo_templates(monkeypatch):
    monkeypatch.delenv("NLZ_TEMPLATES", raising=False)
    assert templates_root() == (ROOT / "templates").resolve()


def test_env_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("NLZ_TEMPLATES", str(tmp_path))
    assert templates_root() == tmp_path.resolve()


def test_packaged_layout_is_preferred_when_present(tmp_path, monkeypatch):
    """安装态：<site-packages>/nlz/_templates/templates 存在时优先用它。"""
    monkeypatch.delenv("NLZ_TEMPLATES", raising=False)
    import nlz.paths as paths_module

    fake_package = tmp_path / "nlz"
    fake_templates = fake_package / "_templates" / "templates"
    fake_templates.mkdir(parents=True)
    monkeypatch.setattr(paths_module, "__file__", str(fake_package / "paths.py"))
    assert paths_module.templates_root() == fake_templates
