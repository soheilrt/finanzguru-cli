"""Budget configuration endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient


class BudgetService:
    """Creates, updates, deletes and adjusts budgets."""

    def __init__(self, client: FinanzguruClient):
        self.client = client

    @property
    def _user_path(self) -> str:
        return f"/bac/v4/user/{self.client.uid}"

    @staticmethod
    def _quote(value: str) -> str:
        return urllib.parse.quote(str(value))

    def put_configurations(self, payload: dict) -> Any:
        return self.client.put(
            f"{self._user_path}/budget-configurations-v2",
            body=payload,
        )

    def delete_configuration(self, budget_id: str) -> Any:
        return self.client.delete(
            f"{self._user_path}/budget-configurations/{self._quote(budget_id)}"
        )

    def update_recharge(self, budget_id: str, amount: float) -> Any:
        return self.client.put(
            f"{self._user_path}/budget-configurations-v2/{self._quote(budget_id)}/recharge",
            body={"amount": float(amount)},
        )
