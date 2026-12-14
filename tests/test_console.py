"""HTTP contract tests against a loopback-only console with a simulated board."""
import http.client
import json
import threading
import unittest
from unittest.mock import Mock

from web.server import App, Handler, Http


class LoopbackHandler(Handler):
    def setup(self):
        super().setup()
        # Exercise the LAN permission branch without exposing a LAN socket.
        if self.server.as_phone:
            self.local = False


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.board = Mock(spec=["snapshot", "action"])
        self.board.snapshot.side_effect = lambda: {"connected": True, "status": "none"}
        server = Http(("127.0.0.1", 0), LoopbackHandler)
        self.server = server
        self.host = f"127.0.0.1:{server.server_port}"
        self.app = server.app = App(self.board, "192.168.1.10", server.server_port)
        server.as_phone = False
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1.0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def request(self, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            h = {"Host": self.host}
            if body is not None:
                h.update({"X-PW": "1", "Origin": "http://" + self.host,
                          "Content-Type": "application/json"})
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode("utf-8")
            h.update(headers)
            conn.request("GET" if body is None else "POST", path, body,
                         {k: v for k, v in h.items() if v is not None})
            r = conn.getresponse()
            data = r.read()
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            if r.headers.get_content_type() == "application/json":
                data = json.loads(data)
            return r.status, data, r.headers
        finally:
            conn.close()

    def test_host_and_cross_origin_controls(self):
        status, state, _ = self.request("/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(state["local"])
        local = f"localhost:{self.server.server_port}"
        self.assertEqual(self.request("/api/state", Host=local)[0], 200)
        self.assertEqual(self.request("/api/state", Host="unexpected.test")[0], 403)
        for headers in (
            {"Host": "unexpected.test", "Origin": "http://unexpected.test"},
            {"Origin": "https://different.test"},
            {"Origin": None}, {"X-PW": None}, {"X-PW": "0"},
            {"Content-Type": "text/plain"},
        ):
            with self.subTest(headers=headers):
                response = self.request("/api/action", {"name": "demo"}, **headers)
                self.assertEqual(response[0], 403)
        self.board.action.assert_not_called()

    def test_pair_pin_and_permissions(self):
        code, pair, _ = self.request("/api/pairing")
        self.assertEqual(code, 200)
        self.assertRegex(pair["pin"], r"^[0-9]{6}$")
        self.assertTrue(0 < pair["ttl"] <= 300)
        self.assertEqual(pair["url"], f"http://{self.app.addr}:{self.app.port}/")
        code, image, headers = self.request("/api/qr")
        self.assertEqual(code, 200)
        self.assertEqual(headers.get_content_type(), "image/png")
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.server.as_phone = True
        self.assertEqual(self.request("/health")[0], 200)
        self.assertEqual(self.request("/api/state")[0], 401)
        self.assertEqual(self.request("/api/state", Cookie="pw_console=invalid")[0], 401)
        self.assertEqual(self.request("/api/action", {"name": "github"})[0], 401)
        self.board.action.assert_not_called()
        pin = {"code": pair["pin"]}
        self.assertEqual(self.request("/api/pair", pin, Origin="null")[0], 403)
        code, result, headers = self.request("/api/pair", pin)
        self.assertEqual((code, result), (200, {"ok": True}))
        raw = headers.get("Set-Cookie")
        self.assertIn("HttpOnly", raw)
        self.assertIn("SameSite=Strict", raw)
        cookie = raw.split(";", 1)[0]
        self.assertEqual(self.request("/api/pair", pin)[0], 403)
        code, state, _ = self.request("/api/state", Cookie=cookie)
        self.assertEqual(code, 200)
        self.assertFalse(state["local"])
        self.assertEqual(state["status"], "none")
        for path in ("/api/pairing", "/api/qr"):
            self.assertIn(self.request(path, Cookie=cookie)[0], (403, 404))
        code, _, _ = self.request("/api/action", {"name": "github"}, Cookie=cookie)
        self.assertEqual(code, 200)
        self.board.action.assert_called_once_with("github")

    def test_expiry_and_qr_one_use(self):
        _, secret, _ = self.app.pairing()
        self.server.as_phone = True
        self.app.expiry = 0
        self.assertEqual(self.request("/api/pair", {"code": secret})[0], 403)
        _, fresh, _ = self.app.pairing()
        self.assertNotEqual(fresh, secret)
        self.assertEqual(self.request("/api/pair", {"code": fresh})[0], 200)
        self.assertEqual(self.request("/api/pair", {"code": fresh})[0], 403)

    def test_bad_pair_codes_are_throttled(self):
        pin, _, _ = self.app.pairing()
        self.server.as_phone = True
        self.assertEqual(self.request("/api/pair", {"code": 123456})[0], 400)
        for _ in range(6):
            self.assertEqual(self.request("/api/pair", {"code": "invalid"})[0], 403)
        self.assertEqual(self.request("/api/pair", {"code": pin})[0], 429)
        self.assertEqual(self.request("/api/state")[0], 401)

    def test_action_whitelist_and_conflict(self):
        for data in (b"{}", b"{?", b"[]", b" " * 201, {"name": "PW DEMO"},
                     {"name": "demo\nPW KEY"}, {"name": ["ack"]}):
            with self.subTest(data=data):
                self.assertEqual(self.request("/api/action", data)[0], 400)
        self.assertEqual(self.request("/api/action")[0], 404)
        self.assertEqual(self.request("/api/other", {"name": "demo"})[0], 404)
        self.board.action.assert_not_called()
        for name in ("github", "requests", "ack", "demo", "home"):
            code, result, _ = self.request("/api/action", {"name": name})
            self.assertEqual((code, result), (200, {"ok": True}))
            self.board.action.assert_called_with(name)
        self.board.action.side_effect = ValueError("设备正在检查，请稍后再试")
        code, result, _ = self.request("/api/action", {"name": "requests"})
        self.assertEqual(code, 409)
        self.assertEqual(result["error"], "设备正在检查，请稍后再试")

    def test_local_only(self):
        self.app.addr = ""
        _, pair, _ = self.request("/api/pairing")
        self.assertEqual(pair["url"], "")
        self.assertEqual(pair["pin"], "")
        self.assertEqual(self.request("/api/qr")[0], 404)
        self.assertEqual(self.request("/board.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
