"""Presentation-independent transformations of domain objects."""

from __future__ import annotations

from .resolvers import eff_category, tag_names_for


def booking_to_dict(booking: dict, userdata: dict | None, group: dict | None,
                    tags_by_id: dict[str, dict], contract: dict | None = None) -> dict:
    main, sub, is_custom = eff_category(booking)
    return {
        "id": booking.get("id"),
        "date": str(booking.get("booking_date") or booking.get("timestamp") or "")[:10],
        "amount": booking.get("amount"),
        "currency": booking.get("currency") or "EUR",
        "counterparty": (
            booking.get("counterpartyName")
            or (booking.get("counterparty") or {}).get("name")
            or ""
        ),
        "purpose": booking.get("purpose") or "",
        "mainCategory": main,
        "subCategory": sub,
        "subCategoryIsCustom": is_custom,
        "excludedInMAI": bool((booking.get("analysisSa") or {}).get("excludedInMAI")),
        "excludedInContract": bool((booking.get("analysisSa") or {}).get("excludedInContract")),
        "group": (
            {"id": group.get("id"), "name": group.get("name"), "contract": bool(group.get("contract"))}
            if group else None
        ),
        "tags": tag_names_for(userdata, tags_by_id),
        "note": (userdata or {}).get("note"),
        "booking": booking,
        "userdata": userdata,
        "contract": contract,
    }
