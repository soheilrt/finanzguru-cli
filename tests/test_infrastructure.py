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

    def test_dirty_marker_survives_cache_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CacheStore(Path(tmp), ttl=300)
            store.write("uid", "analysis.json", {"bookings": []})
            store.mark_dirty("uid", "analysis.json")
            self.assertTrue(store.is_dirty("uid", "analysis.json"))
            self.assertTrue(store.clear_all("uid"))
            self.assertIsNone(store.read("uid", "analysis.json"))
            self.assertTrue(store.is_dirty("uid", "analysis.json"))
            store.clear_dirty("uid", "analysis.json")
            self.assertFalse(store.is_dirty("uid", "analysis.json"))


class AnalysisCacheTests(unittest.TestCase):
    class FakeClient:
        uid = "uid"

        def __init__(self):
            self.gets = 0
            self.posts = 0

        def get(self, path, **kwargs):
            self.gets += 1
            return {"bookings": [{"id": f"get-{self.gets}"}]}

        def post(self, path, body=None, **kwargs):
            self.posts += 1
            return {"bookings": [{"id": f"post-{self.posts}"}]}

    def test_no_analyze_marks_dirty_and_next_read_recomputes(self):
        from finanzguru_cli.services.analysis import AnalysisService

        with tempfile.TemporaryDirectory() as tmp:
            store = CacheStore(Path(tmp), ttl=300)
            client = self.FakeClient()
            service = AnalysisService(client, store, CachePolicy())
            self.assertIsNone(service.recompute_analysis(no_analyze=True))
            self.assertTrue(service.is_analysis_dirty())
            data = service.get_analysis()
            self.assertEqual(data["bookings"][0]["id"], "post-1")
            self.assertEqual(client.posts, 1)
            self.assertEqual(client.gets, 0)
            self.assertFalse(service.is_analysis_dirty())
            # Cached fresh result is reused on the next read.
            self.assertEqual(service.get_analysis()["bookings"][0]["id"], "post-1")
            self.assertEqual(client.posts, 1)

    def test_no_cache_read_still_refreshes_dirty_analysis(self):
        from finanzguru_cli.services.analysis import AnalysisService

        with tempfile.TemporaryDirectory() as tmp:
            store = CacheStore(Path(tmp), ttl=300)
            client = self.FakeClient()
            service = AnalysisService(client, store, CachePolicy(no_cache=True))
            service.recompute_analysis(no_analyze=True)
            data = service.get_analysis()
            self.assertEqual(data["bookings"][0]["id"], "post-1")
            self.assertEqual(client.posts, 1)
            self.assertFalse(service.is_analysis_dirty())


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


class TransportTests(unittest.TestCase):
    def test_gzip_response_is_decoded(self):
        import gzip
        from unittest.mock import patch

        from finanzguru_cli.transport import HttpTransport

        payload = b'{"ok": true}'

        class FakeHeaders:
            def __init__(self, values):
                self.values = {key.lower(): value for key, value in values.items()}

            def items(self):
                return list(self.values.items())

            def get(self, key, default=None):
                return self.values.get(key.lower(), default)

        class FakeResponse:
            status = 200

            def __init__(self):
                self.headers = FakeHeaders({"Content-Encoding": "gzip"})

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def read(self):
                return gzip.compress(payload)

        with patch("finanzguru_cli.transport.urllib.request.urlopen",
                   return_value=FakeResponse()):
            status, _, body = HttpTransport().raw("GET", "https://example.test")
        self.assertEqual(status, 200)
        self.assertEqual(body, payload)

class LoggingTests(unittest.TestCase):
    def test_levels_go_to_stderr(self):
        import contextlib
        import io

        from finanzguru_cli.log import configure_logging, log_debug, log_info

        out = io.StringIO()
        try:
            configure_logging(False)
            with contextlib.redirect_stderr(out):
                log_info("hello info")
                log_debug("hidden detail")
            self.assertIn("hello info", out.getvalue())
            self.assertNotIn("hidden detail", out.getvalue())

            out = io.StringIO()
            configure_logging(True)
            with contextlib.redirect_stderr(out):
                log_debug("shown detail")
            self.assertIn("shown detail", out.getvalue())
        finally:
            configure_logging(False)

    def test_client_requests_gzip(self):
        import tempfile
        from pathlib import Path

        from finanzguru_cli.client import FinanzguruClient

        with tempfile.TemporaryDirectory() as tmp:
            client = FinanzguruClient(Path(tmp) / "state.json")
            headers = client.headers("token", include_device=False)
            self.assertEqual(headers["Accept-Encoding"], "gzip")


if __name__ == "__main__":
    unittest.main()
