"""Read a completed EC200U utterance on USB AT interface 2.

The white board owns recording and cleanup.  Do not send configuration
commands, enumerate files or copy microphone data to the host filesystem.
"""
from contextlib import contextmanager
import ctypes as C
import os
from pathlib import Path
import re
import struct
import threading
import time


_LIB = (Path.home() / '.cache/elder-box-toolchain/data/packages/STMicroelectronics/'
        'tools/xpack-openocd/0.12.0-6/libexec/libusb-1.0.0.dylib')
_LOCK = threading.Lock()
_MAX_SIZE = 2 * 1024 * 1024


class VoiceIOError(RuntimeError):
    """Only fixed, non-sensitive diagnostics may leave the USB layer."""


def _load_libusb():
    """Prefer an explicit trusted path, otherwise try the kit and both Homebrew prefixes."""
    override = os.environ.get('PW_LIBUSB')
    if override and not Path(override).is_absolute():
        raise VoiceIOError('PW_LIBUSB 需要使用绝对路径')
    paths = (override,) if override else (
        str(_LIB),
        '/opt/homebrew/opt/libusb/lib/libusb-1.0.dylib',
        '/usr/local/opt/libusb/lib/libusb-1.0.dylib',
    )
    for path in paths:
        try:
            return C.CDLL(path)
        except OSError:
            continue
    raise VoiceIOError('无法加载 libusb，请检查安装或 PW_LIBUSB 配置')


def _remaining(end, maximum):
    ms = int((end - time.monotonic()) * 1000)
    if ms < 1:
        raise VoiceIOError('黑板读取超时')
    return min(ms, maximum)


def _check(rc):
    if rc < 0:
        raise VoiceIOError('无法使用黑板 USB AT 接口')
    return rc


def _endpoints(raw):
    selected, found, pos = False, [], 0
    while pos < len(raw):
        size = raw[pos]
        if size < 2 or pos + size > len(raw):
            return []
        row = raw[pos:pos + size]
        if row[1] == 4:
            selected = size >= 9 and row[2:4] == b'\x02\x00' and row[5] == 0xff
        elif selected and row[1] == 5 and size >= 7 and row[3] & 3 == 2:
            found.append(row[2])
        pos += size
    return sorted(found)


@contextmanager
def _session(end):
    """Only claim the known interface. Never detach drivers or reset the module."""
    if not _LOCK.acquire(blocking=False):
        raise VoiceIOError('黑板音频接口忙')
    try:
        p, i, b, w, u = C.c_void_p, C.c_int, C.c_ubyte, C.c_uint16, C.c_uint
        lib = _load_libusb()

        def api(name, result, *args):
            fn = getattr(lib, 'libusb_' + name)
            fn.argtypes, fn.restype = args, result
            return fn

        init = api('init', i, C.POINTER(p))
        open_device = api('open_device_with_vid_pid', p, p, w, w)
        configuration = api('get_configuration', i, p, C.POINTER(i))
        claim = api('claim_interface', i, p, i)
        release = api('release_interface', i, p, i)
        close = api('close', None, p)
        leave = api('exit', None, p)
        control = api('control_transfer', i, p, b, b, w, w, p, w, u)
        bulk = api('bulk_transfer', i, p, b, p, i, C.POINTER(i), u)
        ctx, dev, held = p(), None, False
        _check(init(C.byref(ctx)))
        try:
            dev = open_device(ctx, 0x2c7c, 0x0901)
            if not dev:
                raise VoiceIOError('未找到移远黑板，请检查 J401 数据线和电源')
            active, desc = i(), C.create_string_buffer(4096)
            _check(configuration(dev, C.byref(active)))
            size = _check(control(dev, 0x80, 6, 0x0200, 0, desc, len(desc), _remaining(end, 1200)))
            if active.value != 1 or _endpoints(desc.raw[:size]) != [0x02, 0x84]:
                raise VoiceIOError('黑板 USB 接口不匹配')
            _check(claim(dev, 2))
            held = True

            def send(command):
                payload, count = command + b'\r', i()
                _check(bulk(dev, 0x02, C.create_string_buffer(payload), len(payload),
                            C.byref(count), _remaining(end, 800)))
                if count.value != len(payload):
                    raise VoiceIOError('未能完整发送读取请求')

            def receive():
                buf, count = C.create_string_buffer(16384), i()
                rc = bulk(dev, 0x84, buf, len(buf), C.byref(count), _remaining(end, 200))
                if rc != -7:  # LIBUSB_ERROR_TIMEOUT can include a partial transfer.
                    _check(rc)
                return buf.raw[:count.value]

            yield _Reader(send, receive, end)
        finally:
            if held:
                release(dev, 2)
            if dev:
                close(dev)
            leave(ctx)
    except (OSError, AttributeError, C.ArgumentError):
        raise VoiceIOError('本机 USB 读取组件不可用') from None
    finally:
        _LOCK.release()


class _Reader:
    def __init__(self, send, receive, end):
        self.send, self.receive, self.end = send, receive, end
        self.pending = bytearray()

    def _more(self):
        _remaining(self.end, 200)
        self.pending.extend(self.receive())

    def line(self):
        while b'\n' not in self.pending and len(self.pending) <= 1024:
            self._more()
        cut = self.pending.find(b'\n')
        if not 0 <= cut <= 1024:
            raise VoiceIOError('黑板响应异常')
        result = bytes(self.pending[:cut]).strip(b'\r ')
        del self.pending[:cut + 1]
        return result

    def query(self, command, until=b'OK'):
        self.send(command)
        lines = []
        for _ in range(64):
            line = self.line()
            if line == until:
                return lines
            if line.startswith((b'ERROR', b'+CME ERROR', b'+CMS ERROR')) or line == b'OK':
                raise VoiceIOError('黑板未接受读取请求')
            if line and line != command:
                lines.append(line)
        raise VoiceIOError('黑板未完成读取请求')

    def download(self, path, size):
        self.query(b'AT+QFDWL="' + path + b'"', until=b'CONNECT')
        # Never search binary PCM for line terminators, OK or other AT tokens.
        while len(self.pending) < size:
            self._more()
        data = bytes(self.pending[:size])
        del self.pending[:size]
        tail = self.line()
        if not tail:
            tail = self.line()
        match = re.fullmatch(rb'\+QFDWL: *(\d{1,8}), *([0-9a-fA-F]{1,4})', tail)
        if not match or int(match[1]) != size or int(match[2], 16) != _xor16(data):
            raise VoiceIOError('黑板语音传输校验失败')
        # A blank CRLF may separate the informational response and final code.
        if (self.line() or self.line()) != b'OK':
            raise VoiceIOError('黑板未确认传输结束')
        return data


def _xor16(data):
    # Big-endian word XOR. The vendor test vector b'1234567890' gives 0x3938.
    value = 0
    for word, in struct.iter_unpack('>H', data + (b'\0' if len(data) % 2 else b'')):
        value ^= word
    return value


def _wave(raw):
    """Normalize PCM16; some recorders leave RIFF or final data lengths unset."""
    if raw[:4] != b'RIFF' or raw[8:12] != b'WAVE':
        raise VoiceIOError('未收到 WAV 录音')
    pos, rate = 12, None
    while pos + 8 <= len(raw):
        tag, size = struct.unpack_from('<4sI', raw, pos)
        pos += 8
        if tag == b'fmt ':
            if rate is not None or size < 16 or pos + size > len(raw):
                break
            codec, channels, rate, _, _, bits = struct.unpack_from('<HHIIHH', raw, pos)
            if codec != 1 or channels != 1 or bits != 16 or rate not in (8000, 16000):
                raise VoiceIOError('需要 8 或 16 kHz 单声道 PCM16 录音')
        elif tag == b'data' and rate is not None:
            if size in (0, 0xffffffff):
                size = len(raw) - pos
            if size < 2 or size % 2 or pos + size > len(raw):
                break
            header = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', size + 36, b'WAVE',
                                 b'fmt ', 16, 1, 1, rate, rate * 2, 2, 16, b'data', size)
            return header + raw[pos:pos + size]
        pos += size + size % 2
    raise VoiceIOError('黑板录音格式不完整')


def check_device() -> bool:
    """Read capability only. No recording and no changes to audio settings."""
    with _session(time.monotonic() + 3) as reader:
        reader.query(b'AT')
        lines = reader.query(b'AT+QAUDRD=?')
        for line in lines:
            if line.startswith(b'+QAUDRD:'):
                sets = re.findall(rb'\(([^()]*)\)', line.replace(b' ', b''))
                return (len(sets) == 3 and sets[0] in (b'0,1', b'0-1') and
                        b'13' in sets[1].split(b',') and sets[2] in (b'0', b'0,1', b'0-1'))
        return False


def read_wave(token: str) -> bytes:
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{8}', token):
        raise VoiceIOError('无效的录音编号')
    filename = b'pv' + token.encode('ascii') + b'.wav'
    path = b'UFS:' + filename
    # A minute at 16 kHz is about 1.92 MB. Leave 3 s of the board's read lease.
    end = time.monotonic() + 17
    with _session(end) as reader:
        # Keep the original, shorter response deadline until we know its size.
        reader.end = end - 10
        lines = reader.query(b'AT+QFLST="' + path + b'"')
        entries = [line for line in lines if line.startswith(b'+QFLST:')]
        match = len(entries) == 1 and re.fullmatch(
            rb'\+QFLST: *"(?:UFS:)?' + re.escape(filename) + rb'", *(\d{1,8})', entries[0])
        if not match or not 44 <= int(match[1]) <= _MAX_SIZE:
            raise VoiceIOError('未找到匹配的录音或录音长度异常')
        if int(match[1]) > 400000:
            reader.end = end
        data = reader.download(path, int(match[1]))
    _remaining(end, 1000)
    return _wave(data)
