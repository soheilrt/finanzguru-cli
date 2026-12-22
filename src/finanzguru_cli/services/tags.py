"""Tags / collections endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import FinanzguruClient
from .analysis import AnalysisService


class TagService:
    def __init__(self, client: FinanzguruClient, analysis: AnalysisService):
        self.client = client
        self.analysis = analysis

    def list(self, force: bool = False) -> list[dict]:
        return self.analysis.get_tags(force=force)

    def put(self, tags: list[dict]) -> Any:
        response = self.client.put(f"/bac/v4/user/{self.client.uid}/tags", body={"tags": tags})
        self.analysis.put_cache("tags.json", tags)
        return response

    def delete(self, tag_id: str, remaining_tags: list[dict]) -> Any:
        response = self.client.delete(
            f"/bac/v4/user/{self.client.uid}/tags/{urllib.parse.quote(tag_id)}"
        )
        self.analysis.put_cache("tags.json", remaining_tags)
        return response
