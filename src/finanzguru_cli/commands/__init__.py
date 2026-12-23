"""Command collection and default registration list."""

from __future__ import annotations

from .auth import BankAccessesCommand, LoginCommand, LogoutCommand, WhoAmICommand
from .bookings import BookingsCommand, EditCommand, PredictCommand, ShowCommand
from .budgets import BudgetsCommand
from .categories import CategoriesCommand, CategorizeCommand
from .contracts import ContractsCommand
from .data import AccountsCommand, AnalysisCommand, CacheCommand, ExportCommand, RawCommand, SyncCommand
from .planned import PlannedCommand
from .refunds import RefundsCommand
from .splits import SplitCommand, SplitsCommand, UnsplitCommand
from .statistics import StatisticsCommand
from .tags import TagsCommand
from .transfers import TransfersCommand
from .update import UpdateCommand, VersionCommand


def default_commands():
    """Return one instance of every built-in command.

    New commands are added here and nowhere else in the CLI plumbing.
    """
    return [
        LoginCommand(),
        WhoAmICommand(),
        ExportCommand(),
        AnalysisCommand(),
        SyncCommand(),
        BookingsCommand(),
        ShowCommand(),
        EditCommand(),
        CategorizeCommand(),
        PredictCommand(),
        PlannedCommand(),
        SplitCommand(),
        UnsplitCommand(),
        SplitsCommand(),
        RefundsCommand(),
        StatisticsCommand(),
        BudgetsCommand(),
        TransfersCommand(),
        TagsCommand(),
        CategoriesCommand(),
        ContractsCommand(),
        AccountsCommand(),
        BankAccessesCommand(),
        RawCommand(),
        CacheCommand(),
        UpdateCommand(),
        VersionCommand(),
        LogoutCommand(),
    ]
