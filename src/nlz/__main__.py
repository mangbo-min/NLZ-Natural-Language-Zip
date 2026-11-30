"""CLI：check / slots / lock / build / explain。

用法（开发期）：python -m nlz <命令>  或  python nlz.py <命令>
最终形态是 DSH 插件工具，这里只做能跑的最小壳。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .errors import NlzError, ParseError
from .expand import read_meta, resolve
from .lock import LOCK_NAME, write_lock as write_lock_file
from .mapfile import explain as explain_line
from .parse import parse
from .slots import load_decisions, requests_for, requests_json
from .audit import audit
from .router import route
from .tasks import check_decisions, infer_fragment_hint, task_package
from . import model as model_client
from .write import build
from .paths import templates_root

DEFAULT_TEMPLATES = templates_root()


def _non_negative(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("不能是负数")
    return value


def _read_spec(path: str):
    source = Path(path)
    try:  # noqa: SIM105 - 逐个异常翻译成带 code 的 E_READ
        # utf-8-sig：Windows 上不少编辑器（记事本旧版、Excel 导出、部分 IDE 模板）
        # 会带 BOM。BOM 不是说明书内容，别让它变成「未知语句 '\ufeff包'」。
        text = source.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise NlzError("E_READ", f"读不到说明书：{source}") from None
    except UnicodeDecodeError:
        raise NlzError("E_READ", f"说明书不是 UTF-8 文本：{source}（存成 UTF-8 再试）") from None
    except IsADirectoryError:
        raise NlzError("E_READ", f"说明书路径是目录，不是文件：{source}") from None
    except PermissionError:
        raise NlzError("E_READ", f"没有权限读说明书：{source}") from None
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


def cmd_fill(args) -> int:
    spec = _read_spec(args.file)
    meta = read_meta(resolve(spec.stack, Path(args.templates_root).resolve()))
    decisions = load_decisions(args.decisions) if args.decisions else {}

    sources = []

    if args.choice_model:

        def choice_source(missing, model=args.choice_model):
            return {
                request.name: model_client.ask_letter(
                    request, url=args.url, model=model, timeout=args.timeout
                )
                for request in missing
                if request.type == "choice"
            }

        sources.append(("choice-model", choice_source))

    if args.fragment_model:
        hint = infer_fragment_hint(spec)

        def fragment_source(missing, model=args.fragment_model):
            context = "\n".join(
                "  " + line
                for number, line in sorted(spec.lines.items())
                if line.strip().startswith(("规则", "测试"))
            )
            return {
                request.name: model_client.ask_fragment(
                    request,
                    url=args.url,
                    model=model,
                    timeout=args.timeout,
                    context=context,
                    hint=hint,
                )
                for request in missing
                if request.type == "fragment"
            }

        sources.append(("fragment-model", fragment_source))

    chosen, attempts = route(spec, meta, decisions, sources)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(chosen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for attempt in attempts:
        print(attempt.line())
    print(f"ok: 已写入 {target}（{len(chosen)} 个槽位）")
    return 0


def cmd_tasks(args) -> int:
    spec = _read_spec(args.file)
    meta = read_meta(resolve(spec.stack, Path(args.templates_root).resolve()))
    package = task_package(spec, meta)
    if args.decisions:
        decisions = load_decisions(args.decisions)
        check_decisions(spec, meta, decisions)
        package["decisions_valid"] = True
    print(json.dumps(package, ensure_ascii=False, indent=2))
    return 0


def cmd_lock(args) -> int:
    root = Path(args.templates_root).resolve()
    if not root.is_dir():
        raise NlzError("E_LOCK", f"模板根目录不存在：{root}")
    target = Path(args.out) if args.out else Path.cwd() / LOCK_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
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


def cmd_audit(args) -> int:
    result = audit(Path(args.out), sample=args.sample)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": result.ok,
                    "files": result.files,
                    "lines": result.lines,
                    "mapped": result.mapped,
                    "fixed": result.fixed,
                    "compiled": result.compiled,
                    "coverage": round(result.coverage, 4),
                    "problems": result.problems,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(result.text())
    return 0 if result.ok else 1


def cmd_templates(args) -> int:
    from .templates import main as templates_main

    return templates_main(args.rest)


def cmd_gui(args) -> int:
    from .gui import main as gui_main

    argv = ["--dir", args.dir, "--port", str(args.port)]
    if args.no_open:
        argv.append("--no-open")
    return gui_main(argv)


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
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="只解析，打印摘要")
    check.add_argument("file")
    check.set_defaults(func=cmd_check)

    slots = sub.add_parser("slots", help="打印槽位题面（给 filler / 模型）")
    slots.add_argument("file")
    slots.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    slots.set_defaults(func=cmd_slots)

    fill = sub.add_parser("fill", help="按来源优先级填决策，填不满就追问")
    fill.add_argument("file")
    fill.add_argument("-o", "--out", required=True)
    fill.add_argument("--decisions", default=None, help="已有的决策文件（最高优先）")
    fill.add_argument("--choice-model", default=None, help="选择题用的模型（回字母）")
    fill.add_argument("--fragment-model", default=None, help="片段槽用的模型（写函数体）")
    fill.add_argument("--url", default=model_client.DEFAULT_URL)
    fill.add_argument("--timeout", type=float, default=60.0)
    fill.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    fill.set_defaults(func=cmd_fill)

    tasks_cmd = sub.add_parser("tasks", help="输出结构化任务包（输入编译器）")
    tasks_cmd.add_argument("file")
    tasks_cmd.add_argument("--decisions", default=None, help="给了就先过 Schema 校验")
    tasks_cmd.add_argument("--templates-root", default=str(DEFAULT_TEMPLATES))
    tasks_cmd.set_defaults(func=cmd_tasks)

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

    audit_cmd = sub.add_parser("audit", help="事实校验：map.json 与产物是否对得上")
    audit_cmd.add_argument("--out", default=".", help="产物目录，默认当前目录")
    audit_cmd.add_argument("--sample", type=_non_negative, default=0, help="额外确定性抽检的行数")
    audit_cmd.add_argument("--json", action="store_true")
    audit_cmd.set_defaults(func=cmd_audit)

    explain = sub.add_parser("explain", help="查某行生成代码的来源（走 map.json）")
    explain.add_argument("target", help="<产物内相对路径>:<行>，例如 src/main.py:12")
    explain.add_argument("--out", default=".", help="产物目录，默认当前目录")
    explain.set_defaults(func=cmd_explain)

    gui = sub.add_parser("gui", help="本地网页工作台（编辑说明书/构建/审计）")
    gui.add_argument("--dir", default=".", help="工作区目录（默认当前目录）")
    gui.add_argument("--port", type=int, default=0, help="端口（0 = 随机）")
    gui.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    gui.set_defaults(func=cmd_gui)

    templates_cmd = sub.add_parser("templates", help="模板清单 / 脚手架 / 校验 / 查重 / 从 git 安装")
    templates_cmd.add_argument("rest", nargs=argparse.REMAINDER, help="见 nlz templates --help")
    templates_cmd.set_defaults(func=cmd_templates)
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
