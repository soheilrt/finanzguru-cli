"""Tag / collection management commands."""

from __future__ import annotations

import argparse
import uuid
from datetime import datetime, timezone
from typing import Any

from ..config import TAG_COLORS
from ..domain.resolvers import resolve_tag
from ..formatting import emit_json, eprint, parse_date_arg, print_table, truncate
from .base import Command, Runtime
from .common import add_common_arguments


class TagsCommand(Command):
    name = "tags"
    help = "Manage tags/collections"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="tags_command", metavar="ACTION")

        sub = subparsers.add_parser("list", help="List tags")
        add_common_arguments(sub)
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("create", help="Create a tag")
        add_common_arguments(sub)
        sub.add_argument("name")
        sub.add_argument("--emoji", default=None)
        sub.add_argument("--color", default=None, help="Tag color: " + ", ".join(TAG_COLORS))
        sub.add_argument("--start", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--end", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--auto-add", action="store_true", help="Automatically add new matching bookings")
        sub.add_argument("--allow-duplicate", action="store_true")
        sub.add_argument("--dry-run", action="store_true")
        sub.set_defaults(handler=self._create)

        sub = subparsers.add_parser("update", help="Update a tag")
        add_common_arguments(sub)
        sub.add_argument("tag", help="Tag id or name")
        sub.add_argument("--name", default=None)
        sub.add_argument("--emoji", default=None)
        sub.add_argument("--color", default=None)
        sub.add_argument("--start", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--end", default=None, metavar="YYYY-MM-DD")
        sub.add_argument("--auto-add", dest="auto_add", action="store_true", default=None)
        sub.add_argument("--no-auto-add", dest="auto_add", action="store_false")
        sub.add_argument("--allow-duplicate", action="store_true")
        sub.add_argument("--dry-run", action="store_true")
        sub.set_defaults(handler=self._update)

        sub = subparsers.add_parser("delete", help="Delete a tag")
        add_common_arguments(sub)
        sub.add_argument("tag", help="Tag id or name")
        sub.add_argument("--dry-run", action="store_true")
        sub.set_defaults(handler=self._delete)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a tags action: list, create, update or delete.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        tags = runtime.tags.list()
        if args.json:
            emit_json(tags)
            return 0
        if not tags:
            print("(no tags)")
            return 0
        rows = []
        for tag in tags:
            period = tag.get("period") or {}
            rows.append([
                tag.get("id"), truncate(tag.get("emoji") or "", 4), truncate(tag.get("name") or "", 32),
                tag.get("color") or "", f"{period.get('start', '')}..{period.get('end', '')}",
                "yes" if tag.get("addNewBookingsAutomatically") else "",
                "auto" if tag.get("autoCreated") else "",
            ])
        print_table(["TAG_ID", "ICON", "NAME", "COLOR", "PERIOD", "AUTO-ADD", "TYPE"], rows)
        return 0

    def _create(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        tags = list(runtime.tags.list(force=True))
        name = args.name.strip()
        if not name:
            raise ValueError("Tag name must not be empty.")
        if any((tag.get("name") or "").strip().casefold() == name.casefold() for tag in tags) \
                and not args.allow_duplicate:
            raise RuntimeError(f"A tag named {name!r} already exists.")
        color = (args.color or "BLUE").upper()
        if args.color and args.color.upper() not in TAG_COLORS:
            eprint(f"Warning: color {args.color!r} is not one of {', '.join(TAG_COLORS)}.")
        new_tag: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "color": color,
            "name": name,
            "emoji": args.emoji or "🏷️",
            "createdFromOriginalTag": False,
            "autoCreated": False,
            "addNewBookingsAutomatically": bool(args.auto_add),
        }
        if args.start or args.end:
            start = parse_date_arg(args.start, "start") or parse_date_arg(args.end, "end")
            end = parse_date_arg(args.end, "end") or start
            new_tag["period"] = {"start": start, "end": end}
        if args.dry_run:
            emit_json({"body": {"tags": [new_tag] + tags}})
            return 0
        new_tag["createdAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        updated_tags = [new_tag] + tags
        response = runtime.tags.put(updated_tags)
        if args.json:
            emit_json({"tag": new_tag, "response": response})
        else:
            print(f"Created tag {new_tag['name']!r} ({new_tag['id']}).")
        return 0

    def _update(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        tags = list(runtime.tags.list(force=True))
        tag = resolve_tag(tags, args.tag)
        tag_id = tag["id"]
        updated = dict(tag)
        changed = False
        if args.name is not None:
            if any(
                item.get("id") != tag_id
                and (item.get("name") or "").strip().casefold() == args.name.strip().casefold()
                for item in tags
            ) and not args.allow_duplicate:
                raise RuntimeError(f"A tag named {args.name!r} already exists.")
            updated["name"] = args.name.strip()
            changed = True
        if args.emoji is not None:
            updated["emoji"] = args.emoji
            changed = True
        if args.color is not None:
            updated["color"] = args.color.upper()
            changed = True
        if args.auto_add is not None:
            updated["addNewBookingsAutomatically"] = bool(args.auto_add)
            changed = True
        if args.start is not None or args.end is not None:
            period = dict(tag.get("period") or {})
            if args.start is not None:
                period["start"] = parse_date_arg(args.start, "start")
            if args.end is not None:
                period["end"] = parse_date_arg(args.end, "end")
            updated["period"] = period
            changed = True
        if not changed:
            raise ValueError("Nothing to change. Pass --name/--emoji/--color/--start/--end/--auto-add/--no-auto-add.")
        new_tags = [updated if item.get("id") == tag_id else item for item in tags]
        if args.dry_run:
            emit_json({"tag": updated})
            return 0
        response = runtime.tags.put(new_tags)
        if args.json:
            emit_json({"tag": updated, "response": response})
        else:
            print(f"Updated tag {updated.get('name')!r} ({tag_id}).")
        return 0

    def _delete(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        tags = list(runtime.tags.list(force=True))
        tag = resolve_tag(tags, args.tag)
        tag_id = tag["id"]
        if args.dry_run:
            emit_json({"wouldDelete": tag})
            return 0
        remaining = [item for item in tags if item.get("id") != tag_id]
        response = runtime.tags.delete(tag_id, remaining)
        if args.json:
            emit_json({"deleted": tag_id, "response": response})
        else:
            print(f"Deleted tag {tag.get('name')!r} ({tag_id}).")
        return 0
