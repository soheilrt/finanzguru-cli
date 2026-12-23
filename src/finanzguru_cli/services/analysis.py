"""Cached access to analysis and small per-user datasets."""

from __future__ import annotations

import time
from typing import Any, Callable

from ..cache import CachePolicy, CacheStore
from ..client import FinanzguruClient
from ..errors import ApiError
from ..log import log_debug, log_info

SMALL_CACHE_FILES = ("userdata.json", "contracts.json", "tags.json", "custom-categories.json")


class AnalysisService:
    """Central data gateway with local cache and post-mutation recomputation."""

    def __init__(self, client: FinanzguruClient, cache: CacheStore, policy: CachePolicy):
        self.client = client
        self.cache = cache
        self.policy = policy

    @property
    def uid(self) -> str:
        return self.client.uid

    @property
    def _user_path(self) -> str:
        return f"/bac/v4/user/{self.uid}"

    def _policy(self, force: bool) -> CachePolicy:
        return CachePolicy(
            force_refresh=self.policy.force_refresh or force,
            no_cache=self.policy.no_cache,
            ttl=self.policy.ttl,
        )

    def _get_cached(self, name: str, fetcher: Callable[[], Any], force: bool = False) -> Any:
        return self.cache.get_or_fetch(self.uid, name, fetcher, self._policy(force))

    def put_cache(self, name: str, data: Any) -> None:
        if not self.policy.no_cache:
            self.cache.write(self.uid, name, data)

    def clear_cache(self, name: str) -> None:
        self.cache.clear(self.uid, name)

    # ----- fetchers / cached getters

    def fetch_analysis(self) -> dict:
        return self.client.get(f"{self._user_path}/analysis", timeout=120)

    def is_analysis_dirty(self) -> bool:
        return self.cache.is_dirty(self.uid, "analysis.json")

    def mark_analysis_dirty(self) -> None:
        """Record that server-side analysis is stale until the next read refreshes it."""
        self.cache.clear(self.uid, "analysis.json")
        self.invalidate_small_caches()
        self.cache.mark_dirty(self.uid, "analysis.json")

    def get_analysis(self, force: bool = False) -> dict:
        if self.is_analysis_dirty():
            data = self.recompute_analysis()
            if not isinstance(data, dict) or "bookings" not in data:
                data = self._get_cached("analysis.json", self.fetch_analysis, force=True)
        else:
            data = self._get_cached("analysis.json", self.fetch_analysis, force=force)
        if not isinstance(data, dict) or "bookings" not in data:
            raise RuntimeError("Unexpected analysis response from server.")
        return data

    def fetch_userdata(self) -> list[dict]:
        response = self.client.get(f"{self._user_path}/bookings-userdata")
        if isinstance(response, dict):
            return response.get("bookingsUserdata") or []
        return response or []

    def get_userdata(self, force: bool = False) -> list[dict]:
        data = self._get_cached("userdata.json", self.fetch_userdata, force=force)
        return data if isinstance(data, list) else []

    def fetch_contracts(self) -> list[dict]:
        response = self.client.get(f"{self._user_path}/contracts")
        if isinstance(response, dict):
            return response.get("contracts") or []
        return response or []

    def get_contracts(self, force: bool = False) -> list[dict]:
        data = self._get_cached("contracts.json", self.fetch_contracts, force=force)
        return data if isinstance(data, list) else []

    def fetch_tags(self) -> list[dict]:
        response = self.client.get(f"{self._user_path}/tags")
        if isinstance(response, dict):
            return response.get("tags") or []
        return response or []

    def get_tags(self, force: bool = False) -> list[dict]:
        data = self._get_cached("tags.json", self.fetch_tags, force=force)
        return data if isinstance(data, list) else []

    def fetch_categories(self) -> list[dict]:
        response = self.client.get(f"{self._user_path}/custom-categories")
        if isinstance(response, dict):
            return response.get("categories") or []
        return response or []

    def get_categories(self, force: bool = False) -> list[dict]:
        data = self._get_cached("custom-categories.json", self.fetch_categories, force=force)
        return data if isinstance(data, list) else []

    def fetch_user(self) -> dict:
        response = self.client.get(self._user_path)
        return response if isinstance(response, dict) else {}

    def get_user(self, force: bool = False) -> dict:
        data = self._get_cached("user.json", self.fetch_user, force=force)
        return data if isinstance(data, dict) else {}

    # ----- invalidation / recomputation

    def invalidate_small_caches(self) -> None:
        for name in SMALL_CACHE_FILES:
            self.cache.clear(self.uid, name)

    def recompute_analysis(self, *, no_analyze: bool = False) -> dict | None:
        """Ask the server to recompute analysis after a mutation and refresh caches."""
        if no_analyze:
            log_info("analysis marked stale (--no-analyze); next read will refresh")
            self.mark_analysis_dirty()
            return None
        log_info("recomputing analysis...")
        started = time.time()
        try:
            analysis = self.client.post(f"{self._user_path}/analysis", body={}, timeout=180)
        except ApiError:
            self.mark_analysis_dirty()
            raise
        if isinstance(analysis, dict) and "bookings" in analysis:
            self.put_cache("analysis.json", analysis)
            self.cache.clear_dirty(self.uid, "analysis.json")
        else:
            self.mark_analysis_dirty()
        self.invalidate_small_caches()
        log_info(f"analysis recomputed in {time.time() - started:.1f}s")
        log_debug(f"analysis bookings={len(analysis.get('bookings') or []) if isinstance(analysis, dict) else 0}")
        return analysis if isinstance(analysis, dict) else None
