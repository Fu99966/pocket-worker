"""In-memory Chinese ASR, offline playback. No network, audio files, or input device."""
from collections import deque
import io
from pathlib import Path
import re
import subprocess
import threading
import time
import wave


class Speech:
    def __init__(self, root=None):
        import sherpa_onnx
        root = root or Path(__file__).resolve().parents[1]/'.work'/'asr'
        model, tokens = root/'model.int8.onnx', root/'tokens.txt'
        if not model.is_file() or not tokens.is_file():
            raise FileNotFoundError('请先安装本地语音模型')
        self._engine = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(model), tokens=str(tokens), num_threads=3, provider='cpu')

    def __call__(self, data):
        import numpy as np
        with wave.open(io.BytesIO(data), 'rb') as f:
            rate = f.getframerate()
            n = f.getnframes()
            if not (f.getnchannels() == 1 and f.getsampwidth() == 2 and rate in (8000, 16000)
                    and .28 * rate <= n <= 62 * rate):
                raise ValueError('录音长度或格式异常，请等蓝灯亮稳再说话。')
            samples = np.frombuffer(f.readframes(n), dtype='<i2').astype('float32') / 32768
        if len(samples) != n:
            raise ValueError('声音数据不完整，请再试一次。')
        samples -= samples.mean()
        # Reject silence before gain compensation. Avoid amplifying stationary DC noise.
        peak = float(np.abs(samples).max())
        if peak < .003 or np.mean(samples * samples) < 1e-7:
            raise ValueError('声音太小，请靠近黑板麦克风再说一次。')
        samples *= min(10., .86 / peak)
        # Split longer notes at a quiet 100 ms window near each 14 s boundary.
        parts = []
        while len(samples):
            cut = len(samples)
            if cut > 17 * rate:
                window = rate // 10
                section = samples[11*rate:16*rate].reshape(-1, window)
                cut = 11*rate + int(np.argmin((section*section).mean(axis=1))) * window + window//2
            chunk, samples = samples[:cut], samples[cut:]
            if np.max(np.abs(chunk)) < .003:
                continue
            stream = self._engine.create_stream()
            stream.accept_waveform(rate, np.pad(chunk, (rate//8, rate//4)))
            self._engine.decode_stream(stream)
            if stream.result.text.strip():
                parts.append(stream.result.text.strip())
        if not parts:
            raise ValueError('没有听清，请靠近黑板麦克风再说一次。')
        return '\n'.join(parts)


def _plain(text):
    # Remove embedded macOS speech commands, including an unfinished one.
    text = re.sub(r'\[\[.*?(?:\]\]|\Z)', '', text, flags=re.S)
    return re.sub(r'[\[\]<>\x00-\x1f\x7f\ud800-\udfff]', '', text).strip()


def _spoken_answer(text):
    """Speak prose only. Full answers, links and code stay in the local UI."""
    text = text[:4096]
    text = re.sub(r'(```|~~~).*?(?:\1|\Z)', '\n', text, flags=re.S)
    text = re.sub(r'`+[^`\n]*`*', '', text)
    text = re.sub(r'!\[[^\]\n]*\]\([^\n)]*\)', '', text)
    text = re.sub(r'\[([^\[\]\n]+)\]\([^\n)]*\)', r'\1', text)
    text = re.sub(r'(?i)(?:[a-z][a-z0-9+.-]{0,12}://|www\.|mailto:)[^\s，。！？、；：<>）]+', '', text)
    text = re.sub(r'<[^>\n]*>', '', text)
    lines = []
    for line in text.splitlines():
        if line.startswith(('    ', '\t', '|')):
            continue
        line = re.sub(r'^\s*[#>]*\s*(?:[-*+]\s+)?', '', line)
        line = re.sub(r'[*_~|]+', '', line).strip()
        if not any(c.isalnum() for c in line):
            continue
        if lines and lines[-1][-1] not in '，。！？；：,.!?:;':
            lines.append('。')
        lines.append(line)
    answer = _plain(''.join(lines))
    answer = re.sub(r'(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff，。！？、；：])', '', answer)
    if not any(c.isalnum() for c in answer):
        return '请在网页上查看回答。'
    if len(answer) <= 128:
        return answer
    cut = max(answer.rfind(c, 0, 116) for c in '。！？')
    lead = answer[:cut+1] if cut >= 60 else answer[:116].rstrip(' ，、；：,;:') + '。'
    return lead + '完整回答请看网页。'


class _Recording(threading.Event):
    def __init__(self, interrupt):
        super().__init__()
        self._interrupt = interrupt

    def set(self):
        super().set()
        self._interrupt()


class Speaker:
    def __init__(self):
        self._pending = deque()
        self._ready = threading.Condition()
        self._active = None
        self._playing = False
        self.recording = _Recording(self._interrupt)

    @property
    def chat_playing(self):
        """A queued answer or an ordinary spoken reminder is not model playback."""
        with self._ready:
            return bool(self._playing and self._active and self._active[1]
                        and not self._active[0].is_set() and not self.recording.is_set())

    def _enqueue(self, text, chat):
        with self._ready:
            if text and len(self._pending) < 8:
                self._pending.append((text, chat))
                self._ready.notify()

    def say(self, text):
        self._enqueue(_plain(text)[:160], False)

    def say_chat(self, text):
        self._enqueue(_spoken_answer(text), True)

    def _interrupt(self, chat_only=False):
        with self._ready:
            if chat_only:
                self._pending = deque(item for item in self._pending if not item[1])
            if self._active and (not chat_only or self._active[1]):
                self._active[0].set()

    def cancel_chat(self):
        self._interrupt(chat_only=True)

    def _play(self, text, cancel, stop):
        # Only this worker owns the process. B1 and reset callbacks just wake
        # it, never wait for a subprocess or put the answer in its arguments.
        with subprocess.Popen(['/usr/bin/say', '-v', 'Tingting'], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as player:
            try:
                if self.recording.is_set() or cancel.is_set() or stop.is_set():
                    return
                player.stdin.write(text + '\n')
                player.stdin.close()
                with self._ready:
                    self._playing = player.poll() is None
                deadline = time.monotonic() + 45
                while player.poll() is None:
                    if stop.is_set() or time.monotonic() >= deadline or cancel.wait(.04):
                        break
            finally:
                with self._ready:
                    self._playing = False
                if player.poll() is None:
                    player.terminate()
                    try:
                        player.wait(timeout=.3)
                    except subprocess.TimeoutExpired:
                        player.kill()

    def run(self, stop):
        while not stop.is_set():
            with self._ready:
                if self.recording.is_set() or not self._pending:
                    self._ready.wait(.1)
                    continue
                text, chat = self._pending.popleft()
                cancel = threading.Event()
                self._active = cancel, chat
            try:
                self._play(text, cancel, stop)
            except (OSError, UnicodeError):
                pass
            finally:
                with self._ready:
                    self._active = None
