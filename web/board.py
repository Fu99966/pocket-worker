"""Pocket Worker USB bridge. Only the reader handles inbound diagnostic lines.

The existing firmware multiplexes several actions on one key. Never send it
from an unverified page or while there's a risk of marking an alert read.
"""
from __future__ import annotations

import copy
import re
import threading
import time
from collections import deque

import serial
from serial.tools import list_ports

_RUN = re.compile(
    r"PW RUN ms=(\d{1,10}) OLED=(3C|NA) pad=(\d{1,4})/([01]) B1=([01]) "
    r"page=([0-3]) live=(\d{1,10}) fail=(\d{1,10}) pending=([0-3]) "
    r"demo=([01]) busy=([01]) status=(none|minor|major|critical|maintenance|) "
    r"release=([ -~]{0,23})"
)
_RESULT = re.compile(r"PW (GITHUB|REQUESTS) (OK|FAIL) ([ -~]{1,23})")
_OLED_MODELS = ("CODEX", "OLLAMA", "CUSTOM", "LOCAL")
_OLED_PHASES = ("READY", "THINK", "SPEAK", "ANSWER", "ERROR", "OFFLINE", "OFF")
_OLED_INTERVAL = 1.5
_JOBS = ("github", "requests")
_COMMANDS = (*_JOBS, "demo", "home", "ack")
_FRESH = 12.0  # PW RUN normally arrives once every five seconds.


_WX_STATE = re.compile(
    r"PW WX STATE (OFF|READY|SENDING|WAIT|ON) "
    r"(NONE|ACCEPTED|NETWORK|HTTP|REJECTED|INVALID|UNKNOWN) ([0-9]{1,10})"
)
_WX_ACK = re.compile(r"PW WX ACK (SET|TEST|ON|OFF|CLEAR) (OK|ERR)")
_WX_COMMANDS = {
    "set": ("SET", ("off",)),
    "test": ("TEST", ("ready", "wait")),
    "enable": ("ON", ("wait",)),
    "disable": ("OFF", ("on",)),
    "clear": ("CLEAR", ("off", "ready", "wait", "on")),
}


def valid_wechat(action, token=None):
    if not isinstance(action, str) or action not in _WX_COMMANDS:
        return False
    if action == "set":
        return isinstance(token, str) and re.fullmatch(r"[a-zA-Z0-9_-]{16,48}", token) is not None
    return token is None


def _unsupported():
    return dict(state="unsupported", result="none", code=0)


class WechatError(ValueError):
    """Only constant, non-secret status messages may be shown to the user."""


def _jobs():
    return {job: {"at": None, "ok": None, "error": ""} for job in _JOBS}


def _discover():
    devices = {p.device.replace("/dev/tty.", "/dev/cu.") for p in list_ports.comports()
               if (p.vid, p.pid) == (0x0483, 0x374B)}
    if len(devices) != 1:
        raise ValueError("请连接白板 ST-LINK" if not devices else "检测到多块白板，请指定串口")
    return devices.pop()


class Board:
    def __init__(self, port=None):
        self.port = port
        self._state = dict(connected=False, issue="等待设备", lastSeen=0, ms=0,
                           oled=False, pad=0, padReady=False, padCapture=False, page=0, live=0,
                           fail=0, pending=0, demo=False, busy=False, status="",
                           release="", jobs=_jobs(), wechat=_unsupported())
        self._events = deque(maxlen=100)
        self._condition = threading.Condition()
        self._sending = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._device = None
        self._diag = self._starts = 0
        self._seen = 0.0
        self._reset_oled()
        self._pressed = False
        self._voice = deque(maxlen=24)
        self._room_cap = False
        self._room_ack = self._room_tap = 0.0
        self._voice_cap = False
        self._voice_epoch = 0
        self._last = {}
        self._wx_diag = self._wx_epoch = 0
        self._wx_expected = False
        self._wx_waiting = self._wx_reply = None

    def start(self):
        with self._condition:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._listen, name="pw-reader", daemon=True)
            self._thread.start()

    def close(self):
        self._stop.set()
        with self._condition:
            self._offline("串口服务已停止")
        if self._thread:
            self._thread.join(timeout=2)

    def snapshot(self):
        with self._condition:
            data = copy.deepcopy(self._state)
            data["events"] = [dict(e) for e in self._events]
            if data["connected"] and time.monotonic() - self._seen > _FRESH:
                data.update(connected=False, issue="设备数据已超时", busy=False, wechat=_unsupported())
            data["oledChat"] = dict(synced=False, model="LOCAL", phase="OFFLINE")
            if (data["connected"] and data["oled"] and self._device and self._oled_ack is not None
                    and 0 <= time.monotonic() - self._oled_ack < 3 * _OLED_INTERVAL):
                model, phase = self._oled_frame
                data["oledChat"] = dict(synced=True, model=model, phase=phase)
            return data

    def _reset_oled(self):
        self._oled_diag = 0
        self._oled_frame = self._oled_ack = None
        self._oled_sent = 0.0
        self._oled_pending = deque(maxlen=20)

    def oled_update(self, model, phase):
        """Publish enums only, after the last CAP of a complete diagnostic frame."""
        if (type(model) is not str or model not in _OLED_MODELS
                or type(phase) is not str or phase not in _OLED_PHASES):
            raise ValueError("屏幕状态无效")
        with self._condition:
            now = time.monotonic()
            if (not self._state["connected"] or not self._state["oled"] or not self._device
                    or self._stop.is_set() or now - self._seen > _FRESH):
                if self._oled_diag:
                    self._reset_oled()
                return
            if (not self._oled_diag or self._oled_diag != self._diag
                    or self._sending.locked() or self._wx_expected or self._wx_waiting):
                return
            frame = model, phase
            if frame == self._oled_frame and now - self._oled_sent < _OLED_INTERVAL:
                return
            if frame != self._oled_frame:
                self._oled_ack = None
            self._oled_frame, self._oled_sent = frame, now
            # OK has no sequence number. Match replies in serial order and expire losses.
            while self._oled_pending and now - self._oled_pending[0][1] >= _OLED_INTERVAL:
                self._oled_pending.popleft()
            self._oled_pending.append((frame, now))
            try:
                self._write(self._device, f"PW OLED {model} {phase}\n".encode("ascii"))
            except ValueError:
                self._reset_oled()  # Wait for fresh capabilities before retrying.

    def _record(self, job, value, ok=None):
        self._events.appendleft(dict(at=time.time(), job=job, value=value, ok=ok))

    def _reset_wechat(self):
        self._state["wechat"] = _unsupported()
        self._wx_diag = 0
        self._wx_epoch += 1
        self._wx_expected = False
        self._wx_waiting = self._wx_reply = None

    def _voice_reset(self):
        self._state["padCapture"] = False
        self._room_cap = False
        self._room_ack = self._room_tap = 0.0
        self._voice_cap = False
        self._voice_epoch += 1
        self._voice.clear()

    def room_update(self, counts):
        """A side channel for aggregate counts. It can never press a key."""
        message = 'OFF'
        if counts is not None:
            if (not isinstance(counts, tuple) or len(counts) != 7
                    or not all(type(v) is int and v >= 0 for v in counts)):
                raise ValueError("房间计数无效")
            message = ' '.join(str(min(v, 999)) for v in counts)
        with self._condition:
            now = time.monotonic()
            if (not self._room_cap or not self._state["connected"] or not self._device
                    or self._stop.is_set() or now - self._seen > _FRESH):
                return False, False
            tap = self._room_tap > 0 and now - self._room_tap < 4
            self._room_tap = 0.0
            if counts is None:
                self._room_ack = 0.0
            self._write(self._device, ('PW ROOM ' + message + '\n').encode('ascii'))
            return (self._room_ack > 0 and now - self._room_ack < 6), tap

    def voice_session(self):
        with self._condition:
            if (self._voice_cap and self._device and self._state["connected"]
                    and not self._stop.is_set() and time.monotonic()-self._seen <= _FRESH):
                return self._voice_epoch
            return None

    def voice_send(self, epoch, cmd):
        # Only the local worker can write this protocol. Never expose it via HTTP.
        if not re.fullmatch(r"(?:(?:ARM|DONE) [a-f0-9]{8}|MODE (?:NOTE|ROOM)|OK|FAIL)", cmd):
            raise ValueError("语音指令无效")
        with self._condition:
            if epoch is None or epoch != self.voice_session():
                raise ValueError("白板已断开")
            self._write(self._device, ("PW VOICE " + cmd + "\n").encode("ascii"))

    def voice_next(self, epoch, timeout):
        with self._condition:
            self._condition.wait_for(lambda: self._voice or self._voice_epoch != epoch, timeout)
            if epoch == self._voice_epoch and self._voice:
                return self._voice.popleft()

    def _offline(self, issue):
        self._reset_oled()
        self._voice_reset()
        self._reset_wechat()
        if self._state["connected"]:
            self._record("device", "白板连接已断开", False)
        self._state.update(connected=False, busy=False, issue=issue)
        self._device = None
        self._condition.notify_all()

    def _listen(self):
        while not self._stop.is_set():
            issue = "白板连接已断开"
            try:
                with serial.Serial(self.port or _discover(), 115200, timeout=0.15,
                                   write_timeout=0.4, exclusive=True) as link:
                    link.reset_input_buffer()
                    opened = time.monotonic()
                    with self._condition:
                        if self._stop.is_set():
                            return
                        self._device = link
                        self._state["issue"] = "正在读取白板状态"
                        link.write(b"PW DIAG\n")
                    packet = bytearray()
                    while not self._stop.is_set():
                        packet.extend(link.read(min(1024, link.in_waiting or 1)))
                        while b"\n" in packet:
                            row, _, packet = packet.partition(b"\n")
                            if row.startswith(b"PW ") and len(row) < 256 and row.isascii():
                                self._feed(row.rstrip(b"\r").decode("ascii"))
                        if len(packet) >= 256:
                            packet.clear()
                        if time.monotonic() - max(opened, self._seen) > _FRESH:
                            issue = "未收到口袋打工人数据"
                            break
            except (OSError, serial.SerialException):
                issue = "白板未连接或串口正忙"
            except ValueError:
                issue = "请检查白板串口选择" if self.port else "请连接一块 ST-LINK 白板"
            finally:
                with self._condition:
                    self._offline("串口服务已停止" if self._stop.is_set() else issue)
            self._stop.wait(0.85)

    def _feed(self, line):
        with self._condition:
            s = self._state
            # The only trusted WX telemetry is the bounded, typed line
            # immediately following a valid RUN. Never keep a raw WX line.
            expected, self._wx_expected = self._wx_expected, False
            if line == "PW OLED CAP" and s["connected"] and s["oled"]:
                self._oled_diag = self._diag
            elif line == "PW OLED OK" and self._oled_pending:
                frame, sent = self._oled_pending.popleft()
                now = time.monotonic()
                if frame == self._oled_frame and 0 <= now - sent < _OLED_INTERVAL:
                    self._oled_ack = now
            elif line == "PW ROOM CAP" and s["connected"]:
                self._room_cap = True
            elif line == "PW ROOM OK" and self._room_cap:
                self._room_ack = time.monotonic()
            elif line == "PW ROOM TAP" and self._room_cap:
                self._room_tap = time.monotonic()
            elif line == "PW VOICE CAP" and s["connected"]:
                self._voice_cap = True
            elif line == "PW PAD CAP" and s["connected"]:
                s["padCapture"] = True
            elif self._voice_cap and (event := re.fullmatch(
                    r"PW VOICE (READY|DOUBLE|LISTEN|FILE|CLEAN|ERROR) ([0-9a-f]{8})(?: ([A-Z_]{1,24}))?", line)):
                name, _, reason = event.groups()
                if name == 'DOUBLE' and not s['padCapture']:
                    return
                if reason and name != 'ERROR' and not (
                        name == 'LISTEN' and s['padCapture'] and reason in ('PAD_NOTE','PAD_ROOM')):
                    return
                self._voice.append((time.monotonic(), *event.groups()))
            elif line.startswith("PW BOOT "):
                self._reset_oled()
                self._voice_reset()
                self._reset_wechat()
                self._record("device", "白板已启动")
                self._last.clear()
                s.update(connected=False, issue="等待启动数据", jobs=_jobs(), busy=False)
            elif match := _RUN.fullmatch(line):
                ms, oled, pad, ready, b1, page, live, fail, pending, demo, busy, status, tag = match.groups()
                if int(pad) > 4095 or max(int(ms), int(live), int(fail)) > 0xFFFFFFFF:
                    return
                if oled == "NA":
                    self._reset_oled()
                if int(ms) < s["ms"] and s["ms"] < 0xFFFF0000:
                    self._reset_oled()
                    self._voice_reset()
                    self._last.clear()
                    s["jobs"] = _jobs()
                    self._reset_wechat()
                if not s["connected"]:
                    self._record("device", "白板已连接", True)
                elif s["demo"] != bool(int(demo)):
                    self._record("demo", "开始离线演示" if demo == "1" else "离线演示结束")
                if s["connected"] and s["pending"] & ~int(pending):
                    self._record("device", "已确认一条提醒", True)
                self._seen, self._pressed = time.monotonic(), b1 == "1"
                s.update(connected=True, issue="", lastSeen=time.time(), ms=int(ms),
                         oled=oled == "3C", pad=int(pad), padReady=ready == "1",
                         page=int(page), live=int(live), fail=int(fail),
                         pending=int(pending), demo=demo == "1", busy=busy == "1",
                         status=status, release=tag)
                self._diag += 1
                self._wx_expected = True
                s["wechat"] = _unsupported()
            elif match := _WX_STATE.fullmatch(line):
                if not expected or not s["connected"] or time.monotonic() - self._seen > _FRESH:
                    return
                state, result, code = match.groups()
                s["wechat"] = dict(state=state.lower(), result=result.lower(), code=int(code))
                self._wx_diag = self._diag
            elif match := _WX_ACK.fullmatch(line):
                if match[1] != self._wx_waiting:
                    return
                self._wx_reply = match[2]
            elif match := _RESULT.fullmatch(line):
                job, result, value = match.groups()
                job, ok = job.lower(), result == "OK"
                self._last[job] = time.monotonic()
                self._record(job, value, ok)
                s["jobs"][job] = dict(at=self._events[0]["at"], ok=ok, error="" if ok else value)
                # A complete RUN line, not a result line, carries the pending mask.
            elif line == "PW AT":
                s["busy"] = True
                self._starts += 1
            elif line == "PW SAVE FAILED":
                self._record("device", "存档失败，仅保留在内存", False)
            elif line.startswith("PW DEMO "):
                active = line != "PW DEMO EXIT"
                if active != s["demo"]:
                    self._record("demo", "开始离线演示" if active else "离线演示结束")
                s["demo"] = active
            else:
                return
            self._condition.notify_all()

    def _guard(self, name):
        s = self._state
        if (not s["connected"] or not self._device or self._stop.is_set()
                or time.monotonic() - self._seen > _FRESH):
            raise ValueError("设备已离线，请检查 USB 连接")
        if self._pressed:
            raise ValueError("请先松开白板按键")
        if s["busy"] or s["wechat"]["state"] == "sending":
            raise ValueError("设备正在检查，请稍后再试")
        if name == "home":
            return
        if s["demo"]:
            raise ValueError("请先结束离线演示")
        if name == "ack":
            if not s["pending"]:
                raise ValueError("当前没有未读提醒")
            return
        if s["pending"]:
            raise ValueError("请先确认未读提醒")
        if name in self._last:
            wait = (3600 if s["jobs"][name]["error"].startswith("HTTP ") else 15)
            if time.monotonic() - self._last[name] < wait:
                raise ValueError("该任务刚检查过，请稍后重试")

    def _write(self, link, payload):
        if link is not self._device:
            raise ValueError("设备连接已变更")
        try:
            if link.write(payload) != len(payload):
                raise ValueError("串口指令未完整发送")
        except (OSError, serial.SerialException) as exc:
            raise ValueError("串口暂不可用") from exc

    def _send(self, link, payload, started=False):
        before = self._starts if started else self._diag
        self._write(link, payload)

        def replied():
            return link is not self._device or (self._starts if started else self._diag) > before

        if not self._condition.wait_for(replied, timeout=1.25):
            raise ValueError("设备暂未开始检查，请稍后再试" if started else "未收到白板确认，请稍后再试")
        if link is not self._device or not self._state["connected"]:
            raise ValueError("设备已断开")

    def action(self, name):
        if name not in _COMMANDS:
            raise ValueError("不支持该操作")
        if not self._sending.acquire(blocking=False):
            raise ValueError("设备正在处理上一条操作")
        try:
            with self._condition:
                self._guard(name)
                link = self._device
                self._send(link, b"PW DIAG\n")
                self._guard(name)
                if name in _JOBS:
                    # Confirm the destination before pressing B1. A lost PAGE
                    # must never silently dispatch the other network job.
                    prefix = b"PW HOME\n" + (b"PW PAGE\nPW PAGE\n" if name == "requests" else b"")
                    self._send(link, prefix + b"PW DIAG\n")
                    self._guard(name)
                    if self._state["page"] != (2 if name == "requests" else 0):
                        raise ValueError("白板未切换到目标任务")
                    self._send(link, b"PW KEY\nPW HOME\n", started=True)
                elif name == "ack":
                    mask = self._state["pending"]
                    self._send(link, b"PW KEY\nPW DIAG\n")
                    if self._state["pending"] & (mask & -mask):
                        raise ValueError("提醒未确认，请重试")
                else:
                    self._send(link, b"PW DEMO\nPW DIAG\n" if name == "demo" else b"PW HOME\nPW DIAG\n")
                    if self._state["demo"] != (name == "demo"):
                        raise ValueError("白板尚未切换模式")
        finally:
            self._sending.release()

    def _guard_wechat(self, action):
        # "home" checks freshness, physical button and busy state. A WX
        # operation must never touch the real alert mask or simulate B1.
        self._guard("home")
        state = self._state["wechat"]["state"]
        if state == "unsupported":
            raise WechatError("未收到微信状态，请检查白板固件")
        if action == "test" and self._state["demo"]:
            raise WechatError("请先退出演示，再发送测试")
        if state not in _WX_COMMANDS[action][1]:
            raise WechatError("当前微信状态不允许该操作，请刷新后查看")

    def wechat(self, action, token=None):
        if not valid_wechat(action, token):
            raise WechatError("微信参数无效")
        if not self._sending.acquire(blocking=False):
            raise WechatError("设备正在处理上一条操作")
        try:
            with self._condition:
                self._guard_wechat(action)
                link, epoch = self._device, self._wx_epoch

                def interrupted():
                    return link is not self._device or epoch != self._wx_epoch

                # Require a new paired RUN/STATE before sending any sensitive
                # bytes, even if the previous snapshot looked ready.
                before = self._diag
                self._write(link, b"PW DIAG\n")
                if not self._condition.wait_for(
                    lambda: interrupted() or self._wx_diag > before, timeout=1.25
                ) or interrupted():
                    raise WechatError("微信状态暂不可用，请重新连接")
                self._guard_wechat(action)
                verb = _WX_COMMANDS[action][0]
                before = self._diag
                self._wx_waiting, self._wx_reply = verb, None
                try:
                    command = f"PW WX {verb}" + (" " + token if action == "set" else "")
                    self._write(link, (command + "\n").encode("ascii"))
                    # Only a matching ACK and updated state confirm acceptance.
                    # A TEST may now be SENDING. Its network result comes later.
                    if not self._condition.wait_for(
                        lambda: interrupted() or self._wx_reply is not None, timeout=1.75
                    ) or interrupted() or self._wx_diag <= before:
                        raise WechatError("未收到完整确认，请先检查状态，避免重复操作")
                    if self._wx_reply != "OK":
                        raise WechatError("白板拒绝了此次操作，请检查设备状态")
                finally:
                    self._wx_waiting = self._wx_reply = None
        except WechatError:
            raise
        except (ValueError, OSError, serial.SerialException):
            raise WechatError("设备不可用、正在忙或已断开，请检查状态") from None
        finally:
            self._sending.release()
