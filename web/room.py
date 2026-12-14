"""Private, read-only link to the Agent_room service on this Mac."""
from __future__ import annotations

import copy
import http.client
import json
import os
from pathlib import Path
import re
import threading
import time
import unicodedata

from .room_view import read_room, summary

_SOURCE = Path.home() / 'Library/Application Support/Agent_room/data/spaces.json'
_FIELDS = ('online', 'total', 'doing', 'todo', 'review', 'blocked', 'done')
_ALERTS = {'submitted': '个任务等你验收', 'blocked': '个任务卡住了',
           'rejected': '个任务已退回', 'approved': '个任务已通过验收'}
_STALE = 6
_PREFIX = re.compile(r'^(?:小移|口袋打工人)?(?:请|麻烦)?(?:帮我|给我)?(?:现在|今天|目前)?')
_REPORT = re.compile(
    r'(?:(?:看|查|汇报|报告|播报|说|说说|报)(?:一下|一遍|一说|一报)?)?'
    r'(?:办公室|团队|房间|员工|任务|工作|项目|打工人)?(?:的)?'
    r'(?:进度|情况|进展|战报|状态|进度如何|进度怎么样了?|怎么样了?|做到哪了|干得怎么样了?)'
    r'|(?:还有|有)?(?:几个|多少个?|哪些|什么)任务|任务完成了多少|任务有几个|工作汇报')
_PEOPLE = re.compile(
    r'(?:有|都有)?谁(?:还|正|现在)?在(?:上班|线|岗|工作|干活)呢?|'
    r'(?:有|还剩)?(?:几|多少)个?(?:ai|员工|人|打工人)?(?:在线|上班|在工作|在上班|在干活|在岗)|'
    r'有(?:几|多少)个?(?:ai|员工|打工人)|员工在线吗|有人在(?:线|上班|工作|干活)吗|点名')
_REVIEW = re.compile(
    r'老板收件箱|(?:还有|有)?(?:几|哪|多少)个?(?:任务)?(?:待|等我|需要|要|需要我|等着我)?验收(?:的任务)?|'
    r'(?:有|有没有)(?:任务)?(?:待|等我|要|需要我)验收(?:的任务|的)?吗?|待验收(?:的任务)?有几个')
_BLOCK = re.compile(r'[谁水]卡住了|(?:有|还有|有没有)?(?:几|多少)?个?(?:任务)?卡住了?吗?|有几个任务被退回了?')


def service_ready(port=4300):
    # No login. A GET of an authenticated endpoint in Agent_room marks the
    # current member active. Never use it as an observer's heartbeat.
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=.65)
    try:
        conn.request('GET', '/api/host')
        response = conn.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(2048))
        return isinstance(data, dict) and type(data.get('canCreate')) is bool
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return False
    finally:
        conn.close()


def _offline(reason):
    return dict(connected=False, issue=reason, name='', hardware=False, mode='observe',
                worker=False, updated=0, members=[], tasks=[], **dict.fromkeys(_FIELDS, 0))


def _report(s):
    if not s['connected']:
        return '办公室暂时连不上，请检查这台电脑上的房间服务。'
    if not any(s[k] for k in ('todo', 'doing', 'review', 'blocked')):
        staff = f"有{s['online']}位员工在线。" if s['online'] else '现在没人在线。'
        return staff + f"已验收{s['done']}个任务，目前没有待办。"
    return (f"{s['online']}位员工在线，{s['doing']}个任务进行中，{s['todo']}个排队，"
            f"{s['review']}个待验收，{s['blocked']}个卡住或退回，已验收{s['done']}个。")


def _transition(old, current):
    if old is None:
        return ''
    changed = [state for key, state in current.items() if old.get(key) != state]
    parts = [f'{changed.count(state)}{phrase}' for state, phrase in _ALERTS.items()
             if state in changed]
    return '办公室有新进展，' + '，'.join(parts) + '。' if parts else ''


class Room:
    def __init__(self, board, say, path=_SOURCE, space_id=None, probe=service_ready):
        self.board, self.say = board, say
        self.path, self.probe = path, probe
        self.space_id = space_id or os.environ.get('PW_ROOM_ID') or None
        self._lock = threading.Lock()
        self._state = _offline('正在连接本机房间')
        self._previous = None

    def snapshot(self):
        with self._lock:
            if self._state['connected'] and not 0 <= time.time() - self._state['updated'] < _STALE:
                return _offline('房间数据已过期，正在重连')
            return copy.deepcopy(self._state)

    def _read(self):
        if not self.probe():
            return _offline('本机 Agent_room 服务未启动或暂不可用'), None
        try:
            sid, space = read_room(self.path, self.space_id)
            now = time.time()
            state = summary(space, int(now * 1000))
            current = {t['id']: t['status'] for t in space['tasks']
                       if isinstance(t.get('id'), str) and t['id']}
            if len(current) != len(space['tasks']):
                raise ValueError()
        except ValueError as error:
            reason = '无法读取房间，请检查本机服务和数据'
            if str(error).startswith('发现多个房间'):
                reason = '发现多个房间，请在启动时指定 PW_ROOM_ID'
            return _offline(reason), None
        # Pin the first selected room. Never silently switch if it disappears.
        self.space_id = sid
        return dict(state, connected=True, mode='observe', worker=False,
                    hardware=False, updated=now, issue=''), current

    def tick(self):
        state, current = self._read()
        previous = self._previous if self.snapshot()['connected'] else None
        notice = _transition(previous, current) if current is not None else ''
        self._previous = current
        counts = tuple(state[field] for field in _FIELDS) if state['connected'] else None
        try:
            state['hardware'], tap = self.board.room_update(counts)
        except ValueError:
            tap = False
        with self._lock:
            self._state = state
        if tap or notice:
            self.say(_report(state) if tap else notice)

    def command(self, text):
        if not isinstance(text, str) or not 1 <= len(text) <= 160:
            return None
        cmd = re.sub(r'[\s，,。.!！?？、：:]+', '', unicodedata.normalize('NFKC', text)).lower()
        cmd = _PREFIX.sub('', cmd)
        if cmd.startswith(('派任务', '派个任务', '派一个任务', '派发任务')):
            raise ValueError('这个房间只能查看。你可以说，汇报进度。')
        if not any(rule.fullmatch(cmd) for rule in (_PEOPLE, _REVIEW, _BLOCK, _REPORT)):
            return None
        s = self.snapshot()
        if not s['connected']:
            raise ValueError(_report(s))
        if _PEOPLE.fullmatch(cmd):
            roles = {'supervisor': '主管', 'employee': '员工'}
            online = [roles[m['role']] for m in s['members'] if m['online']]
            if not online:
                return f"办公室共{s['total']}位智能助手，最近两分钟都没有上线记录。"
            return f"共{s['total']}位智能助手，{online.count('主管')}位主管和{online.count('员工')}位员工在线。"
        if _REVIEW.fullmatch(cmd):
            return f"有{s['review']}个任务等你验收。" if s['review'] else '没有待验收的任务。'
        if _BLOCK.fullmatch(cmd):
            return f"有{s['blocked']}个任务卡住或被退回。" if s['blocked'] else '没有卡住或被退回的任务。'
        return _report(s)

    def run(self, stop):
        while not stop.is_set():
            try:
                self.tick()
            except Exception:
                # Never retain a stale snapshot, dump a raw exception, or stop
                # the independent voice and serial loops on a malformed record.
                self._previous = None
                with self._lock:
                    self._state = _offline('本机房间暂不可用，正在重试')
            stop.wait(2)

    def start(self, stop):
        threading.Thread(target=self.run, args=(stop,), name='pw-room', daemon=True).start()
