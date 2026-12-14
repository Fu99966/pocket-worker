"""One gesture and one temporary EC200U file. Pad dictation never runs B1 actions."""
import secrets
import threading
import time

from .ecvoice import VoiceIOError, check_device, read_wave
from .reminders import DEFAULT_PATH, notify_mac
from .speech import Speech, Speaker
from .voice_tasks import VoiceTasks, NotLocalCommand

_ERRORS = {
    'MODEM': '请检查黑板电源和板间连接。',
    'BUSY': '设备正忙，请等巡检结束再按。',
    'SHORT': '请保持按住，等蓝灯亮稳再说。',
    'STOP': '未确认录音停止，白板正重试。请检查黑板。',
    'CLEANUP': '未确认录音已删除，白板正重试清理。',
    'LINK': '连接中断，请等设备就绪再试。',
    'START': '黑板未能开始录音，请检查音频通道。',
    'AUDIO': '录音不完整，请等蓝灯亮稳再说。'
}


class Voice:
    def __init__(self, board, tickets, tasks=None, speaker=None, read=read_wave,
                 probe=check_device, load=Speech):
        self.board, self.tickets = board, tickets
        self.speaker = speaker or Speaker()
        self.tasks = tasks or VoiceTasks(DEFAULT_PATH.with_name('voice.json'), self.alert)
        self.read, self.probe, self.load = read, probe, load
        self._lock = threading.Lock()
        self._stage, self._issue, self._reply = 'waiting', '', ''
        self._at = 0
        self._asr = None
        self.room = None
        self.chat = None
        self.workspace = None
        self._source = ''
        self._pad_issue = ''
        self._timer_error = False

    def alert(self, title, message):
        self.speaker.say('倒计时结束。' if title == '倒计时' else '时间到了，记得' + title + '。')
        return notify_mac(title, message, voice=True)

    def snapshot(self):
        with self._lock:
            result = dict(stage=self._stage, issue=self._issue, reply=self._reply, at=self._at,
                          source=self._source, padIssue=self._pad_issue)
        try:
            result['items'] = self.tasks.snapshot()
        except (ValueError, OSError):
            result['items'] = []
            result['issue'] = '本机提醒文件无法读取，请检查文件权限。'
        if self._timer_error:
            result['issue'] = '本机提醒计时异常，请检查文件权限。'
        return result

    def _status(self, stage, issue='', source=None):
        with self._lock:
            self._stage, self._issue = stage, issue
            if source == 'PAD':
                self._pad_issue = ''
            elif self._source == 'PAD' and issue:
                self._pad_issue = issue
            if stage != 'processing':
                self._source = source or ''
        if stage in ('listen', 'processing'):
            self.speaker.recording.set()
        else:
            self.speaker.recording.clear()

    def _answer(self, reply, failed=False):
        with self._lock:
            self._reply, self._at = reply, time.time()
            if failed and self._source == 'PAD':
                self._pad_issue = reply
        self.speaker.say(reply)

    def _execute(self, wave, capture=None, epoch=None, pad=None):
        try:
            text = self._asr(wave)
            disconnected = epoch is not None and self.board.voice_session() != epoch
            if pad is not None:
                if not self.workspace:
                    return False
                self._answer(self.workspace.submit(text, pad, disconnected=disconnected))
                return True
            if disconnected:
                return False
            if self.chat is not None:
                reply = self.chat.control(text)
                if reply is not None:
                    if reply:
                        self._answer(reply)
                    return True
            if self.room is not None:
                reply = self.room.command(text)
                if reply is not None:
                    self._answer(reply)
                    return True
            try:
                tickets = self.tickets.snapshot()['items']
            except (ValueError, OSError):
                tickets = []
            try:
                reply = self.tasks.execute(text, self.board.snapshot(), tickets)
            except NotLocalCommand:
                if self.chat is None:
                    raise
                receipt = self.chat.submit(text, capture)
                # No spoken acknowledgement competing with the actual answer.
                with self._lock:
                    self._reply, self._at = receipt, time.time()
                return True
        except ValueError as exc:
            self._answer(str(exc), failed=True)
            return False
        except Exception:
            self._answer('本机语音识别失败，请再说一次。', failed=True)
            return False
        self._answer(reply)
        return True

    def _session(self, stop, epoch):
        # Use a fresh random file per command. Do not accept unsolicited FILEs,
        # or late responses from a previous connection or a sleeping Mac.
        token = secrets.token_hex(4)
        armed = False
        listening = False
        next_arm = 0
        capture = None
        pad = None
        last_double = -1
        sent_mode = None
        pad_capable = False
        last = time.monotonic()
        self._status('waiting')
        while not stop.is_set() and self.board.voice_session() == epoch:
            now = time.monotonic()
            if now - last > (68 if pad else 16 if listening else 7):
                self._status('waiting', '正在等待白板响应')
                return
            if now >= next_arm:
                self.board.voice_send(epoch, 'ARM ' + token)
                pad_capable = self.workspace is not None and self.board.snapshot().get('padCapture')
                sent_mode = None
                next_arm = now + 1
            if pad_capable:
                mode = self.workspace.mode
                if mode != sent_mode:
                    self.board.voice_send(epoch, 'MODE ' + mode.upper())
                    sent_mode = mode
            event = self.board.voice_next(epoch, .15)
            if not event:
                continue
            seen, name, key, reason = event
            if key != token or time.monotonic()-seen > 3:
                continue
            if name == 'READY' and not listening:
                armed, last = True, seen
                self._status('ready')
            elif name == 'DOUBLE' and armed and not listening and self.workspace and seen-last_double > .45:
                last_double = seen
                mode = self.workspace.toggle()
                self.board.voice_send(epoch, 'MODE ' + mode.upper())
                sent_mode = mode
                self._answer('进入讨论室。' if mode=='room' else '回到语音笔记。')
            elif name == 'LISTEN' and armed and not listening:
                if reason:
                    if not self.workspace or reason not in ('PAD_NOTE','PAD_ROOM'):
                        return
                    pad = self.workspace.capture(reason[4:].lower())
                listening, last = True, seen
                self._status('listen', source='PAD' if pad else 'B1')
                if not pad and self.chat is not None:
                    capture = self.chat.capture()
            elif name == 'FILE' and listening:
                self._status('processing')
                self._finish(epoch, token, stop, capture, pad)
                return
            elif name == 'ERROR':
                if reason != 'USED':
                    issue = _ERRORS.get(reason, '这次语音未完成，请稍后重试。')
                    self._status('error', issue)
                    self._answer(issue)
                    stop.wait(.6)
                return

    def _finish(self, epoch, token, stop, capture=None, pad=None):
        # Always signal DONE to let the board clean its own file. An aborted
        # download, disconnect or missing CLEAN must never execute an action.
        data = None
        error = '未收到完整录音，请检查黑板数据线。'
        try:
            data = self.read(token)
        except VoiceIOError as exc:
            error = str(exc)
        except Exception:
            pass
        finally:
            self.board.voice_send(epoch, 'DONE ' + token)
        deadline = time.monotonic() + 5
        while not stop.is_set() and time.monotonic() < deadline:
            if self.board.voice_session() != epoch:
                return
            event = self.board.voice_next(epoch, .1)
            if not event or event[2] != token:
                continue
            if event[1] == 'CLEAN':
                if data:
                    ok = self._execute(data, capture, epoch, pad)
                else:
                    self._answer(error, failed=True)
                    ok = False
                if self.board.voice_session() == epoch:
                    self.board.voice_send(epoch, 'OK' if ok else 'FAIL')
                return
            if event[1] == 'ERROR':
                break
        if not stop.is_set():
            self._answer('录音清理未确认，没有执行指令。请检查黑板。', failed=True)

    def run(self, stop):
        while not stop.is_set():
            try:
                epoch = self.board.voice_session()
                if epoch is None:
                    self._status('waiting')
                    stop.wait(.4)
                    continue
                if self._asr is None:
                    self._status('loading')
                    self._asr = self.load()
                if not self.probe():
                    raise VoiceIOError('请检查移远黑板录音能力和数据线。')
                if self.board.voice_session() == epoch and not stop.is_set():
                    self._session(stop, epoch)
            except VoiceIOError as exc:
                self._status('error', str(exc))
                stop.wait(5)
            except Exception:
                self._status('error', '请检查本地语音模型。' if self._asr is None else '语音连接中断，正在重试。')
                stop.wait(3)
        self._status('waiting')

    def reminders(self, stop):
        while not stop.is_set():
            try:
                self.tasks.tick()
                self._timer_error = False
            except (OSError, ValueError):
                self._timer_error = True
            stop.wait(3 if self._timer_error else .25)

    def start(self, stop):
        for name, fn in (('voice', self.run), ('speech', self.speaker.run),
                         ('voice-timers', self.reminders)):
            threading.Thread(target=fn, args=(stop,), name='pw-'+name, daemon=True).start()
