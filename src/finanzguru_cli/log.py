"""Stderr diagnostic logging controlled by --verbose or FINANZGURU_VERBOSE."""

from __future__ import annotations

import os
import sys
from typing import Any

_VERBOSE = False


def _env_verbose() -> bool:
    value = os.environ.get("FINANZGURU_VERBOSE", "").strip().lower()
    return value in ("1", "true", "yes", "y", "on")


def configure_logging(verbose: bool | None = None) -> None:
    global _VERBOSE
    _VERBOSE = bool(verbose) or _env_verbose()


def is_verbose() -> bool:
    return _VERBOSE


def _emit(message: str) -> None:
    print(f"[finanzguru] {message}", file=sys.stderr, flush=True)


def log_info(message: str) -> None:
    _emit(message)


def log_debug(message: str) -> None:
    if _VERBOSE:
        _emit(message)


def format_bytes(count: int) -> str:
    size = float(count)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{count} B"


def log_size(value: Any) -> str:
    try:
        return format_bytes(int(value))
    except (TypeError, ValueError):
        return str(value)
