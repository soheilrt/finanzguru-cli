"""Tests for statistics/custom analysis and budget commands."""

from __future__ import annotations

import argparse
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from finanzguru_cli.cli import build_parser
from finanzguru_cli.commands.base import Runtime
from finanzguru_cli.commands.filtering import resolve_filter
from finanzguru_cli.domain.budgets import (
    build_create_payload,
    build_create_request,
    build_update_payload,
    current_recharge_amount,
    latest_budget_summary,
    resolve_budget_calculation,
)
from finanzguru_cli.domain.filters import (
    build_booking_filter,
    describe_booking_filter,
    extract_filter_values,
    validate_filter_for_partial_update,
)
from finanzguru_cli.domain.statistics import (
    active_configurations,
    chart_config_for,
    new_statistics_configuration,
    next_sort_value,
    resolve_configuration,
    sorted_configurations,
    summarize_configuration,
)
from finanzguru_cli.services.budgets import BudgetService
from finanzguru_cli.services.statistics import StatisticsService


class FilterDomainTests(unittest.TestCase):
    def test_build_extract_describe_roundtrip(self):
        booking_filter = build_booking_filter(
            mains=["shopping"],
            subs=[("custom-id", True), ("RESTAURANT", False)],
            account_numbers=["DE123"],
            tag_ids=["tag-1"],
            receivers=["Shop"],
            contract=False,
            balance_ext="balance-ext",
            include_booking_ids={"one": ["booking-1"]},
        )
        self.assertEqual(booking_filter["type"], "OR")
        self.assertEqual(booking_filter["balanceExt"], "BALANCE_EXT")
        self.assertEqual(booking_filter["includeBookingIds"], {"one": ["booking-1"]})
        rule = booking_filter["filter"][0]
        self.assertEqual(rule["type"], "AND")
        self.assertFalse(rule["category"]["not"])
        self.assertEqual(rule["category"]["categories"][0], {
            "type": "MAIN", "category": "SHOPPING", "categoryIsCustom": False,
        })
        self.assertEqual(rule["category"]["categories"][1], {
            "type": "SUB", "category": "custom-id", "categoryIsCustom": True,
        })
        self.assertEqual(rule["contract"], {"not": True})
        self.assertEqual(rule["account"], {"not": False, "values": ["DE123"]})
        self.assertEqual(rule["tags"], {"not": False, "values": ["tag-1"]})
        self.assertEqual(rule["receiver"], {"not": False, "values": ["Shop"]})

        values = extract_filter_values(booking_filter)
        self.assertEqual(values["mains"], ["SHOPPING"])
        self.assertEqual(values["subs"], [("custom-id", True), ("RESTAURANT", False)])
        self.assertEqual(values["accounts"], ["DE123"])
        self.assertEqual(values["tags"], ["tag-1"])
        self.assertEqual(values["receivers"], ["Shop"])
        self.assertFalse(values["contract"])
        self.assertEqual(values["balanceExt"], "BALANCE_EXT")
        self.assertEqual(values["includeBookingIds"], {"one": ["booking-1"]})

        description = describe_booking_filter(booking_filter)
        self.assertIn("MAIN:SHOPPING", description)
        self.assertIn("SUB:custom-id*", description)
        self.assertIn("contract=exclude", description)
        self.assertIn("balanceExt=BALANCE_EXT", description)
        self.assertEqual(describe_booking_filter(None), "all bookings")

    def test_partial_update_guard_rejects_lossy_shapes(self):
        validate_filter_for_partial_update(build_booking_filter(
            mains=["SHOPPING"], contract=False,
        ))

        multiple = build_booking_filter(mains=["SHOPPING"])
        multiple["filter"].append({"type": "AND", "contract": {"not": False}})
        with self.assertRaises(ValueError):
            validate_filter_for_partial_update(multiple)

        negated = build_booking_filter(mains=["SHOPPING"])
        negated["filter"][0]["category"]["not"] = True
        with self.assertRaises(ValueError):
            validate_filter_for_partial_update(negated)

        unknown = build_booking_filter(mains=["SHOPPING"])
        unknown["filter"][0]["category"]["categories"].append({"type": "OTHER"})
        with self.assertRaises(ValueError):
            validate_filter_for_partial_update(unknown)

    def test_resolve_filter_preserves_criteria_and_applies_changes(self):
        analysis = {
            "accounts": [{"account_number": "DE123", "name": "Main", "bank_name": "Bank"}],
        }
        runtime = SimpleNamespace(analysis=SimpleNamespace(
            get_analysis=lambda: analysis,
            get_categories=lambda: [],
            get_tags=lambda: [{"id": "tag-1", "name": "Urlaub"}],
        ))
        existing = build_booking_filter(
            mains=["OLD"],
            account_numbers=["DE123"],
            tag_ids=["tag-1"],
            contract=True,
        )
        args = argparse.Namespace(
            main=["shopping"], sub=None, account=None, tag=None, receiver=None,
            contract="exclude", balance_ext=None, clear_filter=False,
        )
        updated, changed = resolve_filter(
            runtime, args, existing_filter=existing, update_mode=True,
        )
        self.assertTrue(changed)
        values = extract_filter_values(updated)
        self.assertEqual(values["mains"], ["SHOPPING"])
        self.assertEqual(values["accounts"], ["DE123"])
        self.assertEqual(values["tags"], ["tag-1"])
        self.assertFalse(values["contract"])

        unchanged, changed = resolve_filter(
            runtime,
            argparse.Namespace(
                main=None, sub=None, account=None, tag=None, receiver=None,
                contract=None, balance_ext=None, clear_filter=False,
            ),
            existing_filter=existing,
            update_mode=True,
        )
        self.assertFalse(changed)
        self.assertEqual(unchanged, existing)

        cleared, changed = resolve_filter(
            runtime,
            argparse.Namespace(
                main=["SHOPPING"], sub=None, account=None, tag=None, receiver=None,
                contract=None, balance_ext=None, clear_filter=True,
            ),
            existing_filter=existing,
            update_mode=True,
        )
        self.assertTrue(changed)
        cleared_values = extract_filter_values(cleared)
        self.assertEqual(cleared_values["mains"], ["SHOPPING"])
        self.assertIsNone(cleared_values["accounts"])
        self.assertIsNone(cleared_values["tags"])


class StatisticsDomainTests(unittest.TestCase):
    def setUp(self):
        self.configs = [
            {"id": "deleted-1", "name": "Old", "sort": 1, "feedback": "DELETED"},
            {"id": "dismiss-1", "name": "Hint", "sort": 2, "feedback": "DISMISS"},
            {"id": "hidden-1", "name": "Hidden", "sort": 3, "feedback": "HIDDEN"},
            {"id": "aaaa-1111", "name": "Transportation", "sort": 5, "chart": "BAR",
             "duration": {"value": "MONTHS"}, "bookingFilter": build_booking_filter(mains=["SHOPPING"])},
            {"id": "bbbb-2222", "name": "Urlaub", "sort": 4, "chart": "PIE",
             "duration": {"value": "QUARTERS"}, "chartConfig": {"groupBy": "RECEIVER"}},
        ]

    def test_active_and_sorted(self):
        active = active_configurations(self.configs)
        self.assertEqual([c["id"] for c in active], ["aaaa-1111", "bbbb-2222"])
        ordered = sorted_configurations(active)
        self.assertEqual([c["id"] for c in ordered], ["bbbb-2222", "aaaa-1111"])
        self.assertEqual(next_sort_value(self.configs), 6)

    def test_resolve_configuration(self):
        self.assertEqual(resolve_configuration(self.configs, "bbbb-2222")["id"], "bbbb-2222")
        self.assertEqual(resolve_configuration(self.configs, "urlaub")["id"], "bbbb-2222")
        self.assertEqual(resolve_configuration(self.configs, "aaaa-1")["id"], "aaaa-1111")
        self.assertEqual(resolve_configuration(self.configs, "transport")["id"], "aaaa-1111")
        ambiguous = self.configs + [{"id": "aaaa-3333", "name": "Other", "sort": 6}]
        with self.assertRaises(ValueError):
            resolve_configuration(ambiguous, "aaaa")  # ambiguous prefix
        with self.assertRaises(ValueError):
            resolve_configuration(self.configs, "missing")
        with self.assertRaises(ValueError):
            resolve_configuration(self.configs, " ")

    def test_chart_config_and_new_config(self):
        self.assertEqual(chart_config_for("PIE"), {"groupBy": "MAIN_CATEGORY"})
        self.assertEqual(chart_config_for("PIE", "receiver"), {"groupBy": "RECEIVER"})
        self.assertEqual(
            chart_config_for("PIE", existing={"groupBy": "SUB_CATEGORY"}),
            {"groupBy": "SUB_CATEGORY"},
        )
        self.assertEqual(chart_config_for("AVERAGE_PIE", "RECEIVER"),
                         {"groupBy": "MAIN_CATEGORY"})
        self.assertIsNone(chart_config_for("BAR"))
        self.assertIsNone(chart_config_for("CASHFLOW"))

        booking_filter = build_booking_filter(mains=["SHOPPING"])
        config = new_statistics_configuration(
            "My Stats", chart="pie", duration="years", group_by="receiver",
            booking_filter=booking_filter, sort=7,
        )
        self.assertEqual(len(config["id"]), 36)
        self.assertEqual(config["name"], "My Stats")
        self.assertEqual(config["sort"], 7)
        self.assertEqual(config["chart"], "PIE")
        self.assertEqual(config["duration"], {"value": "YEARS"})
        self.assertEqual(config["chartConfig"], {"groupBy": "RECEIVER"})
        self.assertIs(config["bookingFilter"], booking_filter)

        summary = summarize_configuration(config)
        self.assertEqual(summary["groupBy"], "RECEIVER")
        self.assertIn("MAIN:SHOPPING", summary["filter"])


class BudgetDomainTests(unittest.TestCase):
    def setUp(self):
        self.calculations = [
            {
                "balance": 42.0,
                "budgetConfiguration": {
                    "id": "budget-1", "name": "Food", "icon": "LEBENSMITTEL",
                    "filter": build_booking_filter(mains=["ESSEN_TRINKEN"]),
                    "timelinePrediction": True, "amountIsMaxBalance": True, "maiBudget": True,
                    "rechargeRules": [
                        {"fromDate": "2025-01-01", "amount": 100.0},
                        {"fromDate": "2026-01-01", "amount": 150.0},
                    ],
                    "manuallyCorrections": [],
                },
                "timeline": [
                    {"type": "RECHARGE", "rechargeStats": {"amount": 100.0, "balance": 30.0}},
                    {"type": "BOOKING", "rechargeStats": {
                        "amount": 150.0, "spend": 108.0, "balance": 42.0,
                    }},
                ],
            },
            {
                "balance": -5.0,
                "budgetConfiguration": {
                    "id": "budget-2", "name": "Urlaub", "icon": "REISEN_URLAUB",
                    "filter": build_booking_filter(subs=[("SONSTIGE_URLAUBSAUSGABEN", False)]),
                    "periodDayOfMonth": 1, "timelinePrediction": True,
                    "amountIsMaxBalance": False, "maiBudget": False,
                    "rechargeRules": [{"fromDate": "2026-03-01", "amount": 300.0}],
                    "manuallyCorrections": [],
                },
                "timeline": [],
            },
        ]

    def test_resolve_budget(self):
        self.assertEqual(resolve_budget_calculation(self.calculations, "budget-1")["budgetConfiguration"]["name"], "Food")
        self.assertEqual(resolve_budget_calculation(self.calculations, "urlaub")["budgetConfiguration"]["id"], "budget-2")
        with self.assertRaises(ValueError):
            resolve_budget_calculation(self.calculations, "budget-")  # ambiguous prefix
        with self.assertRaises(ValueError):
            resolve_budget_calculation(self.calculations, "missing")

    def test_create_request_and_payload(self):
        request = build_create_request(
            name="New", amount=75.0,
            booking_filter=build_booking_filter(mains=["SHOPPING"]),
            icon="SHOPPING", include_in_analysis=False, budget_type="savings",
            period_day=7,
        )
        self.assertEqual(len(request["budgetId"]), 36)
        self.assertEqual(request["initialRechargeAmount"], 75.0)
        self.assertFalse(request["maiBudget"])
        self.assertFalse(request["amountIsMaxBalance"])
        self.assertEqual(request["periodDayOfMonth"], 7)
        self.assertTrue(request["timelinePrediction"])
        with self.assertRaises(ValueError):
            build_create_request(
                name="Bad", amount=10, booking_filter={}, budget_type="unknown",
            )

        payload = build_create_payload(self.calculations, request)
        configs = payload["configurations"]
        self.assertEqual(len(configs), 3)
        self.assertEqual([c["sort"] for c in configs], [0, 1, 2])
        self.assertEqual(configs[0]["budgetId"], "budget-1")
        self.assertEqual(configs[0]["timelinePrediction"], True)
        self.assertEqual(configs[0]["amountIsMaxBalance"], True)
        self.assertEqual(configs[1]["budgetId"], "budget-2")
        self.assertEqual(configs[1]["periodDayOfMonth"], 1)
        self.assertEqual(configs[2]["budgetId"], request["budgetId"])
        self.assertEqual(configs[2]["name"], "New")
        self.assertEqual(configs[2]["sort"], 2)

    def test_update_payload_and_clear(self):
        updates = {
            "name": "Groceries",
            "periodBgId": None,
            "periodDayOfMonth": None,
            "maiBudget": False,
        }
        payload = build_update_payload(self.calculations, "budget-2", updates)
        target = next(c for c in payload["configurations"] if c["budgetId"] == "budget-2")
        self.assertEqual(target["name"], "Groceries")
        self.assertFalse(target["maiBudget"])
        self.assertNotIn("periodDayOfMonth", target)
        self.assertNotIn("periodBgId", target)
        other = next(c for c in payload["configurations"] if c["budgetId"] == "budget-1")
        self.assertEqual(other["name"], "Food")

        with self.assertRaises(RuntimeError):
            build_update_payload(self.calculations, "missing", {"name": "x"})

    def test_summary_and_current_recharge(self):
        self.assertEqual(current_recharge_amount(self.calculations[0]["budgetConfiguration"]), 150.0)
        summary = latest_budget_summary(self.calculations[0])
        self.assertEqual(summary["type"], "monthly")
        self.assertTrue(summary["inAnalysis"])
        self.assertEqual(summary["latestStats"]["balance"], 42.0)
        self.assertEqual(summary["balance"], 42.0)
        second = latest_budget_summary(self.calculations[1])
        self.assertEqual(second["type"], "savings")
        self.assertEqual(second["currentRechargeAmount"], 300.0)
        self.assertIsNone(second["latestStats"])
        self.assertEqual(second["balance"], -5.0)


class ServiceTests(unittest.TestCase):
    class FakeClient:
        uid = "uid-1"

        def __init__(self):
            self.calls = []

        def get(self, path, **kwargs):
            self.calls.append(("GET", path, kwargs))
            return {"pfmConfigurations": [{"id": "a"}]}

        def put(self, path, body=None, **kwargs):
            self.calls.append(("PUT", path, body, kwargs))
            return {"ok": True}

        def delete(self, path, **kwargs):
            self.calls.append(("DELETE", path, kwargs))
            return {"ok": True}

    def test_statistics_endpoints(self):
        client = self.FakeClient()
        service = StatisticsService(client)  # type: ignore[arg-type]
        self.assertEqual(service.list_configurations(), [{"id": "a"}])
        service.save_configurations([{"id": "a"}, {"id": "b"}])
        self.assertEqual(client.calls, [
            ("GET", "/bac/v4/user/uid-1/pfm", {}),
            ("PUT", "/bac/v4/user/uid-1/pfm",
             {"pfmConfigurations": [{"id": "a"}, {"id": "b"}]}, {}),
        ])

    def test_budget_endpoints(self):
        client = self.FakeClient()
        service = BudgetService(client)  # type: ignore[arg-type]
        service.put_configurations({"configurations": []})
        service.delete_configuration("budget 1")
        service.update_recharge("budget-2", 50)
        self.assertEqual(client.calls, [
            ("PUT", "/bac/v4/user/uid-1/budget-configurations-v2",
             {"configurations": []}, {}),
            ("DELETE", "/bac/v4/user/uid-1/budget-configurations/budget%201", {}),
            ("PUT", "/bac/v4/user/uid-1/budget-configurations-v2/budget-2/recharge",
             {"amount": 50.0}, {}),
        ])


class CommandParsingTests(unittest.TestCase):
    def test_parser(self):
        parser = build_parser()
        args = parser.parse_args([
            "stats", "create", "My Stats", "--chart", "pie", "--duration", "years",
            "--group-by", "receiver", "--main", "SHOPPING", "--account", "Main",
            "--tag", "Urlaub", "--receiver", "Shop", "--contract", "only",
            "--balance-ext", "balance-ext", "--dry-run",
        ])
        self.assertEqual(args.stats_command, "create")
        self.assertEqual(args.chart, "PIE")
        self.assertEqual(args.duration, "YEARS")
        self.assertEqual(args.group_by, "RECEIVER")
        self.assertEqual(args.main, ["SHOPPING"])
        self.assertEqual(args.contract, "only")
        self.assertTrue(args.dry_run)

        args = parser.parse_args(["statistics", "update", "cfg", "--clear-filter", "--json"])
        self.assertEqual(args.stats_command, "update")
        self.assertTrue(args.clear_filter)
        self.assertTrue(args.json)

        args = parser.parse_args([
            "budget", "create", "Fun", "--amount", "100", "--type", "savings",
            "--no-in-analysis", "--period-day", "5", "--main", "SHOPPING", "--dry-run",
        ])
        self.assertEqual(args.budgets_command, "create")
        self.assertEqual(args.amount, 100.0)
        self.assertFalse(args.in_analysis)
        self.assertEqual(args.period_day, 5)
        self.assertTrue(args.dry_run)

        args = parser.parse_args(["budgets", "update", "Food", "--name", "Groceries", "--clear-period"])
        self.assertEqual(args.budgets_command, "update")
        self.assertTrue(args.clear_period)

        args = parser.parse_args(["budgets", "recharge", "Food", "--amount", "80", "--dry-run"])
        self.assertEqual(args.budgets_command, "recharge")
        self.assertEqual(args.amount, 80.0)

        args = parser.parse_args(["budgets", "delete", "Food", "--dry-run"])
        self.assertEqual(args.budgets_command, "delete")


class FakeAnalysis:
    def __init__(self, analysis, *, user=None):
        self._analysis = analysis
        self._user = user or {"settings": {"maiStartDay": 3}}
        self.recomputed = None

    def get_analysis(self):
        return self.recomputed or self._analysis

    def get_categories(self):
        return [
            {"systemMainCategory": "SONSTIGE_AUSGABEN", "custom": None,
             "subCategories": [{"id": "custom-123", "label": "Babysitter"}]},
        ]

    def get_tags(self):
        return [{"id": "tag-1", "name": "Urlaub"}]

    def get_user(self):
        return self._user

    def recompute_analysis(self, *, no_analyze=False):
        return None if no_analyze else (self.recomputed or self._analysis)


class FakeStatisticsService:
    def __init__(self, configurations):
        self.configurations = configurations
        self.saved = []

    def list_configurations(self):
        return [dict(item) for item in self.configurations]

    def save_configurations(self, configurations):
        self.saved.append(configurations)
        self.configurations = [dict(item) for item in configurations]
        return {"ok": True}


class FakeBudgetService:
    def __init__(self):
        self.put_payloads = []
        self.deleted = []
        self.recharges = []

    def put_configurations(self, payload):
        self.put_payloads.append(payload)
        return {"ok": True}

    def delete_configuration(self, budget_id):
        self.deleted.append(budget_id)
        return {"ok": True}

    def update_recharge(self, budget_id, amount):
        self.recharges.append((budget_id, amount))
        return {"ok": True}


class FakeRuntime:
    def __init__(self, *, statistics=None, budgets=None, analysis=None):
        self.client = SimpleNamespace(uid="uid-1")
        self.analysis = FakeAnalysis(analysis or {
            "accounts": [{"account_number": "DE123", "name": "Main", "bank_name": "Bank"}],
            "bookingGroups": [{"id": "bg-1", "name": "Salary", "contract": True}],
        })
        self.statistics = statistics or FakeStatisticsService([])
        self.budgets = budgets or FakeBudgetService()


def _run_handler(argv, runtime):
    parser = build_parser()
    args = parser.parse_args(argv)
    with patch.object(Runtime, "from_args", return_value=runtime):
        return args.handler(args)


class StatisticsCommandTests(unittest.TestCase):
    EXISTING = {
        "id": "existing-1", "name": "Existing", "sort": 0,
        "duration": {"value": "MONTHS"},
        "chart": "BAR",
        "bookingFilter": build_booking_filter(
            mains=["OLD"], account_numbers=["DE123"], contract=True,
        ),
        "feedback": None,
    }

    def test_create_dry_run_and_actual(self):
        runtime = FakeRuntime(statistics=FakeStatisticsService([self.EXISTING]))
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "stats", "create", "New Stats", "--chart", "PIE", "--duration", "QUARTERS",
                "--group-by", "RECEIVER", "--main", "ESSEN_TRINKEN", "--account", "Main",
                "--dry-run",
            ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.statistics.saved, [])
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["method"], "PUT")
        self.assertEqual(dry["path"], "/bac/v4/user/uid-1/pfm")
        self.assertEqual(len(dry["body"]["pfmConfigurations"]), 2)
        created = dry["body"]["pfmConfigurations"][-1]
        self.assertEqual(created["name"], "New Stats")
        self.assertEqual(created["chart"], "PIE")
        self.assertEqual(created["chartConfig"], {"groupBy": "RECEIVER"})
        self.assertEqual(created["duration"], {"value": "QUARTERS"})
        self.assertEqual(created["sort"], 1)
        self.assertEqual(created["bookingFilter"]["filter"][0]["account"]["values"], ["DE123"])
        self.assertEqual(
            created["bookingFilter"]["filter"][0]["category"]["categories"][0]["category"],
            "ESSEN_TRINKEN",
        )

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["stats", "create", "Live Stats", "--json"], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(len(runtime.statistics.saved), 1)
        result = json.loads(out.getvalue())
        self.assertEqual(result["configuration"]["name"], "Live Stats")
        self.assertEqual(len(runtime.statistics.saved[0]), 2)

    def test_update_and_delete(self):
        runtime = FakeRuntime(statistics=FakeStatisticsService([
            self.EXISTING,
            {"id": "deleted-1", "name": "Gone", "sort": 1, "feedback": "DELETED"},
        ]))
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "stats", "update", "existing-1", "--name", "Renamed",
                "--duration", "YEARS", "--chart", "PIE", "--json",
            ], runtime)
        self.assertEqual(code, 0)
        saved = runtime.statistics.saved[-1]
        updated = next(c for c in saved if c["id"] == "existing-1")
        self.assertEqual(updated["name"], "Renamed")
        self.assertEqual(updated["duration"], {"value": "YEARS"})
        self.assertEqual(updated["chart"], "PIE")
        self.assertEqual(updated["chartConfig"], {"groupBy": "MAIN_CATEGORY"})
        self.assertEqual(updated["bookingFilter"], self.EXISTING["bookingFilter"])
        self.assertTrue(any(c["id"] == "deleted-1" for c in saved))

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["stats", "delete", "Renamed", "--json"], runtime)
        self.assertEqual(code, 0)
        deleted = next(c for c in runtime.statistics.saved[-1] if c["id"] == "existing-1")
        self.assertEqual(deleted["feedback"], "DELETED")
        self.assertEqual(json.loads(out.getvalue())["deleted"], "existing-1")

        with self.assertRaises(RuntimeError):
            _run_handler(["stats", "update", "deleted-1", "--name", "Nope"], runtime)

    def test_update_filter_guard(self):
        complex_filter = build_booking_filter(mains=["SHOPPING"])
        complex_filter["filter"][0]["category"]["not"] = True
        config = dict(self.EXISTING, bookingFilter=complex_filter)
        runtime = FakeRuntime(statistics=FakeStatisticsService([config]))
        with self.assertRaises(ValueError):
            _run_handler(["stats", "update", "existing-1", "--main", "SHOPPING"], runtime)
        code = _run_handler([
            "stats", "update", "existing-1", "--clear-filter", "--main", "SHOPPING",
        ], runtime)
        self.assertEqual(code, 0)
        saved_filter = runtime.statistics.saved[-1][0]["bookingFilter"]
        self.assertEqual(extract_filter_values(saved_filter)["mains"], ["SHOPPING"])
        self.assertIsNone(extract_filter_values(saved_filter)["accounts"])


class BudgetsCommandTests(unittest.TestCase):
    ANALYSIS = {
        "accounts": [{"account_number": "DE123", "name": "Main", "bank_name": "Bank"}],
        "bookingGroups": [{"id": "bg-1", "name": "Salary", "contract": True}],
        "budgetCalculations": [
            {
                "balance": 10.0,
                "budgetConfiguration": {
                    "id": "budget-1", "name": "Food", "icon": "LEBENSMITTEL",
                    "filter": build_booking_filter(mains=["ESSEN_TRINKEN"]),
                    "timelinePrediction": True, "amountIsMaxBalance": True, "maiBudget": True,
                    "rechargeRules": [{"fromDate": "2026-01-01", "amount": 100.0}],
                    "manuallyCorrections": [],
                },
                "timeline": [{"rechargeStats": {"amount": 100.0, "spend": 90.0, "balance": 10.0}}],
            },
        ],
    }

    def test_create_dry_run_and_actual(self):
        runtime = FakeRuntime(analysis=self.ANALYSIS)
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "budgets", "create", "Savings", "--amount", "200", "--type", "savings",
                "--no-in-analysis", "--period-day", "5", "--main", "SHOPPING",
                "--account", "Main", "--dry-run",
            ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.budgets.put_payloads, [])
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["method"], "PUT")
        self.assertEqual(dry["path"], "/bac/v4/user/uid-1/budget-configurations-v2")
        configs = dry["body"]["configurations"]
        self.assertEqual(len(configs), 2)
        target = configs[-1]
        self.assertEqual(target["name"], "Savings")
        self.assertEqual(target["sort"], 1)
        self.assertEqual(target["initialRechargeAmount"], 200.0)
        self.assertFalse(target["amountIsMaxBalance"])
        self.assertFalse(target["maiBudget"])
        self.assertEqual(target["periodDayOfMonth"], 5)
        self.assertEqual(target["filter"]["filter"][0]["account"]["values"], ["DE123"])
        self.assertTrue(target["timelinePrediction"])

        code = _run_handler([
            "budgets", "create", "Live", "--amount", "10", "--no-analyze",
        ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(len(runtime.budgets.put_payloads), 1)
        target = runtime.budgets.put_payloads[0]["configurations"][-1]
        self.assertEqual(target["name"], "Live")
        self.assertNotIn("periodDayOfMonth", target)

    def test_update_delete_recharge(self):
        runtime = FakeRuntime(analysis=self.ANALYSIS)
        code = _run_handler([
            "budgets", "update", "Food", "--name", "Groceries", "--type", "savings",
            "--no-in-analysis", "--clear-period", "--no-analyze",
        ], runtime)
        self.assertEqual(code, 0)
        configs = runtime.budgets.put_payloads[-1]["configurations"]
        updated = next(c for c in configs if c["budgetId"] == "budget-1")
        self.assertEqual(updated["name"], "Groceries")
        self.assertFalse(updated["amountIsMaxBalance"])
        self.assertFalse(updated["maiBudget"])

        with self.assertRaises(ValueError):
            _run_handler([
                "budgets", "update", "Food", "--clear-period", "--period-day", "5",
            ], runtime)
        with self.assertRaises(ValueError):
            _run_handler(["budgets", "create", "Bad", "--amount", "0"], runtime)
        with self.assertRaises(ValueError):
            _run_handler([
                "budgets", "create", "Bad", "--amount", "10",
                "--period-day", "5", "--period-bg", "Salary",
            ], runtime)

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "budgets", "recharge", "Food", "--amount", "125", "--dry-run",
            ], runtime)
        self.assertEqual(code, 0)
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["path"], "/bac/v4/user/uid-1/budget-configurations-v2/budget-1/recharge")
        self.assertEqual(dry["body"], {"amount": 125.0})
        self.assertEqual(runtime.budgets.recharges, [])

        code = _run_handler([
            "budgets", "recharge", "Food", "--amount", "125", "--no-analyze",
        ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.budgets.recharges, [("budget-1", 125.0)])

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["budgets", "delete", "Food", "--json", "--no-analyze"], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.budgets.deleted, ["budget-1"])
        self.assertEqual(json.loads(out.getvalue())["deleted"], "budget-1")

    def test_show_and_list(self):
        runtime = FakeRuntime(analysis=self.ANALYSIS)
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["budgets", "list", "--json"], runtime)
        self.assertEqual(code, 0)
        listing = json.loads(out.getvalue())
        self.assertEqual(listing[0]["name"], "Food")
        self.assertEqual(listing[0]["currentRechargeAmount"], 100.0)
        self.assertEqual(listing[0]["latestStats"]["spend"], 90.0)

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["budgets", "show", "Food"], runtime)
        self.assertEqual(code, 0)
        rendered = out.getvalue()
        self.assertIn("name               Food", rendered)
        self.assertIn("current_recharge   100.0", rendered)
        self.assertIn("filter_conflicts   0", rendered)


if __name__ == "__main__":
    unittest.main()
