"""Custom statistics / analysis configuration (PFM) helpers."""

from __future__ import annotations

import uuid
from typing import Any

from .filters import describe_booking_filter

INACTIVE_FEEDBACK = {"DELETED", "DISMISS", "HIDDEN"}
CHARTS = ("BAR", "PIE", "AVERAGE_PIE", "CASHFLOW")
DURATIONS = ("WEEKS", "MONTHS", "QUARTERS", "YEARS")
GROUP_BY = ("RECEIVER", "MAIN_CATEGORY", "SUB_CATEGORY")


def is_active_configuration(config: dict) -> bool:
    if config.get("hidden") is True:
        return False
    return str(config.get("feedback") or "").upper() not in INACTIVE_FEEDBACK


def active_configurations(configurations: list[dict]) -> list[dict]:
    return [config for config in configurations if is_active_configuration(config)]


def resolve_configuration(configurations: list[dict], ref: str) -> dict:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("statistics id or name must not be empty")
    for config in configurations:
        if str(config.get("id") or "") == raw:
            return config
    exact_name = [
        config for config in configurations
        if str(config.get("name") or "").strip().casefold() == raw.casefold()
    ]
    if len(exact_name) == 1:
        return exact_name[0]
    prefix = [
        config for config in configurations
        if len(raw) >= 4 and str(config.get("id") or "").startswith(raw)
    ]
    unique_prefix = {str(config.get("id")): config for config in prefix}
    if len(unique_prefix) == 1:
        return next(iter(unique_prefix.values()))
    if len(unique_prefix) > 1:
        raise ValueError(
            f"Ambiguous statistics id prefix {raw!r}: "
            + ", ".join(sorted(unique_prefix)[:8])
        )
    partial = [
        config for config in configurations
        if raw.casefold() in str(config.get("name") or "").casefold()
    ]
    unique_partial = {str(config.get("id")): config for config in partial}
    if len(unique_partial) == 1:
        return next(iter(unique_partial.values()))
    if unique_partial:
        raise ValueError(
            f"Ambiguous statistics name {raw!r}; matches: "
            + ", ".join(
                f"{config.get('name')} ({config.get('id')})"
                for config in partial[:8]
            )
        )
    raise ValueError(f"Statistics configuration {raw!r} not found. Run `finanzguru stats list`.")


def next_sort_value(configurations: list[dict]) -> int:
    values = []
    for config in configurations:
        sort = config.get("sort")
        if isinstance(sort, (int, float)):
            values.append(int(sort))
    return (max(values) + 1) if values else 0


def chart_config_for(chart: str, group_by: str | None = None,
                     existing: dict | None = None) -> dict | None:
    chart = str(chart).upper()
    if chart == "AVERAGE_PIE":
        return {"groupBy": "MAIN_CATEGORY"}
    if chart == "PIE":
        selected = group_by or (existing or {}).get("groupBy") or "MAIN_CATEGORY"
        return {"groupBy": str(selected).upper()}
    return None


def new_statistics_configuration(name: str, *, chart: str, duration: str,
                                 group_by: str | None, booking_filter: dict,
                                 sort: int) -> dict:
    config: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "name": name,
        "sort": sort,
        "duration": {"value": str(duration).upper()},
        "bookingFilter": booking_filter,
        "chart": str(chart).upper(),
    }
    chart_config = chart_config_for(chart, group_by)
    if chart_config is not None:
        config["chartConfig"] = chart_config
    return config


def summarize_configuration(config: dict) -> dict:
    return {
        "id": config.get("id"),
        "name": config.get("name"),
        "chart": config.get("chart"),
        "duration": (config.get("duration") or {}).get("value"),
        "groupBy": (config.get("chartConfig") or {}).get("groupBy"),
        "sort": config.get("sort"),
        "feedback": config.get("feedback"),
        "hidden": bool(config.get("hidden")),
        "filter": describe_booking_filter(config.get("bookingFilter")),
    }


def sorted_configurations(configurations: list[dict]) -> list[dict]:
    def sort_key(item: tuple[int, dict]) -> tuple[float, int]:
        index, config = item
        sort = config.get("sort")
        if isinstance(sort, (int, float)):
            return float(sort), index
        return 0.0, index

    return [config for _, config in sorted(enumerate(configurations), key=sort_key)]
