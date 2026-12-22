"""Accounts and connected bank accesses."""

from __future__ import annotations

from ..client import FinanzguruClient
from .analysis import AnalysisService


class AccountService:
    def __init__(self, client: FinanzguruClient, analysis: AnalysisService):
        self.client = client
        self.analysis = analysis

    def list_accounts(self, force: bool = False) -> list[dict]:
        return self.analysis.get_analysis(force=force).get("accounts") or []

    def list_bank_accesses(self) -> list[dict]:
        response = self.client.get(f"/bai/v4/user/{self.client.uid}/bank-access")
        if isinstance(response, dict):
            return response.get("bankAccessList") or response.get("bankAccess") or []
        return response or []
