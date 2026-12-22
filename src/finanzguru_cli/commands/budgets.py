"""Budget listing and management commands."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ..domain.budgets import (
    BUDGET_TYPES,
    budget_calculations_from_analysis,
    build_create_payload,
    build_create_request,
    build_update_payload,
    latest_budget_summary,
    resolve_budget_calculation,
)
from ..domain.filters import describe_booking_filter
from ..domain.resolvers import resolve_group
from ..formatting import emit_json, eprint, print_table, short_id, truncate
from .base import Command, Runtime
from .common import add_common_arguments, add_mutation_arguments
from .filtering import add_filter_arguments, resolve_filter


class BudgetsCommand(Command):
    name = "budgets"
    aliases = ("budget",)
    help = "List and manage budgets (add/edit/delete, recharge amount)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="budgets_command", metavar="ACTION")

        sub = subparsers.add_parser("list", aliases=("ls",), help="List budgets and current balances")
        add_common_arguments(sub)
        sub.set_defaults(handler=self._list)

        sub = subparsers.add_parser("show", aliases=("get",), help="Show one budget with configuration and latest stats")
        add_common_arguments(sub)
        sub.add_argument("budget", help="Budget id, name or unique prefix")
        sub.set_defaults(handler=self._show)

        sub = subparsers.add_parser("create", aliases=("add", "new"), help="Create a budget")
        add_common_arguments(sub)
        sub.add_argument("name", help="Budget name")
        sub.add_argument("--amount", type=float, required=True,
                         help="Initial/recharge budget amount (positive)")
        sub.add_argument("--icon", default="SHOPPING", help="Budget icon key (default: SHOPPING)")
        sub.add_argument("--type", dest="budget_type", choices=list(BUDGET_TYPES), default="monthly",
                         help="monthly = expense tracking (amountIsMaxBalance), savings = building budget")
        sub.add_argument("--in-analysis", dest="in_analysis", action="store_true", default=True,
                         help="Include budget in analysis/statistics (default)")
        sub.add_argument("--no-in-analysis", dest="in_analysis", action="store_false",
                         help="Keep budget out of analysis/statistics")
        sub.add_argument("--period-day", type=int, default=None, metavar="DAY",
                         help="Monthly refill day (1-28); defaults to the profile start day")
        sub.add_argument("--period-bg", default=None, metavar="GROUP",
                         help="Salary-cycle contract group id/name (alternative to --period-day)")
        add_filter_arguments(sub)
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._create)

        sub = subparsers.add_parser("update", aliases=("edit", "set"), help="Edit a budget")
        add_common_arguments(sub)
        sub.add_argument("budget", help="Budget id, name or unique prefix")
        sub.add_argument("--name", default=None, help="New name")
        sub.add_argument("--icon", default=None, help="New icon key")
        sub.add_argument("--type", dest="budget_type", choices=list(BUDGET_TYPES), default=None,
                         help="monthly or savings budget type")
        sub.add_argument("--in-analysis", dest="in_analysis", action="store_true", default=None,
                         help="Include budget in analysis/statistics")
        sub.add_argument("--no-in-analysis", dest="in_analysis", action="store_false",
                         help="Keep budget out of analysis/statistics")
        sub.add_argument("--period-day", type=int, default=None, metavar="DAY",
                         help="Monthly refill day (1-28)")
        sub.add_argument("--period-bg", default=None, metavar="GROUP",
                         help="Salary-cycle contract group id/name")
        sub.add_argument("--clear-period", action="store_true",
                         help="Remove explicit period settings (inherit analysis period)")
        add_filter_arguments(sub, allow_clear=True)
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._update)

        sub = subparsers.add_parser("delete", aliases=("rm", "remove"), help="Delete a budget")
        add_common_arguments(sub)
        sub.add_argument("budget", help="Budget id, name or unique prefix")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._delete)

        sub = subparsers.add_parser("recharge", aliases=("amount",), help="Change the current recharge rule amount")
        add_common_arguments(sub)
        sub.add_argument("budget", help="Budget id, name or unique prefix")
        sub.add_argument("--amount", type=float, required=True, help="New recharge amount")
        add_mutation_arguments(sub)
        sub.set_defaults(handler=self._recharge)

    def run(self, args: argparse.Namespace) -> int:
        raise ValueError("Pass a budgets action: list, show, create, update, delete or recharge.")

    def _list(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        if args.json:
            emit_json([latest_budget_summary(item) for item in calculations])
            return 0
        if not calculations:
            print("(no budgets)")
            return 0
        rows = []
        for item in calculations:
            summary = latest_budget_summary(item)
            stats = summary.get("latestStats") or {}
            config = summary["budgetConfiguration"]
            amount = stats.get("amount")
            if not isinstance(amount, (int, float)):
                amount = summary.get("currentRechargeAmount")
            spend = stats.get("spend")
            balance = stats.get("balance")
            if not isinstance(balance, (int, float)):
                balance = summary.get("balance")
            period = (
                f"day {summary['periodDayOfMonth']}"
                if summary.get("periodDayOfMonth") is not None
                else (f"bg {short_id(summary.get('periodBgId'), 8)}"
                      if summary.get("periodBgId") else "analysis")
            )
            rows.append([
                short_id(summary["id"]),
                truncate(summary.get("name") or "", 22),
                summary.get("type") or "",
                "yes" if summary.get("inAnalysis") else "no",
                f"{float(amount):,.2f}" if isinstance(amount, (int, float)) else "-",
                f"{float(spend):,.2f}" if isinstance(spend, (int, float)) else "-",
                f"{float(balance):,.2f}" if isinstance(balance, (int, float)) else "-",
                period,
                truncate(describe_booking_filter(config.get("filter")), 42),
            ])
        print_table(
            ["ID", "NAME", "TYPE", "IN_ANALYSIS", "AMOUNT", "SPENT", "BALANCE", "PERIOD", "FILTER"],
            rows, right_align=(4, 5, 6),
        )
        print(f"\n{len(calculations)} budget(s) (uid={runtime.client.uid}).")
        return 0

    def _show(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        calculation = resolve_budget_calculation(calculations, args.budget)
        if args.json:
            emit_json(calculation)
            return 0
        summary = latest_budget_summary(calculation)
        config = summary["budgetConfiguration"]
        print(f"id                 {summary.get('id')}")
        print(f"name               {summary.get('name')}")
        print(f"icon               {summary.get('icon')}")
        print(f"type               {summary.get('type')}")
        print(f"in_analysis        {'yes' if summary.get('inAnalysis') else 'no'}")
        print(f"period_day         {summary.get('periodDayOfMonth') or '-'}")
        print(f"period_bg          {summary.get('periodBgId') or '-'}")
        print(f"filter             {describe_booking_filter(config.get('filter'))}")
        print(f"recharge_rules     {len(config.get('rechargeRules') or [])}")
        print(f"current_recharge   {summary.get('currentRechargeAmount') or '-'}")
        print(f"balance            {summary.get('balance')}")
        print(f"corrections        {len(config.get('manuallyCorrections') or [])}")
        conflicts = summary.get("filterConflicts") or []
        print(f"filter_conflicts   {len(conflicts)}")
        latest = summary.get("latestStats")
        if latest:
            print("latest_stats       " + json.dumps(latest, ensure_ascii=False))
        else:
            print("latest_stats       -")
        return 0

    @staticmethod
    def _validate_period_args(args: argparse.Namespace, *, allow_clear: bool = False) -> None:
        if args.period_bg is not None and args.period_day is not None:
            raise ValueError("Pass either --period-day or --period-bg, not both.")
        if allow_clear and getattr(args, "clear_period", False) and (
            args.period_bg is not None or args.period_day is not None
        ):
            raise ValueError("--clear-period cannot be combined with --period-day or --period-bg.")
        if args.period_day is not None and not 1 <= args.period_day <= 28:
            raise ValueError("--period-day must be between 1 and 28.")

    @staticmethod
    def _profile_start_day(runtime: Runtime) -> int:
        try:
            user = runtime.analysis.get_user()
            value = ((user.get("settings") or {}).get("maiStartDay"))
            if isinstance(value, (int, float)) and 1 <= int(value) <= 28:
                return int(value)
        except Exception:
            pass
        return 1

    def _create(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        name = args.name.strip()
        if not name:
            raise ValueError("Budget name must not be empty.")
        if args.amount <= 0:
            raise ValueError("--amount must be positive.")
        self._validate_period_args(args)
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        booking_filter, _ = resolve_filter(runtime, args, update_mode=False)
        assert booking_filter is not None

        period_bg_id = None
        period_day = None
        if args.period_bg is not None:
            period_bg_id = str(resolve_group(analysis, args.period_bg)["id"])
        elif args.period_day is not None:
            period_day = int(args.period_day)
        elif not args.in_analysis:
            period_day = self._profile_start_day(runtime)

        request = build_create_request(
            name=name,
            amount=args.amount,
            booking_filter=booking_filter,
            icon=args.icon,
            include_in_analysis=bool(args.in_analysis),
            budget_type=args.budget_type,
            period_day=period_day,
            period_bg_id=period_bg_id,
        )
        payload = build_create_payload(calculations, request)
        path = f"/bac/v4/user/{runtime.client.uid}/budget-configurations-v2"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": payload})
            return 0

        response = runtime.budgets.put_configurations(payload)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            ids = {
                str(item["budgetConfiguration"].get("id"))
                for item in budget_calculations_from_analysis(new_analysis)
            }
            verified = str(request["budgetId"]) in ids
            if not verified:
                eprint(
                    f"Warning: request succeeded but budget {request['budgetId']} is not in the "
                    "recomputed analysis."
                )
        if args.json:
            output: dict[str, Any] = {
                "budgetId": request["budgetId"],
                "request": request,
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Created budget {request['budgetId']} ({name}).")
        return 1 if verified is False else 0

    def _update(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        self._validate_period_args(args, allow_clear=True)
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        calculation = resolve_budget_calculation(calculations, args.budget)
        config = calculation["budgetConfiguration"]
        budget_id = str(config.get("id"))
        updates: dict[str, Any] = {}

        if args.name is not None:
            name = args.name.strip()
            if not name:
                raise ValueError("Budget name must not be empty.")
            updates["name"] = name
        if args.icon is not None:
            updates["icon"] = args.icon
        if args.budget_type is not None:
            updates["amountIsMaxBalance"] = BUDGET_TYPES[args.budget_type]
        if args.in_analysis is not None:
            updates["maiBudget"] = bool(args.in_analysis)

        booking_filter, filter_changed = resolve_filter(
            runtime, args, existing_filter=config.get("filter"), update_mode=True,
        )
        if filter_changed:
            updates["filter"] = booking_filter

        if args.clear_period:
            updates["periodBgId"] = None
            updates["periodDayOfMonth"] = None
        elif args.period_bg is not None:
            updates["periodBgId"] = str(resolve_group(analysis, args.period_bg)["id"])
            updates["periodDayOfMonth"] = None
        elif args.period_day is not None:
            updates["periodDayOfMonth"] = int(args.period_day)
            updates["periodBgId"] = None

        if not updates:
            raise ValueError(
                "Nothing to change. Pass --name/--icon/--type/--in-analysis/--period-day/"
                "--period-bg/--clear-period/--main/--sub/..."
            )
        payload = build_update_payload(calculations, budget_id, updates)
        path = f"/bac/v4/user/{runtime.client.uid}/budget-configurations-v2"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": payload})
            return 0

        response = runtime.budgets.put_configurations(payload)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            matches = [
                item for item in budget_calculations_from_analysis(new_analysis)
                if str(item["budgetConfiguration"].get("id")) == budget_id
            ]
            verified = bool(matches)
            if verified:
                new_config = matches[0]["budgetConfiguration"]
                for key, value in updates.items():
                    if value is None:
                        if new_config.get(key) is not None:
                            verified = False
                    elif new_config.get(key) != value:
                        verified = False
            if not verified:
                eprint(
                    f"Warning: request succeeded but budget {budget_id} changes are not fully "
                    "reflected in the recomputed analysis."
                )
        if args.json:
            output: dict[str, Any] = {
                "budgetId": budget_id,
                "updates": {key: value for key, value in updates.items() if value is not None},
                "response": response,
            }
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Updated budget {budget_id}.")
        return 1 if verified is False else 0

    def _delete(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        calculation = resolve_budget_calculation(calculations, args.budget)
        config = calculation["budgetConfiguration"]
        budget_id = str(config.get("id"))
        path = f"/bac/v4/user/{runtime.client.uid}/budget-configurations/{budget_id}"
        if args.dry_run:
            emit_json({"method": "DELETE", "path": path})
            return 0
        response = runtime.budgets.delete_configuration(budget_id)
        new_analysis = runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        verified = None
        if new_analysis and not args.no_analyze:
            ids = {
                str(item["budgetConfiguration"].get("id"))
                for item in budget_calculations_from_analysis(new_analysis)
            }
            verified = budget_id not in ids
            if not verified:
                eprint(f"Warning: request succeeded but budget {budget_id} is still in the analysis.")
        if args.json:
            output: dict[str, Any] = {"deleted": budget_id, "response": response}
            if verified is not None:
                output["verified"] = verified
            emit_json(output)
        else:
            print(f"Deleted budget {budget_id} ({config.get('name')}).")
        return 1 if verified is False else 0

    def _recharge(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        if args.amount <= 0:
            raise ValueError("--amount must be positive.")
        analysis = runtime.analysis.get_analysis()
        calculations = budget_calculations_from_analysis(analysis)
        calculation = resolve_budget_calculation(calculations, args.budget)
        config = calculation["budgetConfiguration"]
        budget_id = str(config.get("id"))
        body = {"amount": float(args.amount)}
        path = f"/bac/v4/user/{runtime.client.uid}/budget-configurations-v2/{budget_id}/recharge"
        if args.dry_run:
            emit_json({"method": "PUT", "path": path, "body": body})
            return 0
        response = runtime.budgets.update_recharge(budget_id, args.amount)
        runtime.analysis.recompute_analysis(no_analyze=args.no_analyze)
        if args.json:
            emit_json({"budgetId": budget_id, "body": body, "response": response})
        else:
            print(f"Updated recharge amount for budget {budget_id} to {args.amount:.2f}.")
        return 0
