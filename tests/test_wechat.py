"""No external endpoints. Fake board responses, synthetic credentials, localhost only."""
import http.client
import json
import threading
import unittest
from unittest.mock import Mock, patch

from web.board import Board, WechatError
from web.server import App, Http, Handler

SAMPLE = "abcXYZ_0-" * 4


class WXLink:
    """Synchronously simulate the three serial lines emitted for each WX command."""
    def __init__(self, board):
        self.board = board
        self.commands = []
        self.state = "OFF"
        self.busy = self.demo = 0
        self.mask = 0
        self.clock = 101
        self.error = False
        self.ack = None

    def diag(self, result="NONE", code=0, *, paired=True):
        self.clock += 1
        self.board._feed(
            f"PW RUN ms={self.clock} OLED=3C pad=0/1 B1=0 page=0 live=2 fail=1 "
            f"pending={self.mask} demo={self.demo} busy={self.busy} status=none release=v1.2"
        )
        if paired:
            self.board._feed(f"PW WX STATE {self.state} {result} {code}")

    def write(self, data):
        if len(data) > 64 or data.count(b"\n") != 1:
            raise AssertionError("invalid command frame")
        if data == b"PW DIAG\n":
            self.diag()
        else:
            verb = data.split()[2].decode()
            self.commands.append(verb)
            if not self.error:
                self.state = {"SET": "READY", "TEST": "SENDING", "ON": "ON",
                              "OFF": "READY", "CLEAR": "OFF"}[verb]
            self.diag()
            self.board._feed(f"PW WX ACK {self.ack or verb} {'ERR' if self.error else 'OK'}")
        return len(data)


class TestWechatBridge(unittest.TestCase):
    def setUp(self):
        self.b = Board()
        self.link = self.b._device = WXLink(self.b)
        self.link.diag()

    def test_lifecycle_pending_untouched(self):
        self.link.mask = 3
        self.link.diag()
        self.b.wechat("set", SAMPLE)
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "ready")
        self.assertRaises(WechatError, self.b.wechat, "enable")
        self.b.wechat("test")
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "sending")
        self.assertRaises(WechatError, self.b.wechat, "clear")
        self.link.state = "WAIT"
        self.link.diag("ACCEPTED", 200)
        self.assertEqual(self.b.snapshot()["wechat"],
                         {"state": "wait", "result": "accepted", "code": 200})
        self.b.wechat("enable")
        self.b.wechat("disable")
        self.b.wechat("clear")
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "off")
        self.assertEqual(self.link.commands, ["SET", "TEST", "ON", "OFF", "CLEAR"])
        self.assertEqual(self.b.snapshot()["pending"], 3)
        self.assertNotIn(SAMPLE, repr(self.b.snapshot()))

    def test_input_and_transition_guards(self):
        for value in ("x" * 15, "x" * 49, " " + SAMPLE, SAMPLE + "\n", "中文" * 10, None, 99):
            self.assertRaises(WechatError, self.b.wechat, "set", value)
        for action in ("test", "enable", "disable", "demo", "PW KEY", None):
            self.assertRaises(WechatError, self.b.wechat, action)
        self.assertRaises(WechatError, self.b.wechat, "clear", SAMPLE)
        self.link.state = "READY"
        self.link.demo = 1
        self.link.diag()
        self.assertRaises(WechatError, self.b.wechat, "test")
        self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.link.demo, self.link.busy = 0, 1
        self.link.diag()
        self.assertRaises(WechatError, self.b.wechat, "clear")
        self.assertEqual(self.link.commands, [])

    def test_stale_legacy_or_reboot(self):
        self.link.diag(paired=False)
        self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.b._feed("PW WX STATE OFF NONE -10")
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "unsupported")
        self.link.diag()
        self.b._seen -= 20
        self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "unsupported")
        self.link.diag()
        self.b._feed("PW BOOT PocketWorker")
        self.b._feed("PW WX STATE WAIT ACCEPTED 200")
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "unsupported")
        self.assertRaises(WechatError, self.b.wechat, "enable")
        self.link.diag()
        self.b.close()
        self.assertEqual(self.b.snapshot()["wechat"]["state"], "unsupported")
        self.assertEqual(self.link.commands, [])

    def test_state_change_during_preflight(self):
        self.link.state = "WAIT"
        self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.link.busy = 1
        self.assertRaises(WechatError, self.b.wechat, "enable")
        self.assertEqual(self.link.commands, [])

    def test_no_resend_on_err_or_wrong_ack(self):
        self.link.error = True
        self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.link.error = False
        self.link.ack = "ON"
        # Immediate waits in the synchronous fake. A mismatched ACK is ignored.
        with patch.object(self.b._condition, "wait_for", side_effect=lambda fn, timeout: fn()):
            self.assertRaises(WechatError, self.b.wechat, "set", SAMPLE)
        self.assertEqual(self.link.commands, ["SET", "SET"])
        self.b._feed(f"PW WX SET {SAMPLE}")
        self.b._feed(f"PW WX ACK SET ERR {SAMPLE}")
        self.assertNotIn(SAMPLE, repr(self.b.snapshot()))

    def test_simulated_wire_error_does_not_echo_token(self):
        def write(data):
            if data == b"PW DIAG\n":
                self.link.diag()
                return len(data)
            raise OSError(data.decode())
        with patch.object(self.link, "write", side_effect=write):
            with self.assertRaises(WechatError) as ctx:
                self.b.wechat("set", SAMPLE)
            self.assertNotIn(SAMPLE, str(ctx.exception))
        self.assertNotIn(SAMPLE, repr(self.b.snapshot()))


class LocalTestHandler(Handler):
    def setup(self):
        super().setup()
        if self.server.phone:
            self.local = False


class TestWechatHTTP(unittest.TestCase):
    def setUp(self):
        self.b = Mock(spec=Board)
        self.b.snapshot.side_effect = lambda: {
            'connected': True, 'wechat': {'state': 'off', 'result': 'none', 'code': 0}}
        self.server = Http(("127.0.0.1", 0), LocalTestHandler)
        self.server.phone = False
        self.server.app = App(self.b, "", self.server.server_port)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1.0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, payload=None, **headers):
        port = self.server.server_port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            h = {"Origin": f"http://127.0.0.1:{port}", "X-PW": "1",
                 "Content-Type": "application/json",
                 "Cookie": "pw_console=" + self.server.app.token}
            h.update(headers)
            if payload is None:
                conn.request("GET", "/api/state", headers=h)
            else:
                conn.request("POST", "/api/wechat", json.dumps(payload).encode(), h)
            resp = conn.getresponse()
            raw = resp.read()
            self.assertNotIn(SAMPLE.encode(), raw)
            return resp.status, json.loads(raw)
        finally:
            conn.close()

    def test_local_only_even_for_paired_phone(self):
        self.assertIn("wechat", self.call()[1])
        body = {"action": "set", "token": SAMPLE}
        self.assertEqual(self.call(body, Origin="https://example.invalid")[0], 403)
        self.assertEqual(self.call(body, **{"X-PW": "0"})[0], 403)
        self.server.phone = True
        status, state = self.call()
        self.assertEqual(status, 200)
        self.assertNotIn("wechat", state)
        self.assertEqual(self.call(body)[0], 403)
        self.b.wechat.assert_not_called()

    def test_invalid_schema_and_no_echo(self):
        for data in ({"action": "set"}, {"action": "set", "token": "x" * 49},
                     {"action": "enable", "token": None}, {"action": "clear", "token": SAMPLE},
                     {"action": "test", "target": "other"}, {"action": ["test"]},
                     {"action": "disable", "more": 1}, {"action": "set", "token": SAMPLE+"\n"}):
            self.assertEqual(self.call(data)[0], 400)
        self.b.wechat.assert_not_called()
        self.assertEqual(self.call({"action": "set", "token": SAMPLE}), (200, {"ok": True}))
        self.b.wechat.assert_called_once_with("set", SAMPLE)
        for action in ("test", "enable", "disable", "clear"):
            self.assertEqual(self.call({"action": action})[0], 200)
        self.b.wechat.side_effect = ValueError(SAMPLE)
        self.assertEqual(self.call({"action": "set", "token": SAMPLE})[0], 409)
        self.b.wechat.side_effect = WechatError("白板拒绝了此次操作")
        self.assertEqual(self.call({"action": "test"})[0], 409)


if __name__ == "__main__":
    unittest.main()
