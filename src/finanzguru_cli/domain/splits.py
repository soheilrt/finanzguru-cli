"""Validation of Finanzguru split state.

Finanzguru's API can leave ``analysisSa.split.children`` out of sync with the
parent booking's ``bookings-userdata.splits`` list.  The server removes split
children only when they are referenced by the saved userdata, so orphaned
children cannot be safely removed through the normal endpoints.  This module
detects such states before any mutation is attempted.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .resolvers import bookings_by_id

AMOUNT_EPSILON = 0.005


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SplitConsistency:
    parent_id: str
    parent_amount: float | None
    children: tuple[str, ...]
    split_children: tuple[str, ...]
    remainder_children: tuple[str, ...]
    userdata_split_ids: tuple[str, ...]
    orphan_children: tuple[str, ...]
    missing_children: tuple[str, ...]
    expected_remainder: float | None
    actual_remainder: float | None
    remainder_mismatch: bool
    remainder_sign_anomaly: bool

    @property
    def has_children(self) -> bool:
        return bool(self.children)

    @property
    def has_split_children(self) -> bool:
        return bool(self.split_children)

    @property
    def has_userdata_splits(self) -> bool:
        return bool(self.userdata_split_ids)

    @property
    def is_inconsistent(self) -> bool:
        return bool(
            self.orphan_children
            or self.missing_children
            or self.remainder_mismatch
            or self.remainder_sign_anomaly
            or (self.has_children and not self.userdata_split_ids)
        )

    @property
    def can_unsplit(self) -> bool:
        if self.is_inconsistent:
            return False
        return self.has_userdata_splits or not self.has_children

    def issues(self) -> list[str]:
        items: list[str] = []
        if self.has_children and not self.userdata_split_ids:
            items.append(
                "split children exist in analysisSa.split.children but bookings-userdata.splits "
                "is missing or empty"
            )
        if self.orphan_children:
            items.append(
                f"{len(self.orphan_children)} orphan split child(ren) are not referenced in "
                "bookings-userdata.splits: " + ", ".join(self.orphan_children)
            )
        if self.missing_children:
            items.append(
                f"{len(self.missing_children)} userdata split reference(s) have no matching child "
                "booking: " + ", ".join(self.missing_children)
            )
        if self.remainder_mismatch:
            items.append(
                f"remainder child amount {self.actual_remainder} does not match expected "
                f"{self.expected_remainder}"
            )
        if self.remainder_sign_anomaly:
            items.append(
                f"remainder child amount {self.actual_remainder} has the opposite sign of the "
                f"parent booking amount {self.parent_amount}"
            )
        return items

    def to_dict(self) -> dict:
        output = asdict(self)
        output.update({
            "isInconsistent": self.is_inconsistent,
            "canUnsplit": self.can_unsplit,
            "issues": self.issues(),
        })
        return output


def analyze_split(analysis: dict, parent: dict | str, userdata: dict | None) -> SplitConsistency:
    """Compare parent split children with the saved split userdata."""
    index = bookings_by_id(analysis)
    if isinstance(parent, str):
        parent_booking = index.get(parent) or {"id": parent}
        parent_id = parent
    else:
        parent_booking = parent
        parent_id = str(parent.get("id") or "")

    split_info = ((parent_booking.get("analysisSa") or {}).get("split") or {})
    children = list(split_info.get("children") or [])

    split_children: list[str] = []
    remainder_children: list[str] = []
    split_amounts: list[float | None] = []
    remainder_amounts: list[float | None] = []
    for child_id in children:
        child = index.get(child_id)
        if child is None:
            split_children.append(child_id)
            split_amounts.append(None)
            continue
        child_split = ((child.get("analysisSa") or {}).get("split") or {})
        amount = _number(child.get("amount"))
        if child_split.get("remainingBooking"):
            remainder_children.append(child_id)
            remainder_amounts.append(amount)
        else:
            split_children.append(child_id)
            split_amounts.append(amount)

    raw_splits = (userdata or {}).get("splits") or []
    userdata_split_ids: list[str] = []
    if isinstance(raw_splits, list):
        for entry in raw_splits:
            if isinstance(entry, dict):
                split_id = entry.get("id")
                if split_id is not None:
                    userdata_split_ids.append(str(split_id))
            elif isinstance(entry, str):
                userdata_split_ids.append(entry)

    userdata_set = set(userdata_split_ids)
    child_set = set(children)
    orphan_children = [cid for cid in split_children if cid not in userdata_set]
    missing_children = [sid for sid in userdata_split_ids if sid not in child_set]

    parent_amount = _number(parent_booking.get("amount"))
    expected_remainder: float | None = None
    if children and parent_amount is not None and all(amount is not None for amount in split_amounts):
        expected_remainder = round(parent_amount - sum(amount for amount in split_amounts if amount is not None), 2)
    actual_remainder: float | None = None
    if remainder_children and all(amount is not None for amount in remainder_amounts):
        actual_remainder = round(sum(amount for amount in remainder_amounts if amount is not None), 2)

    remainder_mismatch = False
    if children and expected_remainder is not None:
        if remainder_children:
            remainder_mismatch = (
                actual_remainder is None
                or abs(actual_remainder - expected_remainder) > AMOUNT_EPSILON
            )
        elif abs(expected_remainder) > AMOUNT_EPSILON:
            remainder_mismatch = True

    remainder_sign_anomaly = bool(
        children
        and parent_amount is not None
        and actual_remainder is not None
        and abs(actual_remainder) > AMOUNT_EPSILON
        and ((parent_amount < 0 < actual_remainder) or (parent_amount > 0 > actual_remainder))
    )

    return SplitConsistency(
        parent_id=parent_id,
        parent_amount=parent_amount,
        children=tuple(children),
        split_children=tuple(split_children),
        remainder_children=tuple(remainder_children),
        userdata_split_ids=tuple(userdata_split_ids),
        orphan_children=tuple(orphan_children),
        missing_children=tuple(missing_children),
        expected_remainder=expected_remainder,
        actual_remainder=actual_remainder,
        remainder_mismatch=remainder_mismatch,
        remainder_sign_anomaly=remainder_sign_anomaly,
    )
