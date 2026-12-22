"""Booking-level endpoints: userdata, categories, splits and predictions."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient
from ..domain.resolvers import resolve_booking
from ..errors import ApiError
from .analysis import AnalysisService


class BookingService:
    """Mutation and lookup operations on individual bookings."""

    def __init__(self, client: FinanzguruClient, analysis: AnalysisService):
        self.client = client
        self.analysis = analysis

    @property
    def _user_path(self) -> str:
        return f"/bac/v4/user/{self.client.uid}"

    @staticmethod
    def _quote(value: str) -> str:
        return urllib.parse.quote(str(value))

    def get_analysis(self, force: bool = False) -> dict:
        return self.analysis.get_analysis(force=force)

    def resolve(self, ref: str) -> dict:
        return resolve_booking(self.analysis.get_analysis(), ref)

    def get_userdata(self, force: bool = False) -> list[dict]:
        return self.analysis.get_userdata(force=force)

    def userdata_map(self, force: bool = False) -> dict[str, dict]:
        return {item.get("id"): item for item in self.get_userdata(force=force) if item.get("id")}

    def put_userdata(self, booking_id: str, body: dict) -> Any:
        return self.client.put(
            f"{self._user_path}/bookings-userdata/{self._quote(booking_id)}",
            body=body,
        )

    def patch_userdata(self, updates: dict[str, dict]) -> Any:
        """Bulk-patch booking userdata (PATCH /bookings-userdata, body {updates})."""
        return self.client.patch(
            f"{self._user_path}/bookings-userdata",
            body={"updates": updates},
        )

    def delete_userdata(self, booking_id: str) -> Any:
        return self.client.delete(f"{self._user_path}/bookings-userdata/{self._quote(booking_id)}")

    def exclude_from_prediction(self, booking_id: str, excluded: bool) -> Any:
        return self.client.put(
            f"{self._user_path}/exclude-prediction/booking/{self._quote(booking_id)}",
            body={"excludedInPredictions": bool(excluded)},
        )

    def update_prediction(self, booking_id: str, body: dict) -> Any:
        return self.client.put(
            f"{self._user_path}/update-prediction/booking/{self._quote(booking_id)}",
            body=body,
        )

    def set_excluded_in_mai(self, booking_id: str, excluded: bool) -> Any:
        return self.client.put(
            f"{self._user_path}/update-excluded-in-mai/booking/{self._quote(booking_id)}",
            body={"excludedInMAI": bool(excluded)},
        )

    def get_related_category_bookings(self, booking_id: str) -> dict:
        try:
            response = self.client.get(
                f"{self._user_path}/update-category/booking/{self._quote(booking_id)}"
            )
            return response if isinstance(response, dict) else {}
        except ApiError:
            return {}

    def apply_category(self, booking_id: str, subcategory: str, is_custom: bool,
                       scope: str = "booking", preview: dict | None = None) -> Any:
        if preview is None:
            preview = self.get_related_category_bookings(booking_id)
        body = {
            "update": "BOOKING_GROUP" if scope == "group" else "BOOKING",
            "subCategory": subcategory,
            "subCategoryIsCustom": bool(is_custom),
            "subCategoryCustom": None,
            "concernsSubCategories": preview.get("concernsSubCategories") if preview else None,
        }
        return self.client.put(
            f"{self._user_path}/update-category/booking/{self._quote(booking_id)}",
            body=body,
        )

    def split(self, original_booking_id: str, splits: list[dict]) -> Any:
        return self.client.put(
            f"{self._user_path}/split-bookings/{self._quote(original_booking_id)}",
            body={"splits": splits},
        )
