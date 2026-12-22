"""Budget configuration helpers mirroring the app's budget payloads."""

from __future__ import annotations

import uuid
from typing import Any

BUDGET_TYPES = {
    "monthly": True,
    "savings": False,
}


def budget_calculations_from_analysis(analysis: dict) -> list[dict]:
    return [
        item for item in analysis.get("budgetCalculations") or []
        if isinstance(item, dict) and isinstance(item.get("budgetConfiguration"), dict)
    ]


def resolve_budget_calculation(calculations: list[dict], ref: str) -> dict:
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("budget id or name must not be empty")
    configs = [(item, item["budgetConfiguration"]) for item in calculations]

    for item, config in configs:
        if str(config.get("id") or "") == raw:
            return item
    exact_name = [
        item for item, config in configs
        if str(config.get("name") or "").strip().casefold() == raw.casefold()
    ]
    if len(exact_name) == 1:
        return exact_name[0]
    prefix = [
        item for item, config in configs
        if len(raw) >= 4 and str(config.get("id") or "").startswith(raw)
    ]
    unique_prefix = {str(item["budgetConfiguration"].get("id")): item for item in prefix}
    if len(unique_prefix) == 1:
        return next(iter(unique_prefix.values()))
    if len(unique_prefix) > 1:
        raise ValueError(
            f"Ambiguous budget id prefix {raw!r}: "
            + ", ".join(sorted(unique_prefix)[:8])
        )
    partial = [
        item for item, config in configs
        if raw.casefold() in str(config.get("name") or "").casefold()
    ]
    unique_partial = {str(item["budgetConfiguration"].get("id")): item for item in partial}
    if len(unique_partial) == 1:
        return next(iter(unique_partial.values()))
    if unique_partial:
        raise ValueError(
            f"Ambiguous budget name {raw!r}; matches: "
            + ", ".join(
                f"{item['budgetConfiguration'].get('name')} ({item['budgetConfiguration'].get('id')})"
                for item in partial[:8]
            )
        )
    raise ValueError(f"Budget {raw!r} not found. Run `finanzguru budgets list`.")


def normalized_configurations(calculations: list[dict]) -> list[dict]:
    """Return configuration copies with app-style sequential sort values."""
    configurations = []
    for index, item in enumerate(calculations):
        config = dict(item["budgetConfiguration"])
        config["sort"] = index
        configurations.append(config)
    return configurations


def to_update_request(config: dict, *, sort: int | None = None) -> dict:
    """Convert a config to the app's toUpdateBudgetConfigurationRequest shape."""
    request: dict[str, Any] = {
        "budgetId": config.get("id"),
        "name": config.get("name"),
        "icon": config.get("icon"),
        "filter": config.get("filter"),
        "sort": config.get("sort") if sort is None else sort,
    }
    for source, target in (
        ("timelineAssignedAccountNumber", "timelineAssignedAccountNumber"),
        ("timelinePrediction", "timelinePrediction"),
        ("periodBgId", "periodBgId"),
        ("periodDayOfMonth", "periodDayOfMonth"),
        ("amountIsMaxBalance", "amountIsMaxBalance"),
        ("maiBudget", "maiBudget"),
    ):
        value = config.get(source)
        if value is not None:
            request[target] = value
    return request


def build_create_request(
    *,
    name: str,
    amount: float,
    booking_filter: dict,
    icon: str = "SHOPPING",
    include_in_analysis: bool = True,
    budget_type: str = "monthly",
    period_day: int | None = None,
    period_bg_id: str | None = None,
) -> dict:
    if budget_type not in BUDGET_TYPES:
        raise ValueError("budget type must be 'monthly' or 'savings'")
    request: dict[str, Any] = {
        "budgetId": str(uuid.uuid4()),
        "name": name,
        "icon": icon,
        "filter": booking_filter,
        "initialRechargeAmount": float(amount),
        "maiBudget": bool(include_in_analysis),
        "amountIsMaxBalance": BUDGET_TYPES[budget_type],
        "timelinePrediction": True,
    }
    if period_bg_id is not None:
        request["periodBgId"] = period_bg_id
    if period_day is not None:
        request["periodDayOfMonth"] = int(period_day)
    return request


def build_create_payload(calculations: list[dict], new_request: dict) -> dict:
    existing = normalized_configurations(calculations)
    configurations = [to_update_request(config) for config in existing]
    new_config = dict(new_request)
    new_config["sort"] = len(existing)
    configurations.append(new_config)
    configurations = [
        config for _, config in sorted(
            enumerate(configurations),
            key=lambda pair: (float(pair[1].get("sort") or 0), pair[0]),
        )
    ]
    return {"configurations": configurations}


def build_update_payload(calculations: list[dict], budget_id: str, updates: dict) -> dict:
    existing = normalized_configurations(calculations)
    if not any(str(config.get("id")) == str(budget_id) for config in existing):
        raise RuntimeError(f"Budget {budget_id} not found in current configurations.")
    configurations = []
    for config in existing:
        request = to_update_request(config)
        if str(config.get("id")) == str(budget_id):
            for key, value in updates.items():
                if value is None:
                    request.pop(key, None)
                else:
                    request[key] = value
            request["budgetId"] = budget_id
        configurations.append(request)
    configurations = [
        config for _, config in sorted(
            enumerate(configurations),
            key=lambda pair: (float(pair[1].get("sort") or 0), pair[0]),
        )
    ]
    return {"configurations": configurations}


def latest_recharge_stats(calculation: dict) -> dict | None:
    for entry in reversed(calculation.get("timeline") or []):
        stats = entry.get("rechargeStats")
        if isinstance(stats, dict):
            return stats
    return None


def current_recharge_amount(config: dict) -> float | None:
    """Return the amount of the latest scheduled recharge rule, if any."""
    rules = [
        rule for rule in config.get("rechargeRules") or []
        if isinstance(rule, dict) and isinstance(rule.get("amount"), (int, float))
    ]
    if not rules:
        return None
    latest = max(
        enumerate(rules),
        key=lambda pair: (str(pair[1].get("fromDate") or ""), pair[0]),
    )[1]
    return float(latest["amount"])


def latest_budget_summary(calculation: dict) -> dict:
    config = calculation.get("budgetConfiguration") or {}
    stats = latest_recharge_stats(calculation)
    balance = calculation.get("balance")
    if isinstance(stats, dict) and isinstance(stats.get("balance"), (int, float)):
        balance = stats["balance"]
    return {
        "id": config.get("id"),
        "name": config.get("name"),
        "icon": config.get("icon"),
        "type": "monthly" if config.get("amountIsMaxBalance") else "savings",
        "inAnalysis": bool(config.get("maiBudget")),
        "periodDayOfMonth": config.get("periodDayOfMonth"),
        "periodBgId": config.get("periodBgId"),
        "rechargeRules": config.get("rechargeRules") or [],
        "currentRechargeAmount": current_recharge_amount(config),
        "corrections": config.get("manuallyCorrections") or [],
        "balance": balance,
        "filterConflicts": calculation.get("filterConflicts") or [],
        "latestStats": stats,
        "budgetConfiguration": config,
    }
