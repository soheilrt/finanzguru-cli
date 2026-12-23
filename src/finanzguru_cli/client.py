"""Authenticated Finanzguru API client with automatic token refresh."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .auth import OAuthService
from .config import API_BASE, BAC_URL, DEFAULT_STATE, USER_AGENT
from .errors import ApiError
from .formatting import eprint
from .log import log_debug, log_info
from .state import StateStore, jwt_payload, token_expires_at, token_uid
from .transport import HttpTransport


class FinanzguruClient:
    """Thin API client: one place for auth headers, refresh-on-401 and JSON I/O."""

    def __init__(self, state_path: Path = DEFAULT_STATE, *, uid: str | None = None,
                 access_token: str | None = None, refresh_token: str | None = None,
                 timeout: float = 60.0, state_store: StateStore | None = None,
                 transport: HttpTransport | None = None):
        self.state_store = state_store or StateStore(state_path)
        self.transport = transport or HttpTransport(timeout)
        self.oauth = OAuthService(self.transport)
        self.state = self.state_store.load()
        self.state_store.ensure_device_id(self.state)
        self.timeout = timeout
        self._force_refresh = False
        if refresh_token:
            self.state["refresh_token"] = refresh_token.strip()
            self.state_store.save(self.state)
            self._force_refresh = True
        if access_token:
            self.state["access_token"] = access_token.strip()
        self._explicit_uid = uid

    # ----- session / tokens

    def _check_session_present(self) -> None:
        if not self.state.get("access_token") and not self.state.get("refresh_token"):
            raise RuntimeError(
                "No full app session found. Run `finanzguru login --email you@example.com`, "
                "then approve a bank access (see `finanzguru login --help`)."
            )
        token = self.state.get("access_token")
        if token and not self.state.get("refresh_token"):
            payload = jwt_payload(token)
            authorities = payload.get("authorities") or []
            if "ROLE_USER_LOGIN" in authorities and "ROLE_USER" not in authorities:
                raise RuntimeError(
                    "Only a login-scope token (ROLE_USER_LOGIN) is stored. Approve a bank access first: "
                    "`finanzguru login --list-banks`, then "
                    "`finanzguru login --bank-access <BANK_ACCESS_ID> --poll-consent`."
                )

    def refresh(self) -> None:
        refresh_token = self.state.get("refresh_token")
        if not refresh_token:
            raise RuntimeError("No refresh token stored; cannot refresh. Run `finanzguru login ...`.")
        log_info("refreshing access token")
        self.oauth.refresh_session(self.state, refresh_token, self.state_store)
        self.state = self.state_store.load()
        self._force_refresh = False
        log_debug("access token refreshed and saved")

    def ensure_fresh(self, force: bool = False) -> None:
        self._check_session_present()
        access = self.state.get("access_token")
        expired = bool(access and token_expires_at(access) is not None
                       and token_expires_at(access) - time.time() <= 90)
        if force or self._force_refresh or not access or expired:
            if self.state.get("refresh_token"):
                self.refresh()
            elif expired or not access:
                raise RuntimeError(
                    "Access token is missing or expired and no refresh token is stored. "
                    "Run `finanzguru login ...` again."
                )
        else:
            log_debug("access token is still valid")

    def access_token(self) -> str:
        self.ensure_fresh()
        return self.state["access_token"]

    @property
    def uid(self) -> str:
        if self._explicit_uid:
            return self._explicit_uid
        token = self.state.get("access_token")
        uid = (token_uid(token) if token else None) or self.state.get("uid")
        if not uid and self.state.get("refresh_token"):
            uid = token_uid(self.state["refresh_token"])
        if not uid:
            uid = self.state.get("login_uid")
        if not uid:
            raise RuntimeError("Could not determine uid. Pass --uid.")
        return uid

    # ----- headers / requests

    def headers(self, token: str, *, accept: str = "application/json",
                include_device: bool = True) -> dict:
        headers = {
            "Accept": accept,
            "Accept-Encoding": "gzip",
            "Authorization": f"Bearer {token}",
            "User-Agent": USER_AGENT,
            "X-Request-Id": str(uuid.uuid4()),
            "Accept-Language": "de-DE",
        }
        if include_device:
            headers["FG-DeviceId-V2"] = self.state_store.device_id_hash(self.state)
        return headers

    @staticmethod
    def _build_url(path: str, params: dict | None = None) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            url = path
        else:
            url = API_BASE + (path if path.startswith("/") else "/" + path)
        if params:
            pairs: list[tuple[str, Any]] = []
            for key, value in params.items():
                if isinstance(value, (list, tuple)):
                    for item in value:
                        pairs.append((key, item))
                elif value is not None:
                    pairs.append((key, value))
            query = urllib.parse.urlencode(pairs)
            url += ("&" if "?" in url else "?") + query
        return url

    def request(self, method: str, path: str, *, body: Any = None, params: dict | None = None,
                timeout: float | None = None, retry_auth: bool = True, raw: bool = False,
                include_device: bool = True, accept: str = "application/json",
                headers_extra: dict | None = None) -> Any:
        method = method.upper()
        url = self._build_url(path, params)
        token = self.access_token()
        headers = self.headers(
            token, accept=accept,
            include_device=(include_device and url.startswith(API_BASE)),
        )
        data = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            elif isinstance(body, str):
                data = body.encode("utf-8")
                if not headers_extra or "Content-Type" not in headers_extra:
                    headers["Content-Type"] = "application/json"
            else:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
        if headers_extra:
            headers.update(headers_extra)
        try:
            _, _, response_body = self.transport.raw(
                method, url, headers=headers, data=data,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except ApiError as exc:
            if exc.status == 401 and retry_auth and self.state.get("refresh_token"):
                self.refresh()
                return self.request(
                    method, url, body=body, timeout=timeout, retry_auth=False,
                    raw=raw, include_device=include_device, accept=accept,
                    headers_extra=headers_extra,
                )
            raise
        if raw:
            return response_body
        if not response_body:
            return None
        text = response_body.decode("utf-8", "replace")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return self.request("POST", path, body=body, **kwargs)

    def put(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return self.request("PUT", path, body=body, **kwargs)

    def patch(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return self.request("PATCH", path, body=body, **kwargs)

    def delete(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return self.request("DELETE", path, body=body, **kwargs)

    # ----- binary export

    def download_export(self, out_path: Path) -> int:
        uid = urllib.parse.quote(self.uid)
        url = f"{BAC_URL}/user/{uid}/booking-export"
        log_info(f"→ GET /bac/v4/user/{uid}/booking-export")
        for attempt in range(2):
            headers = self.headers(self.access_token(), accept="*/*", include_device=False)
            # The export download writes response bytes directly to disk, so
            # keep it uncompressed rather than relying on transport decoding.
            headers["Accept-Encoding"] = "identity"
            request = urllib.request.Request(url, headers=headers, method="GET")
            tmp_path = out_path.with_suffix(out_path.suffix + ".part")
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    content_type = response.headers.get("Content-Type", "")
                    if "json" in content_type.lower() or "text" in content_type.lower():
                        body = response.read().decode("utf-8", "replace")
                        raise RuntimeError(f"Expected Excel file but got {content_type}: {body[:500]}")
                    total = 0
                    with tmp_path.open("wb") as handle:
                        while True:
                            chunk = response.read(1024 * 64)
                            if not chunk:
                                break
                            handle.write(chunk)
                            total += len(chunk)
                tmp_path.replace(out_path)
                log_info(
                    f"← 200 GET /bac/v4/user/{uid}/booking-export "
                    f"({time.perf_counter() - started:.2f}s, {total:,} bytes)"
                )
                return total
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                try:
                    tmp_path.unlink()
                except FileNotFoundError:
                    pass
                if exc.code == 401 and attempt == 0 and self.state.get("refresh_token"):
                    eprint("Export request returned 401; refreshing token and retrying...")
                    self.refresh()
                    continue
                raise ApiError(exc.code, body, url, "GET") from None
            except Exception:
                try:
                    tmp_path.unlink()
                except FileNotFoundError:
                    pass
                raise
        raise RuntimeError("Export download failed.")
