"""PFM statistics/analysis configuration endpoints."""

from __future__ import annotations

from typing import Any

from ..client import FinanzguruClient


class StatisticsService:
    """Reads and saves custom analysis/statistics configurations (PFM)."""

    def __init__(self, client: FinanzguruClient):
        self.client = client

    @property
    def _path(self) -> str:
        return f"/bac/v4/user/{self.client.uid}/pfm"

    def list_configurations(self) -> list[dict]:
        response = self.client.get(self._path)
        if isinstance(response, dict):
            configurations = response.get("pfmConfigurations") or []
        else:
            configurations = response or []
        return [item for item in configurations if isinstance(item, dict)]

    def save_configurations(self, configurations: list[dict]) -> Any:
        return self.client.put(
            self._path,
            body={"pfmConfigurations": configurations},
        )
