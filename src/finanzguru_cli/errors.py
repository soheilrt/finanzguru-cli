"""Application errors."""

from __future__ import annotations

import json


class ApiError(RuntimeError):
    """An HTTP error returned by the Finanzguru API."""

    def __init__(self, status: int, body: str, url: str, method: str | None = None):
        self.status = status
        self.body = body
        self.url = url
        self.method = method
        super().__init__(self._build_message())

    def _build_message(self) -> str:
        message = self.body.strip()
        try:
            parsed = json.loads(self.body)
            if isinstance(parsed, dict):
                if parsed.get("error"):
                    message = str(parsed["error"])
                    if parsed.get("error_description"):
                        message += f": {parsed['error_description']}"
                    elif parsed.get("message"):
                        message += f": {parsed['message']}"
                elif parsed.get("message"):
                    message = str(parsed["message"])
        except Exception:
            pass
        if not message:
            message = "(empty response)"
        prefix = f"HTTP {self.status}"
        if self.method:
            prefix += f" {self.method}"
        return f"{prefix} {self.url}: {message[:600]}"
