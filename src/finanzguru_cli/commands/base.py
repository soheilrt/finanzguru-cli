"""Command base class and per-invocation runtime/service factory."""

from __future__ import annotations

import argparse
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..cache import CachePolicy, CacheStore
from ..client import FinanzguruClient
from ..log import log_debug
from ..services.accounts import AccountService
from ..services.analysis import AnalysisService
from ..services.bookings import BookingService
from ..services.budgets import BudgetService
from ..services.categories import CategoryService
from ..services.contracts import ContractService
from ..services.export import ExportService
from ..services.planned import PlannedBookingService
from ..services.statistics import StatisticsService
from ..services.sync import SyncService
from ..services.tags import TagService


class Command(ABC):
    """A self-contained CLI command: owns its parser options and execution."""

    name: str = ""
    aliases: tuple[str, ...] = ()
    help: str = ""

    def configure(self, parser: argparse.ArgumentParser) -> None:
        raise NotImplementedError

    @abstractmethod
    def run(self, args: argparse.Namespace) -> int:
        raise NotImplementedError


@dataclass
class Runtime:
    """Lazily constructed client, cache and services for one command invocation."""

    args: argparse.Namespace
    client: FinanzguruClient
    cache: CacheStore
    policy: CachePolicy
    _analysis: AnalysisService | None = None
    _bookings: BookingService | None = None
    _categories: CategoryService | None = None
    _contracts: ContractService | None = None
    _tags: TagService | None = None
    _planned: PlannedBookingService | None = None
    _sync: SyncService | None = None
    _accounts: AccountService | None = None
    _export: ExportService | None = None
    _statistics: StatisticsService | None = None
    _budgets: BudgetService | None = None

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "Runtime":
        client = FinanzguruClient(
            args.state,
            uid=getattr(args, "uid", None),
            access_token=getattr(args, "access_token", None),
            refresh_token=getattr(args, "refresh_token", None),
        )
        cache = CacheStore(
            Path(args.cache_dir) if getattr(args, "cache_dir", None) else None,
        )
        policy = CachePolicy(
            force_refresh=bool(getattr(args, "refresh", False)),
            no_cache=bool(getattr(args, "no_cache", False)),
        )
        log_debug(
            f"state={args.state} cache_dir={cache.base_dir} "
            f"ttl={cache.ttl:g}s"
        )
        return cls(args=args, client=client, cache=cache, policy=policy)

    @property
    def analysis(self) -> AnalysisService:
        if self._analysis is None:
            self._analysis = AnalysisService(self.client, self.cache, self.policy)
        return self._analysis

    @property
    def bookings(self) -> BookingService:
        if self._bookings is None:
            self._bookings = BookingService(self.client, self.analysis)
        return self._bookings

    @property
    def categories(self) -> CategoryService:
        if self._categories is None:
            self._categories = CategoryService(self.client, self.analysis)
        return self._categories

    @property
    def contracts(self) -> ContractService:
        if self._contracts is None:
            self._contracts = ContractService(self.client, self.analysis)
        return self._contracts

    @property
    def tags(self) -> TagService:
        if self._tags is None:
            self._tags = TagService(self.client, self.analysis)
        return self._tags

    @property
    def planned(self) -> PlannedBookingService:
        if self._planned is None:
            self._planned = PlannedBookingService(self.client)
        return self._planned

    @property
    def sync(self) -> SyncService:
        if self._sync is None:
            self._sync = SyncService(self.client)
        return self._sync

    @property
    def accounts(self) -> AccountService:
        if self._accounts is None:
            self._accounts = AccountService(self.client, self.analysis)
        return self._accounts

    @property
    def export(self) -> ExportService:
        if self._export is None:
            self._export = ExportService(self.client)
        return self._export

    @property
    def statistics(self) -> StatisticsService:
        if self._statistics is None:
            self._statistics = StatisticsService(self.client)
        return self._statistics

    @property
    def budgets(self) -> BudgetService:
        if self._budgets is None:
            self._budgets = BudgetService(self.client)
        return self._budgets
