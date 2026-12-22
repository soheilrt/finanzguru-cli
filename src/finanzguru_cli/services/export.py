"""Official Excel export download."""

from __future__ import annotations

from pathlib import Path

from ..client import FinanzguruClient


class ExportService:
    def __init__(self, client: FinanzguruClient):
        self.client = client

    def export(self, out_path: Path) -> int:
        return self.client.download_export(out_path)
