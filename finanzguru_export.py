#!/usr/bin/env python3
"""Backwards-compatible wrapper for the old export-only script.

The full CLI now lives in the `finanzguru_cli` package.  This wrapper routes
legacy invocations:

  python finanzguru_export.py --out buchungen.xlsx      -> finanzguru export --out buchungen.xlsx
  python finanzguru_export.py --login-email you@...     -> finanzguru login --login-email ...

Prefer calling `finanzguru` (or `python -m finanzguru_cli`) directly.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from finanzguru_cli.cli import main  # noqa: E402

LOGIN_FLAGS = {
    "--login-email", "--sms", "--bank-access", "--approach", "--poll-consent",
    "--poll-timeout", "--poll-interval", "--list-banks", "--code",
}


def _is_login_invocation(argv: list[str]) -> bool:
    for arg in argv:
        name = arg.split("=", 1)[0]
        if name in LOGIN_FLAGS:
            return True
    return False


if __name__ == "__main__":
    argv = sys.argv[1:]
    command = "login" if _is_login_invocation(argv) else "export"
    raise SystemExit(main([command, *argv]))
