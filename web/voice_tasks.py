"""Small, local-only Chinese command vocabulary. Free text is reminder data only."""
from datetime import datetime, timedelta, timezone
import json
from math import ceil
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time
import unicodedata

_BJ = timezone(timedelta(hours=8))
_LIMIT = 30
_GRACE = 120
_TIMER = '倒计时'
_UNKNOWN = '没听清。试试说，十分钟后提醒我喝水。'
_TRANSLATE = str.maketrans('〇兩俩計時鐘點後開買還幾麼間備狀態設檢敗沒幫請個啟嗎當餘動鍾報麥場過結氣',
                           '零两两计时钟点后开买还几么间备状态设检败没帮请个启吗当余动钟报麦场过结气')
_NUM = r'[0-9零一二两三四五六七八九十百]{1,5}'
_DURATION = re.compile(
    rf'(?:(?P<h>{_NUM}|半)个?小时(?P<half>半)?)?'
    rf'(?:(?P<m>{_NUM})分钟?)?(?:(?P<s>{_NUM})秒钟?)?')
_CLOCK = re.compile(
    rf'(?P<day>今天|明天|后天|今|明|后)?'
    rf'(?P<period>凌晨|早上?|上午|中午|下午|傍晚|晚上?|夜里)?'
    rf'(?P<h>{_NUM})(?:[:](?P<mm>[0-9]{{2}})|[点时](?P<m>半|一刻|三刻|整|{_NUM}分?)?)')
_BOARD = re.compile(
    r'(?:今天|现在)?(?:设备(?:的)?(?:状态|在线吗|怎么样)|(?:有没(?:有)?|有没有巡检)失败|'
    r'(?:巡检|检查)(?:了)?(?:几次|多少次|有没有失败|状态)|微信(?:提醒|推送)?(?:开|开启|打开)了?吗)')


class NotLocalCommand(ValueError):
    """Only this explicit case is eligible for a conversation."""


def _number(raw):
    if not raw:
        return 0
    if raw.isdecimal():
        return int(raw)
    raw = raw.replace('两', '二')
    digits = '零一二三四五六七八九'
    if len(raw) == 1 and raw in digits:
        return digits.index(raw)
    if re.fullmatch(r'零[一二三四五六七八九]', raw):
        return digits.index(raw[1])
    match = re.fullmatch(r'([一二三四五六七八九])?十([一二三四五六七八九])?', raw)
    if match:
        return 10 * digits.index(match[1] or '一') + digits.index(match[2] or '零')
    match = re.fullmatch(r'([一二三四五六七八九])百(零[一二三四五六七八九]|[一二三四五六七八九]十[一二三四五六七八九]?)?', raw)
    if match:
        return 100 * digits.index(match[1]) + _number(match[2])
    raise ValueError('没听清数字，请再说一次。')


def _seconds(raw):
    if raw == '一刻钟':
        return 900
    raw = re.sub(rf'^({_NUM})个半小时$', r'\1小时半', raw)
    raw = re.sub(rf'^({_NUM})分(?:钟)?半钟?$', r'\1分三十秒', raw)
    match = _DURATION.fullmatch(raw)
    if not raw or not match:
        raise ValueError('请说清时长，比如三分钟倒计时。')
    h, half, m, s = match.groups()
    if (h == '半' or half) and (m or s or (h == '半' and half)):
        raise ValueError('请只说一个时长。')
    total = (1800 if h == '半' else _number(h) * 3600) + (1800 if half else 0)
    minutes, seconds = _number(m), _number(s)
    if (h and minutes >= 60) or ((h or m) and seconds >= 60):
        raise ValueError('请说清时长，比如两分钟三十秒。')
    total += minutes * 60 + seconds
    if not 0 < total <= 86400:
        raise ValueError('时长请设在一秒到二十四小时之间。')
    return total


def _absolute(raw, now):
    match = _CLOCK.fullmatch(raw)
    if not match:
        raise ValueError('请说清具体时间，比如明天下午两点半。')
    day, period, hour, mm, minutes = match.groups()
    days = {'今': 0, '明': 1, '后': 2}.get((day or '')[:1], 0)
    h = _number(hour)
    minute = minutes or mm or '0'
    special = {'半': 30, '一刻': 15, '三刻': 45, '整': 0}
    m = special[minute] if minute in special else _number(minute.rstrip('分'))
    if not period and 1 <= h <= 12 and not (mm and hour.isdecimal() and len(hour) == 2):
        raise ValueError('请说清上午还是下午，比如下午三点。')
    if m > 59 or h > 23 or (period and h > 12) or (period in ('早', '早上', '上午') and h in (0, 12)):
        raise ValueError('时间不正确，请再说一次。')
    if period in ('下午', '晚', '晚上', '傍晚', '夜里', '中午'):
        if h == 0 or (period == '中午' and 3 <= h <= 10) or (
                period in ('晚', '晚上', '夜里', '傍晚') and h == 12):
            raise ValueError('请用二十四小时制再说一次。')
        if h < 12 and not (period == '中午' and h == 11):
            h += 12
    elif period == '凌晨':
        if h == 12:
            h = 0
        elif h > 6:
            raise ValueError('请用二十四小时制再说一次。')
    target = (datetime.fromtimestamp(now, _BJ) + timedelta(days=days)).replace(
        hour=h, minute=m, second=0, microsecond=0)
    if target.timestamp() <= now:
        raise ValueError('这个时间已经过了，请指定未来时间。')
    return int(target.timestamp())


def _when(at, now):
    t = datetime.fromtimestamp(at, _BJ)
    days = (t.date() - datetime.fromtimestamp(now, _BJ).date()).days
    prefix = {0: '今天', 1: '明天', 2: '后天'}.get(days, f'{t.month}月{t.day}日')
    return f'{prefix}{t.hour}点' + (f'{t.minute}分' if t.minute else '') + (f'{t.second}秒' if t.second else '')


def _duration(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return ''.join(f'{n}{u}' for n, u in ((hours, '小时'), (minutes, '分钟'), (seconds, '秒')) if n)


def _speakable(value):
    return (isinstance(value, str) and 1 <= len(value) <= 60 and
            any(ch.isalnum() for ch in value) and
            all(ch.isprintable() for ch in value) and not re.search(r'://|\[\[|[<>]', value))


def _validate(rows):
    if not isinstance(rows, list) or len(rows) > _LIMIT:
        raise ValueError
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {'title', 'at', 'id', 'state'}
                or not _speakable(row['title']) or type(row['at']) is not int
                or not 0 < row['at'] < 4102444800 or not isinstance(row['id'], str)
                or not re.fullmatch(r'[0-9a-f]{24}', row['id']) or row['id'] in seen
                or row['state'] not in ('pending', 'sent', 'missed', 'failed')):
            raise ValueError
        seen.add(row['id'])


class VoiceTasks:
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
        except (ValueError, OSError, RecursionError):
            self._rows = None

    def _copy(self):
        if self._rows is None:
            raise ValueError('语音提醒文件无法读取，已保留原文件。')
        return [r.copy() for r in self._rows]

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
            raise ValueError('语音提醒保存失败，请检查磁盘和文件权限。') from None
        self._rows = rows

    def snapshot(self):
        with self._lock:
            return sorted(self._copy(), key=lambda r: (r['state'] != 'pending', r['at']))

    def cancel(self, id):
        with self._lock:
            rows = self._copy()
            kept = [r for r in rows if r['id'] != id]
            if len(rows) == len(kept):
                raise ValueError('未找到这条提醒。')
            self._commit(kept)

    def _add(self, title, at):
        if re.search(r'验证码|密码|口令|令牌|密钥|token|api[_-]?key|[0-9]{11,}', title, re.I):
            raise ValueError('请不要在提醒里包含凭据或长号码。')
        if not _speakable(title) or '提醒我' in title:
            raise ValueError('请说一件要提醒你的事。')
        with self._lock:
            rows = self._copy()
            if len(rows) >= _LIMIT:
                raise ValueError('最多保存三十条，请先删除旧提醒。')
            if any(r['at'] == at and r['title'] == title for r in rows):
                raise ValueError('这条提醒已经存在。')
            rows.append(dict(title=title, at=at, id=secrets.token_hex(12), state='pending'))
            self._commit(rows)

    def execute(self, text: str, board: dict, tickets: list[dict]) -> str:
        if not isinstance(text, str) or not 1 <= len(text) <= 160:
            raise ValueError(_UNKNOWN)
        raw = unicodedata.normalize('NFKC', text).translate(_TRANSLATE)
        if ('提醒我' in raw or '倒计时' in raw) and re.search(r'\d[.,，。]\d', raw):
            raise ValueError('请用整数说时间，比如一分三十秒。')
        cmd = re.sub(r'[\s，,。.!！?？、]+', '', raw)
        cmd = re.sub(r'^(?:小移)?(?:麻烦|请)?(?:帮我|给我)?', '', cmd)
        now = self.clock()
        if re.fullmatch(r'(?:现在|北京)?几点(?:钟)?了?|现在时间|报时', cmd):
            return '北京时间，' + _when(now, now)[2:] + '。'
        if _BOARD.fullmatch(cmd):
            if not board.get('connected'):
                return '白板未连接，暂时无法读取状态。'
            if '微信' in cmd:
                state = (board.get('wechat') or {}).get('state')
                return {'on': '微信提醒已开启。', 'off': '微信提醒未开启。',
                        'ready': '微信令牌已配置，尚未开启。', 'wait': '正在等待确认微信测试。',
                        'sending': '微信正在发送。'}.get(state, '微信提醒状态未知。')
            ok, fail = board['live'], board['fail']
            return f'设备在线。白板记录了{ok + fail}次巡检，成功{ok}次，失败{fail}次。'
        if re.fullmatch(r'下一个开售(?:提醒|是什么|时间)?|最近有什么票|最近有什么开售|什么时候开售|下一场什么时候开售', cmd):
            next_sale = min((t for t in tickets if t['at'] > now and t.get('sale', 'pending') == 'pending'),
                            key=lambda t: t['at'], default=None)
            if not next_sale:
                return '没有已保存的待开售场次。'
            return f"按已保存的安排，{next_sale['title']}，{_when(next_sale['at'], now)}开售。"
        if re.fullmatch(r'(?:我|现在)?有(?:什么|哪些)提醒|下一个提醒(?:是什么)?|倒计时还剩(?:多久|多少时间)|还有多久', cmd):
            pending = [r for r in self.snapshot() if r['state'] == 'pending' and r['at'] > now
                       and ('倒计时' not in cmd or r['title'] == _TIMER)]
            if not pending:
                return '暂时没有待办提醒。'
            first = pending[0]
            left = _duration(ceil(first['at'] - now))
            return f"还有{len(pending)}条，最近的是{first['title']}，还剩{left}。"

        timer = re.fullmatch(r'(?:设置?|开始?|启动|定|来|我想?要)?(?:一?个)?(?:倒计时(.+)|(.+?)的?倒计时)', cmd)
        if timer:
            duration = _seconds(timer[1] or timer[2])
            self._add(_TIMER, ceil(now + duration))
            return f'已开始{_duration(duration)}倒计时。'
        when, sep, title = cmd.partition('提醒我')
        if sep and not when:
            flipped = re.fullmatch(r'(.+?后)(.+)', title)
            prefix = _CLOCK.match(title)
            if prefix and prefix.end() < len(title):
                when, title = prefix.group(0), title[prefix.end():]
            elif flipped:
                when, title = flipped.groups()
        if not sep and not re.search(r'提醒|倒计时|闹钟|微信绑定|开售提醒|设备状态|语音配置',cmd):
            if not cmd:
                raise ValueError(_UNKNOWN)
            raise NotLocalCommand(_UNKNOWN)
        if not sep or not when or not title:
            raise ValueError(_UNKNOWN)
        if when.endswith('后'):
            duration = _seconds(re.sub('(之|以)?后$', '', when))
            at, timing = ceil(now + duration), _duration(duration) + '后'
        else:
            at = _absolute(when, now)
            timing = _when(at, now)
        self._add(title, at)
        return f'好的，{timing}提醒你{title}。'

    def tick(self):
        # Claim before calling the notifier. No retries after a crash or restart.
        while True:
            with self._lock:
                now, rows = self.clock(), self._copy()
                due = [r for r in rows if r['state'] == 'pending' and r['at'] <= now]
                if not due:
                    return
                row = min(due, key=lambda r: r['at'])
                row['state'] = 'missed' if now - row['at'] > _GRACE else 'failed'
                self._commit(rows)
            if row['state'] == 'missed':
                continue
            try:
                sent = self.notify(row['title'], '倒计时结束' if row['title'] == _TIMER else '提醒时间到了')
            except Exception:
                sent = False
            if sent:
                with self._lock:
                    rows = self._copy()
                    for current in rows:
                        if current['id'] == row['id']:
                            current['state'] = 'sent'
                            self._commit(rows)
                            break
