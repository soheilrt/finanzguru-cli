"""Refund relationship helpers mirroring Finanzguru's booking userdata model.

The original app stores refund links in booking userdata:
- ``refundOriginalBookingId`` on the positive refund booking points to the
  original expense booking (the split parent for split originals).
- Unlinking an automatically detected refund sets
  ``shouldNotConnectRefundAutomatically`` on the refund booking so the backend
  will not reconnect it on the next analysis.
- Linking clears conflicting counter-booking flags (``balanceExt`` and
  ``counterBookingId``) on both sides.
"""

from __future__ import annotations

from typing import Any

from .resolvers import bookings_by_id


def refund_info(booking: dict | None) -> dict:
    if not booking:
        return {}
    return ((booking.get("analysisSa") or {}).get("refund") or {})


def split_parent_id(booking: dict | None) -> str | None:
    if not booking:
        return None
    split = (booking.get("analysisSa") or {}).get("split") or {}
    parent = split.get("parent")
    return str(parent) if parent else None


def canonical_original_id(booking: dict) -> str:
    """Return the booking id refunds attach to (the parent for split children)."""
    return split_parent_id(booking) or str(booking.get("id") or "")


def is_refund_booking(booking: dict, userdata: dict | None = None) -> bool:
    info = refund_info(booking)
    if info.get("originalBookingId"):
        return True
    return bool((userdata or {}).get("refundOriginalBookingId"))


def _link_record(original_id: str, refund_id: str, original: dict | None,
                 refund: dict | None) -> dict:
    original_info = refund_info(original)
    refund_booking_info = refund_info(refund)
    automatic = bool(
        refund_booking_info.get("connectedAutomatically")
        or original_info.get("connectedAutomatically")
    )
    return {
        "originalId": original_id,
        "refundId": refund_id,
        "original": original,
        "refund": refund,
        "connectedAutomatically": automatic,
    }


def linked_refunds(analysis: dict) -> list[dict]:
    """Collect unique original -> refund links from an analysis snapshot."""
    index = bookings_by_id(analysis)
    links: list[dict] = []
    seen: set[tuple[str, str]] = set()

    # Refund side carries originalBookingId, including the split parent id.
    for booking in analysis.get("bookings") or []:
        info = refund_info(booking)
        original_id = info.get("originalBookingId")
        if not original_id:
            continue
        refund_id = str(booking.get("id") or "")
        key = (str(original_id), refund_id)
        if key in seen:
            continue
        seen.add(key)
        original = index.get(str(original_id))
        links.append(_link_record(str(original_id), refund_id, original, booking))

    # Fallback for originals (or split children) exposing refundBookingIds even
    # if the refund-side booking entry is absent from the snapshot.
    for booking in analysis.get("bookings") or []:
        info = refund_info(booking)
        refund_ids = info.get("refundBookingIds") or []
        if not refund_ids:
            continue
        original_id = canonical_original_id(booking)
        original = index.get(original_id) or booking
        for refund_id in refund_ids:
            refund_id = str(refund_id)
            key = (original_id, refund_id)
            if key in seen:
                continue
            seen.add(key)
            links.append(_link_record(original_id, refund_id, original, index.get(refund_id)))

    links.sort(key=lambda link: (
        str((link.get("original") or {}).get("booking_date") or ""),
        link.get("originalId") or "",
        link.get("refundId") or "",
    ), reverse=True)
    return links


def unlinked_refund_candidates(analysis: dict) -> list[dict]:
    """Positive refund candidates that still need an original booking."""
    candidates = []
    for booking in analysis.get("bookings") or []:
        info = refund_info(booking)
        if info.get("originalBookingId"):
            continue
        potential = info.get("potentialOriginalBookingIds") or []
        if not potential:
            continue
        candidates.append({
            "booking": booking,
            "bookingId": str(booking.get("id") or ""),
            "potentialOriginalBookingIds": [str(item) for item in potential],
        })
    candidates.sort(key=lambda item: (
        str(item["booking"].get("booking_date") or item["booking"].get("timestamp") or ""),
        item["bookingId"],
    ), reverse=True)
    return candidates


def refund_ids_for_booking(booking: dict, index: dict[str, dict]) -> list[str]:
    """Refund ids associated with an original booking (directly or as split parent)."""
    info = refund_info(booking)
    refund_ids = [str(item) for item in info.get("refundBookingIds") or []]
    if refund_ids:
        return refund_ids
    split = (booking.get("analysisSa") or {}).get("split") or {}
    for child_id in split.get("children") or []:
        child = index.get(str(child_id))
        if not child:
            continue
        child_ids = [str(item) for item in refund_info(child).get("refundBookingIds") or []]
        if child_ids:
            return child_ids
    return []


def validate_refund_link(analysis: dict, refund_booking: dict, original_booking: dict, *,
                         userdata_map: dict[str, dict] | None = None,
                         force: bool = False) -> tuple[str, str]:
    """Validate linking and return (refund_id, canonical original_id)."""
    del analysis  # reserved for future checks against the full snapshot
    refund_id = str(refund_booking.get("id") or "")
    original_id = canonical_original_id(original_booking)
    if not refund_id or not original_id:
        raise ValueError("Refund and original booking ids are required.")
    if refund_id == original_id or refund_id == str(original_booking.get("id")):
        raise ValueError("A booking cannot be linked as a refund of itself.")

    refund_amount = float(refund_booking.get("amount") or 0)
    if refund_amount <= 0:
        raise ValueError(
            f"Refund booking {refund_id} has amount {refund_amount:.2f}; "
            "only positive incoming refund transactions can be marked as refunds."
        )
    original_amount = float(original_booking.get("amount") or 0)
    if original_amount >= 0:
        raise ValueError(
            f"Original booking {original_id} has amount {original_amount:.2f}; "
            "the original transaction must be an expense (negative amount)."
        )

    existing = refund_info(refund_booking).get("originalBookingId")
    if not existing and userdata_map:
        existing = (userdata_map.get(refund_id) or {}).get("refundOriginalBookingId")
    if existing and str(existing) != original_id and not force:
        raise RuntimeError(
            f"Refund booking {refund_id} is already linked to {existing}. "
            "Unlink it first or pass --force to reassign."
        )

    original_split = (original_booking.get("analysisSa") or {}).get("split") or {}
    has_original_split = bool(original_split.get("children")) or bool(
        (userdata_map or {}).get(original_id, {}).get("splits")
    )
    if has_original_split and not force:
        raise RuntimeError(
            f"Original booking {original_id} is split. The Finanzguru app asks to remove "
            "the split before assigning a refund. Re-run with --force to link the refund "
            "to the split parent directly (the split itself is left untouched)."
        )

    refund_split = (refund_booking.get("analysisSa") or {}).get("split") or {}
    if (refund_split.get("parent") or refund_split.get("children")) and not force:
        raise RuntimeError(
            f"Refund booking {refund_id} is part of a split. Re-run with --force to link "
            "the chosen booking directly."
        )
    return refund_id, original_id


def build_link_updates(refund_id: str, original_id: str) -> dict[str, dict]:
    """PATCH /bookings-userdata updates matching the app's addRefundBooking."""
    return {
        refund_id: {
            "refundOriginalBookingId": original_id,
            "balanceExt": None,
            "counterBookingId": None,
        },
        original_id: {
            "balanceExt": None,
            "counterBookingId": None,
        },
    }


def unlink_targets(analysis: dict, booking: dict, userdata: dict | None = None) -> list[str]:
    """Resolve which refund booking ids should be unlinked for a given booking."""
    index = bookings_by_id(analysis)
    booking_id = str(booking.get("id") or "")
    if is_refund_booking(booking, userdata):
        return [booking_id]
    refund_ids = refund_ids_for_booking(booking, index)
    if refund_ids:
        return refund_ids
    parent_id = split_parent_id(booking)
    if parent_id and parent_id != booking_id:
        parent = index.get(parent_id)
        if parent:
            refund_ids = refund_ids_for_booking(parent, index)
            if refund_ids:
                return refund_ids
    raise RuntimeError(
        f"Booking {booking_id} has no linked refunds. Run `finanzguru refunds list`."
    )


def build_remove_refund_userdata(refund_booking: dict | None) -> dict:
    """Per-refund patch matching the app's createRemoveRefundUserData."""
    if refund_info(refund_booking).get("connectedAutomatically") is True:
        return {"shouldNotConnectRefundAutomatically": True}
    return {"refundOriginalBookingId": None}


def build_unlink_updates(analysis: dict, refund_ids: list[str]) -> dict[str, dict]:
    index = bookings_by_id(analysis)
    return {
        refund_id: build_remove_refund_userdata(index.get(refund_id))
        for refund_id in refund_ids
    }


def booking_summary(booking: dict | None) -> dict[str, Any] | None:
    if not booking:
        return None
    return {
        "id": booking.get("id"),
        "date": str(booking.get("booking_date") or booking.get("timestamp") or "")[:10],
        "amount": booking.get("amount"),
        "currency": booking.get("currency") or "EUR",
        "counterparty": (
            booking.get("counterpartyName")
            or (booking.get("counterparty") or {}).get("name")
            or booking.get("purpose")
            or ""
        ),
    }
