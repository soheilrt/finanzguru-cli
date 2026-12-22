"""Command registry (open/closed extension point for subcommands)."""

from __future__ import annotations

import argparse
from typing import Iterable

from ..config import APP_VERSION
from .base import Command


class CommandRegistry:
    """Builds the root parser from registered Command objects.

    Adding a command only requires creating a new Command subclass and adding
    it to the registry list; the parser/main loop do not change.
    """

    def __init__(self, commands: Iterable[Command] | None = None):
        self._commands: list[Command] = []
        for command in commands or []:
            self.register(command)

    @property
    def commands(self) -> list[Command]:
        return list(self._commands)

    def register(self, command: Command) -> None:
        if not command.name:
            raise ValueError("Command must define a non-empty name")
        if any(existing.name == command.name for existing in self._commands):
            raise ValueError(f"Duplicate command name: {command.name}")
        self._commands.append(command)

    def build_parser(self, prog: str = "finanzguru") -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(
            prog=prog,
            description="Unofficial Finanzguru CLI: transactions, categories, splits, tags, contracts, sync and export.",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=(
                "Two-step login:\n"
                "  finanzguru login --email you@example.com\n"
                "  finanzguru login --bank-access <BANK_ACCESS_ID> --poll-consent\n"
                "Options like --state/--json/--refresh go after the subcommand.\n"
            ),
        )
        parser.add_argument("--version", action="version", version=f"%(prog)s {APP_VERSION}")
        subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
        for command in self._commands:
            subparser = subparsers.add_parser(
                command.name,
                aliases=list(command.aliases),
                help=command.help,
                description=command.help,
            )
            command.configure(subparser)
            if "handler" not in subparser._defaults:
                subparser.set_defaults(handler=command.run)
        return parser
