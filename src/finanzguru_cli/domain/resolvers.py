"""Resolution helpers: map user references to bookings, groups, tags, categories."""

from __future__ import annotations

from typing import Any

from ..formatting import short_id


def bookings_by_id(analysis: dict) -> dict[str, dict]:
    return {booking.get("id"): booking for booking in analysis.get("bookings") or [] if booking.get("id")}


def group_maps(analysis: dict) -> tuple[dict[str, dict], dict[str, dict]]:
    """Return (groups_by_id, booking_to_group)."""
    groups = analysis.get("bookingGroups") or []
    by_id = {group.get("id"): group for group in groups if group.get("id")}
    booking_to_group: dict[str, dict] = {}
    for group in groups:
        for booking_id in group.get("bookingIds") or []:
            booking_to_group.setdefault(booking_id, group)
    return by_id, booking_to_group


def contract_for_group(contracts: list[dict], group_id: str | None) -> dict | None:
    if not group_id:
        return None
    for contract in contracts:
        if contract.get("bookinggroupId") == group_id:
            return contract
    return None


def find_group_for_booking(analysis: dict, userdata: dict | None, booking_id: str,
                           by_id: dict[str, dict], booking_to_group: dict[str, dict]) -> dict | None:
    del analysis  # kept in the signature for backwards-compatible call sites
    group_id = (userdata or {}).get("belongsToBG")
    if group_id and group_id in by_id:
        return by_id[group_id]
    if booking_id in booking_to_group:
        return booking_to_group[booking_id]
    return None


def eff_category(booking: dict) -> tuple[str, str, bool]:
    analysis_sa = booking.get("analysisSa") or {}
    return (
        analysis_sa.get("mainCategory") or "",
        analysis_sa.get("subCategory") or "",
        bool(analysis_sa.get("subCategoryIsCustom")),
    )


def tag_names_for(userdata: dict | None, tags_by_id: dict[str, dict]) -> list[str]:
    names = []
    for tag_id in (userdata or {}).get("tagIds") or []:
        tag = tags_by_id.get(tag_id)
        names.append(tag.get("name") if tag else str(tag_id))
    return names


def is_planned_booking(booking: dict) -> bool:
    return bool(booking.get("planning"))


def resolve_booking(analysis: dict, ref: str) -> dict:
    raw = (ref or "").strip()
    bookings = analysis.get("bookings") or []
    for booking in bookings:
        if booking.get("id") == raw:
            return booking
    matches = [booking for booking in bookings
               if str(booking.get("id", "")).startswith(raw) and len(raw) >= 4]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"Ambiguous booking id prefix {raw!r}: "
            + ", ".join(str(booking.get("id")) for booking in matches[:6])
            + (" ..." if len(matches) > 6 else "")
        )
    raise ValueError(f"Booking {raw!r} not found. Try `finanzguru bookings --search ...`.")


def resolve_planned_booking(analysis: dict, ref: str) -> dict:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("planned booking reference must not be empty")
    planned = [booking for booking in analysis.get("bookings") or [] if is_planned_booking(booking)]
    for booking in planned:
        if booking.get("id") == raw:
            return booking
    matches = [booking for booking in planned
               if str(booking.get("id", "")).startswith(raw) and len(raw) >= 4]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"Ambiguous planned booking id prefix {raw!r}: "
            + ", ".join(str(booking.get("id")) for booking in matches[:6])
        )
    raise ValueError(f"Planned booking {raw!r} not found. Run `finanzguru planned list`.")


def resolve_account(analysis: dict, ref: str) -> dict:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("account reference must not be empty")
    accounts = analysis.get("accounts") or []
    for account in accounts:
        if str(account.get("account_number") or "") == raw:
            return account
    matches = []
    for account in accounts:
        haystack = " ".join(str(account.get(key) or "") for key in
                            ("account_number", "name", "bank", "bank_name", "type", "alias")).casefold()
        if raw.casefold() in haystack:
            matches.append(account)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"Ambiguous account {raw!r}; matches: "
            + ", ".join(
                f"{item.get('account_number')} ({item.get('name')}, {item.get('bank_name')})"
                for item in matches[:8]
            )
        )
    raise ValueError(f"Account {raw!r} not found. Run `finanzguru accounts`.")


def resolve_group(analysis: dict, ref: str) -> dict:
    raw = (ref or "").strip()
    groups = analysis.get("bookingGroups") or []
    if not raw:
        raise ValueError("group reference must not be empty")
    for group in groups:
        if group.get("id") == raw:
            return group
    matches = [group for group in groups
               if str(group.get("id", "")).startswith(raw) and len(raw) >= 4]
    unique = {group.get("id"): group for group in matches}
    if len(unique) == 1:
        return next(iter(unique.values()))
    if len(unique) > 1:
        raise ValueError(f"Ambiguous group id prefix {raw!r}.")
    roots = [group for group in groups if group.get("rootBookinggroupId") == raw]
    if len(roots) == 1:
        return roots[0]
    name_matches = [
        group for group in groups
        if raw.casefold() in str(group.get("name") or "").casefold()
        or raw.casefold() in str(group.get("cname") or "").casefold()
    ]
    if len(name_matches) == 1:
        return name_matches[0]
    contracts = [group for group in name_matches if group.get("contract")]
    if len(contracts) == 1:
        return contracts[0]
    if name_matches:
        raise ValueError(
            f"Ambiguous group name {raw!r}; candidates: "
            + ", ".join(f"{short_id(group.get('id'), 16)} ({group.get('name')})" for group in name_matches[:6])
        )
    raise ValueError(f"Contract/booking group {raw!r} not found. Run `finanzguru contracts list`.")


def resolve_tag(tags: list[dict], ref: str) -> dict:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("tag must not be empty")
    for tag in tags:
        if tag.get("id") == raw:
            return tag
    prefix = [tag for tag in tags if str(tag.get("id", "")).startswith(raw) and len(raw) >= 6]
    if len(prefix) == 1:
        return prefix[0]
    if len(prefix) > 1:
        raise ValueError(f"Ambiguous tag id prefix {raw!r}.")
    exact = [tag for tag in tags if (tag.get("name") or "").strip().casefold() == raw.casefold()]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise ValueError(f"Multiple tags named {raw!r}; use the id.")
    partial = [tag for tag in tags if raw.casefold() in (tag.get("name") or "").casefold()]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        raise ValueError(
            "Ambiguous tag name " + repr(raw) + "; matches: "
            + ", ".join(f"{tag.get('name')} ({short_id(tag.get('id'))})" for tag in partial[:8])
        )
    raise ValueError(f"Tag {raw!r} not found. Run `finanzguru tags list`.")


def resolve_subcategory(value: str, categories: list[dict], *, force_custom: bool = False) -> tuple[str, bool]:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("subcategory must not be empty")
    ids: list[str] = []
    label_matches: list[dict] = []
    for entry in categories:
        for sub in entry.get("subCategories") or []:
            sub_id = str(sub.get("id") or "")
            if sub_id == raw:
                return sub_id, True
            if len(raw) >= 6 and sub_id.startswith(raw):
                ids.append(sub_id)
            if (sub.get("label") or "").casefold() == raw.casefold():
                label_matches.append(sub)
    if len(set(ids)) == 1:
        return ids[0], True
    if len(set(ids)) > 1:
        raise ValueError(f"Ambiguous custom category id prefix {raw!r}.")
    unique_labels = {(sub.get("id"), sub.get("label")) for sub in label_matches}
    if len(unique_labels) == 1:
        return label_matches[0]["id"], True
    if len(unique_labels) > 1:
        raise ValueError(
            f"Ambiguous custom category label {raw!r}; use the id: "
            + ", ".join(sorted({str(sub.get("id")) for sub in label_matches}))
        )
    if force_custom:
        return raw, True
    return raw.upper().replace(" ", "_").replace("-", "_"), False


def normalize_categories(categories: list[dict]) -> list[dict]:
    """Return custom-category entries in the shape the app PUTs to /custom-categories."""
    normalized = []
    for entry in categories:
        custom = entry.get("custom")
        if custom is not None:
            custom = {"id": custom.get("id"), "label": custom.get("label"), "icon": custom.get("icon")}
        subs = []
        for sub in entry.get("subCategories") or []:
            item = {"id": sub.get("id"), "label": sub.get("label")}
            if sub.get("icon"):
                item["icon"] = sub["icon"]
            subs.append(item)
        if not subs:
            continue
        normalized.append({
            "systemMainCategory": entry.get("systemMainCategory"),
            "custom": custom,
            "subCategories": subs,
        })
    return normalized
