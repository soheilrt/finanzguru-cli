"""Refund relationship commands: list, link and unlink."""

from __future__ import annotations

import argparse
from typing import Any

from ..domain.refunds import (
    booking_summary,
    build_link_updates,
    build_unlink_updates,
    canonical_original_id,
    linked_refunds,
    split_parent_id,
    unlink_targets,
    unlinked_refund_candidates,
    validate_refund_link,
)
from ..domain.resolvers import bookings_by_id
from ..formatting import emit_json, eprint, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


def _summary_from_link(link: dict) -> dict[str, Any]:
    return {
        "originalId": link.get("originalId"),
        "refundId": link.get("refundId"),
        "connectedAutomatically": bool(link.get("connectedAutomatically")),
        "original": booking_summary(link.get("original")),
        "refund": booking_summary(link.get("refund")),
    }


class RefundsCommand(Command):
    name = "refunds"
    aliases = ("refund",)
    help = "List and manage refund links between bookings"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="refunds_command", metavar="ACTION")

        sub = subparsers.add_parser(
            "list",
            aliases=("ls",),
            help="List linked refunds and unmatched refund candidates",
        )
        add_common_arguments(sub)
        sub.add_argument("--booking", default=None, metavar="ID",
                         help="Only show refund links for this booking (id or prefix)")
        sub.add_argument("--unlinked", action="store_true",
                         help="Only show refund candidates without an assigned original")
        sub.add_argument("--limit", type=int, default=50,
                         help="Maximum linked rows (default 50; use --all or --limit 0 for all)")
        sub.add_argument("--all", action="store_true", help="Show all linked refunds")
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser(
            "link",
            aliases=("assign", "add", "connect"),
            help="Mark a booking as a refund of an original expense booking",
        )
        add_common_arguments(sub)
        sub.add_argument("refund_id", help="Positive incoming booking that is the refund")
        sub.add_argument("original_id", help="Original expense booking (or one of its split children)")
        sub.add_argument("--force", action="store_true",
                         help="Allow reassigning or linking a split booking without removing its split")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._link)

        sub = subparsers.add_parser(
            "unlink",
            aliases=("remove", "disconnect", "clear"),
            help="Remove a refund link (or all refunds of an original booking)",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_id",
                         help="Refund booking to unlink, or original booking to clear all its refunds")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._unlink)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a refunds action: list, link or unlink.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        links = linked_refunds(analysis)
        candidates = unlinked_refund_candidates(analysis)

        target_ids: set[str] = set()
        if args.booking:
            booking = runtime.bookings.resolve(args.booking)
            target_ids.add(str(booking["id"]))
            parent = split_parent_id(booking)
            if parent:
                target_ids.add(parent)
            links = [
                link for link in links
                if link.get("originalId") in target_ids or link.get("refundId") in target_ids
            ]
            candidates = [
                item for item in candidates
                if item.get("bookingId") in target_ids
                or any(original_id in target_ids
                       for original_id in item.get("potentialOriginalBookingIds") or [])
            ]

        if args.unlinked:
            links_to_show: list[dict] = []
            total_links = 0
        else:
            total_links = len(links)
            if args.limit is not None and args.limit < 0:
                raise ValueError("--limit must be >= 0")
            if args.all or args.limit == 0:
                links_to_show = links
            else:
                links_to_show = links[: max(0, args.limit)]

        if args.json:
            emit_json({
                "linked": [_summary_from_link(link) for link in links_to_show],
                "unlinked": [
                    {
                        "bookingId": item["bookingId"],
                        "booking": booking_summary(item["booking"]),
                        "potentialOriginalBookingIds": item["potentialOriginalBookingIds"],
                    }
                    for item in candidates
                ],
            })
            return 0

        if not args.unlinked:
            if links_to_show:
                rows = []
                for link in links_to_show:
                    original = link.get("original") or {}
                    refund = link.get("refund") or {}
                    rows.append([
                        short_id(link.get("originalId")),
                        str(original.get("booking_date") or original.get("timestamp") or "")[:10],
                        f"{float(original.get('amount') or 0):,.2f}",
                        truncate(original.get("counterpartyName") or original.get("purpose") or "", 24),
                        short_id(link.get("refundId")),
                        str(refund.get("booking_date") or refund.get("timestamp") or "")[:10],
                        f"{float(refund.get('amount') or 0):,.2f}",
                        truncate(refund.get("counterpartyName") or refund.get("purpose") or "", 24),
                        "auto" if link.get("connectedAutomatically") else "manual",
                    ])
                print("Linked refunds:")
                print_table(
                    ["ORIGINAL", "ORIG_DATE", "ORIG_AMOUNT", "ORIG_COUNTERPARTY",
                     "REFUND", "REF_DATE", "REF_AMOUNT", "REF_COUNTERPARTY", "MODE"],
                    rows, right_align=(2, 6),
                )
                if len(links_to_show) < total_links:
                    print(f"\nShowing {len(links_to_show)} of {total_links} linked refunds "
                          "(use --all or --limit 0 for all).")
                else:
                    print(f"\n{total_links} linked refund(s) (uid={runtime.client.uid}).")
            else:
                print("(no linked refunds)")

        if candidates:
            if not args.unlinked:
                print("\nUnmatched refund candidates:")
            rows = []
            for item in candidates:
                booking = item["booking"]
                potential = item["potentialOriginalBookingIds"]
                preview = ", ".join(short_id(value) for value in potential[:3])
                remaining = len(potential) - 3
                if remaining > 0:
                    preview += f" (+{remaining} more)"
                rows.append([
                    short_id(item["bookingId"]),
                    str(booking.get("booking_date") or booking.get("timestamp") or "")[:10],
                    f"{float(booking.get('amount') or 0):,.2f}",
                    truncate(booking.get("counterpartyName") or booking.get("purpose") or "", 28),
                    preview or "-",
                ])
            print_table(
                ["REFUND", "DATE", "AMOUNT", "COUNTERPARTY", "POTENTIAL ORIGINALS"],
                rows, right_align=(2,),
            )
        elif args.unlinked:
            print("(no unmatched refund candidates)")
        return 0

    def _link(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        index = bookings_by_id(analysis)
        refund_booking = runtime.bookings.resolve(args.refund_id)
        original_input = runtime.bookings.resolve(args.original_id)
        original_id = canonical_original_id(original_input)
        original_booking = index.get(original_id) or original_input

        userdata_map = runtime.bookings.userdata_map()
        refund_id, original_id = validate_refund_link(
            analysis,
            refund_booking,
            original_booking,
            userdata_map=userdata_map,
            force=bool(args.force),
        )
        updates = build_link_updates(refund_id, original_id)
        path = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"

        if args.dry_run:
            emit_json({"method": "PATCH", "path": path, "body": {"updates": updates}})
            return 0

        response = runtime.bookings.patch_userdata(updates)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            verified = any(
                link.get("refundId") == refund_id and link.get("originalId") == original_id
                for link in linked_refunds(new_analysis)
            )
            if not verified:
                eprint(
                    f"Warning: request succeeded but refund {refund_id} is not yet linked to "
                    f"{original_id} in the recomputed analysis."
                )

        if args.json:
            output: dict[str, Any] = {
                "refundId": refund_id,
                "originalId": original_id,
                "updates": updates,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Linked refund {refund_id} -> original {original_id}.")
        return 1 if verified is False else 0

    def _unlink(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        userdata = runtime.bookings.userdata_map().get(booking["id"]) or {}
        refund_ids = unlink_targets(analysis, booking, userdata)
        updates = build_unlink_updates(analysis, refund_ids)
        path = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"

        if args.dry_run:
            emit_json({"method": "PATCH", "path": path, "body": {"updates": updates}})
            return 0

        response = runtime.bookings.patch_userdata(updates)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            remaining = {
                link.get("refundId") for link in linked_refunds(new_analysis)
            }
            leftovers = [refund_id for refund_id in refund_ids if refund_id in remaining]
            verified = not leftovers
            if leftovers:
                eprint(
                    "Warning: request succeeded but these refund links still appear in the "
                    f"recomputed analysis: {', '.join(leftovers)}"
                )

        if args.json:
            output: dict[str, Any] = {
                "refundIds": refund_ids,
                "updates": updates,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            if len(refund_ids) == 1:
                refund_id = refund_ids[0]
                mode = (
                    "automatic link disabled"
                    if updates[refund_id].get("shouldNotConnectRefundAutomatically")
                    else "link removed"
                )
                print(f"Unlinked refund {refund_id} ({mode}).")
            else:
                print(f"Unlinked {len(refund_ids)} refunds: {', '.join(refund_ids)}")
        return 1 if verified is False else 0
