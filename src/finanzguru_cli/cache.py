"""Local on-disk cache isolated behind a small store interface."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import DEFAULT_CACHE, DEFAULT_CACHE_TTL


@dataclass(frozen=True)
class CachePolicy:
    """Per-invocation cache behaviour derived from CLI flags."""

    force_refresh: bool = False
    no_cache: bool = False
    ttl: float | None = None


class CacheStore:
    """Atomic JSON cache rooted at a per-user directory."""

    def __init__(self, base_dir: Path | None = None, ttl: float = DEFAULT_CACHE_TTL):
        self.base_dir = Path(base_dir) if base_dir else DEFAULT_CACHE
        self.ttl = ttl

    def directory(self, uid: str) -> Path:
        return self.base_dir / str(uid)

    def file(self, uid: str, name: str) -> Path:
        return self.directory(uid) / name

    def read(self, uid: str, name: str, ttl: float | None = None) -> Any:
        path = self.file(uid, name)
        if not path.exists():
            return None
        effective_ttl = self.ttl if ttl is None else ttl
        if effective_ttl is not None and effective_ttl >= 0 and time.time() - path.stat().st_mtime > effective_ttl:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def write(self, uid: str, name: str, data: Any) -> None:
        path = self.file(uid, name)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(path.parent, 0o700)
            except OSError:
                pass
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            tmp.replace(path)
        except OSError as exc:
            print(f"Warning: could not write cache {path}: {exc}", file=sys.stderr)

    def clear(self, uid: str, name: str) -> None:
        try:
            self.file(uid, name).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass

    def clear_all(self, uid: str) -> bool:
        directory = self.directory(uid)
        if directory.exists():
            shutil.rmtree(directory)
            return True
        return False

    def get_or_fetch(self, uid: str, name: str, fetcher: Callable[[], Any],
                     policy: CachePolicy | None = None) -> Any:
        policy = policy or CachePolicy()
        if policy.force_refresh or policy.no_cache:
            data = fetcher()
            if not policy.no_cache:
                self.write(uid, name, data)
            return data
        cached = self.read(uid, name, policy.ttl)
        if cached is not None:
            return cached
        data = fetcher()
        self.write(uid, name, data)
        return data
