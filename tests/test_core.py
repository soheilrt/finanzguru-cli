"""Unit tests for pure helpers/domain logic (no network access)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from finanzguru_cli.cli import _normalize_argv, build_parser
from finanzguru_cli.commands import default_commands
from finanzguru_cli.commands.splits import parse_split_parts
from finanzguru_cli.domain.resolvers import (
    bookings_by_id,
    eff_category,
    group_maps,
    normalize_categories,
    resolve_account,
    resolve_booking,
    resolve_subcategory,
    resolve_tag,
)
from finanzguru_cli.domain.views import booking_to_dict
from finanzguru_cli.formatting import parse_bool, parse_date_arg, parse_json_value, set_nested, unset_nested


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.analysis = {
            "bookings": [
                {"id": "aaaa-1111", "amount": -5, "booking_date": "2026-01-01", "analysisSa": {
                    "mainCategory": "SHOPPING", "subCategory": "DOMAIN_HOSTING",
                }},
                {"id": "aaaa-2222", "amount": 10, "booking_date": "2026-01-02", "analysisSa": {
                    "mainCategory": "EINKOMMEN", "subCategory": "LOHN",
                }},
            ],
            "accounts": [
                {"account_number": "DE123", "name": "AktivKonto", "bank_name": "Deutsche Bank"},
                {"account_number": "REV1", "name": "Euro account", "bank_name": "Revolut"},
            ],
            "bookingGroups": [
                {"id": "grp1", "rootBookinggroupId": "grp1", "name": "O2", "bookingIds": ["aaaa-1111"], "contract": True},
            ],
        }
        self.categories = [
            {"systemMainCategory": "SONSTIGE_AUSGABEN", "custom": None,
             "subCategories": [{"id": "custom-123456", "label": "Babysitter"}]},
        ]
        self.tags = [{"id": "tag-123456", "name": "Urlaub"}]

    def test_resolve_booking_exact_and_prefix(self):
        self.assertEqual(resolve_booking(self.analysis, "aaaa-2222")["id"], "aaaa-2222")
        self.assertEqual(resolve_booking(self.analysis, "aaaa-1")["id"], "aaaa-1111")
        with self.assertRaises(ValueError):
            resolve_booking(self.analysis, "aaaa")

    def test_resolve_account(self):
        self.assertEqual(resolve_account(self.analysis, "AktivKonto")["account_number"], "DE123")
        self.assertEqual(resolve_account(self.analysis, "revolut")["account_number"], "REV1")
        with self.assertRaises(ValueError):
            resolve_account(self.analysis, "nope")

    def test_resolve_tag(self):
        self.assertEqual(resolve_tag(self.tags, "Urlaub")["id"], "tag-123456")
        self.assertEqual(resolve_tag(self.tags, "tag-123")["id"], "tag-123456")

    def test_resolve_subcategory(self):
        self.assertEqual(resolve_subcategory("Babysitter", self.categories), ("custom-123456", True))
        self.assertEqual(resolve_subcategory("custom-123", self.categories), ("custom-123456", True))
        self.assertEqual(resolve_subcategory("New Thing", self.categories), ("NEW_THING", False))
        self.assertEqual(resolve_subcategory("custom unknown", self.categories, force_custom=True),
                         ("custom unknown", True))

    def test_category_normalization(self):
        normalized = normalize_categories([
            {"systemMainCategory": "SHOPPING", "custom": None,
             "subCategories": [{"id": "1", "label": "Books", "extra": "ignored"}]},
            {"systemMainCategory": "EMPTY", "subCategories": []},
        ])
        self.assertEqual(normalized, [
            {"systemMainCategory": "SHOPPING", "custom": None,
             "subCategories": [{"id": "1", "label": "Books"}]},
        ])

    def test_group_helpers(self):
        by_id, booking_to_group = group_maps(self.analysis)
        self.assertIn("grp1", by_id)
        self.assertEqual(booking_to_group["aaaa-1111"]["id"], "grp1")

    def test_booking_view(self):
        booking = self.analysis["bookings"][0]
        view = booking_to_dict(booking, {"note": "hi", "tagIds": ["tag-123456"]}, None,
                               {"tag-123456": {"name": "Urlaub"}})
        self.assertEqual(view["note"], "hi")
        self.assertEqual(view["tags"], ["Urlaub"])
        self.assertEqual(eff_category(booking), ("SHOPPING", "DOMAIN_HOSTING", False))


class SplitPartTests(unittest.TestCase):
    def test_parse_parts(self):
        parts = parse_split_parts(
            ["12.5:RESTAURANT", "3:custom-id:c"], "SHOPPING", False,
            [{"subCategories": [{"id": "custom-id", "label": "Custom"}]}],
        )
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["subCategory"], "RESTAURANT")
        self.assertFalse(parts[0]["subCategoryIsCustom"])
        self.assertEqual(parts[1]["subCategory"], "custom-id")
        self.assertTrue(parts[1]["subCategoryIsCustom"])
        self.assertTrue(all(len(part["id"]) == 36 for part in parts))

    def test_invalid_parts(self):
        with self.assertRaises(ValueError):
            parse_split_parts(["-1"], "X", False, [])
        with self.assertRaises(ValueError):
            parse_split_parts(["abc"], "X", False, [])


class FormattingTests(unittest.TestCase):
    def test_bool_and_json(self):
        self.assertTrue(parse_bool("YES"))
        self.assertFalse(parse_bool("0"))
        self.assertEqual(parse_json_value('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_json_value("plain"), "plain")

    def test_date(self):
        self.assertEqual(parse_date_arg("2026-12-31T12:00:00", "due"), "2026-12-31")
        with self.assertRaises(ValueError):
            parse_date_arg("31.12.2026", "due")

    def test_nested(self):
        data = {"a": {"b": 1}}
        set_nested(data, "a.c.d", 2)
        self.assertEqual(data, {"a": {"b": 1, "c": {"d": 2}}})
        unset_nested(data, "a.c.d")
        self.assertEqual(data, {"a": {"b": 1, "c": {}}})


class CliParserTests(unittest.TestCase):
    def test_registry_has_commands(self):
        names = {command.name for command in default_commands()}
        for expected in ("login", "export", "bookings", "edit", "split", "refunds", "stats",
                         "budgets", "transfers", "tags", "categories", "contracts", "planned",
                         "raw", "cache", "update"):
            self.assertIn(expected, names)

    def test_parser_builds(self):
        parser = build_parser()
        args = parser.parse_args(["bookings", "--limit", "3", "--json"])
        self.assertEqual(args.limit, 3)
        self.assertTrue(args.json)

    def test_nested_group_parsing(self):
        parser = build_parser()
        args = parser.parse_args(["planned", "list", "--json"])
        self.assertTrue(args.json)

    def test_normalize_global_flags(self):
        self.assertEqual(_normalize_argv(["--refresh", "planned", "list"]), ["planned", "list", "--refresh"])
        self.assertEqual(_normalize_argv(["--json", "bookings", "--limit", "1"]),
                         ["bookings", "--limit", "1", "--json"])
        self.assertEqual(_normalize_argv(["bookings", "--limit", "1"]), ["bookings", "--limit", "1"])
        self.assertEqual(_normalize_argv(["--verbose", "bookings", "--limit", "1"]),
                         ["bookings", "--limit", "1", "--verbose"])


if __name__ == "__main__":
    unittest.main()
