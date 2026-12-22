"""Booking categorization and custom-category management commands."""

from __future__ import annotations

import argparse
import uuid

from ..domain.resolvers import bookings_by_id, eff_category, normalize_categories, resolve_subcategory
from ..formatting import emit_json, eprint, print_table
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments


class CategorizeCommand(Command):
    name = "categorize"
    aliases = ("categorise",)
    help = "Change the category of a booking (uses PUT update-category)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("booking_id", help="Booking id or unique prefix")
        parser.add_argument("--sub", required=True,
                            help="Subcategory: system key/label (e.g. RESTAURANT), custom id or custom label")
        parser.add_argument("--main", default=None, help="Optional main-category check (key, custom id or label)")
        parser.add_argument("--custom", action="store_true", help="Treat --sub as a custom subcategory id")
        parser.add_argument("--scope", choices=["booking", "group"], default="booking",
                            help="booking = only this booking (default); group = whole contract/booking group")
        add_mutation_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        booking = runtime.bookings.resolve(args.booking_id)
        booking_id = booking["id"]
        categories = runtime.analysis.get_categories()
        subcategory, is_custom = resolve_subcategory(
            args.sub, categories, force_custom=bool(args.custom),
        )
        if args.main and is_custom:
            for entry in categories:
                if any(item.get("id") == subcategory for item in entry.get("subCategories") or []):
                    actual = (
                        (entry.get("custom") or {}).get("label")
                        if entry.get("custom") else entry.get("systemMainCategory")
                    )
                    allowed = {
                        str(actual or "").casefold(),
                        str(entry.get("systemMainCategory") or "").casefold(),
                        str((entry.get("custom") or {}).get("label") or "").casefold(),
                    }
                    if args.main.casefold() not in allowed:
                        raise ValueError(
                            f"{subcategory} belongs to main category "
                            f"{entry.get('systemMainCategory') or actual}, not {args.main}."
                        )
        preview = runtime.bookings.get_related_category_bookings(booking_id)
        body = {
            "update": "BOOKING_GROUP" if args.scope == "group" else "BOOKING",
            "subCategory": subcategory,
            "subCategoryIsCustom": is_custom,
            "subCategoryCustom": None,
            "concernsSubCategories": preview.get("concernsSubCategories") if preview else None,
        }
        old_main, old_sub, old_custom = eff_category(booking)
        if not args.json:
            print(
                f"Booking {booking_id}: {old_main} / {old_sub}"
                f"{' (custom)' if old_custom else ''} -> {subcategory}"
                f"{' (custom)' if is_custom else ''} [scope={args.scope}]"
            )
            related = preview.get("concernsBookingIds") or []
            if len(related) > 1:
                eprint(
                    f"Note: {len(related)} related bookings share this receiver/category pattern; "
                    f"use --scope group to update the whole contract group."
                )
        if args.dry_run:
            emit_json({"bookingId": booking_id, "body": body})
            return 0
        response = runtime.bookings.apply_category(
            booking_id, subcategory, is_custom, scope=args.scope, preview=preview,
        )
        if args.json:
            emit_json(response)
        else:
            print("Category updated.")
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        if new_analysis and not args.json:
            updated = bookings_by_id(new_analysis).get(booking_id)
            if updated:
                main, sub, custom = eff_category(updated)
                print(f"Now: {main} / {sub}{' (custom)' if custom else ''}")
        return 0


def _find_sub_entry(categories: list[dict], ref: str) -> tuple[int, int, dict]:
    raw = (ref or "").strip()
    exact = []
    prefix = []
    for entry_index, entry in enumerate(categories):
        for sub_index, sub in enumerate(entry.get("subCategories") or []):
            sub_id = str(sub.get("id") or "")
            if sub_id == raw:
                exact.append((entry_index, sub_index, sub))
            elif len(raw) >= 6 and sub_id.startswith(raw):
                prefix.append((entry_index, sub_index, sub))
    if len(exact) == 1:
        return exact[0]
    if len(prefix) == 1:
        return prefix[0]
    if len(prefix) > 1:
        raise ValueError(f"Ambiguous custom category id prefix {raw!r}.")
    raise ValueError(f"Custom subcategory {raw!r} not found. Run `finanzguru categories list`.")


def _find_main_entry(categories: list[dict], ref: str) -> tuple[int, dict]:
    raw = (ref or "").strip()
    for entry_index, entry in enumerate(categories):
        custom = entry.get("custom")
        if custom and (
            custom.get("id") == raw
            or (len(raw) >= 6 and str(custom.get("id", "")).startswith(raw))
        ):
            return entry_index, entry
        if entry.get("systemMainCategory") and str(entry.get("systemMainCategory")).casefold() == raw.casefold():
            return entry_index, entry
    for entry_index, entry in enumerate(categories):
        custom = entry.get("custom")
        if custom and (custom.get("label") or "").casefold() == raw.casefold():
            return entry_index, entry
    raise ValueError(
        f"Custom main category {raw!r} not found (system categories without custom subcategories are "
        "not listed by GET /custom-categories)."
    )


def _parse_category_ref(value: str, categories: list[dict], *, custom: bool, name: str = "--from") -> dict:
    raw = (value or "").strip()
    if not raw:
        raise ValueError(f"{name} must not be empty")
    if custom:
        sub, is_custom = resolve_subcategory(raw, categories, force_custom=True)
        if not is_custom:
            raise ValueError(f"{name}: not a custom category: {raw!r}")
        known = any(str(sub_item.get("id")) == sub
                    for entry in categories for sub_item in entry.get("subCategories") or [])
        if not known:
            raise ValueError(f"{name}: custom category {sub!r} not found")
        return {"subCategory": sub, "isCustomCategory": True}
    sub = raw.upper().replace(" ", "_").replace("-", "_")
    return {"subCategory": sub, "isCustomCategory": False}


class CategoriesCommand(Command):
    name = "categories"
    aliases = ("custom-categories",)
    help = "Manage custom categories"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="categories_command", metavar="ACTION")

        sub = subparsers.add_parser("list", help="List custom categories (main + subcategory ids)")
        add_common_arguments(sub)
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("add-sub", help="Add a custom subcategory")
        add_common_arguments(sub)
        sub.add_argument("label")
        sub.add_argument("--main", required=True,
                         help="System main category key or custom main category id/label")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._add_sub)

        sub = subparsers.add_parser("rename-sub", help="Rename a custom subcategory")
        add_common_arguments(sub)
        sub.add_argument("sub_id", help="Custom subcategory id or unique prefix")
        sub.add_argument("--label", required=True)
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._rename_sub)

        sub = subparsers.add_parser("delete-sub", help="Delete a custom subcategory")
        add_common_arguments(sub)
        sub.add_argument("sub_id", help="Custom subcategory id or unique prefix")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._delete_sub)

        sub = subparsers.add_parser("add-main", help="Create a custom main category with subcategory(ies)")
        add_common_arguments(sub)
        sub.add_argument("label")
        sub.add_argument("--icon", default=None)
        sub.add_argument("--sub", action="append", default=[], metavar="LABEL",
                         help="Subcategory label (repeatable, at least one)")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._add_main)

        sub = subparsers.add_parser("rename-main", help="Rename/change icon of a custom main category")
        add_common_arguments(sub)
        sub.add_argument("main", help="Custom main category id or label")
        sub.add_argument("--label", default=None)
        sub.add_argument("--icon", default=None)
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._rename_main)

        sub = subparsers.add_parser("delete-main", help="Delete a custom main category")
        add_common_arguments(sub)
        sub.add_argument("main", help="Custom main category id or label")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._delete_main)

        sub = subparsers.add_parser(
            "migrate", help="Move all bookings from one subcategory to another (PUT change-category)",
        )
        add_common_arguments(sub)
        sub.add_argument("--from", dest="from_cat", required=True, help="Source subcategory key or custom id/label")
        sub.add_argument("--to", dest="to_cat", required=True, help="Target subcategory key or custom id/label")
        sub.add_argument("--from-custom", action="store_true")
        sub.add_argument("--to-custom", action="store_true")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._migrate)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError(
            "Pass a categories action: list, add-sub, rename-sub, delete-sub, "
            "add-main, rename-main, delete-main or migrate."
        )

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = runtime.categories.list()
        if args.json:
            emit_json(categories)
            return 0
        if not categories:
            print("(no custom categories)")
            return 0
        rows = []
        for entry in categories:
            custom = entry.get("custom")
            main = f"{custom.get('label')} [{custom.get('id')}]" if custom else str(entry.get("systemMainCategory"))
            for sub in entry.get("subCategories") or []:
                rows.append([main, sub.get("id"), sub.get("label") or ""])
        print_table(["MAIN CATEGORY", "SUBCATEGORY_ID", "LABEL"], rows)
        return 0

    def _add_sub(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        label = args.label.strip()
        if not label:
            raise ValueError("Label must not be empty.")
        main_ref = args.main.strip()
        target = None
        for entry in categories:
            custom = entry.get("custom")
            if (
                custom and (
                    custom.get("id") == main_ref
                    or (custom.get("label") or "").casefold() == main_ref.casefold()
                )
            ) or (entry.get("systemMainCategory") or "").casefold() == main_ref.casefold():
                target = entry
                break
        if target is None:
            if main_ref.replace("_", "").isalnum():
                target = {"systemMainCategory": main_ref.upper(), "custom": None, "subCategories": []}
                categories.append(target)
            else:
                raise ValueError(
                    f"Main category {main_ref!r} not found. Use a system main category key "
                    "(e.g. SONSTIGE_AUSGABEN) or an existing custom main category id/label "
                    "(see `categories list`)."
                )
        for sub in target.get("subCategories") or []:
            if (sub.get("label") or "").strip().casefold() == label.casefold():
                raise RuntimeError(
                    f"Subcategory {label!r} already exists in this main category ({sub.get('id')})."
                )
        new_sub = {"id": str(uuid.uuid4()), "label": label}
        target["subCategories"] = list(target.get("subCategories") or []) + [new_sub]
        if args.dry_run:
            emit_json({"categories": normalize_categories(categories)})
            return 0
        runtime.categories.put(categories)
        if args.json:
            emit_json({"created": new_sub})
        else:
            main_label = target.get("systemMainCategory") or (target.get("custom") or {}).get("label")
            print(f"Added custom subcategory {label!r} -> {new_sub['id']} under {main_label}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _rename_sub(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        entry_index, sub_index, sub = _find_sub_entry(categories, args.sub_id)
        label = args.label.strip()
        if not label:
            raise ValueError("Label must not be empty.")
        new_sub = dict(sub)
        new_sub["label"] = label
        subs = list(categories[entry_index].get("subCategories") or [])
        subs[sub_index] = new_sub
        categories[entry_index] = dict(categories[entry_index], subCategories=subs)
        if args.dry_run:
            emit_json({"categories": normalize_categories(categories)})
            return 0
        runtime.categories.put(categories)
        if args.json:
            emit_json({"updated": new_sub})
        else:
            print(f"Renamed custom subcategory {sub.get('id')}: {sub.get('label')!r} -> {label!r}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _delete_sub(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        _, _, sub = _find_sub_entry(categories, args.sub_id)
        sub_id = sub["id"]
        filtered = []
        for entry in categories:
            subs = [item for item in (entry.get("subCategories") or []) if item.get("id") != sub_id]
            filtered.append(dict(entry, subCategories=subs))
        if args.dry_run:
            emit_json({"wouldDelete": sub, "categories": normalize_categories(filtered)})
            return 0
        response = runtime.categories.delete_sub(sub_id)
        runtime.categories.put(filtered)
        if args.json:
            emit_json({"deleted": sub, "response": response})
        else:
            print(f"Deleted custom subcategory {sub.get('label')!r} ({sub_id}).")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _add_main(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        label = args.label.strip()
        if not label:
            raise ValueError("Label must not be empty.")
        if any((entry.get("custom") or {}).get("label", "").casefold() == label.casefold()
               for entry in categories):
            raise RuntimeError(f"Custom main category {label!r} already exists.")
        main_id = str(uuid.uuid4())
        subs = [
            {"id": str(uuid.uuid4()), "label": sub_label.strip()}
            for sub_label in args.sub or [] if sub_label.strip()
        ]
        if not subs:
            raise ValueError(
                "A custom main category needs at least one subcategory; pass --sub LABEL (repeatable)."
            )
        entry = {
            "systemMainCategory": None,
            "custom": {"id": main_id, "label": label, "icon": args.icon or "📁"},
            "subCategories": subs,
        }
        categories.append(entry)
        if args.dry_run:
            emit_json({"categories": normalize_categories(categories)})
            return 0
        runtime.categories.put(categories)
        if args.json:
            emit_json({"created": entry})
        else:
            print(f"Created custom main category {label!r} ({main_id}) with {len(subs)} subcategory(ies).")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _rename_main(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        entry_index, entry = _find_main_entry(categories, args.main)
        custom = dict(entry.get("custom") or {})
        if not custom.get("id"):
            raise ValueError("Only custom main categories can be renamed (system categories are fixed).")
        if args.label is not None:
            if not args.label.strip():
                raise ValueError("Label must not be empty.")
            custom["label"] = args.label.strip()
        if args.icon is not None:
            custom["icon"] = args.icon
        categories[entry_index] = dict(entry, custom=custom)
        if args.dry_run:
            emit_json({"categories": normalize_categories(categories)})
            return 0
        runtime.categories.put(categories)
        if args.json:
            emit_json({"updated": custom})
        else:
            print(f"Updated custom main category {custom.get('label')!r} ({custom.get('id')}).")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _delete_main(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = [dict(entry) for entry in runtime.categories.list(force=True)]
        entry_index, entry = _find_main_entry(categories, args.main)
        custom = entry.get("custom") or {}
        if not custom.get("id"):
            raise ValueError("Only custom main categories can be deleted.")
        main_id = custom["id"]
        filtered = [item for index, item in enumerate(categories) if index != entry_index]
        if args.dry_run:
            emit_json({"wouldDelete": custom, "categories": normalize_categories(filtered)})
            return 0
        response = runtime.categories.delete_main(main_id)
        runtime.categories.put(filtered)
        if args.json:
            emit_json({"deleted": custom, "response": response})
        else:
            print(f"Deleted custom main category {custom.get('label')!r} ({main_id}).")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0

    def _migrate(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        categories = runtime.categories.list()
        from_cat = _parse_category_ref(args.from_cat, categories, custom=args.from_custom, name="--from")
        to_cat = _parse_category_ref(args.to_cat, categories, custom=args.to_custom, name="--to")
        body = {"fromCat": from_cat, "toCat": to_cat}
        if args.dry_run:
            emit_json(body)
            return 0
        response = runtime.categories.migrate(from_cat, to_cat)
        if args.json:
            emit_json(response)
        else:
            print(f"Requested category migration {from_cat['subCategory']} -> {to_cat['subCategory']}.")
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        return 0
