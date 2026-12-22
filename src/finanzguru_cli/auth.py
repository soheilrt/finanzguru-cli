"""OAuth token handling and the two-stage login flow."""

from __future__ import annotations

import json
import time
import urllib.parse
import uuid
from typing import Any

from .config import (
    API_BASE,
    AUTH_URL,
    CONSENT_ERROR_STATUSES,
    LOGIN_CLIENT_ID,
    LOGIN_CLIENT_SECRET,
    OAUTH_CLIENTS,
    PROD_CLIENT_ID,
    USER_AGENT,
)
from .errors import ApiError
from .formatting import eprint
from .state import StateStore, jwt_payload, token_expires_at, token_uid
from .transport import HttpTransport


class OAuthService:
    """Issues and refreshes OAuth tokens."""

    def __init__(self, transport: HttpTransport):
        self.transport = transport

    def token(self, form: dict, extra_headers: dict | None = None) -> dict:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT,
        }
        if extra_headers:
            headers.update(extra_headers)
        body = urllib.parse.urlencode(form).encode("utf-8")
        data = self.transport.json("POST", f"{AUTH_URL}/oauth/token", headers=headers, data=body)
        if not isinstance(data, dict):
            raise RuntimeError(f"Unexpected OAuth response: {data!r}")
        return data

    @staticmethod
    def tokens_from_response(response: dict) -> dict:
        if not response.get("access_token"):
            raise RuntimeError(f"OAuth response did not contain access_token: {response}")
        return {
            "access_token": response["access_token"],
            "refresh_token": response.get("refresh_token"),
            "expires_in": response.get("expires_in"),
            "saved_at": int(time.time()),
        }

    def refresh_session(self, state: dict, refresh_token: str, state_store: StateStore) -> dict:
        payload = jwt_payload(refresh_token)
        client_id = payload.get("azp") or PROD_CLIENT_ID
        client_secret = OAUTH_CLIENTS.get(client_id)
        if not client_secret:
            raise RuntimeError(
                f"Refresh token belongs to unknown OAuth client {client_id!r}; "
                f"known clients: {', '.join(OAUTH_CLIENTS)}"
            )
        try:
            response = self.token({
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
            })
        except ApiError as exc:
            if exc.status in (400, 401):
                raise RuntimeError(
                    "Refresh failed (refresh token expired or revoked). "
                    "Run `finanzguru login --email you@example.com --bank-access <ID> --poll-consent` again. "
                    f"({exc})"
                ) from None
            raise
        tokens = self.tokens_from_response(response)
        if not tokens.get("refresh_token"):
            tokens["refresh_token"] = refresh_token
        state.update(tokens)
        state["uid"] = token_uid(tokens["access_token"]) or state.get("uid")
        state_store.save(state)
        return tokens


class LoginService:
    """Handles the email code -> bank consent -> full session flow."""

    def __init__(self, state_store: StateStore, transport: HttpTransport):
        self.state_store = state_store
        self.transport = transport
        self.oauth = OAuthService(transport)

    def request_email_code(self, email: str, use_sms: bool) -> str:
        pre = self.oauth.tokens_from_response(self.oauth.token({
            "grant_type": "client_credentials",
            "scope": "login",
            "client_id": LOGIN_CLIENT_ID,
            "client_secret": LOGIN_CLIENT_SECRET,
        }))
        pre_token = pre["access_token"]
        path = "login-v2/sms" if use_sms else "login-v2"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {pre_token}",
        }
        body = json.dumps({"email": email}).encode("utf-8")
        response = self.transport.json("POST", f"{AUTH_URL}/{path}", headers=headers, data=body)
        channel = "SMS" if use_sms else "email"
        print(f"Requested login code via {channel}. Server response: {response}")
        return pre_token

    def exchange_login_code(self, code: str) -> dict:
        response = self.oauth.token({
            "grant_type": "authorization_code",
            "code": code.strip().upper(),
            "client_id": LOGIN_CLIENT_ID,
            "client_secret": LOGIN_CLIENT_SECRET,
        })
        return self.oauth.tokens_from_response(response)

    @staticmethod
    def login_token_from_state(state: dict) -> str:
        token = state.get("login_token")
        if not token and state.get("access_token") and not state.get("refresh_token"):
            payload = jwt_payload(state["access_token"])
            if "ROLE_USER_LOGIN" in (payload.get("authorities") or []):
                token = state["access_token"]
                state["login_token"] = token
                state["login_uid"] = token_uid(token)
        if not token:
            raise RuntimeError(
                "No login-scope token available. Run `finanzguru login --email you@example.com` first."
            )
        exp = token_expires_at(token)
        if exp is not None and exp - time.time() <= 0:
            raise RuntimeError(
                "Login-scope token has expired (it is valid ~12h). Request a new email login code: "
                "`finanzguru login --email you@example.com`."
            )
        return token

    @staticmethod
    def login_uid(state: dict, login_token: str) -> str:
        uid = token_uid(login_token) or state.get("login_uid")
        if not uid:
            raise RuntimeError("Could not read uid from login token.")
        return uid

    def login_api_call(self, state: dict, token: str, method: str, path: str,
                       body: dict | None = None, timeout: float = 60.0) -> Any:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": USER_AGENT,
            "X-Request-Id": str(uuid.uuid4()),
            "Accept-Language": "de-DE",
            "FG-DeviceId-V2": self.state_store.device_id_hash(state),
        }
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        return self.transport.json(method, f"{API_BASE}{path}", headers=headers, data=data, timeout=timeout)

    def list_bank_accesses(self, state: dict, login_token: str) -> list[dict]:
        uid = self.login_uid(state, login_token)
        response = self.login_api_call(state, login_token, "GET", f"/bai/v4/user/{uid}/login/bank-access")
        if isinstance(response, dict):
            return response.get("bankAccessList") or []
        return response or []

    @staticmethod
    def _pick_approach(approaches: list[dict], wanted: str | None) -> str:
        names = [item.get("approach") for item in approaches if item.get("approach")]
        if wanted:
            wanted = wanted.upper()
            if wanted not in names:
                raise RuntimeError(f"Approach {wanted} not offered; available: {', '.join(names)}")
            return wanted
        if "REDIRECT" in names:
            return "REDIRECT"
        for item in approaches:
            if item.get("preferred") and item.get("approach"):
                return item["approach"]
        if names:
            return names[0]
        raise RuntimeError("Server offered no consent approach.")

    def resolve_bank_access(self, state: dict, login_token: str, ref: str) -> str:
        """Resolve an id, unique id prefix, bankId (e.g. 'revolut') or 'preferred'."""
        accesses = self.list_bank_accesses(state, login_token)
        ref = (ref or "").strip()
        if not ref:
            preferred = [item for item in accesses if item.get("preferred")]
            if len(preferred) == 1:
                return preferred[0]["id"]
            raise RuntimeError("No bank access given and no single preferred access found.")
        for item in accesses:
            if item.get("id") == ref:
                return ref
        matches = [item for item in accesses if str(item.get("id", "")).startswith(ref) and len(ref) >= 4]
        if len(matches) == 1:
            return matches[0]["id"]
        by_bank = [item for item in accesses if str(item.get("bankId", "")).casefold() == ref.casefold()]
        if len(by_bank) == 1:
            return by_bank[0]["id"]
        if len(by_bank) > 1:
            preferred = [item for item in by_bank if item.get("preferred")]
            if len(preferred) == 1:
                return preferred[0]["id"]
            raise RuntimeError(f"Multiple bank accesses for {ref!r}; pass a full id.")
        raise RuntimeError(f"Bank access {ref!r} not found. Run with --list-banks to see available accesses.")

    def create_consent(self, state: dict, login_token: str, bank_access_id: str,
                       approach: str | None = None) -> dict:
        uid = self.login_uid(state, login_token)
        consent = self.login_api_call(
            state, login_token, "POST", f"/bai/v4/user/{uid}/login/bank-access",
            {"id": bank_access_id},
        )
        if isinstance(consent, dict) and consent.get("status") == "RED_CONSENT_APPROACH_REQUIRED":
            chosen = self._pick_approach(consent.get("approaches") or [], approach)
            cid = consent["consentRequestId"]
            consent = self.login_api_call(
                state, login_token, "POST",
                f"/bai/v4/user/{uid}/consent-request/{cid}/approach",
                {"approach": chosen, "additionalInformation": None},
            )
        return consent

    def exchange_auth_code_for_session(self, state: dict, auth_code: str) -> dict:
        eprint("Exchanging bank approval authCode for app session tokens...")
        response = self.oauth.token({
            "grant_type": "authorization_code",
            "code": auth_code,
            "client_id": PROD_CLIENT_ID,
            "client_secret": OAUTH_CLIENTS[PROD_CLIENT_ID],
        })
        tokens = self.oauth.tokens_from_response(response)
        state.update(tokens)
        state["uid"] = token_uid(tokens["access_token"])
        state.pop("pending_consent", None)
        self.state_store.save(state)
        return tokens

    def poll_and_complete_consent(self, state: dict, login_token: str, consent_id: str,
                                  *, timeout: float = 900.0, interval: float = 3.0) -> dict:
        uid = self.login_uid(state, login_token)
        deadline = time.time() + timeout
        last_status = None
        while True:
            consent = self.login_api_call(
                state, login_token, "GET", f"/bai/v4/user/{uid}/consent-request/{consent_id}",
            )
            status = consent.get("status") if isinstance(consent, dict) else None
            if status != last_status:
                eprint(f"Consent {consent_id}: status={status}")
                last_status = status
            if status in CONSENT_ERROR_STATUSES or (isinstance(consent, dict) and consent.get("errors")):
                raise RuntimeError(f"Consent request failed: {json.dumps(consent, ensure_ascii=False)[:800]}")
            auth_code = consent.get("authCode") if isinstance(consent, dict) else None
            if auth_code:
                tokens = self.exchange_auth_code_for_session(state, auth_code)
                eprint(f"Login complete for uid={state.get('uid')}; tokens saved to {self.state_store.path}")
                return tokens
            if time.time() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for bank approval (last status: {last_status}). Consent id: {consent_id}"
                )
            time.sleep(interval)
