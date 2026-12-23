"""Tests for split consistency validation and self-update helpers."""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from finanzguru_cli.cli import build_parser
from finanzguru_cli.commands.update import VersionCommand
from finanzguru_cli.config import APP_VERSION
from finanzguru_cli.domain.splits import analyze_split
from finanzguru_cli.services.update import (
    asset_name_for_platform,
    is_newer_version,
    normalize_tag,
    parse_version,
    source_install_dir_for_target,
)


def _child(booking_id: str, amount: float, parent_id: str, *, remaining: bool) -> dict:
    return {
        "id": booking_id,
        "amount": amount,
        "source": "SPLIT",
        "analysisSa": {
            "split": {
                "parent": parent_id,
                "remainingBooking": remaining,
                "children": [],
            }
        },
    }


class SplitConsistencyTests(unittest.TestCase):
    def test_corrupted_orphans_and_wrong_sign_remainder(self):
        parent_id = "ab42bc0e-5881-3069-815b-4cfcdce664e5"
        children = [
            _child("c1", -28.0, parent_id, remaining=False),
            _child("c2", -27.8, parent_id, remaining=False),
            _child("c3", -92.07, parent_id, remaining=False),
            _child("c4", -28.0, parent_id, remaining=False),
            _child("rem", 36.87, parent_id, remaining=True),
        ]
        parent = {
            "id": parent_id,
            "amount": -139.0,
            "analysisSa": {"split": {"children": [child["id"] for child in children]}},
        }
        analysis = {"bookings": [parent, *children]}
        state = analyze_split(analysis, parent, {})
        self.assertEqual(state.orphan_children, ("c1", "c2", "c3", "c4"))
        self.assertEqual(state.remainder_children, ("rem",))
        self.assertAlmostEqual(state.expected_remainder, 36.87)
        self.assertTrue(state.remainder_sign_anomaly)
        self.assertFalse(state.remainder_mismatch)
        self.assertTrue(state.is_inconsistent)
        self.assertFalse(state.can_unsplit)
        issues = "\n".join(state.issues())
        self.assertIn("orphan split child", issues)
        self.assertIn("opposite sign", issues)

    def test_consistent_new_split(self):
        parent = {
            "id": "parent",
            "amount": -7.99,
            "analysisSa": {"split": {"children": ["part1", "part2", "rem"]}},
        }
        children = [
            _child("part1", -2.0, "parent", remaining=False),
            _child("part2", -1.0, "parent", remaining=False),
            _child("rem", -4.99, "parent", remaining=True),
        ]
        analysis = {"bookings": [parent, *children]}
        userdata = {"splits": [{"id": "part1", "amount": -2.0}, {"id": "part2", "amount": -1.0}]}
        state = analyze_split(analysis, parent, userdata)
        self.assertEqual(state.orphan_children, ())
        self.assertEqual(state.missing_children, ())
        self.assertFalse(state.remainder_mismatch)
        self.assertFalse(state.remainder_sign_anomaly)
        self.assertFalse(state.is_inconsistent)
        self.assertTrue(state.can_unsplit)

    def test_legacy_split_without_userdata_is_inconsistent(self):
        parent = {
            "id": "parent",
            "amount": -227.92,
            "analysisSa": {"split": {"children": ["legacy", "rem"]}},
        }
        children = [
            _child("legacy", -209.6, "parent", remaining=False),
            _child("rem", -18.32, "parent", remaining=True),
        ]
        state = analyze_split({"bookings": [parent, *children]}, parent, {})
        self.assertEqual(state.orphan_children, ("legacy",))
        self.assertTrue(state.is_inconsistent)
        self.assertFalse(state.can_unsplit)

    def test_stale_userdata_reference(self):
        parent = {"id": "parent", "amount": -10.0,
                  "analysisSa": {"split": {"children": ["part1", "rem"]}}}
        children = [
            _child("part1", -2.0, "parent", remaining=False),
            _child("rem", -8.0, "parent", remaining=True),
        ]
        userdata = {"splits": [{"id": "part1"}, {"id": "ghost"}]}
        state = analyze_split({"bookings": [parent, *children]}, parent, userdata)
        self.assertEqual(state.missing_children, ("ghost",))
        self.assertEqual(state.orphan_children, ())
        self.assertTrue(state.is_inconsistent)

    def test_remainder_mismatch(self):
        parent = {"id": "parent", "amount": -10.0,
                  "analysisSa": {"split": {"children": ["part1", "rem"]}}}
        children = [
            _child("part1", -2.0, "parent", remaining=False),
            _child("rem", -7.0, "parent", remaining=True),
        ]
        userdata = {"splits": [{"id": "part1"}]}
        state = analyze_split({"bookings": [parent, *children]}, parent, userdata)
        self.assertTrue(state.remainder_mismatch)
        self.assertTrue(state.is_inconsistent)

    def test_no_splits(self):
        booking = {"id": "plain", "amount": -5.0}
        state = analyze_split({"bookings": [booking]}, booking, {})
        self.assertFalse(state.has_children)
        self.assertFalse(state.is_inconsistent)
        self.assertTrue(state.can_unsplit)


class UpdateHelpersTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(parse_version("v0.4.0"), (0, 4, 0))
        self.assertEqual(parse_version("0.10.2"), (0, 10, 2))
        self.assertTrue(is_newer_version("0.4.0", "0.3.9"))
        self.assertFalse(is_newer_version("0.4.0", "0.4.0"))
        self.assertFalse(is_newer_version("0.3.0", "0.4.0"))
        self.assertEqual(normalize_tag("0.4.0"), "v0.4.0")
        self.assertEqual(normalize_tag("v0.4.0"), "v0.4.0")

    def test_asset_selection(self):
        self.assertEqual(asset_name_for_platform("Linux", "x86_64"), "finanzguru-linux-x86_64")
        self.assertEqual(asset_name_for_platform("Linux", "aarch64"), "finanzguru-linux-arm64")
        self.assertEqual(asset_name_for_platform("Windows", "AMD64"), "finanzguru-windows-x86_64.exe")
        self.assertIsNone(asset_name_for_platform("Darwin", "arm64"))
        self.assertIsNone(asset_name_for_platform("Linux", "riscv64"))

    def test_source_install_dir_for_bundle(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp) / "bin"
            bundle = install_dir / "finanzguru.bundle"
            (bundle / "_internal").mkdir(parents=True)
            exe = bundle / "finanzguru"
            exe.write_text("")
            self.assertEqual(source_install_dir_for_target(exe), install_dir)
            legacy = install_dir / "finanzguru"
            legacy.write_text("")
            self.assertEqual(source_install_dir_for_target(legacy), install_dir)

    def test_update_command_parses(self):
        parser = build_parser()
        args = parser.parse_args(["update", "--check", "--json"])
        self.assertTrue(args.check)
        self.assertTrue(args.json)
        self.assertEqual(args.handler.__self__.name, "update")

    def test_version_command_offline(self):
        args = argparse.Namespace(json=False, offline=True, repo="soheilrt/finanzguru-cli")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = VersionCommand().run(args)
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn(f"installed   v{APP_VERSION}", text)
        self.assertIn("not checked", text)

    def test_version_command_parses(self):
        parser = build_parser()
        args = parser.parse_args(["version", "--json"])
        self.assertTrue(args.json)
        self.assertEqual(args.handler.__self__.name, "version")


if __name__ == "__main__":
    unittest.main()
