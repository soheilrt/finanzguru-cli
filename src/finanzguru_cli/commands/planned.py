"""Planned future booking commands."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ..domain.resolvers import (
    bookings_by_id,
    is_planned_booking,
    resolve_account,
    resolve_booking,
    resolve_planned_booking,
    resolve_subcategory,
)
from ..formatting import emit_json, eprint, parse_date_arg, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


def _planned_payload_from_existing(booking: dict) -> dict:
    planning = booking.get("planning") or {}
    analysis_sa = booking.get("analysisSa") or {}
    payload: dict[str, Any] = {
        "dueDate": planning.get("dueDate") or str(booking.get("booking_date") or "")[:10],
        "amount": booking.get("amount"),
        "name": booking.get("counterpartyName") or booking.get("purpose") or "",
        "assignedBookingIds": list(planning.get("assignedBookingIds") or []),
        "notApplicableBookingIds": list(planning.get("notApplicableBookingIds") or []),
    }
    if analysis_sa.get("subCategory"):
        payload["subCategory"] = analysis_sa.get("subCategory")
        payload["isCustomCategory"] = bool(
            analysis_sa.get("subCategoryIsCustom") or analysis_sa.get("isCustomCategory")
        )
    return payload


class PlannedCommand(Command):
    name = "planned"
    aliases = ("plan",)
    help = "Manage manually planned future bookings"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="planned_command", metavar="ACTION")

        sub = subparsers.add_parser("list", help="List planned bookings")
        add_common_arguments(sub)
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("create", help="Create a planned booking")
        add_common_arguments(sub)
        sub.add_argument("name")
        sub.add_argument("--amount", type=float, required=True, help="Signed amount (negative = expense)")
        sub.add_argument("--due", required=True, metavar="YYYY-MM-DD", help="Due date")
        sub.add_argument("--account", required=True, help="Account number or unique substring of name/bank")
        sub.add_argument("--sub", default=None, help="Optional subcategory key, custom id or custom label")
        sub.add_argument("--custom", action="store_true", help="Treat --sub as a custom subcategory id")
        sub.add_argument("--assigned", action="append", default=None,
                         help="Assign an existing booking id (repeatable)")
        sub.add_argument("--not-applicable", action="append", default=None,
                         help="Mark an existing booking as not applicable (repeatable)")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._create)

        sub = subparsers.add_parser("update", help="Update a planned booking")
        add_common_arguments(sub)
        sub.add_argument("booking_id", help="Planned booking id or unique prefix")
        sub.add_argument("--name", default=None)
        sub.add_argument("--amount", type=float, default=None, help="Signed amount")
        sub.add_argument("--due", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--sub", default=None, help="Subcategory key, custom id or custom label")
        sub.add_argument("--custom", action="store_true", help="Treat --sub as a custom subcategory id")
        sub.add_argument("--clear-category", action="store_true", help="Remove the category selection")
        sub.add_argument("--assigned", action="append", default=None,
                         help="Set assigned booking ids (repeatable; replaces list)")
        sub.add_argument("--not-applicable", action="append", default=None,
                         help="Set not-applicable booking ids (repeatable; replaces list)")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._update)

        sub = subparsers.add_parser("delete", help="Delete a planned booking")
        add_common_arguments(sub)
        sub.add_argument("booking_id", help="Planned booking id or unique prefix")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._delete)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a planned action: list, create, update or delete.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        planned = [booking for booking in analysis.get("bookings") or [] if is_planned_booking(booking)]
        if args.json:
            emit_json(planned)
            return 0
        if not planned:
            print("(no planned bookings)")
            return 0
        rows = []
        for booking in sorted(
            planned,
            key=lambda item: (
                str((item.get("planning") or {}).get("dueDate") or ""),
                str(item.get("id") or ""),
            ),
        ):
            planning = booking.get("planning") or {}
            analysis_sa = booking.get("analysisSa") or {}
            rows.append([
                short_id(booking.get("id")),
                str(planning.get("dueDate") or booking.get("booking_date") or "")[:10],
                f"{float(booking.get('amount') or 0):,.2f}",
                truncate(booking.get("counterpartyName") or booking.get("purpose") or "", 28),
                truncate(f"{analysis_sa.get('mainCategory') or ''} / {analysis_sa.get('subCategory') or ''}", 34),
                short_id(booking.get("owner_account_number"), 16),
                str(len(planning.get("assignedBookingIds") or [])),
            ])
        print_table(
            ["ID", "DUE", "AMOUNT", "NAME", "CATEGORY", "ACCOUNT", "ASSIGNED"],
            rows, right_align=(2,),
        )
        print(f"\n{len(planned)} planned booking(s) (uid={runtime.client.uid}).")
        return 0

    def _create(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        account = resolve_account(analysis, args.account)
        account_number = account["account_number"]
        due = parse_date_arg(args.due, "due")
        name = (args.name or "").strip()
        if not name:
            raise ValueError("Name must not be empty.")
        payload: dict[str, Any] = {
            "dueDate": due,
            "amount": args.amount,
            "name": name,
            "assignedBookingIds": [resolve_booking(analysis, ref)["id"] for ref in args.assigned or []],
            "notApplicableBookingIds": [resolve_booking(analysis, ref)["id"] for ref in args.not_applicable or []],
        }
        if args.sub:
            categories = runtime.analysis.get_categories()
            subcategory, is_custom = resolve_subcategory(
                args.sub, categories, force_custom=bool(args.custom),
            )
            payload["subCategory"] = subcategory
            payload["isCustomCategory"] = bool(is_custom)
        elif args.custom:
            raise ValueError("--custom requires --sub.")
        if args.dry_run:
            path = (
                f"/bac/v4/user/{runtime.client.uid}/account/"
                f"{account_number}/planned-bookings"
            )
            emit_json({"method": "POST", "path": path, "body": payload})
            return 0
        response = runtime.planned.create(account_number, payload)
        new_id = response.get("id") if isinstance(response, dict) else None
        category_error = None
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        if args.sub and new_id and not args.no_analyze:
            updated = bookings_by_id(new_analysis or {}).get(str(new_id)) if new_analysis else None
            analysis_sa = (updated or {}).get("analysisSa") or {}
            applied = (
                analysis_sa.get("subCategory") == payload["subCategory"]
                and bool(analysis_sa.get("subCategoryIsCustom")) == bool(payload.get("isCustomCategory"))
            )
            if not applied:
                try:
                    runtime.bookings.apply_category(
                        str(new_id), payload["subCategory"], bool(payload.get("isCustomCategory")),
                    )
                    runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
                except Exception as exc:
                    category_error = str(exc)
                    eprint(f"Warning: planned booking created, but setting its category failed: {exc}")
        if args.json:
            output: dict[str, Any] = {"response": response, "body": payload}
            if new_id:
                output["bookingId"] = new_id
            if category_error:
                output["categoryError"] = category_error
            emit_json(output)
        else:
            print(f"Created planned booking {new_id or ''}: {json.dumps(payload, ensure_ascii=False)}")
            if category_error:
                eprint("Category was not applied; run `finanzguru categorize <id> --sub ...`.")
        return 0

    def _update(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_planned_booking(analysis, args.booking_id)
        booking_id = booking["id"]
        account_number = booking.get("owner_account_number")
        if not account_number:
            raise RuntimeError(f"Planned booking {booking_id} has no owner_account_number.")
        payload = _planned_payload_from_existing(booking)
        changed: dict[str, Any] = {}
        if args.name is not None:
            if not args.name.strip():
                raise ValueError("Name must not be empty.")
            payload["name"] = args.name.strip()
            changed["name"] = payload["name"]
        if args.amount is not None:
            payload["amount"] = args.amount
            changed["amount"] = args.amount
        if args.due is not None:
            payload["dueDate"] = parse_date_arg(args.due, "due")
            changed["dueDate"] = payload["dueDate"]
        if args.sub is not None:
            categories = runtime.analysis.get_categories()
            subcategory, is_custom = resolve_subcategory(
                args.sub, categories, force_custom=bool(args.custom),
            )
            payload["subCategory"] = subcategory
            payload["isCustomCategory"] = bool(is_custom)
            changed["subCategory"] = subcategory
            changed["isCustomCategory"] = bool(is_custom)
        elif args.custom:
            raise ValueError("--custom requires --sub.")
        if args.clear_category:
            payload.pop("subCategory", None)
            payload.pop("isCustomCategory", None)
            changed["subCategory"] = None
            changed["isCustomCategory"] = None
        if args.assigned is not None:
            payload["assignedBookingIds"] = [resolve_booking(analysis, ref)["id"] for ref in args.assigned]
            changed["assignedBookingIds"] = payload["assignedBookingIds"]
        if args.not_applicable is not None:
            payload["notApplicableBookingIds"] = [
                resolve_booking(analysis, ref)["id"] for ref in args.not_applicable
            ]
            changed["notApplicableBookingIds"] = payload["notApplicableBookingIds"]
        if not changed:
            raise ValueError("Nothing to change. Pass --name/--amount/--due/--sub/--clear-category/...")
        if args.dry_run:
            path = (
                f"/bac/v4/user/{runtime.client.uid}/account/{account_number}"
                f"/planned-bookings/{booking_id}"
            )
            emit_json({"method": "PUT", "path": path, "changes": changed, "body": payload})
            return 0
        response = runtime.planned.update(str(account_number), booking_id, payload)
        category_error = None
        if args.sub is not None:
            try:
                runtime.bookings.apply_category(
                    booking_id, payload["subCategory"], bool(payload.get("isCustomCategory")),
                )
            except Exception as exc:
                category_error = str(exc)
                eprint(f"Warning: planned booking updated, but setting its category failed: {exc}")
        if args.json:
            output: dict[str, Any] = {"bookingId": booking_id, "changes": changed, "response": response}
            if category_error:
                output["categoryError"] = category_error
            emit_json(output)
        else:
            print(f"Updated planned booking {booking_id}: {json.dumps(changed, ensure_ascii=False)}")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _delete(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_planned_booking(analysis, args.booking_id)
        booking_id = booking["id"]
        account_number = booking.get("owner_account_number")
        if not account_number:
            raise RuntimeError(f"Planned booking {booking_id} has no owner_account_number.")
        if args.dry_run:
            path = (
                f"/bac/v4/user/{runtime.client.uid}/account/{account_number}"
                f"/planned-bookings/{booking_id}"
            )
            emit_json({"method": "DELETE", "path": path})
            return 0
        response = runtime.planned.delete(str(account_number), booking_id)
        if args.json:
            emit_json({"deleted": booking_id, "response": response})
        else:
            print(
                f"Deleted planned booking {booking_id} "
                f"({booking.get('counterpartyName') or booking.get('purpose') or ''})."
            )
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0
