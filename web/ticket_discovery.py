"""Read-only public ticket discovery. No credentials, arbitrary URLs or reminders."""
from datetime import datetime
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qsl, quote, urlsplit

from .tickets import _BEIJING, _LIMIT, _control, _link

_DETAIL = 'detail.damai.cn'
_CALENDAR = 'piao.renyiu.com'
_INDEX = Path(__file__).with_name('ticket_index.json')
_ROUTES = {
    (_DETAIL, '/item.htm'): 'id',
    ('m.damai.cn', '/shows/item.html'): 'itemId',
    ('m.damai.cn', '/damai/detail/item.html'): 'itemId',
    ('m.damai.cn', '/damai/detail/item.htm'): 'itemId',
}
_BAD_LINK = '请粘贴大麦公开详情链接，短链请先在浏览器展开。淘票票可点「新建提醒」手动填写。'
_BAD_PAGE = '未能读取大麦公开详情，请打开官网核对后手动填写。'
_NO_CALENDAR = '暂时无法更新公开日历。可查本机已收录的场次，或粘贴大麦详情链接。'


def _text(value, limit=100):
    if not isinstance(value, str) or _control(value):
        return ''
    return ' '.join(value.split())[:limit]


def _identifier(link):
    # Validate even discarded parameters. Only a numeric id reaches the network.
    parts = urlsplit(_link(link)[0])
    key = _ROUTES.get((parts.hostname, parts.path))
    ids = [v for k, v in parse_qsl(parts.query, keep_blank_values=True)
           if k.lower() in ('id', 'itemid')]
    if (not key or len(ids) != 1 or not re.fullmatch('[0-9]{1,18}', ids[0])
            or (key, ids[0]) not in parse_qsl(parts.query)):
        raise ValueError(_BAD_LINK)
    return ids[0]


def _download(item):
    # No redirects, cookie jar, proxy credentials, user input in host or path.
    if item is None:
        host, path, mime, cap = _CALENDAR, '/ticket-admin-api/schedule', 'application/json', 3_000_000
    else:
        if not re.fullmatch('[0-9]{1,18}', item):
            raise ValueError
        host, path, mime, cap = _DETAIL, '/item.htm?id=' + item, 'text/html', 768_000
    end = time.monotonic() + 5
    conn = HTTPSConnection(host, timeout=4)
    try:
        conn.request('GET', path, headers={'User-Agent': 'PocketWorker/1.0 (+local ticket lookup)',
                                           'Accept': mime, 'Connection': 'close'})
        with conn.getresponse() as resp:
            if (resp.status != 200 or resp.headers.get_content_type() != mime
                    or (resp.length is not None and resp.length > cap)):
                raise ValueError
            body = bytearray()
            while True:
                if time.monotonic() > end:
                    raise TimeoutError
                chunk = resp.read1(65536)
                if not chunk:
                    return body.decode('utf-8')
                body.extend(chunk)
                if len(body) > cap:
                    raise ValueError
    finally:
        conn.close()


def _block(html, name):
    # The embedded JSON itself contains HTML. Decode one JSON object, never JS.
    marker = re.compile(r"""<div\b[^>]*?\sid=["']""" + name + r"""["'][^>]*>\s*""", re.I)
    match = marker.search(html)
    if not match or marker.search(html, match.end()):
        raise ValueError
    data, end = json.JSONDecoder().raw_decode(html, match.end())
    if not isinstance(data, dict) or not html[end:].lstrip().startswith('</div>'):
        raise ValueError
    return data


def damai(html, item, checked):
    fixed = _block(html, 'staticDataDefault')
    sale = _block(html, 'dataDefault')
    base = fixed.get('itemBase')
    if not isinstance(base, dict) or str(base.get('itemId')) != item:
        raise ValueError
    title = _text(base.get('itemName'))
    if not title:
        raise ValueError
    # showTime is display-only. Never infer a year from sellStartTimeStr.
    ms = sale.get('sellStartTime')
    at = None
    if isinstance(ms, (int, str)) and re.fullmatch('[0-9]{13}', str(ms)):
        seconds, rest = divmod(int(ms), 1000)
        if seconds < _LIMIT and not rest and not seconds % 60:
            dt = datetime.fromtimestamp(seconds, _BEIJING)
            printed = _text(sale.get('sellStartTimeStr'))
            if not printed or re.fullmatch(f'0?{dt.month}月0?{dt.day}日 {dt:%H:%M}', printed):
                at = seconds
    venue = fixed.get('venue')
    return dict(title=title, url='https://' + _DETAIL + '/item.htm?id=' + item,
                at=at, source='damai', checked=checked, show=_text(base.get('showTime')),
                venue=_text(venue.get('venueName')) if isinstance(venue, dict) else '',
                price=_text(sale.get('priceRange'), 40))


def _calendar(raw, checked):
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('ok') is not True or not isinstance(data.get('events'), list):
        raise ValueError
    rows = []
    for event in data['events'][:5000]:
        if not isinstance(event, dict):
            continue
        city, artist = _text(event.get('city'), 16), _text(event.get('title'), 45)
        stamp = _text(event.get('timeStr'), 40)
        if not city or not artist or not re.fullmatch(r'20\d\d-\d\d-\d\d \d\d:\d\d:00', stamp):
            continue
        try:
            at = int(datetime.fromisoformat(stamp).replace(tzinfo=_BEIJING).timestamp())
        except ValueError:
            continue
        if at < checked - 7*86400 or at >= _LIMIT:
            continue
        # This calendar has no verified seller ID. A search link is labelled as such.
        tag = _text(event.get('tag'), 30)
        rows.append(dict(title=f'【{city}】{artist}' + (' · ' + tag if tag else ''),
                         url='https://m.damai.cn/shows/search.html?keyword=' + quote(city+' '+artist),
                         at=at, source='calendar', checked=checked, price='',
                         venue=_text(event.get('venue')), show=_text(event.get('showDate'))))
    return rows


def _matches(row, terms):
    fields = ' '.join((row['title'], row['venue'], row['show'])).casefold()
    return all(term in fields for term in terms)


def _initial():
    try:
        rows = json.loads(_INDEX.read_text(encoding='utf-8'))
        return [r for r in rows if r['source'] == 'damai' and type(r['at']) is int
                and type(r['checked']) is int and 0 < r['checked'] < r['at'] < _LIMIT
                and r['url'] == 'https://' + _DETAIL + '/item.htm?id=' + _identifier(r['url'])
                and all(isinstance(r[key], str) for key in ('show','title','venue','price'))]
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return []


class Discovery:
    def __init__(self, fetch=_download, clock=time.time, initial=None):
        self.fetch, self.clock = fetch, clock
        self.index = {r['url']: r for r in (_initial() if initial is None else initial)}
        self.lock = threading.Lock()
        self.cache = {}
        self.last = {}

    def preview(self):
        # This path runs on local polls. It never starts an external request.
        now = self.clock()
        with self.lock:
            rows = list(self.index.values())
            if None in self.cache and now - self.cache[None][0] < 1800:
                rows.extend(self.cache[None][1])
        return self._select(rows, [], now)

    def _read(self, item):
        now = int(self.clock())
        with self.lock:
            old = self.cache.get(item)
            if old and now - old[0] < (90 if item else 300):
                return old[1]
            host = _DETAIL if item else _CALENDAR
            tick = time.monotonic()
            if tick - self.last.get(host, -60) < (1 if item else 15):
                raise ValueError('查询间隔太短，请稍后再试。')
            self.last[host] = tick
        try:
            body = self.fetch(item)
            result = damai(body, item, now) if item else _calendar(body, now)
        except (OSError, HTTPException, ValueError, RecursionError, OverflowError):
            raise ValueError(_BAD_PAGE if item else _NO_CALENDAR) from None
        with self.lock:
            if len(self.cache) >= 64 and item not in self.cache:
                self.cache.pop(next(iter(self.cache)))
            self.cache[item] = (now, result)
            if item and result['url'] in self.index:
                self.index[result['url']] = result
        return result

    @staticmethod
    def _select(rows, terms, now):
        cutoff = now - 7*86400 if terms else now
        matches = [r for r in rows if r['at'] and r['at'] > cutoff and _matches(r, terms)]
        matches.sort(key=lambda r: (r['at'] <= now, r['at'] if r['at'] > now else -r['at']))
        unique = {}
        for r in matches:
            unique.setdefault((r['url'], r['at'], r['title']), r)
        return list(unique.values())[:20]

    def find(self, body):
        if (not isinstance(body, dict) or set(body) != {'query'} or not isinstance(body['query'], str)
                or len(body['query']) > 1024 or _control(body['query'])):
            raise ValueError('请输入城市、演出名称或大麦详情链接。')
        query = body['query'].strip()
        if '://' in query or query.startswith('//'):
            urls = re.findall(r'https://[^\s，。！、<>【】]+', query)
            if len(urls) != 1:
                raise ValueError(_BAD_LINK)
            url, platform = _link(urls[0])
            if platform == '淘票票':
                return dict(rows=[dict(source='manual', title='', url=url, at=None)],
                            note='淘票票需登录，已保留链接，请手动补充片名和开售时间。')
            return dict(rows=[self._read(_identifier(url))], note='')
        if len(query) > 60:
            raise ValueError('搜索词请控制在 60 字以内。')
        note = ''
        try:
            calendar = self._read(None)
        except ValueError as exc:
            calendar, note = [], str(exc)
        with self.lock:
            rows = list(self.index.values()) + calendar
        now = self.clock()
        return dict(rows=self._select(rows, query.casefold().split(), now), note=note)
