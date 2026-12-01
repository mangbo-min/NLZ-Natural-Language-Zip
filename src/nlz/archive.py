"""`nlz-archive`：把「说明书 + 决策 + 模板锁」打成一个可重建的包（程序 zip）。

这不是通用压缩：它不存程序，只存**重建程序所需的最小输入**，靠模板（codec）还原。
所以包能不能解开，取决于模板版本对不对得上——`templates.lock` 就是 codec 版本号。

包格式（zip，deflate）：

    archive.json        清单：format/version/stack/哈希/outputs/统计
    spec.nlz            说明书原文（逐字节）
    decisions.json      决策（可选，逐字节）
    templates.lock      模板锁（codec 版本 + 每个模板文件哈希）
    templates/...       可选：把模板一起塞进来（自包含包）

三种操作：

    nlz-archive pack spec.nlz --decisions decisions.json -o pkg.nlzpkg
    nlz-archive unpack pkg.nlzpkg -o out
    nlz-archive verify pkg.nlzpkg

`pack` 默认会先真构建一次，把产物每个文件的 sha256 记进清单；`unpack` 重建后逐文件比对，
不一致就报错——「解压出来必须和压缩时一模一样」。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from . import __version__
from .errors import NlzError, ParseError
from .lock import LOCK_NAME, verify as verify_lock, load as load_lock
from .parse import parse
from .paths import templates_root
from .slots import load_decisions
from .write import build

FORMAT = "nlz-archive"
VERSION = 1
SPEC = "spec.nlz"
DECISIONS = "decisions.json"
MANIFEST = "archive.json"
TEMPLATES = "templates/"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes(path: Path, what: str) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise NlzError("E_READ", f"读不到{what}：{path}") from None
    except OSError as error:
        raise NlzError("E_READ", f"读不了{what}：{path}（{error}）") from None


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name:
        return False
    return all(part not in ("..", "") for part in name.split("/"))


def _product_files(directory: Path) -> list[Path]:
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and ".pytest_cache" not in path.parts
        and path.suffix != ".db"
    )


def pack(
    spec_path: Path,
    out_path: Path,
    decisions_path: Path | None = None,
    templates: Path | None = None,
    embed_templates: bool = False,
    do_build: bool = True,
) -> dict:
    root = (templates or templates_root()).resolve()
    spec_bytes = _read_bytes(spec_path, "说明书")
    spec = parse(spec_bytes.decode("utf-8-sig"), str(spec_path))

    cwd = Path.cwd()
    lock_path = cwd / LOCK_NAME
    lock_bytes = _read_bytes(lock_path, "模板锁")
    lock = load_lock(lock_path)
    verify_lock(Path(root) / _stack_dir(root, spec.stack), root, lock)

    decisions_bytes = None
    decisions = None
    if decisions_path is not None:
        decisions_bytes = _read_bytes(decisions_path, "决策文件")
        decisions = load_decisions(decisions_path)

    manifest: dict = {
        "format": FORMAT,
        "version": VERSION,
        "created_by": f"nlz {__version__}",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "package": spec.package,
        "stack": spec.stack,
        "spec_source": str(spec_path),
        "spec": SPEC,
        "decisions": DECISIONS if decisions_bytes is not None else None,
        "lock": LOCK_NAME,
        "spec_sha256": _sha256(spec_bytes),
        "decisions_sha256": _sha256(decisions_bytes) if decisions_bytes is not None else None,
        "lock_sha256": _sha256(lock_bytes),
        "template_embedded": bool(embed_templates),
        "outputs": [],
        "spec_lines": spec_bytes.count(b"\n"),
    }

    tmpdir = Path(tempfile.mkdtemp(prefix=".nlz-pack-", dir=str(cwd)))
    try:
        if do_build:
            work = tmpdir / "work"
            work.mkdir()
            (work / LOCK_NAME).write_bytes(lock_bytes)
            (work / SPEC).write_bytes(spec_bytes)
            if decisions_bytes is not None:
                (work / DECISIONS).write_bytes(decisions_bytes)
            built = build(spec, "out", work, templates_root=root, decisions=decisions)
            files = _product_files(built)
            manifest["outputs"] = [
                {"path": p.relative_to(built).as_posix(), "sha256": _sha256(p.read_bytes())}
                for p in files
            ]
            manifest["product_files"] = len(files)
            manifest["product_lines"] = sum(len(p.read_bytes().splitlines()) for p in files)
            manifest["product_bytes"] = sum(p.stat().st_size for p in files)
            # 「代码」口径：不含 map.json / manifest.json 这类元数据（它们随产物生成，不是程序本身）
            code = [p for p in files if p.name not in ("map.json", "manifest.json")]
            manifest["code_files"] = len(code)
            manifest["code_lines"] = sum(len(p.read_bytes().splitlines()) for p in code)
            manifest["code_bytes"] = sum(p.stat().st_size for p in code)
            manifest["spec_bytes"] = len(spec_bytes)
            manifest["decisions_bytes"] = len(decisions_bytes) if decisions_bytes else 0
            manifest["core_bytes"] = len(spec_bytes) + (len(decisions_bytes) if decisions_bytes else 0)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = out_path.with_suffix(out_path.suffix + ".tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(SPEC, spec_bytes)
        if decisions_bytes is not None:
            zf.writestr(DECISIONS, decisions_bytes)
        zf.writestr(LOCK_NAME, lock_bytes)
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        if embed_templates:
            for path in sorted(root.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                zf.write(path, TEMPLATES + path.relative_to(root).as_posix())
    tmp_zip.replace(out_path)
    manifest["archive_bytes"] = out_path.stat().st_size
    if manifest.get("product_bytes"):
        manifest["ratio"] = round(manifest["product_bytes"] / manifest["archive_bytes"], 1)
    if manifest.get("code_bytes") and manifest.get("archive_bytes"):
        manifest["code_ratio"] = round(manifest["code_bytes"] / manifest["archive_bytes"], 1)
    if manifest.get("code_bytes") and manifest.get("core_bytes"):
        manifest["core_ratio"] = round(manifest["code_bytes"] / manifest["core_bytes"], 1)
    return manifest


def _stack_dir(root: Path, stack: str) -> str:
    from .expand import STACKS

    name = STACKS.get(stack)
    if name is None:
        raise NlzError("E_SLOT", f"不认识的栈 {stack!r}（已知：{', '.join(STACKS)}）")
    return name


def _load_archive(package: Path) -> tuple[dict, dict[str, bytes]]:
    try:
        with zipfile.ZipFile(package) as zf:
            names = zf.namelist()
            for name in names:
                if not _safe_member(name):
                    raise NlzError("E_READ", f"归档里有不安全的路径：{name!r}")
            try:
                manifest = json.loads(zf.read(MANIFEST).decode("utf-8"))
            except KeyError:
                raise NlzError("E_READ", f"不是 nlz 归档（缺少 {MANIFEST}）：{package}") from None
            if manifest.get("format") != FORMAT:
                raise NlzError("E_READ", f"归档格式不认识：{manifest.get('format')!r}")
            if manifest.get("version") != VERSION:
                raise NlzError("E_READ", f"归档版本不支持：{manifest.get('version')!r}")
            members = {name: zf.read(name) for name in names}
    except FileNotFoundError:
        raise NlzError("E_READ", f"读不到归档：{package}") from None
    except zipfile.BadZipFile:
        raise NlzError("E_READ", f"不是合法的 zip 归档：{package}") from None
    for key, member in (("spec_sha256", SPEC), ("lock_sha256", LOCK_NAME)):
        if _sha256(members[member]) != manifest.get(key):
            raise NlzError("E_READ", f"归档损坏：{member} 的 sha256 与清单不符")
    if manifest.get("decisions"):
        if _sha256(members[DECISIONS]) != manifest.get("decisions_sha256"):
            raise NlzError("E_READ", "归档损坏：decisions.json 的 sha256 与清单不符")
    return manifest, members


def _prepare_work(members: dict[str, bytes], manifest: dict, templates: Path | None) -> tuple[Path, Path, dict | None]:
    work = Path(tempfile.mkdtemp(prefix=".nlz-unpack-", dir=str(Path.cwd())))
    (work / SPEC).write_bytes(members[SPEC])
    (work / LOCK_NAME).write_bytes(members[LOCK_NAME])
    decisions = None
    if manifest.get("decisions"):
        (work / DECISIONS).write_bytes(members[DECISIONS])
        decisions = load_decisions(work / DECISIONS)
    if manifest.get("template_embedded"):
        root = work / "templates"
        root.mkdir()
        for name, data in members.items():
            if not name.startswith(TEMPLATES):
                continue
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        lock = load_lock(work / LOCK_NAME)
        verify_lock(Path(root) / _stack_dir(root, manifest["stack"]), root, lock)
    else:
        root = (templates or templates_root()).resolve()
        lock = load_lock(work / LOCK_NAME)
        verify_lock(Path(root) / _stack_dir(root, manifest["stack"]), root, lock)
    return work, root, decisions


def unpack(package: Path, out_dir: Path, templates: Path | None = None) -> dict:
    manifest, members = _load_archive(package)
    cwd = Path.cwd().resolve()
    out_dir = out_dir.resolve()
    if out_dir.exists():
        raise NlzError("E_WRITE", f"输出目录已存在，先删掉或换一个：{out_dir}")
    if out_dir != cwd and cwd not in out_dir.parents:
        raise NlzError("E_WRITE", f"-o 必须在当前目录下：{out_dir}")

    work, root, decisions = _prepare_work(members, manifest, templates)
    try:
        spec = parse(
            (work / SPEC).read_text(encoding="utf-8"),
            manifest.get("spec_source") or str(package),
        )
        staged = build(spec, "out", work, templates_root=root, decisions=decisions)
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(out_dir))
        built = out_dir
        files = _product_files(built)
        actual = {p.relative_to(built).as_posix(): _sha256(p.read_bytes()) for p in files}
        expected = {item["path"]: item["sha256"] for item in manifest.get("outputs") or []}
        if expected:
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            changed = sorted(name for name in set(expected) & set(actual) if expected[name] != actual[name])
            if missing or extra or changed:
                raise NlzError(
                    "E_MAP",
                    "解压结果与归档清单不一致（模板版本变了？）："
                    f"缺少 {missing or '无'}；多出 {extra or '无'}；内容不同 {changed or '无'}",
                )
        return {
            "manifest": manifest,
            "out": built,
            "files": len(files),
            "lines": sum(len(p.read_bytes().splitlines()) for p in files),
            "bytes": sum(p.stat().st_size for p in files),
            "byte_identical": bool(expected) and not (set(expected) ^ set(actual)),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def info(package: Path) -> dict:
    manifest, _ = _load_archive(package)
    manifest["archive_bytes"] = package.stat().st_size
    return manifest


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="nlz-archive", description="把程序「压缩」成说明书（可重建包）")
    sub = parser.add_subparsers(dest="command", required=True)

    packer = sub.add_parser("pack", help="说明书 + 决策 + 模板锁 → .nlzpkg")
    packer.add_argument("spec")
    packer.add_argument("--decisions", default=None)
    packer.add_argument("-o", "--out", required=True)
    packer.add_argument("--templates-root", default=None)
    packer.add_argument("--embed-templates", action="store_true", help="把模板一起放进包（自包含，但更大）")
    packer.add_argument("--no-build", action="store_true", help="只打包，不先构建（不记录产物哈希）")

    opener = sub.add_parser("unpack", help=".nlzpkg → 重建工程")
    opener.add_argument("package")
    opener.add_argument("-o", "--out", required=True)
    opener.add_argument("--templates-root", default=None)

    checker = sub.add_parser("verify", help="解包重建并比对产物哈希（不落盘到指定目录）")
    checker.add_argument("package")
    checker.add_argument("--templates-root", default=None)

    shower = sub.add_parser("info", help="查看归档清单")
    shower.add_argument("package")

    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            manifest = pack(
                Path(args.spec),
                Path(args.out),
                Path(args.decisions) if args.decisions else None,
                Path(args.templates_root) if args.templates_root else None,
                embed_templates=args.embed_templates,
                do_build=not args.no_build,
            )
            print(
                f"ok: 已写入 {args.out}（{manifest['archive_bytes']} 字节，"
                f"模板{'已内嵌' if manifest['template_embedded'] else '不内嵌'}）"
            )
            if manifest.get("product_bytes"):
                print(
                    f"  解压后 {manifest['product_files']} 个文件 / {manifest['product_lines']} 行 / "
                    f"{manifest['product_bytes']} 字节（其中代码 {manifest['code_bytes']} 字节）"
                )
                print(
                    f"  包 {manifest['archive_bytes']} 字节：产物/包 {manifest['ratio']}×；"
                    f"代码/包 {manifest['code_ratio']}×；"
                    f"说明书+决策 {manifest['core_bytes']} 字节，代码/核心 {manifest['core_ratio']}×"
                )
            return 0
        if args.command == "unpack":
            result = unpack(
                Path(args.package),
                Path(args.out),
                Path(args.templates_root) if args.templates_root else None,
            )
            print(
                f"ok: 已重建 {args.out}（{result['files']} 个文件 / {result['lines']} 行 / "
                f"{result['bytes']} 字节）"
            )
            print(f"  byte-identical: {'是' if result['byte_identical'] else '未记录产物哈希（--no-build）'}")
            return 0
        if args.command == "verify":
            tmp = Path(tempfile.mkdtemp(prefix=".nlz-verify-", dir=str(Path.cwd())))
            try:
                result = unpack(
                    Path(args.package),
                    tmp / "out",
                    Path(args.templates_root) if args.templates_root else None,
                )
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            print(
                f"ok: {args.package} 可重建（{result['files']} 个文件 / {result['lines']} 行）；"
                f"byte-identical: {'是' if result['byte_identical'] else '未记录产物哈希'}"
            )
            return 0
        manifest = info(Path(args.package))
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0
    except (NlzError, ParseError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
