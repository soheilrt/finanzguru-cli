"""Persistent session state and JWT helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from .config import DEFAULT_STATE, DEVICE_ID_SALT


def b64url_decode(data: str) -> bytes:
    data += "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data)


def jwt_payload(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        return json.loads(b64url_decode(parts[1]))
    except Exception:
        return {}


def token_uid(token: str) -> str | None:
    payload = jwt_payload(token)
    return payload.get("sub") or payload.get("user_id") or payload.get("uid")


def token_expires_at(access_token: str) -> float | None:
    exp = jwt_payload(access_token).get("exp")
    return float(exp) if exp is not None else None


class StateStore:
    """Reads and writes the token/device state file with 0600 permissions."""

    def __init__(self, path: Path = DEFAULT_STATE):
        self.path = Path(path)

    def load(self) -> dict:
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
                return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except Exception as exc:
            print(f"Warning: could not read state file {self.path}: {exc}", file=sys.stderr)
            return {}

    def save(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        tmp = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        )
        try:
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2)
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass

    def ensure_device_id(self, state: dict) -> str:
        device_id = state.get("device_id")
        if not device_id:
            device_id = str(uuid.uuid4())
            state["device_id"] = device_id
        return device_id

    def device_id_hash(self, state: dict) -> str:
        raw = self.ensure_device_id(state) + DEVICE_ID_SALT
        digest = hashlib.sha1(raw.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
