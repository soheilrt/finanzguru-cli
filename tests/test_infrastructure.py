"""Cache store and state store tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from finanzguru_cli.cache import CachePolicy, CacheStore
from finanzguru_cli.errors import ApiError
from finanzguru_cli.state import StateStore, jwt_payload, token_uid


class CacheTests(unittest.TestCase):
    def test_roundtrip_and_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CacheStore(Path(tmp), ttl=300)
            calls = {"count": 0}

            def fetch():
                calls["count"] += 1
                return {"bookings": [], "n": calls["count"]}

            first = store.get_or_fetch("uid", "analysis.json", fetch, CachePolicy())
            second = store.get_or_fetch("uid", "analysis.json", fetch, CachePolicy())
            self.assertEqual(calls["count"], 1)
            self.assertEqual(first, second)

            forced = store.get_or_fetch("uid", "analysis.json", fetch, CachePolicy(force_refresh=True))
            self.assertEqual(calls["count"], 2)
            self.assertEqual(forced["n"], 2)

            nocache = store.get_or_fetch("uid", "analysis.json", fetch, CachePolicy(no_cache=True))
            self.assertEqual(calls["count"], 3)
            self.assertEqual(nocache["n"], 3)

            store.clear("uid", "analysis.json")
            self.assertIsNone(store.read("uid", "analysis.json"))


class StateTests(unittest.TestCase):
    def test_state_permissions_and_device_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            store = StateStore(path)
            state = {}
            device_id = store.ensure_device_id(state)
            self.assertTrue(device_id)
            self.assertEqual(store.device_id_hash(state), store.device_id_hash(state))
            store.save({"device_id": device_id, "access_token": "a"})
            self.assertEqual(store.load()["device_id"], device_id)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_jwt_helpers(self):
        # {"sub": "u1", "exp": 123} encoded as an unsigned test token
        token = "x.eyJzdWIiOiJ1MSIsImV4cCI6MTIzfQ.y"
        self.assertEqual(jwt_payload(token)["sub"], "u1")
        self.assertEqual(token_uid(token), "u1")


class ApiErrorTests(unittest.TestCase):
    def test_message_extraction(self):
        error = ApiError(404, '{"message": "not found"}', "https://example.test/x", "GET")
        self.assertIn("HTTP 404", str(error))
        self.assertIn("not found", str(error))


if __name__ == "__main__":
    unittest.main()
