"""CLI：check / slots / lock / build / explain。

用法（开发期）：python -m nlz <命令>  或  python nlz.py <命令>
最终形态是 DSH 插件工具，这里只做能跑的最小壳。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import NlzError, ParseError
from .expand import read_meta, resolve
from .lock import LOCK_NAME, write_lock as write_lock_file
from .mapfile import explain as explain_line
from .parse import parse
from .slots import load_decisions, requests_for, requests_json
from .write import build

DEFAULT_TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


def _read_spec(path: str):
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NlzError("E_READ", f"读不到说明书：{source}") from None
    return parse(text, str(source))


def cmd_check(args) -> int:
    spec = _read_spec(args.file)
    delegated = sum(1 for value in spec.slots.values() if value is None)
    print(
        f"ok: {args.file}  包={spec.package}  栈={spec.stack}  "
        f"实体={len(spec.entities)}  规则={len(spec.rules)}  测试={len(spec.tests)}  "
        f"槽={len(spec.slots)}（委托 {delegated}）"
    )
    for name, line in spec.slot_lines.items():
        value = spec.slots[name]
        print(f"  槽 {name} = {'? 待 filler' if value is None else value}（第 {line} 行）")
    return 0


def cmd_slots(args) -> int:
    spec = _read_spec(args.file)
    meta = read_meta(resolve(spec.stack, Path(args.templates_root).resolve()))
    delegated = {name for name, value in spec.slots.items() if value is None}
    payload = {
        "package": spec.package,
        "stack": spec.stack,
        "source": str(Path(args.file)),
        "requests": requests_json(requests_for(meta), delegated),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_lock(args) -> int:
    root = Path(args.templates_root).resolve()
    if not root.is_dir():
        raise NlzError("E_LOCK", f"模板根目录不存在：{root}")
    target = Path(args.out) if args.out else Path.cwd() / LOCK_NAME
    data = write_lock_file(root, target)
    print(f"ok: 已写入 {target}（{len(data['templates'])} 个模板文件）")
    return 0


def cmd_build(args) -> int:
    spec = _read_spec(args.file)
    decisions = load_decisions(args.decisions) if args.decisions else None
    target = build(
        spec,
        args.out,
        Path.cwd(),
        templates_root=args.templates_root,
        decisions=decisions,
    )
    print(f"ok: 已生成 {target}")
    print(
        f"  栈={spec.stack}  实体={len(spec.entities)}  规则={len(spec.rules)}  "
        f"测试={len(spec.tests)}  map={target / 'map.json'}"
    )
    return 0


def cmd_explain(args) -> int:
    target, _, raw = args.target.rpartition(":")
    if not target or not raw.isdigit():
        raise NlzError("E_MAP", "explain 的写法：nlz explain <文件>:<行> --out <产物目录>")
    out = Path(args.out).resolve()
    path = Path(target)
    if not path.is_absolute():
        path = out / path
    print(explain_line(out, str(path), int(raw)).render())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nlz", description="受控自然语言 → 确定性展开 → 门禁 → 落盘")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="只解析，打印摘要")
    check.add_argument("file")
    check.set_defaults(func=cmd_check)

    slots = sub.add_parser("slots", help="打印槽位题面（给 filler / 模型）")
    slots.add_argument("file")
    slots.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    slots.set_defaults(func=cmd_slots)

    lock = sub.add_parser("lock", help="写 templates.lock")
    lock.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    lock.add_argument("--out", default=None)
    lock.set_defaults(func=cmd_lock)

    build_cmd = sub.add_parser("build", help="展开 + 门禁 + 落盘")
    build_cmd.add_argument("file")
    build_cmd.add_argument("-o", "--out", required=True)
    build_cmd.add_argument("--decisions", default=None)
    build_cmd.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    build_cmd.set_defaults(func=cmd_build)

    explain = sub.add_parser("explain", help="查某行生成代码的来源（走 map.json）")
    explain.add_argument("target", help="<产物内相对路径>:<行>，例如 src/main.py:12")
    explain.add_argument("--out", default=".", help="产物目录，默认当前目录")
    explain.set_defaults(func=cmd_explain)
    return parser


def main(argv=None) -> int:
    """Windows 控制台默认 GBK，中文错误消息会乱码，这里统一成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ParseError, NlzError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
