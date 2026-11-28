"""两类错误：语法错带行号，语义/模板/门禁/写盘错带机器可读 code。"""

from __future__ import annotations


class NlzError(Exception):
    """语义错误：E_SLOT / E_LOCK / E_GATE / E_WRITE / E_MAP。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class ParseError(Exception):
    """说明书本身写错了：位置一律 路径:行。"""

    def __init__(self, line: int, message: str, source: str = "") -> None:
        super().__init__(message)
        self.line = line
        self.message = message
        self.source = source

    def __str__(self) -> str:
        where = f"{self.source}:{self.line}" if self.source else f"第 {self.line} 行"
        return f"{where}: {self.message}"
