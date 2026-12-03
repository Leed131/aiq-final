import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import c07_capture_ascii as c


class Receipts(unittest.TestCase):
    def check_capture(self, image, fake_http):
        state = {"container": "isolated", "started_at": "2026-12-03T20:00:00+00:00",
                 "dialogs": [{"sample": "r1", "session_id": "sid", "langfuse_session_url": "local"}]}
        with tempfile.TemporaryDirectory() as folder, patch.object(c, "http", fake_http), patch.object(c.time, "sleep"):
            ok = c.collect_lf_receipts(Path(folder), state, {}, "docker", {"image": image})
            receipt = c.read(Path(folder) / "dialogs/r1/langfuse-session-receipt.json")
            self.assertEqual(ok, receipt["confirmed"])
            return receipt

    def test_v4_uses_filtered_observations(self):
        def get(_, env, docker, method, path, langfuse):
            self.assertEqual(method, "GET")
            self.assertTrue(langfuse)
            self.assertEqual(urlsplit(path).path, "/api/public/v2/observations")
            pattern = re.findall(r're.fullmatch\(r"([^"]+)",p\)', c.HTTP_CODE)[-1]
            self.assertTrue(re.fullmatch(pattern, path))
            q = parse_qs(urlsplit(path).query)
            self.assertEqual(json.loads(q["filter"][0])[0]["value"], "sid")
            self.assertEqual(q["fromStartTime"], ["2026-12-03T19:58:00Z"])
            data = [{"sessionId": "sid", "traceId": str(i)} for i in range(5)]
            return {"status": 200, "data": {"data": data + [data[0], {"sessionId": "other", "traceId": "wrong"}]}}
        r = self.check_capture("langfuse:4.69.0", get)
        self.assertTrue(r["confirmed"])
        self.assertEqual(len(r["trace_ids"]), 5)

    def test_v3_sessions(self):
        def get(_, env, docker, method, path, langfuse):
            self.assertEqual(path, "/api/public/sessions/sid")
            return {"status": 200, "data": {"id": "sid", "traces": [{"id": str(i)} for i in range(5)]}}
        self.assertTrue(self.check_capture("langfuse:3", get)["confirmed"])

    def test_partial_and_wrong_session_remain_pending(self):
        def get(_, env, docker, method, path, langfuse):
            if "/sessions/" in path:
                return {"status": 404, "data": None}
            rows = [{"sessionId": "sid", "traceId": str(i)} for i in range(4)]
            return {"status": 200, "data": {"data": rows + [rows[0], {"sessionId": "other", "traceId": "5"}]}}
        r = self.check_capture("langfuse:latest", get)
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["verification"], "pending_manual_langfuse_check")
        self.assertEqual(r["langfuse_session_url"], "local")
