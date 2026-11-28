import sys

# 开发期垫片：把 src 放进 sys.path，让 `python nlz.py ...` 与 `python -m nlz ...` 等价。
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent / "src"))

from nlz.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
