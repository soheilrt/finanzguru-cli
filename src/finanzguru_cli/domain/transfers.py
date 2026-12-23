"""Transfer / balance-external booking helpers mirroring Finanzguru's app model.

Finanzguru stores internal account-to-account transfers as a one-sided
``counterBookingId`` in booking userdata (the backend derives the reciprocal
link and ``analysisSa.balanceExt = true`` on both bookings). A standalone
balance-external booking is marked with userdata ``balanceExt = true`` and no
counter booking.

The app's actions map to these payloads:
- link two bookings: clear the second booking's link, clear ``balanceExt`` on
  both, then store ``counterBookingId`` on the first booking pointing at the
  second.
- unmark / unlink: clear ``balanceExt`` and ``counterBookingId`` on the booking
  and clear ``counterBookingId`` on its partner (and any stale stored owner).
"""

from __future__ import annotations

from typing import Any

from .refunds import booking_summary
from .resolvers import bookings_by_id, is_planned_booking


def _analysis_sa(booking: dict | None) -> dict:
    return (booking or {}).get("analysisSa") or {}


def transfer_partner_id(booking: dict | None) -> str | None:
    partner = _analysis_sa(booking).get("counterBookingId")
    return str(partner) if partner else None


def stored_counter_booking_id(userdata: dict | None) -> str | None:
    partner = (userdata or {}).get("counterBookingId")
    return str(partner) if partner else None


def is_balance_ext(booking: dict | None) -> bool:
    return bool(_analysis_sa(booking).get("balanceExt"))


def _transfer_booking_summary(booking: dict | None) -> dict[str, Any] | None:
    summary = booking_summary(booking)
    if summary is None:
        return None
    summary["account"] = (booking or {}).get("owner_account_number")
    summary["counterpartyAccount"] = (booking or {}).get("creditor_account_number")
    return summary


def booking_transfer_info(booking: dict, index: dict[str, dict] | None = None,
                          userdata: dict | None = None) -> dict[str, Any]:
    sa = _analysis_sa(booking)
    partner_id = transfer_partner_id(booking)
    partner = (index or {}).get(partner_id) if partner_id else None
    return {
        "balanceExt": bool(sa.get("balanceExt")),
        "counterBookingId": partner_id,
        "partnerId": partner_id,
        "partner": _transfer_booking_summary(partner),
        "storedCounterBookingId": stored_counter_booking_id(userdata),
        "paired": bool(partner_id),
    }


def transfer_pairs(analysis: dict, userdata_map: dict[str, dict] | None = None) -> list[dict]:
    """Return unique counter-booking pairs derived from the analysis snapshot."""
    index = bookings_by_id(analysis)
    userdata_map = userdata_map or {}
    seen: set[frozenset[str]] = set()
    pairs: list[dict] = []
    for booking in analysis.get("bookings") or []:
        booking_id = str(booking.get("id") or "")
        partner_id = transfer_partner_id(booking)
        if not booking_id or not partner_id or partner_id == booking_id:
            continue
        partner = index.get(partner_id)
        if not partner:
            continue
        key = frozenset((booking_id, partner_id))
        if key in seen:
            continue
        seen.add(key)

        stored_on = None
        if stored_counter_booking_id(userdata_map.get(booking_id)) == partner_id:
            stored_on = booking_id
        elif stored_counter_booking_id(userdata_map.get(partner_id)) == booking_id:
            stored_on = partner_id

        if stored_on == partner_id:
            first_id, second_id = partner_id, booking_id
            first, second = partner, booking
        elif stored_on == booking_id:
            first_id, second_id = booking_id, partner_id
            first, second = booking, partner
        elif booking_id <= partner_id:
            first_id, second_id = booking_id, partner_id
            first, second = booking, partner
        else:
            first_id, second_id = partner_id, booking_id
            first, second = partner, booking

        pairs.append({
            "aId": first_id,
            "bId": second_id,
            "a": _transfer_booking_summary(first),
            "b": _transfer_booking_summary(second),
            "storedOn": stored_on,
        })

    def sort_key(pair: dict) -> tuple[str, str, str]:
        dates = [
            str((pair.get("a") or {}).get("date") or ""),
            str((pair.get("b") or {}).get("date") or ""),
        ]
        return (max(dates), str(pair.get("aId") or ""), str(pair.get("bId") or ""))

    pairs.sort(key=sort_key, reverse=True)
    return pairs


def standalone_balance_ext(analysis: dict) -> list[dict]:
    """Bookings marked balance-external without a linked counter booking."""
    rows = []
    for booking in analysis.get("bookings") or []:
        sa = _analysis_sa(booking)
        if sa.get("balanceExt") and not sa.get("counterBookingId"):
            summary = _transfer_booking_summary(booking)
            if summary is not None:
                rows.append(summary)
    rows.sort(key=lambda item: (
        str(item.get("date") or ""),
        str(item.get("id") or ""),
    ), reverse=True)
    return rows


def _counter_booking_owners(userdata_map: dict[str, dict] | None, target_id: str,
                            *, exclude: set[str] | None = None) -> set[str]:
    exclude = exclude or set()
    owners: set[str] = set()
    for booking_id, userdata in (userdata_map or {}).items():
        if booking_id in exclude:
            continue
        if stored_counter_booking_id(userdata) == target_id:
            owners.add(str(booking_id))
    return owners


def is_transfer_linked(analysis: dict, booking_a_id: str, booking_b_id: str) -> bool:
    index = bookings_by_id(analysis)
    a = index.get(booking_a_id)
    b = index.get(booking_b_id)
    if not a or not b:
        return False
    sa_a = _analysis_sa(a)
    sa_b = _analysis_sa(b)
    return (
        str(sa_a.get("counterBookingId") or "") == booking_b_id
        and str(sa_b.get("counterBookingId") or "") == booking_a_id
    )


def validate_transfer_link(analysis: dict, booking_a: dict, booking_b: dict, *,
                           userdata_map: dict[str, dict] | None = None,
                           force: bool = False) -> tuple[str, str]:
    a_id = str(booking_a.get("id") or "")
    b_id = str(booking_b.get("id") or "")
    if not a_id or not b_id:
        raise ValueError("Both booking ids are required to link a transfer.")
    if a_id == b_id:
        raise ValueError("A booking cannot be linked as a counter booking of itself.")
    if is_planned_booking(booking_a) or is_planned_booking(booking_b):
        raise ValueError("Planned/predicted bookings cannot be linked as a transfer pair.")

    amount_a = float(booking_a.get("amount") or 0)
    amount_b = float(booking_b.get("amount") or 0)
    if amount_a == 0 or amount_b == 0:
        raise ValueError("Zero-amount bookings cannot be linked as a transfer pair.")
    if amount_a * amount_b > 0:
        raise ValueError(
            "Transfer pairs must have opposite signs (one outgoing, one incoming); "
            f"got {amount_a:.2f} and {amount_b:.2f}."
        )
    if abs(amount_a + amount_b) > 0.005 and not force:
        raise RuntimeError(
            f"Booking amounts do not cancel out ({amount_a:.2f} and {amount_b:.2f}). "
            "Re-run with --force to link them anyway."
        )

    existing_a = transfer_partner_id(booking_a) or stored_counter_booking_id(
        (userdata_map or {}).get(a_id)
    )
    existing_b = transfer_partner_id(booking_b) or stored_counter_booking_id(
        (userdata_map or {}).get(b_id)
    )
    if existing_a and existing_a != b_id and not force:
        raise RuntimeError(
            f"Booking {a_id} is already linked to {existing_a}. "
            "Unlink it first or pass --force to reassign."
        )
    if existing_b and existing_b != a_id and not force:
        raise RuntimeError(
            f"Booking {b_id} is already linked to {existing_b}. "
            "Unlink it first or pass --force to reassign."
        )

    # A stored edge pointing at either booking from a different booking also
    # means one of them is already paired in userdata.
    if not force:
        owners_a = _counter_booking_owners(userdata_map, a_id, exclude={a_id, b_id})
        owners_b = _counter_booking_owners(userdata_map, b_id, exclude={a_id, b_id})
        if owners_a:
            raise RuntimeError(
                f"Booking {a_id} is already linked from {', '.join(sorted(owners_a))}. "
                "Unlink it first or pass --force to reassign."
            )
        if owners_b:
            raise RuntimeError(
                f"Booking {b_id} is already linked from {', '.join(sorted(owners_b))}. "
                "Unlink it first or pass --force to reassign."
            )
    return a_id, b_id


def build_link_updates(analysis: dict, booking_a: dict, booking_b: dict,
                       userdata_map: dict[str, dict] | None = None) -> dict[str, dict]:
    """PATCH updates linking A -> B (stored one-sided) like the app."""
    del analysis  # reserved for future validation; callers pass analysis separately
    a_id = str(booking_a.get("id") or "")
    b_id = str(booking_b.get("id") or "")
    updates: dict[str, dict] = {}

    stale_owners: set[str] = set()
    stale_owners |= _counter_booking_owners(userdata_map, a_id, exclude={a_id, b_id})
    stale_owners |= _counter_booking_owners(userdata_map, b_id, exclude={a_id, b_id})
    for owner_id in sorted(stale_owners):
        updates[owner_id] = {"counterBookingId": None}

    updates[a_id] = {"balanceExt": None, "counterBookingId": b_id}
    updates[b_id] = {"balanceExt": None, "counterBookingId": None}
    return updates


def build_unlink_updates(analysis: dict, booking: dict,
                         userdata_map: dict[str, dict] | None = None) -> dict[str, dict]:
    """PATCH updates removing a counter-booking link / balance-ext transfer."""
    index = bookings_by_id(analysis)
    booking_id = str(booking.get("id") or "")
    partner_id = transfer_partner_id(booking)
    stored_own = stored_counter_booking_id((userdata_map or {}).get(booking_id))
    owners = _counter_booking_owners(userdata_map, booking_id, exclude={booking_id})
    if not partner_id and not stored_own and not owners:
        raise RuntimeError(
            f"Booking {booking_id} is not linked to a counter booking. "
            "Use `finanzguru transfers mark` for a standalone balance-external flag."
        )

    targets: set[str] = set(owners)
    if partner_id:
        targets.add(partner_id)
    if stored_own and stored_own in index:
        targets.add(stored_own)
        # Also find anyone who stores the reciprocal edge to the stored target.
        targets |= _counter_booking_owners(userdata_map, stored_own, exclude={booking_id})
    targets.discard(booking_id)

    updates: dict[str, dict] = {}
    for target_id in sorted(targets):
        updates[target_id] = {"counterBookingId": None}
    updates[booking_id] = {"balanceExt": False, "counterBookingId": None}
    return updates


def build_balance_ext_updates(analysis: dict, booking: dict, value: bool,
                              userdata_map: dict[str, dict] | None = None) -> dict[str, dict]:
    """PATCH updates matching the app's updateBalanceExt action."""
    index = bookings_by_id(analysis)
    booking_id = str(booking.get("id") or "")
    derived_partner = transfer_partner_id(booking)
    stored_own = stored_counter_booking_id((userdata_map or {}).get(booking_id))
    owners = _counter_booking_owners(userdata_map, booking_id, exclude={booking_id})

    targets: set[str] = set(owners)
    if not value:
        if derived_partner:
            targets.add(derived_partner)
        if stored_own and stored_own in index:
            targets.add(stored_own)
    targets.discard(booking_id)

    updates: dict[str, dict] = {}
    for target_id in sorted(targets):
        updates[target_id] = {"counterBookingId": None}
    updates[booking_id] = {
        "balanceExt": bool(value),
        "counterBookingId": None,
    }
    return updates


def transfer_updates_verified(analysis: dict, updates: dict[str, dict], *,
                              linked_pair: tuple[str, str] | None = None,
                              balance_ext_booking: tuple[str, bool] | None = None) -> bool:
    """Verify post-mutation analysis state for transfer updates."""
    if linked_pair:
        a_id, b_id = linked_pair
        if not is_transfer_linked(analysis, a_id, b_id):
            return False
        index = bookings_by_id(analysis)
        for booking_id in (a_id, b_id):
            if not is_balance_ext(index.get(booking_id)):
                return False
    if balance_ext_booking:
        booking_id, value = balance_ext_booking
        target = bookings_by_id(analysis).get(booking_id)
        if target is None:
            return False
        sa = _analysis_sa(target)
        if bool(sa.get("balanceExt")) != bool(value):
            return False
        if sa.get("counterBookingId"):
            return False

    for booking_id in updates:
        if linked_pair and booking_id in linked_pair:
            continue
        if balance_ext_booking and booking_id == balance_ext_booking[0]:
            continue
        target = bookings_by_id(analysis).get(booking_id)
        if target is not None and _analysis_sa(target).get("counterBookingId"):
            return False
    return True


def affected_transfer_booking_ids(updates: dict[str, dict]) -> list[str]:
    return list(updates.keys())
