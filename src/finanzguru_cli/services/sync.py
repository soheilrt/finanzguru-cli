"""Bank sync job endpoints."""

from __future__ import annotations

from typing import Any

from ..client import FinanzguruClient


class SyncService:
    def __init__(self, client: FinanzguruClient):
        self.client = client

    def start(self, process_type: str, bank_access_ids: list[str] | None = None) -> Any:
        body: dict[str, Any] = {"processType": process_type}
        if bank_access_ids:
            body["bankAccessIds"] = list(bank_access_ids)
        return self.client.post(f"/bac/v4/user/{self.client.uid}/sync-jobs", body=body, timeout=120)

    def latest(self) -> Any:
        return self.client.get(f"/bac/v4/user/{self.client.uid}/sync-jobs/latest", timeout=60)
