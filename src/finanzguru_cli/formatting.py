"""Small formatting and argument parsing helpers used by commands."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import Any, Iterable


def short_id(value: Any, width: int = 12) -> str:
    text = str(value or "")
    if len(text) <= width:
        return text
    return text[:width] + "…"


def truncate(value: Any, width: int) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\n", " ").replace("\r", " ")
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)] + "…"


def parse_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in ("1", "true", "yes", "y", "on"):
        return True
    if normalized in ("0", "false", "no", "n", "off"):
        return False
    raise argparse.ArgumentTypeError(f"expected true/false, got {value!r}")


def parse_json_value(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return text


def print_table(headers: list[str], rows: list[list[Any]], *, right_align: Iterable[int] = ()) -> None:
    right = set(right_align)
    if not rows:
        print("(no results)")
        return
    widths = [len(str(header)) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(str(cell)))
    formats = []
    for index, width in enumerate(widths):
        align = ">" if index in right else "<"
        formats.append("{" + str(index) + ":" + align + str(width) + "}")
    line = "  ".join(formats)
    print(line.format(*[str(header) for header in headers]).rstrip())
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print(line.format(*[str(cell) for cell in row]).rstrip())


def emit_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def eprint(*args: Any, **kwargs: Any) -> None:
    print(*args, file=sys.stderr, **kwargs)


def parse_date_arg(value: str | None, name: str = "date") -> str | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        datetime.strptime(text[:10], "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"--{name} must be YYYY-MM-DD, got {value!r}") from None
    return text[:10]


def set_nested(obj: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    current = obj
    for part in parts[:-1]:
        nxt = current.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            current[part] = nxt
        current = nxt
    current[parts[-1]] = value


def unset_nested(obj: dict, path: str) -> None:
    parts = path.split(".")
    current: Any = obj
    for part in parts[:-1]:
        if not isinstance(current, dict) or part not in current:
            return
        current = current[part]
    if isinstance(current, dict):
        current.pop(parts[-1], None)
