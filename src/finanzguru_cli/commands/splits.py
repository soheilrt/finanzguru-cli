"""Split / unsplit / split listing commands."""

from __future__ import annotations

import argparse
import json
import uuid
from typing import Any

from ..domain.resolvers import bookings_by_id, eff_category, resolve_subcategory
from ..domain.splits import analyze_split
from ..formatting import emit_json, eprint, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


def parse_split_parts(specs: list[str], default_sub: str, default_custom: bool,
                      categories: list[dict]) -> list[dict]:
    parts = []
    for spec in specs:
        bits = spec.split(":")
        if not bits[0].strip():
            raise ValueError(f"Invalid --part {spec!r}; expected AMOUNT[:SUBCATEGORY[:c]]")
        try:
            amount = float(bits[0].replace(",", "."))
        except ValueError:
            raise ValueError(f"Invalid amount in --part {spec!r}") from None
        if amount <= 0:
            raise ValueError(f"Split amount must be positive in --part {spec!r} (sign is derived from the original)")
        if len(bits) >= 2 and bits[1].strip():
            force_custom = len(bits) >= 3 and bits[2].strip().lower() in ("c", "custom", "true", "1", "yes")
            subcategory, is_custom = resolve_subcategory(
                bits[1].strip(), categories, force_custom=force_custom,
            )
        else:
            subcategory, is_custom = default_sub, default_custom
        parts.append({
            "id": str(uuid.uuid4()),
            "amount": round(amount, 2),
            "subCategory": subcategory,
            "subCategoryIsCustom": bool(is_custom),
        })
    return parts


class SplitCommand(Command):
    name = "split"
    help = "Split a booking into parts (PUT split-bookings/{id})"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Booking id or unique prefix (original booking or one of its split children)")
        parser.add_argument("--part", action="append", default=None, metavar="AMOUNT[:SUBCATEGORY[:c]]",
                            help="Split amount (positive) and optional category; 'c' forces custom category. Repeatable.")
        parser.add_argument("--equal", type=int, default=None, metavar="N",
                            help="Split into N equal parts (category inherited)")
        parser.add_argument("--force", action="store_true", help="Replace existing splits")
        add_mutation_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = booking["id"]
        analysis_sa = booking.get("analysisSa") or {}
        split_info = analysis_sa.get("split") or {}
        original_id = split_info.get("parent") or booking_id
        original = bookings_by_id(analysis).get(original_id)
        if original is None:
            raise RuntimeError(f"Original booking {original_id} not found in analysis.")
        original_userdata = runtime.bookings.userdata_map().get(original_id) or {}
        original_sa = original.get("analysisSa") or {}
        split_state = analyze_split(analysis, original, original_userdata)
        if split_state.has_children or split_state.has_userdata_splits or split_state.is_inconsistent:
            if split_state.is_inconsistent:
                issues = "\n".join(f"  - {issue}" for issue in split_state.issues())
                raise RuntimeError(
                    f"Refusing to split {original_id}: existing split state is inconsistent.\n"
                    f"{issues}\nNo changes were made. The server has split children that cannot "
                    "be safely replaced via the API."
                )
            if not args.force:
                count = max(len(split_state.children), len(split_state.userdata_split_ids))
                raise RuntimeError(
                    f"Booking {original_id} already has {count} split(s). "
                    "Use --force to replace them, or `unsplit` to remove them first."
                )

        if args.part:
            specs = list(args.part)
        elif args.equal:
            if args.equal <= 0:
                raise ValueError("--equal must be a positive number of parts")
            total = abs(float(original.get("amount") or 0))
            each = round(total / args.equal, 2)
            specs = [f"{each}"] * args.equal
            difference = round(total - each * args.equal, 2)
            if difference:
                specs[0] = f"{round(each + difference, 2)}"
        else:
            raise ValueError("Pass --part AMOUNT[:SUBCATEGORY[:c]] (repeatable) or --equal N.")

        categories = runtime.analysis.get_categories()
        parts = parse_split_parts(
            specs,
            original_sa.get("subCategory") or "",
            bool(original_sa.get("subCategoryIsCustom")),
            categories,
        )
        sign = -1.0 if float(original.get("amount") or 0) < 0 else 1.0
        for part in parts:
            part["amount"] = round(sign * abs(float(part["amount"])), 2)
        total_parts = round(sum(abs(float(part["amount"])) for part in parts), 2)
        original_abs = abs(float(original.get("amount") or 0))
        if total_parts > original_abs + 0.005:
            raise ValueError(
                f"Split amounts sum to {total_parts:.2f}, which exceeds the original amount {original_abs:.2f}."
            )

        body = {"splits": parts}
        if args.dry_run:
            emit_json({"originalBookingId": original_id, "body": body})
            return 0
        if not args.json:
            print(
                f"Splitting {original_id} (amount {original.get('amount')} {original.get('currency') or 'EUR'}) "
                f"into {len(parts)} part(s), remainder {round(sign * (original_abs - total_parts), 2):.2f}:"
            )
            for part in parts:
                suffix = " (custom)" if part["subCategoryIsCustom"] else ""
                print(f"  {part['id']}  {part['amount']:.2f}  {part['subCategory']}{suffix}")
        response = runtime.bookings.split(original_id, parts)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        state_after = None
        if new_analysis and not args.no_analyze:
            updated_original = bookings_by_id(new_analysis).get(original_id)
            userdata_after = runtime.bookings.userdata_map()
            state_after = analyze_split(
                new_analysis,
                updated_original or original_id,
                userdata_after.get(original_id) or {},
            )
            if state_after.is_inconsistent:
                eprint("Warning: split state is inconsistent after the request:")
                for issue in state_after.issues():
                    eprint(f"  - {issue}")
        if args.json:
            output: dict[str, Any] = {"parts": parts, "response": response}
            if new_analysis:
                output["analysis"] = new_analysis
            if state_after is not None:
                output["splitConsistency"] = state_after.to_dict()
            emit_json(output)
            return 1 if state_after is not None and state_after.is_inconsistent else 0
        if new_analysis:
            analysis_after = new_analysis
        else:
            analysis_after = runtime.analysis.get_analysis(force=True)
        updated_original = bookings_by_id(analysis_after).get(original_id)
        children = (((updated_original or {}).get("analysisSa") or {}).get("split") or {}).get("children") or []
        if children:
            print("Created split booking ids:")
            index = bookings_by_id(analysis_after)
            for child_id in children:
                child = index.get(child_id) or {}
                main, sub, is_custom = eff_category(child)
                print(f"  {child_id}  {child.get('amount')}  {main} / {sub}"
                      f"{' (custom)' if is_custom else ''}")
        if state_after is not None and state_after.is_inconsistent:
            print("\nWARNING: split state is inconsistent after the request; verify with `finanzguru splits`.")
            return 1
        return 0


class UnsplitCommand(Command):
    name = "unsplit"
    help = "Remove all splits from a booking"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Original booking or one of its split children (id or prefix)")
        add_mutation_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        split_info = (booking.get("analysisSa") or {}).get("split") or {}
        original_id = split_info.get("parent") or booking["id"]
        original = bookings_by_id(analysis).get(original_id) or booking
        original_userdata = dict(runtime.bookings.userdata_map().get(original_id) or {})
        split_state = analyze_split(analysis, original, original_userdata)
        if not split_state.has_children and not split_state.has_userdata_splits:
            print(f"Booking {original_id} has no splits.")
            return 0
        if split_state.is_inconsistent:
            issues = "\n".join(f"  - {issue}" for issue in split_state.issues())
            raise RuntimeError(
                f"Refusing to unsplit {original_id}: split state is inconsistent and cannot be "
                f"cleaned safely through the API.\n{issues}\nNo changes were made."
            )
        new_userdata = {key: value for key, value in original_userdata.items() if key != "id"}
        new_userdata["splits"] = []
        new_userdata["id"] = original_id
        if args.dry_run:
            emit_json({"originalBookingId": original_id, "body": new_userdata})
            return 0
        response = runtime.bookings.put_userdata(original_id, new_userdata)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        state_after = None
        if new_analysis and not args.no_analyze:
            updated_original = bookings_by_id(new_analysis).get(original_id)
            userdata_after = runtime.bookings.userdata_map()
            state_after = analyze_split(
                new_analysis,
                updated_original or original_id,
                userdata_after.get(original_id) or {},
            )
        remaining = bool(state_after and state_after.has_children)
        if args.json:
            output: dict[str, Any] = {"response": response}
            if state_after is not None:
                output["splitConsistency"] = state_after.to_dict()
            emit_json(output)
            return 1 if remaining else 0
        if remaining:
            print(
                f"Requested split removal from {original_id}, but split children still remain "
                f"on the server ({len(state_after.children)})."
            )
            for issue in state_after.issues():
                print(f"  - {issue}")
            return 1
        print(f"Removed splits from {original_id}.")
        return 0


class SplitsCommand(Command):
    name = "splits"
    help = "Show the splits of a booking"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Original booking or one of its split children (id or prefix)")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        booking = runtime.bookings.resolve(args.booking_id)
        split_info = (booking.get("analysisSa") or {}).get("split") or {}
        original_id = split_info.get("parent") or booking["id"]
        index = bookings_by_id(analysis)
        original = index.get(original_id) or booking
        original_userdata = runtime.bookings.userdata_map().get(original_id) or {}
        split_state = analyze_split(analysis, original, original_userdata)
        children = ((original.get("analysisSa") or {}).get("split") or {}).get("children") or []
        if args.json:
            emit_json({
                "original": original,
                "userdata": original_userdata,
                "children": [index.get(child_id) for child_id in children],
                "consistency": split_state.to_dict(),
            })
            return 0
        main, sub, is_custom = eff_category(original)
        print(
            f"Original  {original_id}  amount={original.get('amount')} {original.get('currency') or 'EUR'}  "
            f"category={main} / {sub}{' (custom)' if is_custom else ''}"
        )
        if not children and not original_userdata.get("splits"):
            print("No splits.")
            return 0
        rows = []
        for child_id in children:
            child = index.get(child_id) or {}
            child_main, child_sub, child_custom = eff_category(child)
            amount = child.get("amount")
            rows.append([
                short_id(child_id),
                str(child.get("booking_date") or "")[:10],
                f"{amount:,.2f}" if isinstance(amount, (int, float)) else str(amount),
                truncate(f"{child_main} / {child_sub}{'*' if child_custom else ''}", 40),
                truncate(child.get("counterpartyName") or child.get("purpose") or "", 30),
            ])
        if rows:
            print("\nSplit parts:")
            print_table(["ID", "DATE", "AMOUNT", "CATEGORY", "COUNTERPARTY"], rows, right_align=(2,))
        if original_userdata.get("splits"):
            print("\nUserdata splits:", json.dumps(original_userdata.get("splits"), ensure_ascii=False))
        if split_state.is_inconsistent:
            print("\nWARNING: split state is inconsistent:")
            for issue in split_state.issues():
                print(f"  - {issue}")
            print("  The server cannot safely remove untracked split children via the normal API.")
        else:
            print("\nSplit state: consistent.")
        return 0
