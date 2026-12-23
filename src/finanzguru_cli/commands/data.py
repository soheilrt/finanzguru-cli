"""Export, analysis, sync, accounts, raw API and cache commands."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..cache import CacheStore
from ..config import SYNC_TERMINAL_STATUSES
from ..errors import ApiError
from ..formatting import emit_json, eprint, parse_json_value, print_table, truncate
from ..state import StateStore, token_uid
from .base import Command, Runtime
from .common import add_common_arguments


class ExportCommand(Command):
    name = "export"
    help = "Download the official Excel export (Plus/Genius feature)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--out", type=Path, default=None,
                            help="Output .xlsx path (default: finanzguru-export-<timestamp>.xlsx)")
        parser.add_argument("--dump-user", action="store_true",
                            help="Also save GET /bac/v4/user/{uid} JSON (debugging)")
        parser.add_argument("--no-export", action="store_true",
                            help="Authenticate and optionally dump user JSON without downloading")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        client = runtime.client
        client.ensure_fresh(force=bool(args.refresh_token))
        print(f"Authenticated as uid={client.uid}", file=sys.stderr)
        if args.dump_user:
            user = runtime.analysis.fetch_user()
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            user_path = Path(f"finanzguru-user-{timestamp}.json")
            user_path.write_text(json.dumps(user, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Saved user JSON to {user_path}")
        if args.no_export:
            return 0
        out_path = Path(args.out) if args.out else Path(
            f"finanzguru-export-{datetime.now().strftime('%Y%m%d-%H%M%S')}.xlsx"
        )
        try:
            total = runtime.export.export(out_path)
        except ApiError as exc:
            eprint(f"Export failed: {exc}")
            if exc.status in (402, 403):
                eprint(
                    "Hint: the Excel export is a Finanzguru Plus/Genius feature; the server may be "
                    "refusing it for accounts without an active subscription."
                )
            return 1
        print(f"Saved {total:,} bytes to {out_path}")
        return 0


class AnalysisCommand(Command):
    name = "analysis"
    help = "Show analysis summary, or --recompute to POST /analysis"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--recompute", action="store_true",
                            help="Trigger POST /bac/v4/user/{uid}/analysis and refresh the cache")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        if args.recompute:
            analysis = runtime.analysis.recompute_analysis()
            if analysis is None:
                analysis = runtime.analysis.get_analysis(force=True)
        else:
            analysis = runtime.analysis.get_analysis(force=args.refresh)
        if args.json:
            emit_json(analysis)
            return 0
        meta = analysis.get("metadata") or {}
        mai = analysis.get("mai") or {}
        accounts = analysis.get("accounts") or []
        bookings = analysis.get("bookings") or []
        groups = analysis.get("bookingGroups") or []
        contracts = [group for group in groups if group.get("contract")]
        print(f"bookings         {len(bookings):,}")
        print(f"accounts         {len(accounts):,}")
        print(f"booking groups   {len(groups):,} ({len(contracts):,} contracts)")
        print(f"last updated     {meta.get('lastUpdatedAt', '?')}")
        print(f"model version    {meta.get('modelVersion', '?')}  weight={meta.get('weight', '?')} "
              f"catVersion={meta.get('catVersion', '?')}")
        if mai:
            print(f"MAI              {mai.get('currentMAI')} ({mai.get('type', '?')}), period "
                  f"{mai.get('fromDayMonth')}..{mai.get('toDayMonth')}, days left {mai.get('daysTillPayDay')}")
            print(f"left to spend    {mai.get('leftToSpend')}")
            print(f"fix income       {mai.get('fixIncome')}  actual income {mai.get('actualIncome')}")
            print(f"total savings    {mai.get('totalSavings')}  other spendings {mai.get('totalOtherSpendings')}")
        return 0


class SyncCommand(Command):
    name = "sync"
    help = "Start a bank sync job and wait for it to finish"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--process-type", default="MANUAL_SYNC",
                            help="Sync process type (default MANUAL_SYNC; e.g. BANKACCESS_ADDED, CONSENT_UPDATE, LOGIN)")
        parser.add_argument("--bank-access", action="append", default=None, metavar="BANK_ACCESS_ID",
                            help="Bank access id to sync (repeatable; optional)")
        parser.add_argument("--timeout", type=float, default=300.0, help="Seconds to wait (default 300)")
        parser.add_argument("--interval", type=float, default=2.0, help="Polling interval in seconds (default 2)")
        parser.add_argument("--no-wait", action="store_true", help="Only start the sync job")

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        response = runtime.sync.start(args.process_type, args.bank_access)
        if args.json and args.no_wait:
            emit_json(response)
            return 0
        job = response if isinstance(response, dict) else {}
        job_id = job.get("jobId") or job.get("id")
        status = job.get("status")
        if not args.json:
            print(f"Started sync job {job_id or '(no id)'}: status={status} processType={args.process_type}")
        runtime.analysis.invalidate_small_caches()
        runtime.analysis.clear_cache("analysis.json")
        if args.no_wait:
            return 0
        deadline = time.time() + args.timeout
        last_status = status
        final: dict = job
        while True:
            latest = runtime.sync.latest()
            if isinstance(latest, dict):
                final = latest
                status = latest.get("status")
                if status != last_status:
                    if not args.json:
                        print(f"Sync {latest.get('jobId') or job_id}: status={status}")
                    last_status = status
                if status in SYNC_TERMINAL_STATUSES or latest.get("endedAt"):
                    break
            if time.time() >= deadline:
                raise TimeoutError(
                    f"Sync job did not finish within {args.timeout:.0f}s (last status {last_status})."
                )
            time.sleep(args.interval)
        if args.json:
            emit_json(final)
        else:
            print(f"Sync finished: status={final.get('status')} jobId={final.get('jobId') or job_id} "
                  f"endedAt={final.get('endedAt')}")
        runtime.analysis.invalidate_small_caches()
        runtime.analysis.clear_cache("analysis.json")
        return 0 if final.get("status") in (None, "OK") else 1


class AccountsCommand(Command):
    name = "accounts"
    help = "List accounts from the analysis"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        accounts = runtime.accounts.list_accounts()
        if args.json:
            emit_json(accounts)
            return 0
        rows = []
        for account in accounts:
            rows.append([
                str(account.get("account_number") or ""), truncate(account.get("name") or "", 24),
                truncate(account.get("bank_name") or "", 24), truncate(account.get("type") or "", 16),
                f"{float(account.get('balance') or 0):,.2f}", account.get("currency") or "EUR",
                "yes" if account.get("excluded") else "", "yes" if account.get("closed") else "",
            ])
        print_table(
            ["ACCOUNT_NUMBER", "NAME", "BANK", "TYPE", "BALANCE", "CUR", "EXCLUDED", "CLOSED"],
            rows, right_align=(4,),
        )
        return 0


class RawCommand(Command):
    name = "raw"
    help = "Make an arbitrary authenticated API request"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("method", help="HTTP method (GET, POST, PUT, PATCH, DELETE)")
        parser.add_argument("path", help="API path (e.g. /bac/v4/user/{uid}/app-storage) or full URL; {uid} is substituted")
        parser.add_argument("--body", default=None, help="JSON body (string)")
        parser.add_argument("--body-file", default=None, help="Raw body from file")
        parser.add_argument("--output", default=None, help="Write raw response bytes to this file")
        parser.add_argument("--timeout", type=float, default=60.0)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        client = runtime.client
        path = args.path.replace("{uid}", client.uid)
        body: Any = None
        if args.body_file:
            body = Path(args.body_file).read_bytes()
        elif args.body is not None:
            body = parse_json_value(args.body)
        method = args.method.upper()
        if args.output:
            raw = client.request(method, path, body=body, raw=True, timeout=args.timeout)
            if method != "GET":
                runtime.analysis.mark_analysis_dirty()
            Path(args.output).write_bytes(raw)
            print(f"Wrote {len(raw):,} bytes to {args.output}")
            return 0
        result = client.request(method, path, body=body, timeout=args.timeout)
        if method != "GET":
            runtime.analysis.mark_analysis_dirty()
        if isinstance(result, str):
            print(result)
        elif result is None:
            print("(empty response)")
        else:
            emit_json(result)
        return 0


class CacheCommand(Command):
    name = "cache"
    help = "Inspect/clear/refresh the local cache"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("action", nargs="?", choices=["path", "clear", "refresh"], default="path")

    def run(self, args: argparse.Namespace) -> int:
        store = StateStore(args.state)
        state = store.load()
        uid = args.uid or state.get("uid")
        if not uid and state.get("access_token"):
            uid = token_uid(state["access_token"])
        uid = uid or state.get("login_uid") or "?"
        cache = CacheStore(Path(args.cache_dir) if args.cache_dir else None)
        root = cache.directory(uid)
        if args.action == "path":
            print(root)
            return 0
        if args.action == "clear":
            if cache.clear_all(uid):
                print(f"Removed cache directory {root}")
            else:
                print("Cache is already empty.")
            return 0
        if args.action == "refresh":
            runtime = Runtime.from_args(args)
            analysis_service = runtime.analysis
            if analysis_service.is_analysis_dirty():
                analysis = analysis_service.recompute_analysis()
                if not isinstance(analysis, dict) or "bookings" not in analysis:
                    analysis = analysis_service.fetch_analysis()
            else:
                analysis = analysis_service.fetch_analysis()
            data = {
                "analysis.json": analysis,
                "userdata.json": analysis_service.fetch_userdata(),
                "contracts.json": analysis_service.fetch_contracts(),
                "tags.json": analysis_service.fetch_tags(),
                "custom-categories.json": analysis_service.fetch_categories(),
                "user.json": analysis_service.fetch_user(),
            }
            for name, value in data.items():
                analysis_service.put_cache(name, value)
            analysis_service.cache.clear_dirty(runtime.client.uid, "analysis.json")
            print(f"Refreshed {len(data)} cached datasets for uid={runtime.client.uid} in "
                  f"{runtime.cache.directory(runtime.client.uid)}")
            return 0
        raise ValueError(f"Unknown cache action {args.action!r}")
