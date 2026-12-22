"""Login / profile / logout / bank-access commands."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from ..auth import LoginService
from ..client import FinanzguruClient
from ..formatting import emit_json, eprint, print_table
from ..state import StateStore, token_uid
from ..transport import HttpTransport
from .base import Command, Runtime
from .common import add_common_arguments


class LoginCommand(Command):
    name = "login"
    help = "Email code login + bank approval (2nd factor) + token refresh"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument(
            "--email", "--login-email", dest="email",
            default=os.environ.get("FINANZGURU_EMAIL"),
            help="Email address for the login code",
        )
        parser.add_argument("--sms", action="store_true", help="Request the login code via SMS instead of email")
        parser.add_argument("--code", default=None, help="Login code (skip the interactive prompt)")
        parser.add_argument("--list-banks", action="store_true", help="List bank accesses available for login approval")
        parser.add_argument(
            "--bank-access", metavar="BANK_ACCESS_ID_OR_BANK",
            help="Bank access id/prefix or bankId (e.g. revolut/PAYPAL) to start a login consent request",
        )
        parser.add_argument(
            "--approach", default=None,
            help="Consent approach (REDIRECT or APP_TO_APP; default: REDIRECT preferred)",
        )
        parser.add_argument(
            "--poll-consent", nargs="?", const="pending", default=None, metavar="CONSENT_ID",
            help="Poll a consent request until approved ('pending' = use pending_consent from state)",
        )
        parser.add_argument("--poll-timeout", type=float, default=900.0,
                            help="Seconds to wait for bank approval (default 900)")
        parser.add_argument("--poll-interval", type=float, default=3.0,
                            help="Seconds between consent polls (default 3)")

    def run(self, args: argparse.Namespace) -> int:
        state_path = Path(args.state)
        store = StateStore(state_path)
        state = store.load()
        store.ensure_device_id(state)
        login = LoginService(store, HttpTransport())

        if args.refresh_token:
            state["refresh_token"] = args.refresh_token.strip()
            if state.get("access_token") and token_uid(state["access_token"]) != token_uid(state["refresh_token"]):
                state.pop("access_token", None)
            store.save(state)

        if args.email:
            login.request_email_code(args.email.strip(), args.sms)
            code = args.code or input("Enter the login code you received: ").strip()
            if not code:
                eprint("No code entered; aborting.")
                return 2
            tokens = login.exchange_login_code(code)
            login_token = tokens["access_token"]
            state["login_token"] = login_token
            state["login_uid"] = token_uid(login_token)
            state.pop("access_token", None)
            state.pop("refresh_token", None)
            store.save(state)
            print(f"Login code accepted. Login-scope token saved to {state_path} (valid ~12h).")
            print("Next: approve the login with one of your banks (Finanzguru's second factor).")

        login_token = None
        try:
            login_token = login.login_token_from_state(state)
        except RuntimeError:
            login_token = None

        if args.list_banks or (args.email and not args.bank_access and not args.poll_consent):
            if not login_token:
                raise RuntimeError(
                    "No valid login-scope token. Run `finanzguru login --email you@example.com`."
                )
            accesses = login.list_bank_accesses(state, login_token)
            if args.json:
                emit_json(accesses)
            else:
                rows = [
                    [
                        item.get("id"), item.get("bankId"), item.get("interfaceType"),
                        "yes" if item.get("preferred") else "",
                        ", ".join(item.get("accountNumbers") or []),
                    ]
                    for item in accesses
                ]
                print_table(["BANK_ACCESS_ID", "BANK", "INTERFACE", "PREFERRED", "ACCOUNTS"], rows)
            if not args.bank_access and not args.poll_consent:
                print("\nStart the bank approval with:")
                print("  finanzguru login --bank-access <BANK_ACCESS_ID> --poll-consent")
                return 0

        if args.bank_access:
            if not login_token:
                raise RuntimeError(
                    "No valid login-scope token. Run `finanzguru login --email you@example.com` first."
                )
            bank_access_id = login.resolve_bank_access(state, login_token, args.bank_access)
            consent = login.create_consent(state, login_token, bank_access_id, args.approach)
            state["pending_consent"] = {
                "id": consent.get("consentRequestId"),
                "bankId": consent.get("bankId"),
                "bankAccessId": consent.get("bankAccessId"),
                "status": consent.get("status"),
                "approach": consent.get("approach"),
                "authURL": consent.get("authURL"),
                "created": int(time.time()),
            }
            store.save(state)
            if args.json:
                emit_json(consent)
            else:
                print(json.dumps(consent, ensure_ascii=False, indent=2))
            if consent.get("status") == "RED_CONSENT_AUTH_REQUIRED" and consent.get("authURL"):
                print("\nOpen this URL in a browser / banking app to approve the Finanzguru login:")
                print(consent["authURL"])
                if not args.poll_consent:
                    print("\nAfter approving, run: finanzguru login --poll-consent pending")
            elif consent.get("status") == "EBD_CONSENT_CRED_REQ":
                eprint(
                    "This bank access uses an embedded credential flow (the script does not handle bank "
                    "credentials). Choose an XS2A redirect bank access instead."
                )
            if not args.poll_consent:
                return 0

        if args.poll_consent:
            if not login_token:
                raise RuntimeError(
                    "No valid login-scope token. Run `finanzguru login --email you@example.com` first."
                )
            consent_id = args.poll_consent
            if consent_id == "pending":
                consent_id = (state.get("pending_consent") or {}).get("id")
            if not consent_id:
                eprint("No consent id given and no pending_consent in state.")
                return 2
            login.poll_and_complete_consent(
                state, login_token, consent_id,
                timeout=args.poll_timeout, interval=args.poll_interval,
            )
            state = store.load()

        if not state.get("access_token") and not state.get("refresh_token"):
            eprint(
                "No full app session yet. Complete the flow: login --email ..., then "
                "login --bank-access <ID> --poll-consent."
            )
            return 2
        verify = FinanzguruClient(state_path)
        verify.ensure_fresh(force=bool(args.refresh_token and not args.email and not args.bank_access))
        print(f"Authenticated as uid={verify.uid}. Tokens saved to {state_path}.")
        return 0


class WhoAmICommand(Command):
    name = "whoami"
    aliases = ("user",)
    help = "Show profile and subscription"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        user = runtime.analysis.get_user()
        if args.json:
            emit_json(user)
            return 0
        subscription = user.get("subscription") or {}
        android = subscription.get("android") or {}
        settings = user.get("settings") or {}
        print(f"uid            {user.get('uid') or runtime.client.uid}")
        print(f"name           {user.get('givenName', '')} {user.get('surname', '')}".rstrip())
        print(f"email          {user.get('mail', '')}")
        print(f"phone          {(user.get('phone') or {}).get('mobile', '')}")
        print(f"date of birth  {user.get('dateOfBirth', '')}")
        print(f"registered     {user.get('registrationDate', '')}")
        print(
            f"subscription   {subscription.get('plan', '?')} / {subscription.get('status', '?')}"
            + (f" (expires {android.get('expires')})" if android.get("expires") else "")
        )
        print(f"language       {((settings.get('language') or {}).get('current')) or '?'}")
        print(f"MAI            {settings.get('maiPeriod', '?')}, start day {settings.get('maiStartDay', '?')}")
        return 0


class LogoutCommand(Command):
    name = "logout"
    help = "Remove stored tokens from the state file"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        store = StateStore(args.state)
        state = store.load()
        for key in (
            "access_token", "refresh_token", "login_token", "login_uid",
            "uid", "pending_consent", "expires_in", "saved_at",
        ):
            state.pop(key, None)
        store.save(state)
        print(f"Removed stored tokens from {args.state}.")
        return 0


class BankAccessesCommand(Command):
    name = "bank-accesses"
    help = "List connected bank accesses"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)

    def run(self, args: argparse.Namespace) -> int:
        runtime = Runtime.from_args(args)
        accesses = runtime.accounts.list_bank_accesses()
        if args.json:
            emit_json(accesses)
            return 0
        rows = [
            [
                str(item.get("id") or ""), str(item.get("bankId") or ""), str(item.get("interfaceType") or ""),
                str(item.get("status") or ""), "yes" if item.get("preferred") else "",
                ", ".join(item.get("accountNumbers") or []),
            ]
            for item in accesses
        ]
        print_table(["BANK_ACCESS_ID", "BANK", "INTERFACE", "STATUS", "PREFERRED", "ACCOUNTS"], rows)
        return 0
