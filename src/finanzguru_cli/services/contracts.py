"""Contract userdata and booking-group endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient
from .analysis import AnalysisService


class ContractService:
    def __init__(self, client: FinanzguruClient, analysis: AnalysisService):
        self.client = client
        self.analysis = analysis

    @property
    def _base(self) -> str:
        return f"/bac/v4/user/{self.client.uid}"

    def list(self, force: bool = False) -> list[dict]:
        return self.analysis.get_contracts(force=force)

    def put(self, contract_id: str, data: dict) -> Any:
        return self.client.put(
            f"{self._base}/contracts/{urllib.parse.quote(contract_id)}",
            body=data,
        )

    def reset(self, contract_id: str, current_contracts: list[dict]) -> Any:
        response = self.client.delete(
            f"{self._base}/contracts",
            params={"bookinggroupIds": contract_id},
        )
        remaining = [item for item in current_contracts if item.get("bookinggroupId") != contract_id]
        self.analysis.put_cache("contracts.json", remaining)
        return response

    def add_booking(self, group_id: str, booking_id: str, action: str) -> Any:
        path = (
            f"{self._base}/bookinggroup/{urllib.parse.quote(group_id)}"
            f"/add-booking/{urllib.parse.quote(booking_id)}/{urllib.parse.quote(action)}"
        )
        return self.client.post(path, body=None)

    def decision(self, group_id: str, booking_id: str) -> Any:
        path = (
            f"{self._base}/bookinggroup/{urllib.parse.quote(group_id)}"
            f"/add-booking/{urllib.parse.quote(booking_id)}"
        )
        return self.client.get(path)

    def validate(self, root_group_id: str, body: dict) -> Any:
        path = f"{self._base}/user-bookinggroup/{urllib.parse.quote(root_group_id)}"
        return self.client.post(path, body=body)
