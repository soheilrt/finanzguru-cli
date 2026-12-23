"""HTTP transport built on the Python standard library."""

from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any

from .config import API_BASE
from .errors import ApiError
from .log import format_bytes, log_debug, log_info


def _display_url(url: str) -> str:
    if url.startswith(API_BASE):
        return url[len(API_BASE):]
    parsed = urllib.parse.urlsplit(url)
    target = parsed.path or "/"
    if parsed.query:
        target += "?" + parsed.query
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}{target}"
    return target


class HttpTransport:
    """Low-level HTTP access with Finanzguru-independent error handling."""

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout

    def raw(self, method: str, url: str, *, headers: dict | None = None,
            data: bytes | None = None, timeout: float | None = None) -> tuple[int, dict, bytes]:
        request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        effective_timeout = self.timeout if timeout is None else timeout
        target = _display_url(url)
        log_info(f"→ {method} {target}")
        log_debug(
            f"request timeout={effective_timeout:.0f}s "
            f"request-body={format_bytes(len(data or b''))}"
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=effective_timeout) as response:
                headers_out = dict(response.headers.items())
                compressed = response.read()
                encoding = str(
                    response.headers.get("Content-Encoding")
                    or headers_out.get("content-encoding") or ""
                ).lower()
                body = compressed
                if "gzip" in encoding:
                    body = gzip.decompress(body)
                elif "deflate" in encoding:
                    try:
                        body = zlib.decompress(body)
                    except zlib.error:
                        body = zlib.decompress(body, -zlib.MAX_WBITS)
                elapsed = time.perf_counter() - started
                extra = ""
                if encoding and encoding != "identity":
                    extra = f", {encoding} wire {format_bytes(len(compressed))}"
                log_info(
                    f"← {response.status} {method} {target} "
                    f"({elapsed:.2f}s, {format_bytes(len(body))}{extra})"
                )
                return response.status, headers_out, body
        except urllib.error.HTTPError as exc:
            elapsed = time.perf_counter() - started
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            log_info(f"← HTTP {exc.code} {method} {target} ({elapsed:.2f}s)")
            raise ApiError(exc.code, body, url, method) from None
        except urllib.error.URLError as exc:
            elapsed = time.perf_counter() - started
            log_info(f"✗ {method} {target} network error ({elapsed:.2f}s): {exc.reason}")
            raise RuntimeError(f"Network error contacting {url}: {exc.reason}") from None
        except TimeoutError:
            elapsed = time.perf_counter() - started
            log_info(f"✗ {method} {target} timed out ({elapsed:.2f}s)")
            raise TimeoutError(f"Request timed out after {effective_timeout:.0f}s: {method} {url}") from None

    def json(self, method: str, url: str, *, headers: dict | None = None,
             data: bytes | None = None, timeout: float | None = None) -> Any:
        _, _, raw = self.raw(method, url, headers=headers, data=data, timeout=timeout)
        if not raw:
            return None
        text = raw.decode("utf-8", "replace")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
