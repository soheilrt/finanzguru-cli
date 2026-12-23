"""CLI entry point and argument dispatch."""

from __future__ import annotations

import sys
from typing import Any

from .commands import default_commands
from .commands.registry import CommandRegistry
from .errors import ApiError
from .formatting import eprint
from .log import configure_logging, log_debug


def build_parser(prog: str = "finanzguru"):
    return CommandRegistry(default_commands()).build_parser(prog=prog)


def _normalize_argv(argv: list[str]) -> list[str]:
    """Allow common options before the subcommand: `--refresh bookings` -> `bookings --refresh`."""
    if not argv or not argv[0].startswith("-"):
        return argv
    value_flags = {"--state", "--uid", "--access-token", "--refresh-token", "--cache-dir"}
    bool_flags = {"--json", "--refresh", "--no-cache", "--verbose", "-v"}
    prefix: list[str] = []
    index = 0
    while index < len(argv) and argv[index].startswith("-"):
        token = argv[index]
        name, eq, _ = token.partition("=")
        if name in value_flags and not eq:
            if index + 1 >= len(argv):
                break
            prefix.extend(argv[index:index + 2])
            index += 2
        elif name in value_flags or name in bool_flags:
            prefix.append(token)
            index += 1
        else:
            break
    if prefix and index < len(argv):
        # Append common options after the full subcommand chain so they reach
        # the leaf parser (e.g. `--refresh planned list` -> `planned list --refresh`).
        return argv[index:] + prefix
    return argv


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(_normalize_argv(raw_argv))
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    for attribute, default in (
        ("json", False),
        ("refresh", False),
        ("no_cache", False),
        ("dry_run", False),
        ("no_analyze", False),
        ("verbose", False),
    ):
        if not hasattr(args, attribute):
            setattr(args, attribute, default)
    configure_logging(verbose=bool(getattr(args, "verbose", False)))
    command_name = getattr(getattr(handler, "__self__", None), "name", None)
    log_debug(f"command={command_name or '?'}")
    log_debug(
        f"options: refresh={getattr(args, 'refresh', False)} "
        f"no_cache={getattr(args, 'no_cache', False)} "
        f"no_analyze={getattr(args, 'no_analyze', False)} "
        f"dry_run={getattr(args, 'dry_run', False)}"
    )
    try:
        return int(handler(args) or 0)
    except KeyboardInterrupt:
        eprint("\nAborted.")
        return 130
    except (ApiError, RuntimeError, TimeoutError, ValueError) as exc:
        eprint(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
