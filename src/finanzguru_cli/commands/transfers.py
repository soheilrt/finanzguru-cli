"""Transfer / balance-external booking management commands."""

from __future__ import annotations

import argparse
from typing import Any

from ..domain.transfers import (
    affected_transfer_booking_ids,
    build_balance_ext_updates,
    build_link_updates,
    build_unlink_updates,
    standalone_balance_ext,
    transfer_pairs,
    transfer_updates_verified,
    validate_transfer_link,
)
from ..domain.resolvers import bookings_by_id
from ..formatting import emit_json, eprint, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


def _money(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):,.2f}"
    return "-"


def _account(value: Any) -> str:
    if not value:
        return "-"
    return truncate(str(value), 14)


class TransfersCommand(Command):
    name = "transfers"
    aliases = ("transfer", "counter-bookings")
    help = "List, mark and link internal transfers (balance-ext + counter-booking pairs)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="transfers_command", metavar="ACTION")

        sub = subparsers.add_parser(
            "list",
            aliases=("ls",),
            help="List linked counter-booking pairs and standalone balance-external bookings",
        )
        add_common_arguments(sub)
        sub.add_argument("--booking", default=None, metavar="ID",
                         help="Only show transfer status involving this booking")
        sub.add_argument("--limit", type=int, default=50,
                         help="Maximum linked pairs/standalone rows (default 50; --all or 0 = all)")
        sub.add_argument("--all", action="store_true", help="Show all rows")
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser(
            "link",
            aliases=("attach", "connect", "pair"),
            help="Attach two bookings as an internal transfer pair (counter bookings)",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_a", help="First booking (userdata stores the link to booking_b)")
        sub.add_argument("booking_b", help="Counter booking (opposite amount)")
        sub.add_argument("--force", action="store_true",
                         help="Allow reassigning existing links or linking non-matching amounts")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._link)

        sub = subparsers.add_parser(
            "unlink",
            aliases=("detach", "disconnect"),
            help="Remove a transfer pair link (clears counter-booking and balance-ext)",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_id", help="Either booking of the transfer pair")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._unlink)

        sub = subparsers.add_parser(
            "mark",
            aliases=("balance-ext", "mark-transfer"),
            help="Mark a booking as balance-external/transfer (breaks any existing pair)",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_id", help="Booking id or unique prefix")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._mark)

        sub = subparsers.add_parser(
            "unmark",
            aliases=("clear-balance-ext", "unmark-transfer"),
            help="Clear balance-external/transfer marking and any counter-booking link",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_id", help="Booking id or unique prefix")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._unmark)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a transfers action: list, link, unlink, mark or unmark.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        userdata_map = runtime.bookings.userdata_map()
        pairs = transfer_pairs(analysis, userdata_map)
        standalone = standalone_balance_ext(analysis)

        if args.booking:
            booking = runtime.bookings.resolve(args.booking)
            booking_id = str(booking["id"])
            pairs = [
                pair for pair in pairs
                if booking_id in (pair.get("aId"), pair.get("bId"))
            ]
            standalone = [item for item in standalone if item.get("id") == booking_id]

        if args.limit is not None and args.limit < 0:
            raise ValueError("--limit must be >= 0")
        total_pairs = len(pairs)
        total_standalone = len(standalone)
        if not args.all and args.limit:
            pairs = pairs[: args.limit]
            standalone = standalone[: args.limit]

        if args.json:
            emit_json({
                "transfers": pairs,
                "standaloneBalanceExt": standalone,
            })
            return 0

        if pairs:
            rows = []
            for pair in pairs:
                a = pair.get("a") or {}
                b = pair.get("b") or {}
                rows.append([
                    short_id(pair.get("aId")),
                    str(a.get("date") or "")[:10],
                    _money(a.get("amount")),
                    _account(a.get("account")),
                    truncate(a.get("counterparty") or "", 22),
                    short_id(pair.get("bId")),
                    str(b.get("date") or "")[:10],
                    _money(b.get("amount")),
                    _account(b.get("account")),
                    truncate(b.get("counterparty") or "", 22),
                    short_id(pair.get("storedOn")) if pair.get("storedOn") else "-",
                ])
            print("Linked transfer pairs:")
            print_table(
                ["A", "A_DATE", "A_AMOUNT", "A_ACCOUNT", "A_COUNTERPARTY",
                 "B", "B_DATE", "B_AMOUNT", "B_ACCOUNT", "B_COUNTERPARTY", "EDGE"],
                rows, right_align=(2, 7),
            )
            if len(pairs) < total_pairs:
                print(f"\nShowing {len(pairs)} of {total_pairs} transfer pair(s) "
                      "(use --all or --limit 0 for all).")
            else:
                print(f"\n{total_pairs} transfer pair(s) (uid={runtime.client.uid}).")
        else:
            print("(no linked transfer pairs)")

        if standalone:
            rows = []
            for item in standalone:
                rows.append([
                    short_id(item.get("id")),
                    str(item.get("date") or "")[:10],
                    _money(item.get("amount")),
                    _account(item.get("account")),
                    truncate(item.get("counterparty") or "", 28),
                ])
            if pairs:
                print("\nStandalone balance-external bookings:")
            print_table(
                ["ID", "DATE", "AMOUNT", "ACCOUNT", "COUNTERPARTY"],
                rows, right_align=(2,),
            )
            if len(standalone) < total_standalone:
                print(f"\nShowing {len(standalone)} of {total_standalone} standalone row(s) "
                      "(use --all or --limit 0 for all).")
            elif not pairs:
                print(f"\n{total_standalone} standalone balance-external booking(s) "
                      f"(uid={runtime.client.uid}).")
        elif not pairs:
            print("(no standalone balance-external bookings)")
        return 0

    def _link(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking_a = runtime.bookings.resolve(args.booking_a)
        booking_b = runtime.bookings.resolve(args.booking_b)
        userdata_map = runtime.bookings.userdata_map()
        a_id, b_id = validate_transfer_link(
            analysis,
            booking_a,
            booking_b,
            userdata_map=userdata_map,
            force=bool(args.force),
        )
        updates = build_link_updates(analysis, booking_a, booking_b, userdata_map)
        path = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"

        if args.dry_run:
            emit_json({"method": "PATCH", "path": path, "body": {"updates": updates}})
            return 0

        response = runtime.bookings.patch_userdata(updates)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            verified = transfer_updates_verified(
                new_analysis, updates, linked_pair=(a_id, b_id),
            )
            if not verified:
                eprint(
                    f"Warning: request succeeded but transfer link {a_id} <-> {b_id} "
                    "is not fully reflected in the recomputed analysis."
                )

        if args.json:
            output: dict[str, Any] = {
                "bookingA": a_id,
                "bookingB": b_id,
                "storedOn": a_id,
                "updates": updates,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Linked transfer {a_id} <-> {b_id} (counter booking stored on {a_id}).")
        return 1 if verified is False else 0

    def _unlink(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = str(booking["id"])
        userdata_map = runtime.bookings.userdata_map()
        updates = build_unlink_updates(analysis, booking, userdata_map)
        path = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"

        if args.dry_run:
            emit_json({"method": "PATCH", "path": path, "body": {"updates": updates}})
            return 0

        response = runtime.bookings.patch_userdata(updates)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        affected = affected_transfer_booking_ids(updates)
        if new_analysis and not args.no_analyze:
            verified = transfer_updates_verified(
                new_analysis, updates, balance_ext_booking=(booking_id, False),
            )
            if not verified:
                eprint(
                    f"Warning: request succeeded but booking {booking_id} or its partner "
                    "still appears linked in the recomputed analysis."
                )

        if args.json:
            output: dict[str, Any] = {
                "bookingId": booking_id,
                "affectedBookingIds": affected,
                "updates": updates,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Unlinked transfer for booking {booking_id}.")
        return 1 if verified is False else 0

    def _mark(self, args: argparse.Namespace) -> int:
        return self._set_balance_ext(args, True)

    def _unmark(self, args: argparse.Namespace) -> int:
        return self._set_balance_ext(args, False)

    def _set_balance_ext(self, args: argparse.Namespace, value: bool) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = str(booking["id"])
        userdata_map = runtime.bookings.userdata_map()
        updates = build_balance_ext_updates(analysis, booking, value, userdata_map)
        path = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"

        if args.dry_run:
            emit_json({"method": "PATCH", "path": path, "body": {"updates": updates}})
            return 0

        response = runtime.bookings.patch_userdata(updates)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            verified = transfer_updates_verified(
                new_analysis, updates, balance_ext_booking=(booking_id, value),
            )
            if not verified:
                eprint(
                    f"Warning: request succeeded but balanceExt={value} for booking "
                    f"{booking_id} is not fully reflected in the recomputed analysis."
                )

        if args.json:
            output: dict[str, Any] = {
                "bookingId": booking_id,
                "balanceExt": value,
                "updates": updates,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            action = "Marked" if value else "Unmarked"
            print(f"{action} booking {booking_id} as balance-external (balanceExt={value}).")
        return 1 if verified is False else 0
