"""Offline tests; all serial ports are replaced, no attached board needed."""
from collections import deque
from queue import Empty, Queue
from types import SimpleNamespace
from unittest import TestCase, mock
import time

from web.board import Board, _discover


def diag(ms=97, busy=0, pending=0, demo=0, page=0, btn=0, status="none", tag="v1.0"):
    return (f"PW RUN ms={ms} OLED=3C pad=17/1 B1={btn} page={page} live=2 fail=0 "
            f"pending={pending} demo={demo} busy={busy} status={status} release={tag}")


class FakeLink:
    def __init__(self):
        self.lines = Queue()
        self.closed = False
        self.page = self.pending = self.demo = self.busy = 0
        self.skip_page = False
        self.commands = []
        self.script = deque()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def reset_input_buffer(self):
        pass

    @property
    def in_waiting(self):
        return self.lines.qsize()

    def read(self, n):
        try:
            return self.lines.get(timeout=0.02)
        except Empty:
            return b""

    def write(self, payload):
        for command in payload.decode().splitlines():
            self.commands.append(command)
            if command == "PW DIAG":
                line = self.script.popleft() if self.script else diag(
                    page=self.page, pending=self.pending, demo=self.demo, busy=self.busy)
                raw = (line + "\r\n").encode()
                self.lines.put(raw[:31])
                self.lines.put(raw[31:])
            elif command == "PW HOME":
                self.demo = self.page = 0
            elif command == "PW PAGE" and not self.skip_page:
                self.page = (self.page + 1) % 4
            elif command == "PW DEMO":
                self.demo = 1
            elif command == "PW KEY":
                if self.pending:
                    self.pending &= self.pending - 1
                else:
                    self.busy = 1
                    self.lines.put(b"PW AT\r\n")
        return len(payload)


def wait_until(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("timeout")


class TestBoard(TestCase):
    def test_discovery_never_selects_unknown_or_ambiguous(self):
        def port(name, vid=0x0483):
            return SimpleNamespace(device=name, vid=vid, pid=0x374B)
        with mock.patch("web.board.list_ports.comports") as ports:
            ports.return_value = [port("/dev/cu.a", 0x2C7C)]
            self.assertRaises(ValueError, _discover)
            ports.return_value += [port("/dev/tty.usbmodem1"), port("/dev/cu.usbmodem1")]
            self.assertEqual(_discover(), "/dev/cu.usbmodem1")
            ports.return_value += [port("/dev/cu.usbmodem2")]
            self.assertRaises(ValueError, _discover)

    def test_diagnostics_are_not_job_success(self):
        b = Board()
        for invalid in (diag()[:-12],diag().replace('17/1','4096/1'),diag(status="unknown"),"AT"):
            b._feed(invalid)
        self.assertFalse(b.snapshot()['connected'])
        b._feed(diag(tag="",status=""))
        s = b.snapshot()
        self.assertTrue(s["connected"])
        self.assertEqual(s["jobs"]["github"], {"ok": None,"at": None,"error": ""})
        self.assertEqual((s['pad'],s['padReady'],s['oled']),(17,True,True))
        b._feed(diag(ms=122))
        b._feed("PW DEMO history v2.34.1 -> v2.34.2 (offline sample)")
        self.assertTrue(b.snapshot()['demo'])
        b._feed(diag(ms=128))
        self.assertFalse(any(e["job"] == "requests" for e in b.snapshot()["events"]))
        b._feed("PW REQUESTS OK v1.0")
        b._feed("PW GITHUB FAIL NO LTE")
        s = b.snapshot()
        self.assertEqual(s["jobs"]["github"]["error"], "NO LTE")
        self.assertEqual(s["events"][1]["value"],"v1.0")
        self.assertTrue(s["jobs"]["requests"]["ok"])
        s["jobs"]["requests"]["ok"] = False
        s["events"][0]["ok"] = True
        self.assertTrue(b.snapshot()["jobs"]["requests"]["ok"])
        self.assertFalse(b.snapshot()["events"][0]["ok"])
        b._feed(diag(ms=10))
        self.assertIsNone(b.snapshot()["jobs"]["requests"]["ok"])
        for _ in range(110):
            b._feed("PW GITHUB OK none")
        self.assertEqual(len(b.snapshot()["events"]),100)

    def online(self):
        link = FakeLink()
        b = Board(port="/fake-only")
        patcher = mock.patch("web.board.serial.Serial",return_value=link)
        opened = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(b.close)
        b.start()
        wait_until(lambda:b.snapshot()["connected"])
        self.assertTrue(opened.call_args.kwargs['exclusive'])
        return b,link

    def test_actions_and_shutdown(self):
        b, link = self.online()
        b.action("demo")
        self.assertTrue(b.snapshot()["demo"])
        self.assertRaises(ValueError,b.action,"github")
        b.action("home")
        self.assertFalse(b.snapshot()["demo"])
        b.action("requests")
        self.assertEqual(link.commands[-5:],["PW PAGE","PW PAGE","PW DIAG","PW KEY","PW HOME"])
        self.assertTrue(b.snapshot()["busy"])
        self.assertRaises(ValueError,b.action,"github")
        b.close()
        self.assertFalse(b.snapshot()["connected"])
        self.assertTrue(link.closed)
        self.assertRaises(ValueError,b.action,"home")

    def test_pending_changed_before_query(self):
        b, link = self.online()
        link.script.extend([diag(),diag(pending=1)])
        self.assertRaises(ValueError,b.action,"github")
        self.assertNotIn("PW KEY",link.commands)

    def test_ack_only_when_requested(self):
        b,link = self.online()
        self.assertRaises(ValueError,b.action,"ack")
        link.pending = 3
        self.assertRaises(ValueError,b.action,"github")
        self.assertNotIn("PW KEY",link.commands)
        b.action("ack")
        self.assertEqual(b.snapshot()["pending"],2)
        b.action("ack")
        self.assertEqual(b.snapshot()["pending"],0)

    def test_stale_and_wrong_page_and_cooldown(self):
        b,link = self.online()
        self.assertRaises(ValueError,b.action,"PW DEMO\nPW KEY")
        link.skip_page = True
        self.assertRaises(ValueError,b.action,"requests")
        b._feed("PW GITHUB OK none")
        self.assertRaises(ValueError,b.action,"github")
        b._seen -= 18
        self.assertFalse(b.snapshot()["connected"])
        self.assertRaises(ValueError,b.action,"demo")
        self.assertNotIn("PW KEY",link.commands)
        self.assertNotIn("PW DEMO",link.commands)

    def test_disconnected_then_recovers(self):
        link = FakeLink()
        b = Board(port="/fake-only")
        with mock.patch("web.board.serial.Serial",side_effect=[OSError(),link]):
            try:
                b.start()
                wait_until(lambda:b.snapshot()["connected"])
                b.action("github")
                self.assertIn("PW KEY",link.commands)
            finally:
                b.close()
