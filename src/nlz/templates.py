"""`nlz templates`：模板（codec）的清单、脚手架、校验、指纹与查重、从 git 安装。

模板在客户端，所以这里管的是「本机这套模板」：
- `list`        装了哪些栈、每个栈多少模板文件/行、宏、锁状态、指纹；
- `new`         生成一个可构建的空栈骨架（meta.json + .tpl + 示例说明书 + 验收脚本）；
- `verify`      本机模板和 templates.lock 的差异（新增/删除/改内容）；
- `fingerprint` 每个栈的内容指纹（sha256），用于版本记录与查重；
- `dups`        跨栈重复度（5 行 shingle 的 Jaccard + 全等文件），模板多了用来发现复制粘贴；
- `install`     从 git 仓库安装模板（浅克隆 → 校验 meta.json → 拷进本机 templates/）。

查重不是「抓抄袭」，而是「发现可以抽公共片段的复制」：阈值只能提示，最终要人看 diff。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from .errors import NlzError
from .expand import STACKS, read_meta
from .lock import LOCK_NAME, compute, load as load_lock
from .paths import templates_root

SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".git"}
SHINGLE = 5
DUP_THRESHOLD = 0.3


def _template_files(stack_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in stack_dir.rglob("*")
        if path.is_file() and not any(part in SKIP_DIRS for part in path.parts)
    )


def _stack_dirs(root: Path) -> dict[str, Path]:
    result = {}
    for name, directory in STACKS.items():
        path = Path(root) / directory
        if path.is_dir():
            result[name] = path
    return result


def _fingerprint(stack_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in _template_files(stack_dir):
        digest.update(path.relative_to(stack_dir).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
        digest.update(b"\0")
    return digest.hexdigest()


def _lines(stack_dir: Path) -> int:
    total = 0
    for path in _template_files(stack_dir):
        if path.suffix in (".tpl", ".json", ".md"):
            total += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return total


def list_stacks(root: Path | None = None) -> list[dict]:
    root = Path(root or templates_root())
    lock_path = Path.cwd() / LOCK_NAME
    locked = load_lock(lock_path)["templates"] if lock_path.is_file() else None
    rows = []
    for name, stack_dir in _stack_dirs(root).items():
        files = _template_files(stack_dir)
        entry = {
            "stack": name,
            "dir": stack_dir.name,
            "files": len(files),
            "lines": _lines(stack_dir),
            "fingerprint": _fingerprint(stack_dir)[:12],
            "macro": (read_meta(stack_dir).get("macro") or {}).get("name"),
            "locked": bool(locked),
            "lock_ok": True,
        }
        if locked is not None:
            prefix = stack_dir.relative_to(root).as_posix().rstrip("/") + "/"
            for path in files:
                rel = path.relative_to(root).as_posix()
                if rel.startswith(prefix) and locked.get(rel) != "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest():
                    entry["lock_ok"] = False
        rows.append(entry)
    return rows


def verify(root: Path | None = None) -> dict:
    root = Path(root or templates_root())
    lock_path = Path.cwd() / LOCK_NAME
    if not lock_path.is_file():
        raise NlzError("E_LOCK", f"模板未锁定：{lock_path}（先跑 nlz lock）")
    locked = load_lock(lock_path)["templates"]
    actual = compute(root)["templates"]
    added = sorted(set(actual) - set(locked))
    missing = sorted(set(locked) - set(actual))
    changed = sorted(name for name in set(actual) & set(locked) if actual[name] != locked[name])
    return {"ok": not (added or missing or changed), "added": added, "missing": missing, "changed": changed}


def _shingles(text: str) -> set[str]:
    lines = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return {"\n".join(lines[index : index + SHINGLE]) for index in range(max(1, len(lines) - SHINGLE + 1))}


def dups(root: Path | None = None, threshold: float = DUP_THRESHOLD) -> dict:
    root = Path(root or templates_root())
    stacks = {}
    for name, stack_dir in _stack_dirs(root).items():
        text = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(stack_dir.rglob("*.tpl"))
            if path.is_file()
        )
        stacks[name] = {
            "shingles": _shingles(text),
            "files": {path.relative_to(stack_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in _template_files(stack_dir)},
        }
    pairs = []
    names = sorted(stacks)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            a, b = stacks[left]["shingles"], stacks[right]["shingles"]
            if not a or not b:
                continue
            score = len(a & b) / len(a | b)
            if score >= threshold:
                pairs.append({"a": left, "b": right, "jaccard": round(score, 3)})
    pairs.sort(key=lambda item: item["jaccard"], reverse=True)

    exact = defaultdict(list)
    for name in names:
        for rel, sha in stacks[name]["files"].items():
            exact[sha].append(f"{name}/{rel}")
    duplicated_files = [sorted(group) for group in exact.values() if len(group) > 1]
    return {"threshold": threshold, "shingle": SHINGLE, "pairs": pairs, "duplicate_files": duplicated_files}


def new(target: str, stack: str, name: str, gates: bool = False, root: str | None = None) -> list[Path]:
    target_dir = Path(target)
    if target_dir.exists():
        raise NlzError("E_WRITE", f"模板目录已存在：{target_dir}")
    target_dir.mkdir(parents=True)
    meta = {
        "stack": stack,
        "outputs": [{"from": "main.txt.tpl", "to": "src/main.txt"}],
        "gates": [] if not gates else [{"name": "compile", "command": ["python", "-c", "print('gate')"]}],
        "slots": {
            "路由": {
                "question": "接口路由前缀用哪个？",
                "default": "/items",
                "options": [{"letter": "A", "value": "/items", "label": "/items", "when": "默认"}],
            }
        },
        "ignores": [],
    }
    (target_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (target_dir / "main.txt.tpl").write_text(
        "# {{包}}（模板锁 {{模板锁}}）\n\n"
        "{{#entities}}\n"
        "资源：{{ident}}  路由：{{route}}  表：{{table}}\n"
        "{{/entities}}\n",
        encoding="utf-8",
        newline="\n",
    )
    (target_dir / "README.md").write_text(
        f"# {stack}\n\n"
        "由 `nlz templates new` 生成的空骨架。至少要做完：\n\n"
        "1. 在 `main.txt.tpl` 里实现完整工程（模型/存储/路由/入口/测试，按文件拆成多个 `.tpl`）；\n"
        "2. `meta.json` 的 `outputs` 逐项映射，`gates` 写成本机可离线执行的真门禁；\n"
        "3. 在 `src/nlz/expand.py` 的 `STACKS` 里登记栈名；\n"
        "4. 写 `examples/{name}.nlz` 与 `scripts/accept_{name}.sh`，过验收线；\n"
        "5. `nlz lock` 后用 `nlz templates verify` 确认；\n"
        "6. 细节见 `docs/TEMPLATE-AUTHORING.md` 与 `docs/TEMPLATE-SPEC.md`。\n",
        encoding="utf-8",
        newline="\n",
    )
    spec = (
        f"# 由 nlz templates new 生成的最小说明书\n"
        f"包 {name}\n"
        f"栈 {stack}\n"
        f"实体 条目: id:int, title:str\n"
        f"路由 条目 = /items\n"
        f"槽 错误语言 = zh\n"
    )
    repo = Path(root or ".")
    spec_path = repo / "examples" / f"{name}.nlz"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(spec, encoding="utf-8", newline="\n")
    accept = repo / "scripts" / f"accept_{name}.sh"
    accept.parent.mkdir(parents=True, exist_ok=True)
    accept.write_text(
        "#!/usr/bin/env bash\n"
        "set -u\ncd \"$(dirname \"$0\")/..\" || exit 1\n"
        f"fail() {{ echo \"FAIL: $*\"; exit 1; }}\n"
        "PY=${PYTHON:-python}\n"
        "$PY -m nlz lock || fail lock\n"
        f"rm -rf .tmp/{name}-new && $PY -m nlz build examples/{name}.nlz -o .tmp/{name}-new || fail build\n"
        f"$PY -m nlz audit --out .tmp/{name}-new --sample 8 | grep -q \"100.0%\" || fail audit\n"
        f"echo \"accept {name} ok\"\n",
        encoding="utf-8",
        newline="\n",
    )
    return [target_dir / "meta.json", target_dir / "main.txt.tpl", target_dir / "README.md", spec_path, accept]


def install(source: str, rev: str | None = None, dest: str | None = None, only: str | None = None,
            force: bool = False) -> list[str]:
    """从 git 仓库浅克隆模板（只拷 templates/* 目录），不执行其中任何代码。"""
    dest_dir = Path(dest or (Path.cwd() / "templates")).resolve()
    tmp = Path(tempfile.mkdtemp(prefix=".nlz-templates-"))
    try:
        args = ["git", "clone", "--depth", "1"]
        if rev:
            args += ["--branch", rev]
        args += [source, str(tmp / "repo")]
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode != 0:
            raise NlzError("E_READ", f"git clone 失败：{(done.stderr or done.stdout).strip()[:300]}")
        candidates = [p for p in sorted((tmp / "repo" / "templates").glob("*")) if (p / "meta.json").is_file()]
        if only:
            candidates = [p for p in candidates if p.name == only]
        if not candidates:
            raise NlzError("E_READ", f"仓库里没有找到模板目录（templates/*/meta.json）：{source}")
        copied = []
        for candidate in candidates:
            target = dest_dir / candidate.name
            if target.exists() and not force:
                raise NlzError("E_WRITE", f"模板目录已存在：{target}（加 --force 覆盖，或不加 --only 逐个装）")
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(candidate, target)
            copied.append(candidate.name)
        return copied
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="nlz templates", description="模板（codec）清单 / 脚手架 / 校验 / 查重 / 安装")
    parser.add_argument("--templates-root", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出已安装的栈与锁状态")
    sub.add_parser("verify", help="本机模板与 templates.lock 的差异")

    finger = sub.add_parser("fingerprint", help="每个栈的内容指纹")
    finger.add_argument("--json", action="store_true")

    dup = sub.add_parser("dups", help="跨栈重复度（查重）")
    dup.add_argument("--threshold", type=float, default=DUP_THRESHOLD)
    dup.add_argument("--json", action="store_true")

    creator = sub.add_parser("new", help="生成一个空栈骨架")
    creator.add_argument("dir", help="模板目录名（例如 templates/py-xxx）")
    creator.add_argument("--stack", required=True, help="栈名，例如 py/xxx")
    creator.add_argument("--name", required=True, help="示例包名/文件名")
    creator.add_argument("--with-gate", action="store_true", help="同时生成一条占位门禁")

    inst = sub.add_parser("install", help="从 git 仓库安装模板")
    inst.add_argument("source", help="git URL 或本地路径")
    inst.add_argument("--rev", default=None, help="分支/标签/提交")
    inst.add_argument("--dest", default=None, help="目标 templates 目录（默认 ./templates）")
    inst.add_argument("--only", default=None, help="只装某个模板目录名")
    inst.add_argument("--force", action="store_true", help="覆盖已存在的模板目录")

    args = parser.parse_args(argv)
    root = Path(args.templates_root).resolve() if args.templates_root else templates_root()
    try:
        if args.command == "list":
            rows = list_stacks(root)
            print(f"{'栈':<20}{'目录':<16}{'文件':>5}{'行':>7}  {'锁':<6}{'指纹':<14}宏")
            for row in rows:
                lock = "ok" if row["lock_ok"] else "DRIFT" if row["locked"] else "no-lock"
                print(f"{row['stack']:<20}{row['dir']:<16}{row['files']:>5}{row['lines']:>7}  {lock:<6}{row['fingerprint']:<14}{row['macro'] or '-'}")
            return 0
        if args.command == "verify":
            result = verify(root)
            if result["ok"]:
                print("ok: 本机模板与 templates.lock 一致")
                return 0
            for key in ("added", "missing", "changed"):
                if result[key]:
                    print(f"{key}: {', '.join(result[key])}")
            return 1
        if args.command == "fingerprint":
            rows = list_stacks(root)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for row in rows:
                    print(f"{row['stack']:<20}{row['fingerprint']}")
            return 0
        if args.command == "dups":
            result = dups(root, args.threshold)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"shingle={result['shingle']} 行，阈值 {result['threshold']}")
                if not result["pairs"]:
                    print("ok: 没有超过阈值的跨栈相似对")
                for pair in result["pairs"]:
                    print(f"{pair['jaccard']:.3f}  {pair['a']}  <->  {pair['b']}")
                if result["duplicate_files"]:
                    print("完全相同的模板文件：")
                    for group in result["duplicate_files"]:
                        print("  " + "  ==  ".join(group))
            return 0
        if args.command == "new":
            paths = new(args.dir, args.stack, args.name, gates=args.with_gate)
            for path in paths:
                print(f"已写入 {path}")
            print("下一步：补模板 → 登记 STACKS → nlz lock → nlz build examples/… → nlz templates verify")
            return 0
        if args.command == "install":
            copied = install(args.source, args.rev, args.dest, args.only, args.force)
            for name in copied:
                print(f"已安装模板目录：{name}")
            print("注意：模板是可执行 codec；安装后先看 meta.json 的 gates，再跑 nlz lock。")
            return 0
        return 2
    except NlzError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
