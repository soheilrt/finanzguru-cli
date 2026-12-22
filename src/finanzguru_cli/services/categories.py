"""Custom category endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient
from ..domain.resolvers import normalize_categories
from .analysis import AnalysisService


class CategoryService:
    def __init__(self, client: FinanzguruClient, analysis: AnalysisService):
        self.client = client
        self.analysis = analysis

    @property
    def _base(self) -> str:
        return f"/bac/v4/user/{self.client.uid}/custom-categories"

    def list(self, force: bool = False) -> list[dict]:
        return self.analysis.get_categories(force=force)

    def put(self, categories: list[dict]) -> tuple[list[dict], Any]:
        normalized = normalize_categories(categories)
        response = self.client.put(self._base, body={"categories": normalized})
        self.analysis.put_cache("custom-categories.json", normalized)
        return normalized, response

    def delete_sub(self, subcategory_id: str) -> Any:
        return self.client.delete(f"{self._base}/sub/{urllib.parse.quote(subcategory_id)}")

    def delete_main(self, main_id: str) -> Any:
        return self.client.delete(f"{self._base}/main/{urllib.parse.quote(main_id)}")

    def migrate(self, from_cat: dict, to_cat: dict) -> Any:
        return self.client.put(
            f"/bac/v4/user/{self.client.uid}/change-category",
            body={"fromCat": from_cat, "toCat": to_cat},
        )
