"""Local pressure-pad notebook and discussion queue. Audio never enters this module."""
from collections import OrderedDict
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import threading
import time

from .relay import Relay
from .reminders import DEFAULT_PATH

_PATH = DEFAULT_PATH.with_name('workspace.sqlite3')
_STORAGE = '笔记库无法读写，请检查本机存储空间和文件权限。'
_ACTIVE = ('queued', 'running')
_QUEUE_LIMIT = 16


def _id():
    return secrets.token_hex(12)


def _open(path):
    # Restrict the database and SQLite's transient journal to the current account.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = path.parent.lstat()
    if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o022:
        raise OSError(_STORAGE)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_nlink != 1 or info.st_mode & 0o077):
            raise OSError(_STORAGE)
    finally:
        os.close(fd)
    db = sqlite3.connect(path, timeout=2, check_same_thread=False)
    with db:
        db.execute('PRAGMA secure_delete=ON')
        db.execute('CREATE TABLE IF NOT EXISTS entries (id TEXT UNIQUE, data TEXT NOT NULL)')
        # A restart never silently resubmits material to a model.
        for row in db.execute('SELECT data FROM entries'):
            item = json.loads(row[0])
            if item['status'] in _ACTIVE:
                _interrupt(item, '上次处理被中断，原文已保留。')
                _write(db, item)
    return db


def _write(db, item):
    db.execute('INSERT INTO entries(id, data) VALUES(?, ?) ON CONFLICT(id) '
               'DO UPDATE SET data=excluded.data', (item['id'], json.dumps(item, ensure_ascii=False)))


def _interrupt(item, message):
    item.update(status='error', issue=message)
    for step in item['steps']:
        if step['state'] == 'running':
            step.update(state='error', text=message)


class Workspace:
    def __init__(self, speaker=None, path=_PATH, relay=None):
        self.speaker, self.relay = speaker, relay or Relay()
        self._lock = threading.RLock()
        self._jobs = OrderedDict()
        self._worker = None
        self._closed = False
        self._mode, self._thread = 'note', _id()
        self._feedback = None
        self._version = self.relay.capture()
        self._focus = self._revision = 0
        self._issue = ''
        self._db = None
        try:
            self._db = _open(Path(path))
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
            self._issue = _STORAGE

    @property
    def mode(self):
        with self._lock:
            return self._mode

    def _switch(self, mode):
        if mode not in ('room', 'note'):
            raise ValueError('请选择语音笔记或 Agent Room。')
        if mode != self._mode:
            self._mode = mode
            self._focus += 1
            self._revision += 1
            if self.speaker:
                self.speaker.cancel_chat()
        return mode

    def toggle(self):
        with self._lock:
            return self._switch('room' if self._mode == 'note' else 'note')

    def display(self):
        """No transcript or seat names travel over the hardware status line."""
        with self._lock:
            if any(item['mode'] == self._mode and (self._mode == 'note' or item['thread'] == self._thread)
                   for item, _, _ in self._jobs.values()):
                return 'THINK'
            if self._feedback:
                mode, topic, until, phase = self._feedback
                if mode == self._mode and (mode=='note' or topic==self._thread):
                    if mode == 'room' and self.speaker and self.speaker.chat_playing:
                        return 'SPEAK'
                    if time.monotonic() < until:
                        return phase
            return None

    def _sync(self):
        version = self.relay.capture()
        if self._version != version:
            self._feedback = None
            self._thread, self._version = _id(), version
            self._revision += 1
            if self.speaker:
                self.speaker.cancel_chat()

    def capture(self, mode=None):
        with self._lock:
            self._sync()
            self._focus += 1
            if mode is not None and mode != self._mode:
                # A disagreement between the display and the host can't grant a
                # new delivery destination. Keep only the transcript locally.
                return 'note', '', None
            return mode or self._mode, self._thread, self._version

    def snapshot(self, full=False):
        with self._lock:
            self._sync()
            view = dict(mode=self._mode, focus=self._focus, revision=self._revision,
                        thread=self._thread, busy=bool(self._jobs), issue=self._issue,
                        config=self.relay.snapshot())
            if full:
                view['items'] = [] if self._db is None else [
                    json.loads(row[0]) for row in self._db.execute('SELECT data FROM entries ORDER BY rowid DESC')]
            return view

    def _save(self, item):
        try:
            with self._db:
                _write(self._db, item)
        except sqlite3.Error:
            self._issue = _STORAGE
            raise ValueError(_STORAGE) from None
        self._revision += 1

    def submit(self, text, capture, source='PAD', disconnected=False):
        if not isinstance(text, str) or not text.strip() or len(text) > (2000 if source == 'text' else 4000):
            raise ValueError('没有收到清晰的内容，或文字太长，请分段再试。')
        try:
            text.encode('utf-8')
        except UnicodeError:
            raise ValueError('文字格式无效。') from None
        mode, topic, version = capture
        item = dict(id=_id(), source=source, text=text.strip(), mode=mode, thread=topic if mode=='room' else '',
                    at=time.time(), steps=[], result='', status='queued', issue='')
        with self._lock:
            if self._closed or self._db is None:
                raise ValueError(_STORAGE)
            if version is None or disconnected:
                why = '模式切换尚未完成' if version is None else '转写时设备已断开'
                where = '语音笔记' if mode == 'note' else '本机讨论记录'
                _interrupt(item, f'{why}，原文已存入{where}，没有发送给模型。')
                self._save(item)
                raise ValueError(item['issue'])
            self._queue(item, version)
        return '原文已保存。' if mode == 'note' else '问题已记录。'

    def _queue(self, item, version):
        if self._closed or not self._db:
            raise ValueError(_STORAGE)
        if len(self._jobs) >= _QUEUE_LIMIT:
            # Keep the transcript even when the model queue is full.
            _interrupt(item, '等待处理的内容较多，原文已保存，请稍后重试。')
            self._save(item)
            raise ValueError(item['issue'])
        self._save(item)
        self._jobs[item['id']] = (item, version, threading.Event())
        if self._worker is None:
            self._worker = threading.Thread(target=self._drain, daemon=True, name='pw-workspace')
            self._worker.start()

    def _history(self, item):
        history = []
        for row in self._db.execute('SELECT data FROM entries WHERE rowid < '
                                    '(SELECT rowid FROM entries WHERE id=?) ORDER BY rowid DESC', (item['id'],)):
            other = json.loads(row[0])
            if other['status']=='done' and other['mode']=='room' and other['thread']==item['thread']:
                history.append(dict(question=other['text'], answer=other['result']))
                if len(history) == 3:
                    break
        return history[::-1]

    def _run(self, item, version, stop):
        def emit(step):
            with self._lock:
                if stop.is_set():
                    raise ValueError('已停止。')
                steps = item['steps']
                if steps and steps[-1]['role'] == step['role']:
                    steps.pop()
                steps.append(step.copy())
                self._save(item)

        with self._lock:
            if stop.is_set():
                return
            item['status'] = 'running'
            self._save(item)
            history = self._history(item) if item['mode'] == 'room' else []
        if item['mode'] == 'note':
            result = self.relay.summarize(item['text'], stop, capture=version)
        else:
            result = self.relay.discuss(item['text'], history, emit, stop, capture=version)
        with self._lock:
            if stop.is_set():
                return
            item.update(status='done', result=result)
            self._save(item)
            if item['source']=='PAD':
                self._feedback = (item['mode'], item['thread'], time.monotonic()+4,
                                  'ANSWER' if item['mode']=='room' else 'READY')
            if (item['mode'] == self._mode == 'room' and item['thread'] == self._thread
                    and self.speaker and item['source'] == 'PAD' and version == self.relay.capture()):
                self.speaker.say_chat(result)

    def _drain(self):
        while True:
            with self._lock:
                if not self._jobs or self._closed:
                    self._worker = None
                    return
                key, job = next(iter(self._jobs.items()))
            item, _, stop = job
            try:
                self._run(*job)
            except Exception as exc:
                with self._lock:
                    if not stop.is_set():
                        _interrupt(item, str(exc) if isinstance(exc, ValueError) else '处理未完成，请重试。')
                        self._feedback = (item['mode'], item['thread'], time.monotonic()+4, 'ERROR')
                        try:
                            self._save(item)
                        except ValueError:
                            pass
            finally:
                with self._lock:
                    if self._jobs.get(key) is job:
                        del self._jobs[key]
                        self._revision += 1

    def action(self, body):
        with self._lock:
            action = body.get('action')
            keys = set(body)
            if action == 'mode' and keys == {'action','mode'}:
                self._switch(body['mode'])
            elif action == 'new' and keys == {'action'} and self._mode == 'room':
                self._thread = _id()
                self._revision += 1
                if self.speaker:
                    self.speaker.cancel_chat()
            elif action == 'submit' and keys == {'action','mode','text'}:
                if body['mode'] != self._mode:
                    raise ValueError('模式已切换，请确认后再发送。')
                self.submit(body['text'], self.capture(), 'text')
            elif action in ('cancel','delete','retry') and keys == {'action','id'} and self._db:
                key = body['id']
                if not isinstance(key, str) or len(key) != 24 or not key.isascii():
                    raise ValueError('记录编号无效。')
                row = self._db.execute('SELECT data FROM entries WHERE id=?', (key,)).fetchone()
                if not row:
                    raise ValueError('这条记录已移除。')
                item = json.loads(row[0])
                if action == 'retry':
                    if item['status'] != 'error' and not (item['mode']=='note' and item['result'].startswith('本机摘录 · ')):
                        raise ValueError('这条记录无需重试。')
                    if len(self._jobs) >= _QUEUE_LIMIT:
                        raise ValueError('等待处理的内容较多，原记录未改动，请稍后再试。')
                    self._sync()
                    item.update(steps=[], result='', status='queued', issue='')
                    if item['mode']=='room':
                        item['thread'] = self._thread
                    self._queue(item, self._version)
                else:
                    job = self._jobs.pop(key, None)
                    if job:
                        job[2].set()
                    if action == 'delete':
                        with self._db:
                            self._db.execute('DELETE FROM entries WHERE id=?', (key,))
                        self._revision += 1
                    elif job and item['status'] in _ACTIVE:
                        _interrupt(item, '已停止，原文已保留。')
                        self._save(item)
                    if self.speaker and item['mode']=='room':
                        self.speaker.cancel_chat()
            else:
                raise ValueError('请刷新后再操作。')
            return self.snapshot(full=True)

    def close(self):
        with self._lock:
            self._closed = True
            for _, _, stop in self._jobs.values():
                stop.set()
            worker = self._worker
        if worker:
            worker.join(timeout=2)
        with self._lock:
            if self._db:
                self._db.close()
                self._db = None
