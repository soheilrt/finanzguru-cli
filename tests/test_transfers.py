"""Tests for transfer / counter-booking helpers and commands."""

from __future__ import annotations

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
from finanzguru_cli.domain.transfers import (
    booking_transfer_info,
    build_balance_ext_updates,
    build_link_updates,
    build_unlink_updates,
    is_transfer_linked,
    standalone_balance_ext,
    transfer_pairs,
    transfer_updates_verified,
    validate_transfer_link,
)


def _booking(booking_id: str, amount: float, *, account: str = "ACC1",
             date: str = "2026-01-10", counter: str | None = None,
             balance_ext: bool = False, planned: bool = False,
             userdata: dict | None = None) -> dict:
    sa: dict = {}
    if counter is not None:
        sa["counterBookingId"] = counter
    if balance_ext:
        sa["balanceExt"] = True
    booking = {
        "id": booking_id,
        "amount": amount,
        "currency": "EUR",
        "booking_date": date,
        "owner_account_number": account,
        "counterpartyName": f"Party {booking_id}",
        "analysisSa": sa,
    }
    if planned:
        booking["planning"] = {"assignedBookingIds": []}
    if userdata is not None:
        booking["_userdata"] = userdata
    return booking


class TransferDomainTests(unittest.TestCase):
    def setUp(self):
        self.a = _booking("aaaa-1111", -50.0, account="ACC1", date="2026-01-02",
                          counter="bbbb-2222", balance_ext=True)
        self.b = _booking("bbbb-2222", 50.0, account="ACC2", date="2026-01-02",
                          counter="aaaa-1111", balance_ext=True)
        self.c = _booking("cccc-3333", 50.0, account="ACC3", date="2026-01-03",
                          balance_ext=True)
        self.d = _booking("dddd-4444", -50.0, account="ACC4", date="2026-01-04")
        self.analysis = {"bookings": [self.a, self.b, self.c, self.d]}

    def test_transfer_pairs_and_standalone(self):
        userdata = {
            "aaaa-1111": {"id": "aaaa-1111", "counterBookingId": "bbbb-2222"},
            "bbbb-2222": {"id": "bbbb-2222"},
        }
        pairs = transfer_pairs(self.analysis, userdata)
        self.assertEqual(len(pairs), 1)
        pair = pairs[0]
        self.assertEqual((pair["aId"], pair["bId"]), ("aaaa-1111", "bbbb-2222"))
        self.assertEqual(pair["storedOn"], "aaaa-1111")
        self.assertEqual(pair["a"]["account"], "ACC1")
        self.assertEqual(pair["b"]["amount"], 50.0)
        self.assertTrue(is_transfer_linked(self.analysis, "aaaa-1111", "bbbb-2222"))
        self.assertFalse(is_transfer_linked(self.analysis, "aaaa-1111", "cccc-3333"))

        standalone = standalone_balance_ext(self.analysis)
        self.assertEqual([item["id"] for item in standalone], ["cccc-3333"])

        info = booking_transfer_info(
            self.a, {"aaaa-1111": self.a, "bbbb-2222": self.b},
            userdata["aaaa-1111"],
        )
        self.assertTrue(info["paired"])
        self.assertEqual(info["counterBookingId"], "bbbb-2222")
        self.assertEqual(info["partner"]["id"], "bbbb-2222")
        self.assertEqual(info["storedCounterBookingId"], "bbbb-2222")

    def test_validate_link_cases(self):
        e = _booking("eeee-5555", 50.0)
        f = _booking("ffff-6666", -50.0, counter="dddd-4444", balance_ext=True)
        analysis = {"bookings": [self.d, e, f]}

        self.assertEqual(
            validate_transfer_link(analysis, e, self.d),
            ("eeee-5555", "dddd-4444"),
        )
        with self.assertRaises(ValueError):
            validate_transfer_link(analysis, e, e)
        with self.assertRaises(ValueError):
            validate_transfer_link(analysis, self.c, e)  # both positive
        with self.assertRaises(ValueError):
            validate_transfer_link(analysis, e, _booking("zero", 0.0))

        mismatch = _booking("frac", -49.5)
        with self.assertRaises(RuntimeError):
            validate_transfer_link(analysis, e, mismatch)
        self.assertEqual(
            validate_transfer_link(analysis, e, mismatch, force=True),
            ("eeee-5555", "frac"),
        )
        planned = _booking("plan", -50.0, planned=True)
        with self.assertRaises(ValueError):
            validate_transfer_link(analysis, e, planned)

        # f is already linked to d.
        with self.assertRaises(RuntimeError):
            validate_transfer_link(analysis, f, e)
        self.assertEqual(
            validate_transfer_link(analysis, f, e, force=True),
            ("ffff-6666", "eeee-5555"),
        )
        # Stored userdata link pointing at e also counts as already linked.
        with self.assertRaises(RuntimeError):
            validate_transfer_link(
                {"bookings": [self.d, e]}, e, self.d,
                userdata_map={"someone": {"id": "someone", "counterBookingId": "eeee-5555"},
                              "dddd-4444": {}},
            )

    def test_build_link_updates(self):
        e = _booking("eeee-5555", 50.0)
        analysis = {"bookings": [self.a, self.b, e]}
        userdata = {
            "aaaa-1111": {"counterBookingId": "bbbb-2222"},
            "bbbb-2222": {"counterBookingId": "aaaa-1111"},
            "eeee-5555": {},
        }
        updates = build_link_updates(analysis, self.a, e, userdata)
        self.assertEqual(updates["bbbb-2222"], {"counterBookingId": None})
        self.assertEqual(updates["aaaa-1111"], {
            "balanceExt": None,
            "counterBookingId": "eeee-5555",
        })
        self.assertEqual(updates["eeee-5555"], {
            "balanceExt": None,
            "counterBookingId": None,
        })

    def test_build_unlink_updates(self):
        userdata = {
            "aaaa-1111": {"counterBookingId": "bbbb-2222"},
            "bbbb-2222": {},
            "eeee-5555": {"counterBookingId": "bbbb-2222"},
        }
        updates = build_unlink_updates(self.analysis, self.b, userdata)
        self.assertEqual(updates["bbbb-2222"], {
            "balanceExt": False,
            "counterBookingId": None,
        })
        self.assertEqual(updates["aaaa-1111"], {"counterBookingId": None})
        self.assertEqual(updates["eeee-5555"], {"counterBookingId": None})

        with self.assertRaises(RuntimeError):
            build_unlink_updates({"bookings": [self.d]}, self.d, {})

    def test_build_balance_ext_updates(self):
        userdata = {
            "aaaa-1111": {"counterBookingId": "bbbb-2222"},
            "bbbb-2222": {},
        }
        # Marking the derived side breaks the stored edge on the other side.
        mark = build_balance_ext_updates(self.analysis, self.b, True, userdata)
        self.assertEqual(mark["bbbb-2222"], {
            "balanceExt": True,
            "counterBookingId": None,
        })
        self.assertEqual(mark["aaaa-1111"], {"counterBookingId": None})

        # Unmarking clears the current booking and its partner.
        unmark = build_balance_ext_updates(self.analysis, self.b, False, userdata)
        self.assertEqual(unmark["bbbb-2222"], {
            "balanceExt": False,
            "counterBookingId": None,
        })
        self.assertEqual(unmark["aaaa-1111"], {"counterBookingId": None})

        # Standalone mark/unmark only touches the booking itself.
        standalone = build_balance_ext_updates(self.analysis, self.d, True, {})
        self.assertEqual(standalone, {
            "dddd-4444": {"balanceExt": True, "counterBookingId": None},
        })

    def test_verification_helpers(self):
        linked_analysis = {
            "bookings": [
                _booking("a", -10, counter="b", balance_ext=True),
                _booking("b", 10, counter="a", balance_ext=True),
            ],
        }
        updates = {"a": {}, "b": {}}
        self.assertTrue(transfer_updates_verified(
            linked_analysis, updates, linked_pair=("a", "b"),
        ))
        unlinked_analysis = {
            "bookings": [_booking("a", -10), _booking("b", 10)],
        }
        self.assertTrue(transfer_updates_verified(
            unlinked_analysis, updates, balance_ext_booking=("a", False),
        ))
        self.assertFalse(transfer_updates_verified(
            linked_analysis, updates, balance_ext_booking=("a", False),
        ))


class FakeAnalysis:
    def __init__(self, analysis):
        self._analysis = analysis
        self.recomputed = None

    def get_analysis(self):
        return self.recomputed or self._analysis

    def get_tags(self):
        return []

    def get_categories(self):
        return []

    def get_contracts(self):
        return []

    def recompute_analysis(self, *, no_analyze=False):
        return None if no_analyze else self.recomputed


class FakeBookingService:
    def __init__(self, analysis):
        self.analysis = analysis
        self.userdata = {
            "aaaa-1111": {"id": "aaaa-1111", "counterBookingId": "bbbb-2222", "tagIds": []},
            "bbbb-2222": {"id": "bbbb-2222", "tagIds": []},
        }
        self.patch_calls = []
        self.put_calls = []

    def resolve(self, ref):
        bookings = self.analysis.get_analysis().get("bookings") or []
        for booking in bookings:
            if booking.get("id") == ref:
                return booking
        for booking in bookings:
            if str(booking.get("id") or "").startswith(ref) and len(ref) >= 4:
                return booking
        raise ValueError(f"Booking {ref!r} not found")

    def userdata_map(self):
        return dict(self.userdata)

    def patch_userdata(self, updates):
        self.patch_calls.append(updates)
        return {"ok": True}

    def put_userdata(self, booking_id, body):
        self.put_calls.append((booking_id, body))
        return {"ok": True}


class FakeRuntime:
    def __init__(self, analysis):
        self.client = SimpleNamespace(uid="uid-1")
        self.analysis = FakeAnalysis(analysis)
        self.bookings = FakeBookingService(self.analysis)


def _run_handler(argv, runtime):
    parser = build_parser()
    args = parser.parse_args(argv)
    with patch.object(Runtime, "from_args", return_value=runtime):
        return args.handler(args)


class TransferCommandTests(unittest.TestCase):
    def setUp(self):
        self.a = _booking("aaaa-1111", -50.0, account="ACC1", date="2026-01-02")
        self.b = _booking("bbbb-2222", 50.0, account="ACC2", date="2026-01-02")
        self.analysis = {"bookings": [self.a, self.b], "accounts": [], "bookingGroups": []}

    def test_parser(self):
        parser = build_parser()
        args = parser.parse_args(["transfers", "list", "--booking", "aaaa", "--all", "--json"])
        self.assertEqual(args.transfers_command, "list")
        self.assertTrue(args.all)
        self.assertTrue(args.json)

        args = parser.parse_args(["transfer", "link", "aaaa-1111", "bbbb-2222", "--force", "--dry-run"])
        self.assertEqual(args.transfers_command, "link")
        self.assertTrue(args.force)
        self.assertTrue(args.dry_run)

        args = parser.parse_args(["transfers", "unlink", "aaaa-1111", "--no-analyze"])
        self.assertEqual(args.transfers_command, "unlink")
        self.assertTrue(args.no_analyze)

        args = parser.parse_args(["transfers", "mark", "aaaa-1111", "--dry-run"])
        self.assertEqual(args.transfers_command, "mark")
        args = parser.parse_args(["transfers", "unmark", "aaaa-1111", "--dry-run"])
        self.assertEqual(args.transfers_command, "unmark")

    def test_link_dry_run_and_actual(self):
        runtime = FakeRuntime(self.analysis)
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "transfers", "link", "aaaa-1111", "bbbb-2222", "--dry-run",
            ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.bookings.patch_calls, [])
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["method"], "PATCH")
        self.assertEqual(dry["path"], "/bac/v4/user/uid-1/bookings-userdata")
        self.assertEqual(dry["body"]["updates"]["aaaa-1111"], {
            "balanceExt": None,
            "counterBookingId": "bbbb-2222",
        })
        self.assertEqual(dry["body"]["updates"]["bbbb-2222"], {
            "balanceExt": None,
            "counterBookingId": None,
        })

        # Make the recomputed analysis reflect the link.
        runtime.analysis.recomputed = {"bookings": [
            _booking("aaaa-1111", -50.0, counter="bbbb-2222", balance_ext=True),
            _booking("bbbb-2222", 50.0, counter="aaaa-1111", balance_ext=True),
        ]}
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "transfers", "link", "aaaa-1111", "bbbb-2222", "--json",
            ], runtime)
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertTrue(result["verified"])
        self.assertEqual(result["storedOn"], "aaaa-1111")
        self.assertEqual(len(runtime.bookings.patch_calls), 1)

    def test_unlink_mark_unmark(self):
        linked_a = _booking("aaaa-1111", -50.0, counter="bbbb-2222", balance_ext=True)
        linked_b = _booking("bbbb-2222", 50.0, counter="aaaa-1111", balance_ext=True)
        runtime = FakeRuntime({"bookings": [linked_a, linked_b]})
        # FakeBookingService starts with a -> b stored.
        runtime.bookings.analysis._analysis = {"bookings": [linked_a, linked_b]}
        runtime.analysis.recomputed = {"bookings": [
            _booking("aaaa-1111", -50.0), _booking("bbbb-2222", 50.0),
        ]}
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "transfers", "unlink", "bbbb-2222", "--json",
            ], runtime)
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertTrue(result["verified"])
        self.assertEqual(result["updates"]["bbbb-2222"], {
            "balanceExt": False,
            "counterBookingId": None,
        })
        self.assertEqual(result["updates"]["aaaa-1111"], {"counterBookingId": None})

        # Mark dry-run on the derived side includes clearing the stored owner.
        runtime2 = FakeRuntime({"bookings": [linked_a, linked_b]})
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "transfers", "mark", "bbbb-2222", "--dry-run",
            ], runtime2)
        self.assertEqual(code, 0)
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["body"]["updates"]["aaaa-1111"], {"counterBookingId": None})
        self.assertEqual(dry["body"]["updates"]["bbbb-2222"], {
            "balanceExt": True,
            "counterBookingId": None,
        })

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "transfers", "unmark", "bbbb-2222", "--dry-run",
            ], runtime2)
        self.assertEqual(code, 0)
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["body"]["updates"]["bbbb-2222"], {
            "balanceExt": False,
            "counterBookingId": None,
        })

    def test_edit_balance_ext_uses_app_workflow(self):
        linked_a = _booking("aaaa-1111", -50.0, counter="bbbb-2222", balance_ext=True)
        linked_b = _booking("bbbb-2222", 50.0, counter="aaaa-1111", balance_ext=True)
        runtime = FakeRuntime({"bookings": [linked_a, linked_b]})
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler([
                "edit", "bbbb-2222", "--balance-ext", "--dry-run", "--json",
            ], runtime)
        self.assertEqual(code, 0)
        dry = json.loads(out.getvalue())
        self.assertEqual(dry["changes"]["balanceExt"], True)
        self.assertTrue(dry["body"]["balanceExt"])
        self.assertNotIn("counterBookingId", dry["body"])
        self.assertEqual(dry["collateralUpdates"], {
            "aaaa-1111": {"counterBookingId": None},
        })

        runtime.analysis.recomputed = {"bookings": [
            _booking("aaaa-1111", -50.0),
            _booking("bbbb-2222", 50.0, balance_ext=True),
        ]}
        code = _run_handler([
            "edit", "bbbb-2222", "--balance-ext", "--no-analyze",
        ], runtime)
        self.assertEqual(code, 0)
        self.assertEqual(runtime.bookings.patch_calls[-1], {
            "aaaa-1111": {"counterBookingId": None},
        })
        self.assertEqual(runtime.bookings.put_calls[-1][0], "bbbb-2222")
        self.assertTrue(runtime.bookings.put_calls[-1][1]["balanceExt"])
        self.assertNotIn("counterBookingId", runtime.bookings.put_calls[-1][1])

        with self.assertRaises(ValueError):
            _run_handler([
                "edit", "bbbb-2222", "--balance-ext", "--set", "counterBookingId=aaaa-1111",
            ], runtime)

    def test_list_and_show_transfer_info(self):
        a = _booking("aaaa-1111", -50.0, counter="bbbb-2222", balance_ext=True)
        b = _booking("bbbb-2222", 50.0, counter="aaaa-1111", balance_ext=True)
        c = _booking("cccc-3333", 10.0, balance_ext=True)
        runtime = FakeRuntime({"bookings": [a, b, c], "accounts": [], "bookingGroups": []})
        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["transfers", "list", "--json"], runtime)
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(len(data["transfers"]), 1)
        self.assertEqual(data["transfers"][0]["aId"], "aaaa-1111")
        self.assertEqual(data["transfers"][0]["storedOn"], "aaaa-1111")
        self.assertEqual([item["id"] for item in data["standaloneBalanceExt"]], ["cccc-3333"])

        out = io.StringIO()
        with redirect_stdout(out):
            code = _run_handler(["show", "aaaa-1111", "--json"], runtime)
        self.assertEqual(code, 0)
        shown = json.loads(out.getvalue())
        self.assertTrue(shown["transfer"]["paired"])
        self.assertEqual(shown["transfer"]["counterBookingId"], "bbbb-2222")
        self.assertEqual(shown["transfer"]["partner"]["id"], "bbbb-2222")


if __name__ == "__main__":
    unittest.main()
