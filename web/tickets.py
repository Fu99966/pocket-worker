"""Local sale times only. Never fetch a saved link or contact a ticket platform."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time
import unicodedata
from urllib.parse import unquote, urlsplit

_BEIJING = timezone(timedelta(hours=8))
_LIMIT = int(datetime(2100, 1, 1, tzinfo=_BEIJING).timestamp())
_GRACE = 120
_HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*(damai\.cn|taopiaopiao\.com)(?::443)?')
_SECRET = re.compile(r'token|session|cookie|password|secret|redirect|returnurl|callback|'
                     r'jumpurl|targeturl|authcode|credential|^(?:url|target|next|goto|jump|return|dest|'
                     r'code|key|auth|sid|sign|ticket|pwd|accesskey|apikey)$')
_DONE = {'sent', 'failed', 'missed'}
_DATA = {'title', 'url', 'at', 'lead'}
_FIELDS = _DATA | {'id', 'platform', 'early', 'sale', 'read'}
_INVALID_URL = '请粘贴大麦或淘票票官方 HTTPS 购票链接，移除登录凭证和跳转参数'


def _control(text):
    return any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') for c in text)


def _link(raw):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= 1024 or _control(raw)
            or any(c.isspace() for c in raw)):
        raise ValueError(_INVALID_URL)
    try:
        parts = urlsplit(raw)
    except ValueError:
        raise ValueError(_INVALID_URL) from None
    host = _HOST.fullmatch(parts.netloc.lower()) if parts.netloc.isascii() else None
    if not host or parts.scheme != 'https' or len(parts.netloc) > 257:
        raise ValueError(_INVALID_URL)
    # Inspect fragments too (mobile sites often carry parameters in hash routes).
    tail = original = raw[len('https://') + len(parts.netloc):]
    for _ in range(4):
        if (_control(tail) or '\\' in tail or '//' in tail or
                re.search(r'(?:https?|data|javascript):', tail, re.I)):
            raise ValueError(_INVALID_URL)
        for key in re.findall(r'[?&#;]([^?&#;=]*)=', tail):
            if _SECRET.search(re.sub(r'[^a-z0-9]', '', key.lower())):
                raise ValueError(_INVALID_URL)
        decoded = unquote(tail)
        if decoded == tail:
            break
        tail = decoded
    else:
        raise ValueError(_INVALID_URL)
    url = 'https://' + parts.hostname + original
    return url, '大麦' if host[1] == 'damai.cn' else '淘票票'


def _details(data):
    title, at, lead = data['title'], data['at'], data['lead']
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60 or _control(title):
        raise ValueError('任务名称应为 1 至 60 个字')
    if type(at) is not int or not 0 < at < _LIMIT:
        raise ValueError('请输入 2100 年以前的有效开售时间')
    if type(lead) is not int or lead not in (0, 1, 5, 10, 30, 60):
        raise ValueError('请选择有效的提前提醒时间')
    url, platform = _link(data['url'])
    return dict(title=title.strip(), url=url, platform=platform, at=at, lead=lead)


def _validate(rows):
    if not isinstance(rows, list) or len(rows) > 30:
        raise ValueError
    seen, slots = set(), set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != _FIELDS or
                not isinstance(row['id'], str) or not re.fullmatch('[0-9a-f]{24}', row['id']) or
                row['id'] in seen or type(row['read']) is not bool or
                row['sale'] not in _DONE | {'pending'} or
                row['early'] not in _DONE | {'pending', 'off', 'skipped'} or
                not _details(row).items() <= row.items() or
                (row['url'], row['at']) in slots):
            raise ValueError
        seen.add(row['id'])
        slots.add((row['url'], row['at']))


class Tickets:
    def __init__(self, path: Path, notify, clock=time.time):
        self.path, self.notify, self.clock = Path(path), notify, clock
        self._lock = threading.Lock()
        self._rows = []
        try:
            if self.path.is_symlink():
                raise ValueError
            rows = json.loads(self.path.read_text(encoding='utf-8'))
            _validate(rows)
            self._rows = rows
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, RecursionError):
            self._rows = None  # Fail closed. Never replace an unreadable file.

    def _copy(self):
        if self._rows is None:
            raise ValueError('无法读取本地开售提醒，已保留原文件，请检查后重启服务')
        return [row.copy() for row in self._rows]

    def _commit(self, rows):
        tmp = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.path.parent,
                                             delete=False) as stream:
                tmp = Path(stream.name)
                json.dump(rows, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path)
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ValueError('开售提醒保存失败，请检查磁盘和文件权限') from None
        self._rows = rows

    def _snapshot(self):
        return dict(now=self.clock(), items=sorted(self._copy(), key=lambda r: r['at']))

    def snapshot(self):
        with self._lock:
            return self._snapshot()

    def action(self, body):
        if not isinstance(body, dict):
            raise ValueError('请求格式无效')
        action = body.get('action')
        if action == 'save':
            if body.keys() not in (_DATA | {'action'}, _DATA | {'action', 'id'}):
                raise ValueError('请检查任务信息')
            data = _details(body)
        elif action not in ('ack', 'delete') or body.keys() != {'action', 'id'}:
            raise ValueError('不支持此操作')
        with self._lock:
            rows = self._copy()
            prior = next((r for r in rows if r['id'] == body.get('id')), None)
            if 'id' in body and not prior:
                raise ValueError('任务不存在，请刷新页面')
            if action == 'delete':
                rows.remove(prior)
            elif action == 'ack':
                prior['read'] = True
            else:
                now = int(self.clock())
                if data['at'] <= now:
                    raise ValueError('开售时间必须晚于当前时间')
                if any(r is not prior and r['url'] == data['url'] and r['at'] == data['at'] for r in rows):
                    raise ValueError('该链接在同一开售时间已有提醒')
                if not prior:
                    if len(rows) >= 30:
                        raise ValueError('最多保存 30 个任务，请先删除不需要的任务')
                    prior = dict(id=secrets.token_hex(12))
                    rows.append(prior)
                changed_time = prior.get('at') != data['at']
                if changed_time:
                    prior.update(read=True, sale='pending', early='off')
                if prior['early'] not in _DONE and (changed_time or prior.get('lead') != data['lead']):
                    prior['early'] = ('off' if not data['lead'] else
                                      'skipped' if data['at'] - data['lead'] * 60 < now else 'pending')
                prior.update(data)
            self._commit(rows)
            return self._snapshot()

    def _claim(self):
        now, rows = self.clock(), self._copy()
        changed = False
        for row in rows:
            at = row['at']
            for phase, due in (('early', at - 60 * row['lead']), ('sale', at)):
                if row[phase] != 'pending' or now < due:
                    continue
                changed = True
                row['read'] = False
                if now - due > _GRACE or (phase == 'early' and now >= at):
                    row[phase] = 'missed'
                    continue
                # Claim before notification. A crash can leave this marked as
                # failed, but will never cause a second attempt on restart.
                row[phase] = 'failed'
                self._commit(rows)
                return row, phase
        if changed:
            self._commit(rows)
        return None

    def tick(self):
        while True:
            with self._lock:
                claimed = self._claim()
            if not claimed:
                return
            row, phase = claimed
            stamp = datetime.fromtimestamp(row['at'], _BEIJING).strftime('%m月%d日 %H:%M:%S')
            label = '即将开售' if phase == 'early' else '已到预定开售时间'
            try:
                sent = self.notify(row['title'], f"{row['platform']} · {label}（北京时间 {stamp}）")
            except Exception:
                sent = False
            if sent:
                with self._lock:
                    rows = self._copy()
                    for current in rows:
                        if (current['id'] == row['id'] and current['at'] == row['at']
                                and current[phase] == 'failed'):
                            current[phase] = 'sent'
                            self._commit(rows)
                            break
