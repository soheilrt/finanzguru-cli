"""Shared CLI filter flags for statistics and budgets."""

from __future__ import annotations

import argparse
from typing import Any

from ..domain.filters import (
    build_booking_filter,
    extract_filter_values,
    validate_filter_for_partial_update,
)
from ..domain.resolvers import resolve_account, resolve_subcategory, resolve_tag
from .base import Runtime


def add_filter_arguments(parser: argparse.ArgumentParser, *, allow_clear: bool = False) -> None:
    group = parser.add_argument_group("booking filter")
    group.add_argument("--main", action="append", default=None, metavar="MAIN_CATEGORY",
                       help="Include a main category (repeatable)")
    group.add_argument("--sub", action="append", default=None, metavar="SUBCATEGORY",
                       help="Include a subcategory/custom category id or label (repeatable)")
    group.add_argument("--account", action="append", default=None, metavar="ACCOUNT",
                       help="Include an account by number/name substring (repeatable)")
    group.add_argument("--tag", action="append", default=None, metavar="TAG",
                       help="Include bookings carrying this tag (repeatable)")
    group.add_argument("--receiver", action="append", default=None, metavar="LABEL",
                       help="Include a receiver label (repeatable)")
    group.add_argument("--contract", choices=["any", "only", "exclude"], default=None,
                       help="Contract booking handling: any (default), only contract bookings, or exclude them")
    group.add_argument("--balance-ext", dest="balance_ext", choices=["smart", "balance-ext"], default=None,
                       help="Balance-external booking handling (default: smart)")
    if allow_clear:
        group.add_argument("--clear-filter", action="store_true",
                           help="Reset the booking filter to match all bookings before applying other flags")


def filter_args_provided(args: argparse.Namespace) -> bool:
    return any([
        getattr(args, "main", None) is not None,
        getattr(args, "sub", None) is not None,
        getattr(args, "account", None) is not None,
        getattr(args, "tag", None) is not None,
        getattr(args, "receiver", None) is not None,
        getattr(args, "contract", None) is not None,
        getattr(args, "balance_ext", None) is not None,
        getattr(args, "clear_filter", False),
    ])


def resolve_filter(runtime: Runtime, args: argparse.Namespace, *,
                   existing_filter: dict | None = None,
                   update_mode: bool = False) -> tuple[dict | None, bool]:
    """Return (bookingFilter, changed). Preserves existing criteria on partial edits."""
    if update_mode and not filter_args_provided(args):
        return existing_filter, False

    if update_mode and not getattr(args, "clear_filter", False):
        validate_filter_for_partial_update(existing_filter)
        base: dict[str, Any] = extract_filter_values(existing_filter)
    else:
        base = {
            "mains": [],
            "subs": [],
            "accounts": None,
            "tags": None,
            "receivers": None,
            "contract": None,
            "balanceExt": "SMART",
            "includeBookingIds": {},
        }

    analysis = runtime.analysis.get_analysis()

    if getattr(args, "main", None) is not None:
        base["mains"] = [str(value).strip().upper() for value in args.main if str(value).strip()]
    if getattr(args, "sub", None) is not None:
        categories = runtime.analysis.get_categories()
        resolved = []
        seen: set[tuple[str, bool]] = set()
        for value in args.sub:
            text = str(value).strip()
            if not text:
                continue
            sub, is_custom = resolve_subcategory(text, categories)
            key = (sub, bool(is_custom))
            if key not in seen:
                seen.add(key)
                resolved.append(key)
        base["subs"] = resolved
    if getattr(args, "account", None) is not None:
        numbers = []
        for value in args.account:
            number = str(resolve_account(analysis, value)["account_number"])
            if number not in numbers:
                numbers.append(number)
        base["accounts"] = numbers or None
    if getattr(args, "tag", None) is not None:
        tags = runtime.analysis.get_tags()
        ids = []
        for value in args.tag:
            tag_id = str(resolve_tag(tags, value)["id"])
            if tag_id not in ids:
                ids.append(tag_id)
        base["tags"] = ids or None
    if getattr(args, "receiver", None) is not None:
        base["receivers"] = [str(value) for value in args.receiver if str(value)] or None
    if getattr(args, "contract", None) is not None:
        if args.contract == "any":
            base["contract"] = None
        elif args.contract == "only":
            base["contract"] = True
        else:
            base["contract"] = False
    if getattr(args, "balance_ext", None) is not None:
        base["balanceExt"] = "SMART" if args.balance_ext == "smart" else "BALANCE_EXT"

    booking_filter = build_booking_filter(
        mains=base.get("mains") or [],
        subs=base.get("subs") or [],
        account_numbers=base.get("accounts"),
        tag_ids=base.get("tags"),
        receivers=base.get("receivers"),
        contract=base.get("contract"),
        balance_ext=base.get("balanceExt") or "SMART",
        include_booking_ids=base.get("includeBookingIds") or {},
    )
    return booking_filter, True
