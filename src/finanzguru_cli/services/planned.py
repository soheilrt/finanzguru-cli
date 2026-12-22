"""Planned booking endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient


class PlannedBookingService:
    def __init__(self, client: FinanzguruClient):
        self.client = client

    def _path(self, account_number: str, booking_id: str | None = None) -> str:
        base = (
            f"/bac/v4/user/{self.client.uid}/account/"
            f"{urllib.parse.quote(str(account_number))}/planned-bookings"
        )
        if booking_id:
            base += f"/{urllib.parse.quote(str(booking_id))}"
        return base

    def create(self, account_number: str, payload: dict) -> Any:
        return self.client.post(self._path(account_number), body=payload)

    def update(self, account_number: str, booking_id: str, payload: dict) -> Any:
        return self.client.put(self._path(account_number, booking_id), body=payload)

    def delete(self, account_number: str, booking_id: str) -> Any:
        return self.client.delete(self._path(account_number, booking_id))
