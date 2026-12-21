import os
import unittest
from unittest.mock import patch, AsyncMock
from datetime import datetime
from starlette.testclient import TestClient
import server as s

CAL = {"X-STS-Key": "c"*43}
ATLAS = {"X-STS-Key": "a"*43}
DOC = {"document": {"fields": {
    "date": {"timestampValue": "2026-03-28T23:00:00Z"},
    "created_time": {"timestampValue": "2026-03-28T23:00:00Z"},
    "teamdom": {"stringValue": "A"}, "teamext": {"stringValue": "B"},
    "league_value": {"stringValue": "L"}, "member": {"stringValue": "private"}}}}


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(self):
        self.enterClassContext(patch.dict(os.environ, STS_CALENDAR="c"*43, STS_ATLAS="a"*43))
        self.fetch = self.enterClassContext(patch.object(s, "fetch", AsyncMock(return_value=[DOC, DOC])))
        self.client = self.enterClassContext(TestClient(s.application(), base_url="http://" + s.host))

    def setUp(self):
        self.fetch.reset_mock()
        self.fetch.return_value = [DOC, DOC]

    def test_denied(self):
        for path, headers in [("events", {}), ("events", ATLAS), ("news", CAL),
                              ("events", {**CAL, "Origin": "https://example.org"})]:
            self.assertEqual(self.client.get("/v1/"+path, headers=headers).status_code, 403)
        self.fetch.assert_not_called()

    def test_filter(self):
        r = self.client.get("/v1/news", headers=ATLAS)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("private", r.text)
        self.assertNotIn("member", str(self.fetch.call_args))

    def test_duplicates(self):
        data = self.client.get("/v1/duplicates", headers=CAL).json()
        self.assertEqual(data["candidates"][0]["count"], 2)

    def test_window(self):
        q = s.query("events", datetime(2026, 3, 29, 12, tzinfo=s.PARIS))
        self.assertIn("2026-03-29T00:00:00+01:00", str(q))
        self.assertIn("2026-04-05T00:00:00+02:00", str(q))

    def test_incomplete(self):
        for rows in [[], [DOC]*301, [{"error": {}}]]:
            self.fetch.return_value = rows
            self.assertEqual(self.client.get("/v1/events", headers=CAL).status_code, 503)

    def test_mcp(self):
        def rpc(method, params, headers):
            return self.client.post("/mcp", headers={**headers, "Accept": "application/json, text/event-stream"},
                json={"jsonrpc":"2.0", "id":1, "method":method, "params":params}).json()["result"]
        names = {t["name"] for t in rpc("tools/list", {}, CAL)["tools"]}
        self.assertEqual(names, {"get_events","check_duplicates","get_news"})
        params = {"name":"get_events","arguments":{}}
        self.assertFalse(rpc("tools/call", params, CAL)["isError"])
        self.assertTrue(rpc("tools/call", params, ATLAS)["isError"])

    def test_no_write(self):
        self.assertEqual(self.client.post("/v1/events", headers=CAL).status_code, 405)
        self.fetch.assert_not_called()
