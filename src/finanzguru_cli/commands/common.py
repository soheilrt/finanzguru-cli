"""Shared argparse helpers."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from ..config import DEFAULT_CACHE, DEFAULT_STATE


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("session / output")
    group.add_argument(
        "--state", type=Path, default=DEFAULT_STATE,
        help=f"Token/device state file (default: {DEFAULT_STATE})",
    )
    group.add_argument("--uid", default=None, help="Override user id (default: JWT 'sub' claim)")
    group.add_argument(
        "--access-token", default=os.environ.get("FINANZGURU_ACCESS_TOKEN"),
        help="Existing OAuth2 access token (env FINANZGURU_ACCESS_TOKEN)",
    )
    group.add_argument(
        "--refresh-token", default=os.environ.get("FINANZGURU_REFRESH_TOKEN"),
        help="Existing OAuth2 refresh token (env FINANZGURU_REFRESH_TOKEN)",
    )
    group.add_argument("--json", action="store_true", help="Print raw JSON instead of a table")
    group.add_argument("--refresh", action="store_true", help="Ignore cached data and fetch fresh data")
    group.add_argument("--no-cache", action="store_true", help="Do not read or write the local API cache")
    group.add_argument(
        "--cache-dir", type=Path, default=None,
        help=f"Cache directory (default: {DEFAULT_CACHE})",
    )
    group.add_argument(
        "-v", "--verbose", action="store_true", default=False,
        help="Verbose stderr diagnostics (also FINANZGURU_VERBOSE=1)",
    )


def add_mutation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show the request that would be sent; do not modify anything",
    )
    parser.add_argument(
        "--no-analyze", action="store_true",
        help="Do not trigger POST /analysis after the change (it will update on next sync/app open)",
    )
