"""Booking filter construction/shared helpers for statistics and budgets.

Finanzguru stores the same filter shape on PFM statistics configurations and
budget configurations.
"""

from __future__ import annotations

from typing import Any


def build_booking_filter(
    *,
    mains: list[str] | None = None,
    subs: list[tuple[str, bool]] | None = None,
    account_numbers: list[str] | None = None,
    tag_ids: list[str] | None = None,
    receivers: list[str] | None = None,
    contract: bool | None = None,
    balance_ext: str | None = "SMART",
    include_booking_ids: dict[str, Any] | None = None,
) -> dict:
    """Build a booking filter matching the app's mapFormToConfig output."""
    rule: dict[str, Any] = {"type": "AND"}
    if account_numbers:
        rule["account"] = {"not": False, "values": list(account_numbers)}
    if contract is not None:
        rule["contract"] = {"not": not bool(contract)}
    if tag_ids:
        rule["tags"] = {"not": False, "values": list(tag_ids)}
    if receivers:
        rule["receiver"] = {"not": False, "values": list(receivers)}

    categories = []
    for main in mains or []:
        main = str(main).strip().upper()
        if main:
            categories.append({
                "type": "MAIN",
                "category": main,
                "categoryIsCustom": False,
            })
    for category, is_custom in subs or []:
        category = str(category).strip()
        if category:
            categories.append({
                "type": "SUB",
                "category": category,
                "categoryIsCustom": bool(is_custom),
            })
    if categories:
        rule["category"] = {"not": False, "categories": categories}

    booking_filter: dict[str, Any] = {
        "type": "OR",
        "filter": [rule],
    }
    if balance_ext is not None:
        booking_filter["balanceExt"] = str(balance_ext).strip().upper().replace("-", "_")
    booking_filter["includeBookingIds"] = dict(include_booking_ids or {})
    return booking_filter


def extract_filter_values(booking_filter: dict | None) -> dict[str, Any]:
    """Extract form-like filter values from an existing booking filter."""
    booking_filter = booking_filter or {}
    rules = booking_filter.get("filter") or []
    rule = next((item for item in rules if isinstance(item, dict) and item.get("type") == "AND"),
                rules[0] if rules and isinstance(rules[0], dict) else {})

    mains: list[str] = []
    subs: list[tuple[str, bool]] = []
    category = rule.get("category") or {}
    for entry in category.get("categories") or []:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("type") or "").upper()
        cat = str(entry.get("category") or "")
        is_custom = bool(entry.get("categoryIsCustom"))
        if not cat:
            continue
        if kind == "MAIN":
            mains.append(cat)
        elif kind == "SUB":
            subs.append((cat, is_custom))

    account = rule.get("account")
    accounts = list(account.get("values") or []) if isinstance(account, dict) else None
    tags = rule.get("tags")
    tag_ids = list(tags.get("values") or []) if isinstance(tags, dict) else None
    receiver = rule.get("receiver")
    receivers = list(receiver.get("values") or []) if isinstance(receiver, dict) else None

    contract: bool | None = None
    contract_rule = rule.get("contract")
    if isinstance(contract_rule, dict):
        contract = not bool(contract_rule.get("not", False))

    balance_ext = booking_filter.get("balanceExt")
    if balance_ext is None:
        balance_ext = "SMART"
    return {
        "mains": mains,
        "subs": subs,
        "accounts": accounts,
        "tags": tag_ids,
        "receivers": receivers,
        "contract": contract,
        "balanceExt": str(balance_ext).strip().upper().replace("-", "_"),
        "includeBookingIds": dict(booking_filter.get("includeBookingIds") or {}),
    }


def validate_filter_for_partial_update(booking_filter: dict | None) -> None:
    """Refuse lossy rewrites of filter shapes the CLI flags cannot represent."""
    if not booking_filter:
        return
    if str(booking_filter.get("type") or "OR").upper() != "OR":
        raise ValueError("Existing booking filter has an unsupported top-level shape.")
    rules = booking_filter.get("filter") or []
    if not isinstance(rules, list):
        raise ValueError("Existing booking filter has an unsupported rule list.")
    if len(rules) > 1:
        raise ValueError(
            "Existing booking filter uses multiple OR rules; pass --clear-filter "
            "to replace it explicitly."
        )
    if not rules:
        return
    rule = rules[0]
    if not isinstance(rule, dict) or str(rule.get("type") or "").upper() != "AND":
        raise ValueError("Existing booking filter has an unsupported rule shape.")
    for key in ("account", "tags", "receiver", "category"):
        entry = rule.get(key)
        if isinstance(entry, dict) and entry.get("not") is True:
            raise ValueError(
                f"Existing booking filter excludes {key}; pass --clear-filter "
                "to replace it explicitly."
            )
    category = rule.get("category")
    if isinstance(category, dict):
        for item in category.get("categories") or []:
            if not isinstance(item, dict) or str(item.get("type") or "").upper() not in (
                "MAIN", "SUB",
            ):
                raise ValueError(
                    "Existing booking filter has an unsupported category entry; "
                    "pass --clear-filter to replace it explicitly."
                )


def describe_booking_filter(booking_filter: dict | None) -> str:
    """Return a compact human-readable filter description."""
    if not booking_filter:
        return "all bookings"
    values = extract_filter_values(booking_filter)
    parts: list[str] = []
    categories = []
    for main in values["mains"]:
        categories.append(f"MAIN:{main}")
    for sub, is_custom in values["subs"]:
        categories.append(f"SUB:{sub}" + ("*" if is_custom else ""))
    if categories:
        parts.append("category=" + ",".join(categories))
    if values["contract"] is True:
        parts.append("contract=only")
    elif values["contract"] is False:
        parts.append("contract=exclude")
    if values["accounts"]:
        parts.append(f"accounts={len(values['accounts'])}")
    if values["tags"]:
        parts.append(f"tags={len(values['tags'])}")
    if values["receivers"]:
        parts.append(f"receivers={len(values['receivers'])}")
    if values["balanceExt"]:
        parts.append(f"balanceExt={values['balanceExt']}")
    included = values["includeBookingIds"]
    if included:
        parts.append(f"includedBookings={len(included)}")
    return "; ".join(parts) if parts else "all bookings"
