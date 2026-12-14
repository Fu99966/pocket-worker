"""A small, private conversation associated with this console, not a Codex desktop thread."""
from __future__ import annotations

import re
import threading
import time
import unicodedata

from .model_choice import Choice, DEFAULT_PATH, read_choice
from .models import connect, ask, ModelError

_OFF = Choice('off', '已关闭')
_PRIVATE = re.compile(r'密码|口令|密钥|验证码|令牌|身份证|银行卡|token|api[ _-]?key|sk-[a-z0-9_-]{12}|'
                      r'[0-9零一二三四五六七八九幺两]{11}', re.I)
_HISTORY = 6


class Conversation:
    def __init__(self, speaker, path=DEFAULT_PATH, probe=connect, respond=ask):
        self.speaker, self.path = speaker, path
        self.probe, self.respond = probe, respond
        self._lock = threading.RLock()
        self._revision = self._generation = 0
        self._selection = None
        self._choice, self._client = _OFF, None
        self._stage, self._issue = 'idle', '正在检查本机模型。'
        self._turns, self._pending = [], ''
        self._cancel = threading.Event()
        self._worker = None
        self._next_probe = 0
        self._stopped = False

    def snapshot(self):
        with self._lock:
            return dict(provider=self._choice.provider, name=self._choice.name,
                        ready=self._client is not None, issue=self._issue,
                        stage=self._stage, turns=[t.copy() for t in self._turns],
                        pending=self._pending, revision=self._revision)

    def _clear(self):
        self._cancel.set()
        self._turns.clear()
        self._stage, self._pending = 'idle', ''
        if self._client:
            self._issue = ''
        self._generation += 1
        self._revision += 1
        self.speaker.cancel_chat()

    def reset(self, revision=None):
        with self._lock:
            if revision is not None and revision != self._revision:
                raise ValueError('对话刚刚更新，请刷新后重试。')
            self._clear()

    def _sync(self):
        # Compare the file identity too. Even a rapid off/on cycle must start over.
        try:
            try:
                st = self.path.lstat()
                stamp = (st.st_ino, st.st_mtime_ns)
            except FileNotFoundError:
                stamp = None
            choice, issue = read_choice(self.path), ''
        except (OSError, ValueError):
            stamp, choice, issue = None, _OFF, '无法读取模型配置。已暂停对话，请检查本机设置。'
        selection = (choice, stamp, issue)
        if self._selection != selection:
            self._clear()
            self._choice, self._client = choice, None
            self._selection, self._next_probe = selection, 0
            self._issue = issue or ('正在检查本机模型。' if choice != _OFF else '')

    def refresh(self):
        with self._lock:
            self._sync()
            if (self._stopped or self._choice == _OFF or self._stage == 'thinking'
                    or time.monotonic() < self._next_probe):
                return
            selection = self._selection
        try:
            client, issue = self.probe(selection[0]), ''
        except ModelError as error:
            client, issue = None, str(error)
        except Exception:
            client, issue = None, '无法检查模型连接，请检查本机服务。'
        with self._lock:
            self._sync()
            if self._selection != selection or self._stopped or self._stage == 'thinking':
                return
            if self._client is not None and self._client != client:
                self._clear()
            if self._stage != 'error' or not client:
                self._issue = issue
            self._client = client
            self._next_probe = time.monotonic() + (45 if client else 5)

    def start(self, stop):
        def watch():
            while not stop.is_set():
                self.refresh()
                stop.wait(.6)
        threading.Thread(target=watch, name='pw-model-check', daemon=True).start()

    def close(self):
        with self._lock:
            self._stopped = True
            self._clear()
            worker = self._worker
        if worker:
            worker.join(timeout=1)

    def capture(self):
        with self._lock:
            self._sync()
            return self._generation

    def control(self, text):
        if not isinstance(text, str):
            return None
        cmd = re.sub(r'[\s，,。.!！?？、]+', '', text)
        if cmd in ('新对话','开启新对话','开始新对话','开个新对话','换个话题','清空对话','重新开始对话'):
            self.reset()
            return '已清空本次对话。'
        if cmd in ('你是什么模型','你用的什么模型','现在用的什么模型','你连接的是什么模型','当前模型'):
            s = self.snapshot()
            return '现在用的是' + s['name'] + '。' if s['ready'] else s['issue'] or '语音对话已关闭。'
        if cmd in ('再说一遍','再讲一遍','再读一遍','重听回答','重复上一条回答'):
            with self._lock:
                if not self._turns:
                    return '还没有可以重听的回答。'
                self.speaker.say_chat(self._turns[-1]['answer'])
            return ''  # Replay goes only to the speaker, not the local reminder panel.
        return None

    def submit(self, text, capture=None):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 160:
            raise ValueError('没有听清，请再说一次。')
        question = ' '.join(text.split())
        normalized = unicodedata.normalize('NFKC', question)
        if _PRIVATE.search(re.sub(r'[\s，,。-]', '', normalized)):
            raise ValueError('可能含有凭据或长号码，这句话没有发给模型。')
        with self._lock:
            self._sync()
            if capture is not None and capture != self._generation:
                raise ValueError('对话或模型刚刚切换，这次没有发送，请再说一次。')
            if self._stopped or not self._client:
                raise ValueError(self._issue or '语音对话已关闭，本机指令仍可用。')
            if self._stage == 'thinking':
                raise ValueError('上一条还在思考，请稍等，或说新对话。')
            messages = []
            for turn in self._turns:
                messages.extend([dict(role='user', content=turn['question']),
                                 dict(role='assistant', content=turn['answer'])])
            messages.append(dict(role='user', content=question))
            self._pending, self._stage, self._issue = question, 'thinking', ''
            self._revision += 1
            self._cancel = threading.Event()
            self._worker = threading.Thread(target=self._respond, name='pw-chat', daemon=True,
                                            args=(self._client, messages, self._cancel))
            self._worker.start()
            return '已交给' + self._choice.name + '。'

    def _respond(self, client, messages, cancel):
        try:
            with self._lock:
                self._sync()
                if cancel.is_set():
                    return
            answer = self.respond(client, messages, cancel)
            issue = ''
        except ModelError as error:
            issue = str(error)
        except Exception:
            issue = '这次没有收到回答，请检查模型连接。'
        with self._lock:
            self._sync()
            if self._stopped or cancel.is_set() or cancel is not self._cancel:
                return
            self._revision += 1
            if issue:
                self._stage, self._issue, self._next_probe = 'error', issue, 0
                self.speaker.say_chat(issue)
                return
            self._turns.append(dict(question=self._pending, answer=answer))
            del self._turns[:-_HISTORY]
            self._stage, self._pending = 'answered', ''
            self.speaker.say_chat(answer)
