"""Contract and booking-group commands."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ..config import CONTRACT_ADD_ACTIONS, EFFECTIVE_FEEDBACKS
from ..domain.resolvers import (
    bookings_by_id,
    group_maps,
    resolve_booking,
    resolve_group,
    resolve_subcategory,
)
from ..formatting import (
    emit_json,
    parse_bool,
    parse_date_arg,
    parse_json_value,
    print_table,
    set_nested,
    short_id,
    truncate,
    unset_nested,
)
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


def _resolve_contract_ref(analysis: dict, contracts: list[dict], ref: str) -> tuple[str, dict | None, dict | None]:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("contract reference must not be empty")
    groups_by_id, _ = group_maps(analysis)
    contract_ids = {contract.get("bookinggroupId") for contract in contracts}
    for contract in contracts:
        if contract.get("bookinggroupId") == raw:
            return raw, contract, groups_by_id.get(raw)
    prefix = [contract_id for contract_id in contract_ids
              if contract_id and contract_id.startswith(raw) and len(raw) >= 4]
    if len(prefix) == 1:
        contract_id = prefix[0]
        contract = next(item for item in contracts if item.get("bookinggroupId") == contract_id)
        return contract_id, contract, groups_by_id.get(contract_id)
    if len(prefix) > 1:
        raise ValueError(f"Ambiguous contract id prefix {raw!r}.")
    group = resolve_group(analysis, raw)
    group_id = group.get("id")
    contract = next((item for item in contracts if item.get("bookinggroupId") == group_id), None)
    return group_id, contract, group


class ContractsCommand(Command):
    name = "contracts"
    aliases = ("contract",)
    help = "View/modify contracts and contract groups"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="contracts_command", metavar="ACTION")

        sub = subparsers.add_parser("list", help="List contracts (merged with booking groups)")
        add_common_arguments(sub)
        sub.add_argument("--search", "-s", default=None, help="Filter by name, receiver, category or id")
        sub.add_argument("--status", choices=["all", "effective", "assumption", "not-effective", "contracts"],
                         default="all", help="Filter by effectiveFeedback (default all)")
        sub.add_argument("--limit", type=int, default=100, help="Maximum rows (default 100; 0 = all)")
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("show", help="Show a contract with its booking group and bookings")
        add_common_arguments(sub)
        sub.add_argument("contract_id", help="Contract bookinggroupId/nHash id, prefix, or group name")
        sub.add_argument("--limit", type=int, default=50, help="Show last N bookings (default 50; 0 = all)")
        sub.set_defaults(handler=self._show)

        sub = subparsers.add_parser("set", help="Update contract userdata (PUT /contracts/{nHashId})")
        add_common_arguments(sub)
        sub.add_argument("contract_id", help="Contract bookinggroupId/nHash id, prefix, or group name")
        sub.add_argument("--cycle", default=None, help="MONTHLY, QUARTERLY, HALF_YEARLY, YEARLY, WEEKLY, ...")
        sub.add_argument("--effective-feedback", default=None, choices=EFFECTIVE_FEEDBACKS)
        sub.add_argument("--subcategory", default=None, help="Contract subcategory key or custom id/label")
        sub.add_argument("--subcategory-custom", dest="subcategory_custom", action="store_true", default=None)
        sub.add_argument("--no-subcategory-custom", dest="subcategory_custom", action="store_false")
        sub.add_argument("--termination-date", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--cancellation-status", default=None, help="e.g. SUBMITTED, CANCELLED, ...")
        sub.add_argument("--amount", type=float, default=None)
        sub.add_argument("--receiver-label", default=None)
        sub.add_argument("--note", default=None)
        sub.add_argument("--monthly-cancelable", type=parse_bool, default=None, metavar="true|false")
        sub.add_argument("--cancellation-doc-stored", type=parse_bool, default=None, metavar="true|false")
        sub.add_argument("--free-contract", type=parse_bool, default=None, metavar="true|false")
        sub.add_argument("--notice-period", default=None, metavar="AMOUNT:UNIT", help="e.g. 3:MONTHS")
        sub.add_argument("--details-json", default=None, metavar="JSON",
                         help="Merge a JSON object into contract details")
        sub.add_argument("--set", action="append", default=None, metavar="PATH=VALUE",
                         help="Set any field/nested field (JSON value), e.g. --set details.LOAN.nominalInterest=1.5")
        sub.add_argument("--unset", action="append", default=None, metavar="PATH", help="Remove a field")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._set)

        sub = subparsers.add_parser("reset", help="Reset contract userdata (DELETE /contracts?bookinggroupIds=...)")
        add_common_arguments(sub)
        sub.add_argument("contract_id", help="Contract bookinggroupId/nHash id, prefix, or group name")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._reset)

        sub = subparsers.add_parser(
            "link", help="Link a booking to a contract/booking group (booking userdata belongsToBG)",
        )
        add_common_arguments(sub)
        sub.add_argument("booking_id")
        sub.add_argument("--group", required=True, help="Group id, prefix or name")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._link)

        sub = subparsers.add_parser("unlink", help="Remove a booking's contract group assignment")
        add_common_arguments(sub)
        sub.add_argument("booking_id")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._unlink)

        sub = subparsers.add_parser("add-booking", help="POST bookinggroup/{group}/add-booking/{booking}/{action}")
        add_common_arguments(sub)
        sub.add_argument("booking_id")
        sub.add_argument("--group", required=True)
        sub.add_argument("--action", default="USER_BOOKING_BELONGS_TO_BG", choices=CONTRACT_ADD_ACTIONS)
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._add_booking)

        sub = subparsers.add_parser("decision", help="GET bookinggroup/{group}/add-booking/{booking} (preview decision)")
        add_common_arguments(sub)
        sub.add_argument("booking_id")
        sub.add_argument("--group", required=True)
        sub.set_defaults(handler=self._decision)

        sub = subparsers.add_parser(
            "validate", help="POST user-bookinggroup/{root} to validate a contract/booking group definition",
        )
        add_common_arguments(sub)
        sub.add_argument("group", help="Root booking group id")
        sub.add_argument("--booking", action="append", default=None, help="Template booking id (repeatable)")
        sub.add_argument("--dry-run", action="store_true")
        sub.set_defaults(handler=self._validate)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError(
            "Pass a contracts action: list, show, set, reset, link, unlink, "
            "add-booking, decision or validate."
        )

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        contracts = runtime.contracts.list()
        groups_by_id, _ = group_maps(analysis)
        custom_labels = {
            sub.get("id"): sub.get("label")
            for entry in runtime.analysis.get_categories()
            for sub in entry.get("subCategories") or [] if sub.get("id")
        }
        search = (args.search or "").casefold().strip()
        rows_data = []
        for contract in contracts:
            contract_id = contract.get("bookinggroupId")
            group = groups_by_id.get(contract_id) or {}
            name = group.get("name") or contract.get("receiverLabel") or group.get("cname") or ""
            cname = group.get("cname") or ""
            subcategory = contract.get("subCategory") or group.get("saSubCategory") or group.get("catSubCategory") or ""
            main = group.get("saMainCategory") or group.get("catMainCategory") or ""
            if str(subcategory) in custom_labels:
                subcategory = f"{custom_labels[str(subcategory)]} (custom)"
            if search:
                haystack = " ".join(
                    str(item) for item in [contract_id, name, cname, subcategory, main, contract.get("receiverLabel")]
                ).casefold()
                if search not in haystack:
                    continue
            effective = contract.get("effectiveFeedback")
            if args.status == "effective" and effective not in ("EFFECTIVE", "EFFECTIVE_ASSUMPTION"):
                continue
            if args.status == "assumption" and effective != "EFFECTIVE_ASSUMPTION":
                continue
            if args.status == "not-effective" and not (effective or "").startswith("NOT_EFFECTIVE"):
                continue
            if args.status == "contracts" and not (group.get("contract") or effective):
                continue
            rows_data.append((contract, group, contract_id, name, main, subcategory))
        rows_data.sort(key=lambda item: (str(item[1].get("since") or "9999"), str(item[3] or "").casefold()))
        total = len(rows_data)
        if args.limit and args.limit > 0:
            rows_data = rows_data[: args.limit]
        if args.json:
            emit_json([{"contract": contract, "group": group}
                       for contract, group, *_ in rows_data])
            return 0
        rows = []
        for contract, group, contract_id, name, main, subcategory in rows_data:
            rows.append([
                short_id(contract_id, 16), truncate(name, 28),
                truncate((main + " / " + subcategory).strip(" /"), 32),
                str(contract.get("cycle") or group.get("cycle") or "-"),
                f"{group.get('amount')}" if group.get("amount") is not None else "-",
                str(group.get("numBookings", "-")),
                str(contract.get("effectiveFeedback") or group.get("effective") or "-"),
                str(group.get("since") or "-"),
            ])
        print_table(
            ["CONTRACT/NGROUP ID", "NAME", "CATEGORY", "CYCLE", "AMOUNT", "BOOKINGS", "EFFECTIVE", "SINCE"],
            rows,
        )
        print(f"\n{len(rows)} of {total} contracts (uid={runtime.client.uid}). Use `contracts show <ID>` for details.")
        return 0

    def _show(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        contracts = runtime.contracts.list()
        groups_by_id, _ = group_maps(analysis)
        custom_labels = {
            sub.get("id"): sub.get("label")
            for entry in runtime.analysis.get_categories()
            for sub in entry.get("subCategories") or [] if sub.get("id")
        }
        contract_id, contract, group = _resolve_contract_ref(analysis, contracts, args.contract_id)
        if group is None:
            group = groups_by_id.get(contract_id)
        if args.json:
            emit_json({"contract": contract, "group": group})
            return 0
        print(f"contract id       {contract_id}")
        if contract:
            print(f"contract userdata {json.dumps(contract, ensure_ascii=False)}")
        else:
            print("contract userdata (none yet - use `contracts set` to create)")
        if group:
            sub_label = group.get("saSubCategory") or group.get("catSubCategory")
            if str(sub_label) in custom_labels:
                sub_label = f"{custom_labels[str(sub_label)]} (custom)"
            print(f"group name        {group.get('name')}  (cname: {group.get('cname')})")
            print(f"root group id     {group.get('rootBookinggroupId')}")
            print(f"category          {group.get('saMainCategory') or group.get('catMainCategory')} / {sub_label}")
            print(f"cycle             {group.get('cycle') or '-'}   amount={group.get('amount')}   "
                  f"bookings={group.get('numBookings')}")
            print(f"contract={group.get('contract')} effective={group.get('effective')} since={group.get('since')} "
                  f"till={group.get('till')} next={group.get('next')}")
            print(f"total costs       {group.get('totalCosts')} over {group.get('totalMonths')} months")
            booking_ids = group.get("bookingIds") or []
            print(f"\n{len(booking_ids)} booking(s) in group:")
            booking_map = bookings_by_id(analysis)
            selected = booking_ids[-args.limit:] if args.limit else booking_ids
            rows = []
            for booking_id in selected:
                booking = booking_map.get(booking_id) or {}
                amount = booking.get("amount")
                rows.append([
                    short_id(booking_id), str(booking.get("booking_date") or "")[:10],
                    f"{amount:,.2f}" if isinstance(amount, (int, float)) else "-",
                    truncate(booking.get("counterpartyName") or booking.get("purpose") or "", 40),
                ])
            print_table(["BOOKING_ID", "DATE", "AMOUNT", "COUNTERPARTY"], rows, right_align=(2,))
        return 0

    def _set(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        contracts = runtime.contracts.list(force=True)
        contract_id, contract, _ = _resolve_contract_ref(analysis, contracts, args.contract_id)
        data = dict(contract or {})
        data.setdefault("bookinggroupId", contract_id)
        changed: dict[str, Any] = {}

        def apply(key: str, value: Any) -> None:
            data[key] = value
            changed[key] = value

        if args.cycle is not None:
            apply("cycle", args.cycle.upper())
        if args.effective_feedback is not None:
            apply("effectiveFeedback", args.effective_feedback.upper())
        if args.subcategory is not None:
            raw = args.subcategory.strip()
            if args.subcategory_custom is True:
                apply("subCategory", raw)
                apply("subCategoryIsCustom", True)
            elif args.subcategory_custom is False:
                apply("subCategory", raw.upper().replace(" ", "_").replace("-", "_"))
                apply("subCategoryIsCustom", False)
            else:
                categories = runtime.analysis.get_categories()
                sub_value, is_custom = resolve_subcategory(raw, categories)
                apply("subCategory", sub_value)
                apply("subCategoryIsCustom", bool(is_custom))
        elif args.subcategory_custom is not None:
            apply("subCategoryIsCustom", bool(args.subcategory_custom))
        if args.termination_date is not None:
            apply("contractTerminationDate", parse_date_arg(args.termination_date, "termination-date"))
        if args.cancellation_status is not None:
            apply("cancellationStatus", args.cancellation_status.upper())
        if args.amount is not None:
            apply("amount", args.amount)
        if args.receiver_label is not None:
            apply("receiverLabel", args.receiver_label)
        if args.note is not None:
            apply("note", args.note)
        if args.monthly_cancelable is not None:
            apply("monthlyCancelable", bool(args.monthly_cancelable))
        if args.cancellation_doc_stored is not None:
            apply("cancellationDocStored", bool(args.cancellation_doc_stored))
        if args.free_contract is not None:
            apply("freeContract", bool(args.free_contract))
        if args.notice_period is not None:
            if ":" not in args.notice_period:
                raise ValueError("--notice-period expects AMOUNT:UNIT, e.g. 3:MONTHS")
            amount_text, unit = args.notice_period.split(":", 1)
            try:
                amount = int(amount_text)
            except ValueError:
                raise ValueError("--notice-period amount must be an integer") from None
            apply("noticePeriod", {"amount": amount, "unit": unit.strip().upper()})
        if args.details_json is not None:
            try:
                parsed = json.loads(args.details_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"--details-json is not valid JSON: {exc}") from None
            if not isinstance(parsed, dict):
                raise ValueError("--details-json must be a JSON object")
            details = dict(data.get("details") or {})
            for key, value in parsed.items():
                if isinstance(value, dict) and isinstance(details.get(key), dict):
                    details[key] = {**details[key], **value}
                else:
                    details[key] = value
            apply("details", details)
        for item in args.set or []:
            if "=" not in item:
                raise ValueError(f"--set expects PATH=VALUE, got {item!r}")
            path, raw = item.split("=", 1)
            value = parse_json_value(raw)
            set_nested(data, path, value)
            set_nested(changed, path, value)
        for path in args.unset or []:
            unset_nested(data, path)
            changed[path] = None

        if not changed:
            raise ValueError(
                "Nothing to change. Pass --cycle/--effective-feedback/--set/... (see `contracts set -h`)."
            )
        if args.dry_run:
            emit_json({"contractId": contract_id, "changes": changed, "body": data})
            return 0
        response = runtime.contracts.put(contract_id, data)
        if args.json:
            emit_json({
                "contractId": contract_id, "changes": changed, "body": data, "response": response,
            })
        else:
            print(f"Updated contract {contract_id}: {json.dumps(changed, ensure_ascii=False)}")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _reset(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        contracts = runtime.contracts.list(force=True)
        contract_id, _, _ = _resolve_contract_ref(analysis, contracts, args.contract_id)
        if args.dry_run:
            emit_json({
                "method": "DELETE",
                "path": f"/bac/v4/user/{runtime.client.uid}/contracts",
                "params": {"bookinggroupIds": contract_id},
            })
            return 0
        response = runtime.contracts.reset(contract_id, contracts)
        if args.json:
            emit_json({"contractId": contract_id, "response": response})
        else:
            print(f"Reset contract userdata for {contract_id}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _link(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_booking(analysis, args.booking_id)
        booking_id = booking["id"]
        group = resolve_group(analysis, args.group)
        group_id = group.get("id")
        existing = runtime.bookings.userdata_map(force=True).get(booking_id) or {}
        new_userdata = {key: value for key, value in existing.items() if key != "id"}
        changes = {"belongsToBG": group_id, "excludedInContract": False}
        new_userdata.update(changes)
        new_userdata["id"] = booking_id
        if args.dry_run:
            emit_json({"bookingId": booking_id, "changes": changes, "body": new_userdata})
            return 0
        response = runtime.bookings.put_userdata(booking_id, new_userdata)
        if args.json:
            emit_json({"bookingId": booking_id, "changes": changes, "response": response})
        else:
            print(f"Linked booking {booking_id} to group {group.get('name')!r} ({group_id}).")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _unlink(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_booking(analysis, args.booking_id)
        booking_id = booking["id"]
        existing = runtime.bookings.userdata_map(force=True).get(booking_id) or {}
        new_userdata = {key: value for key, value in existing.items() if key != "id"}
        new_userdata["belongsToBG"] = None
        new_userdata["id"] = booking_id
        if args.dry_run:
            emit_json({"bookingId": booking_id, "body": new_userdata})
            return 0
        response = runtime.bookings.put_userdata(booking_id, new_userdata)
        if args.json:
            emit_json({"bookingId": booking_id, "response": response})
        else:
            print(f"Removed contract group assignment from booking {booking_id}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _add_booking(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_booking(analysis, args.booking_id)
        group = resolve_group(analysis, args.group)
        group_id = group.get("id")
        booking_id = booking["id"]
        action = args.action.upper()
        if args.dry_run:
            path = (
                f"/bac/v4/user/{runtime.client.uid}/bookinggroup/"
                f"{group_id}/add-booking/{booking_id}/{action}"
            )
            emit_json({"method": "POST", "path": path})
            return 0
        response = runtime.contracts.add_booking(group_id, booking_id, action)
        if args.json:
            emit_json({"response": response})
        else:
            print(f"Applied {action} for booking {booking_id} in group {group_id}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _decision(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = resolve_booking(analysis, args.booking_id)
        group = resolve_group(analysis, args.group)
        response = runtime.contracts.decision(group.get("id"), booking["id"])
        emit_json(response)
        return 0

    def _validate(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        group = resolve_group(analysis, args.group)
        group_id = group.get("id")
        body: dict[str, Any] = {}
        if args.booking:
            body["templateBookingIds"] = [resolve_booking(analysis, ref)["id"] for ref in args.booking]
        if args.dry_run:
            emit_json({
                "method": "POST",
                "path": f"/bac/v4/user/{runtime.client.uid}/user-bookinggroup/{group_id}",
                "body": body,
            })
            return 0
        response = runtime.contracts.validate(group_id, body)
        emit_json(response)
        return 0
