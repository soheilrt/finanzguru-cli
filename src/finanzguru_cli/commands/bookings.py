"""Booking listing, details and userdata mutation commands."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ..domain.resolvers import (
    bookings_by_id,
    contract_for_group,
    eff_category,
    find_group_for_booking,
    group_maps,
    resolve_group,
    resolve_tag,
    tag_names_for,
)
from ..domain.splits import analyze_split
from ..domain.transfers import (
    booking_transfer_info,
    build_balance_ext_updates,
)
from ..domain.views import booking_to_dict
from ..formatting import (
    emit_json,
    parse_date_arg,
    parse_json_value,
    print_table,
    short_id,
    truncate,
)
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


class BookingsCommand(Command):
    name = "bookings"
    aliases = ("tx", "transactions", "ls")
    help = "List / search transactions"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--search", "-s", default=None, help="Search counterparty, purpose, category, note, tags, id")
        parser.add_argument("--from", dest="date_from", default=None, metavar="YYYY-MM-DD", help="From date (inclusive)")
        parser.add_argument("--to", dest="date_to", default=None, metavar="YYYY-MM-DD", help="To date (inclusive)")
        parser.add_argument("--main", default=None, help="Main category key (e.g. ESSEN_TRINKEN)")
        parser.add_argument("--sub", default=None, help="Subcategory key, custom id or custom label")
        parser.add_argument("--account", default=None, help="Account number, name, bank or type substring")
        parser.add_argument("--tag", default=None, help="Only bookings with this tag (name or id)")
        parser.add_argument("--type", choices=["all", "income", "expense"], default="all",
                            help="Amount sign filter")
        parser.add_argument("--min-amount", type=float, default=None, help="Minimum signed amount")
        parser.add_argument("--max-amount", type=float, default=None, help="Maximum signed amount")
        parser.add_argument("--contract", choices=["all", "yes", "no"], default="all",
                            help="Only/no bookings in a contract group")
        parser.add_argument("--group", default=None,
                            help="Only bookings of this contract/booking group (id, prefix or name)")
        parser.add_argument("--limit", type=int, default=30,
                            help="Maximum rows (default 30; use --all or --limit 0 for all)")
        parser.add_argument("--all", action="store_true", help="Show all matching rows")
        parser.add_argument("--offset", type=int, default=0, help="Skip first N rows after sorting")
        parser.add_argument("--sort", choices=["date", "amount"], default="date", help="Sort field (default date)")
        parser.add_argument("--asc", action="store_true", help="Sort ascending (default descending)")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        userdata_list = runtime.analysis.get_userdata()
        tags_list = runtime.analysis.get_tags()
        userdata_map = {item.get("id"): item for item in userdata_list if item.get("id")}
        tags_by_id = {tag.get("id"): tag for tag in tags_list if tag.get("id")}
        groups_by_id, booking_to_group = group_maps(analysis)

        date_from = parse_date_arg(args.date_from, "from")
        date_to = parse_date_arg(args.date_to, "to")

        tag_filter_id = resolve_tag(tags_list, args.tag)["id"] if args.tag else None
        group_filter_id = resolve_group(analysis, args.group)["id"] if args.group else None

        account_tokens: set[str] | None = None
        if args.account:
            reference = args.account.casefold()
            account_tokens = {
                str(account.get("account_number"))
                for account in analysis.get("accounts") or []
                if reference in " ".join(
                    str(account.get(key) or "")
                    for key in ("account_number", "name", "bank_name", "type")
                ).casefold()
            }
        search = (args.search or "").casefold().strip()
        main_filter = (args.main or "").strip().upper()
        sub_filter = (args.sub or "").strip().casefold()

        results = []
        for booking in analysis.get("bookings") or []:
            booking_id = booking.get("id")
            userdata = userdata_map.get(booking_id) or {}
            analysis_sa = booking.get("analysisSa") or {}
            main, sub, _ = eff_category(booking)
            booking_date = str(booking.get("booking_date") or booking.get("timestamp") or "")[:10]
            if date_from and booking_date < date_from:
                continue
            if date_to and booking_date > date_to:
                continue
            amount = booking.get("amount") or 0
            if args.type == "income" and amount <= 0:
                continue
            if args.type == "expense" and amount >= 0:
                continue
            if args.min_amount is not None and amount < args.min_amount:
                continue
            if args.max_amount is not None and amount > args.max_amount:
                continue
            if account_tokens is not None and str(booking.get("owner_account_number")) not in account_tokens:
                continue
            if main_filter and main.upper() != main_filter:
                continue
            if sub_filter and sub.casefold() != sub_filter:
                continue
            if tag_filter_id and tag_filter_id not in (userdata.get("tagIds") or []):
                continue
            group = find_group_for_booking(analysis, userdata, booking_id, groups_by_id, booking_to_group)
            if args.contract in ("yes", "no"):
                is_contract = bool(group and group.get("contract"))
                if args.contract == "yes" and not is_contract:
                    continue
                if args.contract == "no" and is_contract:
                    continue
            if group_filter_id:
                if group is None:
                    continue
                if group.get("id") != group_filter_id and group.get("rootBookinggroupId") != group_filter_id:
                    continue
            if search:
                haystack_parts = [
                    booking_id, booking.get("counterpartyName"), booking.get("purpose"),
                    (booking.get("counterparty") or {}).get("name"), analysis_sa.get("receiverLabel"),
                    main, sub, userdata.get("note"), group.get("name") if group else "",
                ]
                haystack_parts.extend(tag_names_for(userdata, tags_by_id))
                haystack = " ".join(str(part) for part in haystack_parts if part).casefold()
                if search not in haystack:
                    continue
            results.append((booking, userdata, group))

        if args.sort == "amount":
            results.sort(
                key=lambda item: (item[0].get("amount") or 0, str(item[0].get("booking_date") or "")),
                reverse=not args.asc,
            )
        else:
            results.sort(
                key=lambda item: (
                    str(item[0].get("booking_date") or item[0].get("timestamp") or ""),
                    str(item[0].get("id") or ""),
                ),
                reverse=not args.asc,
            )

        total = len(results)
        if args.offset:
            results = results[args.offset:]
        if not args.all and args.limit is not None:
            results = results[: args.limit]

        if args.json:
            contracts_list = runtime.analysis.get_contracts()
            output = []
            for booking, userdata, group in results:
                contract = contract_for_group(contracts_list, group.get("id")) if group else None
                output.append(booking_to_dict(booking, userdata, group, tags_by_id, contract))
            emit_json(output)
            return 0

        rows = []
        for booking, userdata, group in results:
            main, sub, is_custom = eff_category(booking)
            category = f"{main} / {sub}" + ("*" if is_custom else "")
            amount = booking.get("amount") or 0
            counterparty = (
                booking.get("counterpartyName")
                or (booking.get("counterparty") or {}).get("name")
                or booking.get("purpose")
                or ""
            )
            group_name = ""
            if group:
                group_name = ("CONTRACT " if group.get("contract") else "") + str(group.get("name") or "")
            notes = []
            if userdata.get("note"):
                notes.append(str(userdata.get("note")))
            tag_names = tag_names_for(userdata, tags_by_id)
            if tag_names:
                notes.append("#" + ",".join(tag_names))
            rows.append([
                short_id(booking.get("id")),
                str(booking.get("booking_date") or booking.get("timestamp") or "")[:10],
                f"{amount:,.2f}",
                truncate(category, 34),
                truncate(counterparty, 30),
                truncate(group_name, 22),
                truncate(" ".join(notes), 30),
            ])
        print_table(
            ["ID", "DATE", "AMOUNT", "CATEGORY", "COUNTERPARTY", "GROUP/CONTRACT", "NOTE/TAGS"],
            rows, right_align=(2,),
        )
        print(f"\n{len(results)} of {total} matching bookings (uid={runtime.client.uid}).")
        return 0


class ShowCommand(Command):
    name = "show"
    aliases = ("get",)
    help = "Show one booking with userdata, tags, split and contract info"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Booking id or unique prefix (>= 4 chars)")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = booking["id"]
        userdata_map = runtime.bookings.userdata_map()
        userdata = userdata_map.get(booking_id)
        tags_list = runtime.analysis.get_tags()
        tags_by_id = {tag.get("id"): tag for tag in tags_list if tag.get("id")}
        groups_by_id, booking_to_group = group_maps(analysis)
        group = find_group_for_booking(analysis, userdata, booking_id, groups_by_id, booking_to_group)
        contracts_list = runtime.analysis.get_contracts() if group else []
        contract = contract_for_group(contracts_list, group.get("id")) if group else None
        combined = booking_to_dict(booking, userdata, group, tags_by_id, contract)
        analysis_sa = booking.get("analysisSa") or {}
        booking_index = bookings_by_id(analysis)
        transfer = booking_transfer_info(booking, booking_index, userdata)
        combined["transfer"] = transfer
        split = analysis_sa.get("split") or {}
        split_state = None
        if split:
            parent_id = split.get("parent") or booking_id
            parent_booking = booking_index.get(parent_id) or booking
            parent_userdata = userdata_map.get(parent_id) or {}
            split_state = analyze_split(analysis, parent_booking, parent_userdata)
            combined["splitConsistency"] = split_state.to_dict()
        if args.json:
            emit_json(combined)
            return 0
        print(f"id                {booking_id}")
        print(f"date              {str(booking.get('booking_date') or booking.get('timestamp') or '')[:10]}")
        print(f"amount            {booking.get('amount')} {booking.get('currency') or 'EUR'}")
        print(f"status/source     {booking.get('status')} / {booking.get('source')}")
        print(f"account           {booking.get('owner_account_number')}")
        print(f"counterparty      {booking.get('counterpartyName') or ''}")
        print(f"purpose           {truncate(booking.get('purpose') or '', 120)}")
        print(f"category          {combined['mainCategory']} / {combined['subCategory']}"
              + (" (custom)" if combined["subCategoryIsCustom"] else ""))
        print(f"balanceExt        {'yes' if analysis_sa.get('balanceExt') else 'no'}")
        if transfer.get("paired"):
            partner = transfer.get("partner") or {}
            print(
                f"transfer          partner={transfer.get('counterBookingId')} "
                f"date={partner.get('date') or '-'} "
                f"amount={partner.get('amount')} "
                f"counterparty={partner.get('counterparty') or '-'}"
            )
        elif transfer.get("storedCounterBookingId"):
            print(
                f"transfer          stored counterBookingId={transfer.get('storedCounterBookingId')} "
                "(not yet reflected in analysis)"
            )
        elif transfer.get("balanceExt"):
            print("transfer          standalone balance-external (no counter booking)")
        print(f"excludedInMAI     {'yes' if analysis_sa.get('excludedInMAI') else 'no'}")
        print(f"excludedInContract {'yes' if analysis_sa.get('excludedInContract') else 'no'}")
        if group:
            print(f"group             {group.get('name')}  id={group.get('id')}  contract={group.get('contract')}  "
                  f"effective={group.get('effective')}  cycle={group.get('cycle')}  "
                  f"bookings={group.get('numBookings')}")
        if contract:
            print(f"contract userdata effectiveFeedback={contract.get('effectiveFeedback')} "
                  f"cycle={contract.get('cycle')} status={contract.get('cancellationStatus')} "
                  f"termination={contract.get('contractTerminationDate')}")
        if split:
            print(f"split             remaining={split.get('remainingBooking')} parent={split.get('parent')} "
                  f"children={split.get('children') or []}")
            if split_state is not None and split_state.is_inconsistent:
                print("split warning     split state is INCONSISTENT:")
                for issue in split_state.issues():
                    print(f"                  - {issue}")
        refund = analysis_sa.get("refund") or {}
        if refund:
            combined["refund"] = refund
            print(f"refund            original={refund.get('originalBookingId') or '-'} "
                  f"refunds={refund.get('refundBookingIds') or []} "
                  f"auto={'yes' if refund.get('connectedAutomatically') else 'no'} "
                  f"potential={refund.get('potentialOriginalBookingIds') or []}")
        print(f"tags              {', '.join(combined['tags']) or '-'}")
        print(f"note              {(userdata or {}).get('note') or '-'}")
        if userdata:
            extra = {
                key: value for key, value in userdata.items()
                if key not in ("id", "tagIds", "note") and value not in (None, [], False)
            }
            if extra:
                print(f"userdata          {json.dumps(extra, ensure_ascii=False)}")
        return 0


class EditCommand(Command):
    name = "edit"
    help = "Modify a booking's userdata (note, tags, exclusions, contract group, raw fields)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Booking id or unique prefix")
        parser.add_argument("--note", default=None, help="Set the note")
        parser.add_argument("--clear-note", action="store_true", help="Remove the note")
        parser.add_argument("--tag", action="append", default=None, metavar="TAG",
                            help="Add a tag (name or id; repeatable)")
        parser.add_argument("--untag", action="append", default=None, metavar="TAG",
                            help="Remove a tag (name or id; repeatable)")
        parser.add_argument("--tags", default=None, metavar="A,B,C",
                            help="Set the exact tag list (comma-separated names/ids; '' clears)")
        parser.add_argument("--exclude-mai", dest="excluded_mai", action="store_true", default=None,
                            help="Exclude the booking from 'available income' (MAI)")
        parser.add_argument("--include-mai", dest="excluded_mai", action="store_false",
                            help="Include in MAI again")
        parser.add_argument("--exclude-contract", dest="excluded_contract", action="store_true", default=None,
                            help="Exclude the booking from contract recognition")
        parser.add_argument("--include-contract", dest="excluded_contract", action="store_false")
        parser.add_argument("--balance-ext", dest="balance_ext", action="store_true", default=None,
                            help="Mark as balance-external/transfer (clears any counter-booking link)")
        parser.add_argument("--no-balance-ext", dest="balance_ext", action="store_false",
                            help="Clear balance-external/transfer marking and any counter-booking link")
        parser.add_argument("--exclude-prediction", dest="excluded_prediction", action="store_true", default=None,
                            help="Exclude the booking from predictions (PUT exclude-prediction)")
        parser.add_argument("--include-prediction", dest="excluded_prediction", action="store_false",
                            help="Include the booking in predictions again")
        parser.add_argument("--group", default=None, metavar="GROUP",
                            help="Link the booking to a contract/booking group")
        parser.add_argument("--remove-group", action="store_true",
                            help="Clear the booking's contract group assignment")
        parser.add_argument("--set", action="append", default=None, metavar="KEY=VALUE",
                            help="Set any raw booking-userdata field (VALUE parsed as JSON if possible; repeatable)")
        parser.add_argument("--unset", action="append", default=None, metavar="KEY",
                            help="Remove a raw userdata field")
        add_mutation_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = booking["id"]
        userdata_map = runtime.bookings.userdata_map()
        existing = dict(userdata_map.get(booking_id) or {})
        tags_list = runtime.analysis.get_tags()
        new_userdata = {key: value for key, value in existing.items() if key != "id"}
        changed: dict[str, Any] = {}
        prediction_changed: bool | None = None
        collateral_updates: dict[str, dict] = {}

        if args.note is not None:
            new_userdata["note"] = args.note
            changed["note"] = args.note
        if args.clear_note:
            new_userdata["note"] = None
            changed["note"] = None
        if args.excluded_mai is not None:
            new_userdata["excludedInMAI"] = bool(args.excluded_mai)
            changed["excludedInMAI"] = bool(args.excluded_mai)
        if args.excluded_contract is not None:
            new_userdata["excludedInContract"] = bool(args.excluded_contract)
            changed["excludedInContract"] = bool(args.excluded_contract)
        if args.balance_ext is not None:
            for item in args.set or []:
                if "=" in item and item.split("=", 1)[0].strip() in ("balanceExt", "counterBookingId"):
                    raise ValueError(
                        "Use --balance-ext/--no-balance-ext or `finanzguru transfers` "
                        "instead of raw --set for transfer fields."
                    )
            value = bool(args.balance_ext)
            transfer_updates = build_balance_ext_updates(
                analysis, booking, value, userdata_map,
            )
            collateral_updates = {
                item_id: update
                for item_id, update in transfer_updates.items()
                if item_id != booking_id
            }
            new_userdata["balanceExt"] = value
            if "counterBookingId" in new_userdata:
                new_userdata.pop("counterBookingId", None)
                changed["counterBookingId"] = None
            changed["balanceExt"] = value
        if args.excluded_prediction is not None:
            prediction_changed = bool(args.excluded_prediction)
            changed["excludedInPredictions"] = prediction_changed

        tag_options_used = args.tags is not None or bool(args.tag) or bool(args.untag)
        if tag_options_used:
            if args.tags is not None:
                if args.tags.strip() == "":
                    tag_ids: list[str] = []
                else:
                    tag_ids = []
                    for part in args.tags.split(","):
                        part = part.strip()
                        if part:
                            tag_id = resolve_tag(tags_list, part)["id"]
                            if tag_id not in tag_ids:
                                tag_ids.append(tag_id)
            else:
                tag_ids = list(new_userdata.get("tagIds") or [])
            for reference in args.tag or []:
                tag_id = resolve_tag(tags_list, reference)["id"]
                if tag_id not in tag_ids:
                    tag_ids.append(tag_id)
            for reference in args.untag or []:
                tag_id = resolve_tag(tags_list, reference)["id"]
                tag_ids = [item for item in tag_ids if item != tag_id]
            new_userdata["tagIds"] = tag_ids
            changed["tagIds"] = tag_ids

        if args.group:
            group = resolve_group(analysis, args.group)
            new_userdata["belongsToBG"] = group.get("id")
            new_userdata["excludedInContract"] = False
            changed["belongsToBG"] = group.get("id")
            changed["excludedInContract"] = False
        if args.remove_group:
            new_userdata["belongsToBG"] = None
            changed["belongsToBG"] = None

        for item in args.set or []:
            if "=" not in item:
                raise ValueError(f"--set expects KEY=VALUE, got {item!r}")
            key, raw = item.split("=", 1)
            new_userdata[key] = parse_json_value(raw)
            changed[key] = new_userdata[key]
        for key in args.unset or []:
            new_userdata.pop(key, None)
            changed[key] = None

        if not changed:
            raise ValueError("Nothing to change. Pass --note/--tag/--exclude-mai/... (see `finanzguru edit -h`).")

        userdata_changed = any(key != "excludedInPredictions" for key in changed)
        if userdata_changed:
            new_userdata["id"] = booking_id
        if args.dry_run:
            output: dict[str, Any] = {"bookingId": booking_id, "changes": changed}
            if userdata_changed:
                output["body"] = new_userdata
            if collateral_updates:
                output["collateralPath"] = f"/bac/v4/user/{runtime.client.uid}/bookings-userdata"
                output["collateralUpdates"] = collateral_updates
            if prediction_changed is not None:
                output["predictionBody"] = {"excludedInPredictions": prediction_changed}
            emit_json(output)
            return 0

        response = None
        prediction_response = None
        collateral_response = None
        if collateral_updates:
            collateral_response = runtime.bookings.patch_userdata(collateral_updates)
        if userdata_changed:
            response = runtime.bookings.put_userdata(booking_id, new_userdata)
        if prediction_changed is not None:
            prediction_response = runtime.bookings.exclude_from_prediction(booking_id, prediction_changed)
        if args.json:
            output = {"bookingId": booking_id, "changes": changed}
            if userdata_changed:
                output["userdata"] = new_userdata
                output["response"] = response
            if collateral_updates:
                output["collateralUpdates"] = collateral_updates
                output["collateralResponse"] = collateral_response
            if prediction_changed is not None:
                output["predictionResponse"] = prediction_response
            emit_json(output)
        else:
            rendered = ", ".join(
                f"{key}={json.dumps(value, ensure_ascii=False)}" for key, value in changed.items()
            )
            print(f"Updated {booking_id}: {rendered}")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0


class PredictCommand(Command):
    name = "predict"
    help = "Correct a booking prediction (PUT update-prediction)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Booking id or unique prefix")
        parser.add_argument("--amount", type=float, default=None, help="Corrected predicted amount")
        parser.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="Corrected predicted booking date")
        add_mutation_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = booking["id"]
        body: dict[str, Any] = {}
        if args.amount is not None:
            body["predictedAmount"] = args.amount
        if args.date is not None:
            body["predictedBookingDate"] = parse_date_arg(args.date, "date")
        if not body:
            raise ValueError("Nothing to change. Pass --amount and/or --date.")
        if args.dry_run:
            emit_json({"bookingId": booking_id, "body": body})
            return 0
        response = runtime.bookings.update_prediction(booking_id, body)
        if args.json:
            emit_json({"bookingId": booking_id, "body": body, "response": response})
        else:
            print(f"Updated prediction for {booking_id}: {json.dumps(body, ensure_ascii=False)}")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0
