"""HTTP transport built on the Python standard library."""

from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.request
import zlib
from typing import Any

from .errors import ApiError


class HttpTransport:
    """Low-level HTTP access with Finanzguru-independent error handling."""

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout

    def raw(self, method: str, url: str, *, headers: dict | None = None,
            data: bytes | None = None, timeout: float | None = None) -> tuple[int, dict, bytes]:
        request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        effective_timeout = self.timeout if timeout is None else timeout
        try:
            with urllib.request.urlopen(request, timeout=effective_timeout) as response:
                headers_out = dict(response.headers.items())
                body = response.read()
                encoding = str(
                    response.headers.get("Content-Encoding")
                    or headers_out.get("content-encoding") or ""
                ).lower()
                if "gzip" in encoding:
                    body = gzip.decompress(body)
                elif "deflate" in encoding:
                    try:
                        body = zlib.decompress(body)
                    except zlib.error:
                        body = zlib.decompress(body, -zlib.MAX_WBITS)
                return response.status, headers_out, body
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            raise ApiError(exc.code, body, url, method) from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error contacting {url}: {exc.reason}") from None
        except TimeoutError:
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
