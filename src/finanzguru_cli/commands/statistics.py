"""Custom statistics / analysis configuration (PFM) commands."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ..domain.filters import describe_booking_filter
from ..domain.statistics import (
    CHARTS,
    DURATIONS,
    GROUP_BY,
    active_configurations,
    chart_config_for,
    new_statistics_configuration,
    next_sort_value,
    resolve_configuration,
    sorted_configurations,
    summarize_configuration,
)
from ..formatting import emit_json, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments
from .filtering import add_filter_arguments, resolve_filter


class StatisticsCommand(Command):
    name = "stats"
    aliases = ("statistics", "pfm")
    help = "List/create/edit/delete custom statistics (analysis configurations)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="stats_command", metavar="ACTION")

        sub = subparsers.add_parser("list", aliases=("ls",), help="List statistics configurations")
        add_common_arguments(sub)
        sub.add_argument("--all", action="store_true",
                         help="Include deleted/dismissed/hidden configurations")
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("show", aliases=("get",), help="Show one statistics configuration")
        add_common_arguments(sub)
        sub.add_argument("config", help="Configuration id, name or unique prefix")
        sub.set_defaults(handler=self._show)

        sub = subparsers.add_parser("create", aliases=("add", "new"), help="Create a custom statistics configuration")
        add_common_arguments(sub)
        sub.add_argument("name", help="Display name")
        sub.add_argument("--chart", type=str.upper, choices=list(CHARTS), default="BAR",
                         help="Chart type (default: BAR)")
        sub.add_argument("--duration", type=str.upper, choices=list(DURATIONS), default="MONTHS",
                         help="Time period (default: MONTHS)")
        sub.add_argument("--group-by", dest="group_by", type=str.upper,
                         choices=list(GROUP_BY), default=None,
                         help="Grouping for PIE charts (default: MAIN_CATEGORY)")
        add_filter_arguments(sub)
        sub.add_argument("--dry-run", action="store_true",
                         help="Show the request that would be sent; do not modify anything")
        sub.set_defaults(handler=self._create)

        sub = subparsers.add_parser("update", aliases=("edit", "set"), help="Edit a custom statistics configuration")
        add_common_arguments(sub)
        sub.add_argument("config", help="Configuration id, name or unique prefix")
        sub.add_argument("--name", default=None, help="New display name")
        sub.add_argument("--chart", type=str.upper, choices=list(CHARTS), default=None,
                         help="Chart type")
        sub.add_argument("--duration", type=str.upper, choices=list(DURATIONS), default=None,
                         help="Time period")
        sub.add_argument("--group-by", dest="group_by", type=str.upper,
                         choices=list(GROUP_BY), default=None,
                         help="Grouping for PIE charts")
        add_filter_arguments(sub, allow_clear=True)
        sub.add_argument("--dry-run", action="store_true",
                         help="Show the request that would be sent; do not modify anything")
        sub.set_defaults(handler=self._update)

        sub = subparsers.add_parser("delete", aliases=("rm", "remove"), help="Delete a statistics configuration")
        add_common_arguments(sub)
        sub.add_argument("config", help="Configuration id, name or unique prefix")
        sub.add_argument("--dry-run", action="store_true",
                         help="Show the request that would be sent; do not modify anything")
        sub.set_defaults(handler=self._delete)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a stats action: list, show, create, update or delete.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        configurations = runtime.statistics.list_configurations()
        selected = configurations if args.all else active_configurations(configurations)
        selected = sorted_configurations(selected)

        if args.json:
            emit_json(selected)
            return 0
        if not selected:
            print("(no statistics configurations)")
            return 0
        rows = []
        for config in selected:
            summary = summarize_configuration(config)
            rows.append([
                short_id(summary["id"]),
                truncate(summary["name"] or "", 24),
                summary["chart"] or "",
                summary["duration"] or "",
                summary["groupBy"] or "",
                truncate(summary["filter"] or "", 56),
                summary["feedback"] or "active",
            ])
        print_table(
            ["ID", "NAME", "CHART", "DURATION", "GROUPBY", "FILTER", "STATUS"],
            rows,
        )
        print(f"\n{len(selected)} of {len(configurations)} statistics configuration(s) "
              f"(uid={runtime.client.uid}).")
        return 0

    def _show(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        configurations = runtime.statistics.list_configurations()
        config = resolve_configuration(configurations, args.config)
        if args.json:
            emit_json(config)
            return 0
        print(f"id                {config.get('id')}")
        print(f"name              {config.get('name')}")
        print(f"chart             {config.get('chart')}")
        print(f"duration          {(config.get('duration') or {}).get('value')}")
        print(f"groupBy           {(config.get('chartConfig') or {}).get('groupBy') or '-'}")
        print(f"sort              {config.get('sort')}")
        print(f"feedback          {config.get('feedback') or 'active'}")
        print(f"filter            {describe_booking_filter(config.get('bookingFilter'))}")
        print("bookingFilter     " + json.dumps(config.get("bookingFilter") or {},
                                                  ensure_ascii=False))
        return 0

    def _create(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        name = args.name.strip()
        if not name:
            raise ValueError("Statistics name must not be empty.")
        if args.chart not in ("PIE", "AVERAGE_PIE") and args.group_by is not None:
            raise ValueError("--group-by is only supported with --chart PIE.")
        configurations = runtime.statistics.list_configurations()
        booking_filter, _ = resolve_filter(runtime, args, update_mode=False)
        assert booking_filter is not None
        config = new_statistics_configuration(
            name,
            chart=args.chart,
            duration=args.duration,
            group_by=args.group_by,
            booking_filter=booking_filter,
            sort=next_sort_value(configurations),
        )
        body = {"pfmConfigurations": sorted_configurations([*configurations, config])}
        path = f"/bac/v4/user/{runtime.client.uid}/pfm"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": body})
            return 0
        response = runtime.statistics.save_configurations(body["pfmConfigurations"])
        if args.json:
            emit_json({"configuration": config, "response": response})
        else:
            print(f"Created statistics {config['id']} ({config['name']}, {config['chart']}).")
        return 0

    def _update(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        configurations = runtime.statistics.list_configurations()
        existing = resolve_configuration(configurations, args.config)
        if str(existing.get("feedback") or "").upper() == "DELETED":
            raise RuntimeError(
                f"Statistics configuration {existing.get('id')} is deleted; create a new one instead."
            )
        updated = dict(existing)
        changed: dict[str, Any] = {}

        if args.name is not None:
            name = args.name.strip()
            if not name:
                raise ValueError("Statistics name must not be empty.")
            updated["name"] = name
            changed["name"] = name

        old_chart = str(existing.get("chart") or "").upper()
        new_chart = args.chart or old_chart
        if args.chart is not None:
            updated["chart"] = new_chart
            changed["chart"] = new_chart
        if new_chart != "PIE" and args.group_by is not None:
            raise ValueError("--group-by is only supported with --chart PIE.")

        if args.duration is not None:
            updated["duration"] = {"value": args.duration}
            changed["duration"] = args.duration
        elif args.chart is not None and new_chart != old_chart:
            updated["duration"] = {"value": "MONTHS"}
            changed["duration"] = "MONTHS"

        if args.chart is not None or args.group_by is not None:
            chart_config = chart_config_for(
                new_chart, args.group_by, existing=existing.get("chartConfig"),
            )
            if chart_config is None:
                if "chartConfig" in updated:
                    changed["chartConfig"] = None
                updated.pop("chartConfig", None)
            else:
                updated["chartConfig"] = chart_config
                changed["chartConfig"] = chart_config

        booking_filter, filter_changed = resolve_filter(
            runtime,
            args,
            existing_filter=existing.get("bookingFilter"),
            update_mode=True,
        )
        if filter_changed:
            updated["bookingFilter"] = booking_filter
            changed["bookingFilter"] = booking_filter

        if not changed:
            raise ValueError(
                "Nothing to change. Pass --name/--chart/--duration/--group-by/--main/--sub/..."
            )

        body = {"pfmConfigurations": sorted_configurations([
            updated if str(config.get("id")) == str(existing.get("id")) else config
            for config in configurations
        ])}
        path = f"/bac/v4/user/{runtime.client.uid}/pfm"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": body})
            return 0
        response = runtime.statistics.save_configurations(body["pfmConfigurations"])
        if args.json:
            emit_json({"configuration": updated, "changes": changed, "response": response})
        else:
            print(f"Updated statistics {updated.get('id')} ({updated.get('name')}).")
        return 0

    def _delete(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        configurations = runtime.statistics.list_configurations()
        existing = resolve_configuration(configurations, args.config)
        if str(existing.get("feedback") or "").upper() == "DELETED":
            print(f"Statistics {existing.get('id')} is already deleted.")
            return 0
        updated = dict(existing)
        updated["feedback"] = "DELETED"
        body = {"pfmConfigurations": sorted_configurations([
            updated if str(config.get("id")) == str(existing.get("id")) else config
            for config in configurations
        ])}
        path = f"/bac/v4/user/{runtime.client.uid}/pfm"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": body})
            return 0
        response = runtime.statistics.save_configurations(body["pfmConfigurations"])
        if args.json:
            emit_json({"deleted": existing.get("id"), "response": response})
        else:
            print(f"Deleted statistics {existing.get('id')} ({existing.get('name')}).")
        return 0
