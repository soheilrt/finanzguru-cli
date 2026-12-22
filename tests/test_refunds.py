"""Tests for refund relationship helpers and commands."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from finanzguru_cli.cli import build_parser
from finanzguru_cli.domain.refunds import (
    build_link_updates,
    build_remove_refund_userdata,
    build_unlink_updates,
    linked_refunds,
    unlink_targets,
    unlinked_refund_candidates,
    validate_refund_link,
)
from finanzguru_cli.services.bookings import BookingService


def _booking(booking_id: str, amount: float, *, refund: dict | None = None,
             split: dict | None = None) -> dict:
    analysis_sa: dict = {}
    if refund is not None:
        analysis_sa["refund"] = refund
    if split is not None:
        analysis_sa["split"] = split
    return {
        "id": booking_id,
        "amount": amount,
        "booking_date": "2026-01-10",
        "analysisSa": analysis_sa,
    }


class RefundDomainTests(unittest.TestCase):
    def setUp(self):
        self.original = _booking("orig", -50.0, refund={
            "refundBookingIds": ["ref1"], "connectedAutomatically": False,
        })
        self.refund = _booking("ref1", 50.0, refund={
            "originalBookingId": "orig", "connectedAutomatically": False,
        })
        self.candidate = _booking("cand", 19.99, refund={
            "potentialOriginalBookingIds": ["orig", "other"],
        })
        self.analysis = {"bookings": [self.original, self.refund, self.candidate]}

    def test_linked_refunds_and_unmatched(self):
        links = linked_refunds(self.analysis)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["originalId"], "orig")
        self.assertEqual(links[0]["refundId"], "ref1")
        self.assertFalse(links[0]["connectedAutomatically"])

        candidates = unlinked_refund_candidates(self.analysis)
        self.assertEqual([item["bookingId"] for item in candidates], ["cand"])
        self.assertEqual(candidates[0]["potentialOriginalBookingIds"], ["orig", "other"])

    def test_split_children_do_not_duplicate_links(self):
        parent = _booking("parent", -10.0, split={"children": ["child1", "child2"]})
        child = _booking("child1", -4.0, refund={
            "refundBookingIds": ["ref1"], "connectedAutomatically": True,
        }, split={"parent": "parent", "children": []})
        refund = _booking("ref1", 4.0, refund={
            "originalBookingId": "parent", "connectedAutomatically": True,
        })
        links = linked_refunds({"bookings": [parent, child, refund]})
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["originalId"], "parent")
        self.assertTrue(links[0]["connectedAutomatically"])

    def test_validate_link_cases(self):
        refund_id, original_id = validate_refund_link(
            self.analysis,
            _booking("new_refund", 12.5),
            self.original,
        )
        self.assertEqual((refund_id, original_id), ("new_refund", "orig"))

        with self.assertRaises(ValueError):
            validate_refund_link(self.analysis, self.original, self.refund)
        with self.assertRaises(ValueError):
            validate_refund_link(self.analysis, _booking("same", -5.0), self.original)
        with self.assertRaises(ValueError):
            validate_refund_link(self.analysis, _booking("pos_orig", 5.0), _booking("pos_original", 10.0))

        already = _booking("already", 20.0, refund={"originalBookingId": "other"})
        with self.assertRaises(RuntimeError):
            validate_refund_link(self.analysis, already, self.original)
        self.assertEqual(
            validate_refund_link(self.analysis, already, self.original, force=True),
            ("already", "orig"),
        )

        split_parent = _booking("split_parent", -20.0, split={"children": ["part"]})
        with self.assertRaises(RuntimeError):
            validate_refund_link(self.analysis, _booking("ref", 20.0), split_parent)
        self.assertEqual(
            validate_refund_link(
                self.analysis, _booking("ref", 20.0), split_parent, force=True,
            ),
            ("ref", "split_parent"),
        )

    def test_link_updates_match_app_shape(self):
        updates = build_link_updates("ref1", "orig")
        self.assertEqual(updates, {
            "ref1": {
                "refundOriginalBookingId": "orig",
                "balanceExt": None,
                "counterBookingId": None,
            },
            "orig": {
                "balanceExt": None,
                "counterBookingId": None,
            },
        })

    def test_unlink_manual_and_automatic(self):
        self.assertEqual(
            build_remove_refund_userdata(self.refund),
            {"refundOriginalBookingId": None},
        )
        auto_refund = _booking("auto", 5.0, refund={
            "originalBookingId": "orig", "connectedAutomatically": True,
        })
        self.assertEqual(
            build_remove_refund_userdata(auto_refund),
            {"shouldNotConnectRefundAutomatically": True},
        )
        updates = build_unlink_updates({"bookings": [self.original, self.refund, auto_refund]}, ["ref1", "auto"])
        self.assertEqual(updates, {
            "ref1": {"refundOriginalBookingId": None},
            "auto": {"shouldNotConnectRefundAutomatically": True},
        })

    def test_unlink_targets_refund_original_and_split_parent(self):
        self.assertEqual(unlink_targets(self.analysis, self.refund), ["ref1"])
        self.assertEqual(unlink_targets(self.analysis, self.original), ["ref1"])

        parent = _booking("parent", -10.0, split={"children": ["child1"]})
        child = _booking("child1", -4.0, refund={"refundBookingIds": ["ref1"]},
                         split={"parent": "parent", "children": []})
        refund = _booking("ref1", 4.0, refund={"originalBookingId": "parent"})
        split_analysis = {"bookings": [parent, child, refund]}
        self.assertEqual(unlink_targets(split_analysis, parent), ["ref1"])

        with self.assertRaises(RuntimeError):
            unlink_targets({"bookings": [_booking("plain", -1.0)]}, _booking("plain", -1.0))
        with self.assertRaises(RuntimeError):
            unlink_targets(self.analysis, self.candidate)


class RefundCommandTests(unittest.TestCase):
    def test_parser(self):
        parser = build_parser()
        args = parser.parse_args(["refunds", "list", "--unlinked", "--json"])
        self.assertEqual(args.refunds_command, "list")
        self.assertTrue(args.unlinked)
        self.assertTrue(args.json)

        args = parser.parse_args(["refund", "link", "ref1", "orig", "--force", "--dry-run"])
        self.assertEqual(args.refunds_command, "link")
        self.assertEqual((args.refund_id, args.original_id), ("ref1", "orig"))
        self.assertTrue(args.force)
        self.assertTrue(args.dry_run)

        args = parser.parse_args(["refunds", "unlink", "ref1", "--dry-run"])
        self.assertEqual(args.refunds_command, "unlink")
        self.assertEqual(args.booking_id, "ref1")

    def test_patch_userdata_endpoint(self):
        class FakeClient:
            uid = "uid-1"

            def __init__(self):
                self.calls = []

            def patch(self, path, body=None):
                self.calls.append((path, body))
                return {"ok": True}

        client = FakeClient()
        service = BookingService(client, analysis=None)  # type: ignore[arg-type]
        updates = {"ref1": {"refundOriginalBookingId": "orig"}}
        service.patch_userdata(updates)
        self.assertEqual(client.calls, [
            ("/bac/v4/user/uid-1/bookings-userdata", {"updates": updates}),
        ])


if __name__ == "__main__":
    unittest.main()
