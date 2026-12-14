"""Public synthetic fixtures only. Never call a seller from the test suite."""
from datetime import datetime
import json
import unittest
from unittest.mock import Mock, patch

from web.ticket_discovery import Discovery, damai, _download
from web.tickets import _BEIJING, _link

NOW = int(datetime(2026, 12, 14, 13, tzinfo=_BEIJING).timestamp())
SALE = NOW + 86400
URL = 'https://detail.damai.cn/item.htm?id=123456'


def page(item='123456', at=SALE, display='12月15日 13:00'):
    fixed = {'itemBase': {'itemName':'【上海】云间音乐会', 'itemId':item,
                          'showTime':'2027.01.01 20:00'}, 'venue': {'venueName':'云间剧场'}}
    sale = {'sellStartTime':at*1000 if at else None, 'sellStartTimeStr':display,
            'priceRange':'¥180 - ¥380', 'notice':'<div>正式开票后配票</div>'}
    return (f'<div id="dataDefault" style="display: none">{json.dumps(sale)}</div>'
            f'<div id="staticDataDefault">{json.dumps(fixed)}</div>')


def calendar():
    row = dict(city='上海', title='云间', tag='二轮', timeStr='2026-12-15 14:00:00',
               showDate='2027年1月1日', venue='剧场', url='https://example.org/',
               enrichmentSources={'showDate':{'url':'https://invalid.invalid'}})
    return json.dumps(dict(ok=True, events=[row, row, None, {}, dict(row,timeStr='2026-02-30 12:00:00'),
                     dict(row,timeStr='2026-12-15 12:13:42'),dict(row,timeStr='2026-12-14 10:00:00'),
                     dict(row,timeStr='2026-05-01 10:00:00')]))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.fetch = Mock(return_value=page())
        self.now = NOW
        self.initial = damai(page(), '123456', NOW-120)
        self.index = Discovery(self.fetch, lambda:self.now, initial=[self.initial])

    def search(self,q):
        return self.index.find(dict(query=q))

    def test_preview_no_io_and_expiry(self):
        self.assertEqual(self.index.preview(), [self.initial])
        self.now = SALE
        self.assertEqual(self.index.preview(), [])
        self.fetch.assert_not_called()

    def test_canonical_detail_and_cache(self):
        row = self.search('分享 https://m.damai.cn/shows/item.html?itemId=123456&spm=abc 了解详情')['rows'][0]
        self.assertEqual((row['at'], row['show'], row['url']), (SALE, '2027.01.01 20:00', URL))
        self.assertEqual(row['price'], '¥180 - ¥380')
        self.assertEqual(row['venue'], '云间剧场')
        self.assertEqual(self.search(URL)['rows'], [row])
        self.fetch.assert_called_once_with('123456')
        self.assertEqual(self.index.preview(),[row])
        with self.assertRaisesRegex(ValueError,'间隔'):
            self.search(URL+'7')
        self.assertEqual(self.fetch.call_count,1)

    def test_show_time_not_sale_time(self):
        for html in (page(at=None),page(at=SALE+1),page(at=SALE+3600),
                     page().replace('sellStartTime"', 'showTime"'),page(at=4102444800)):
            self.assertIsNone(damai(html, '123456', NOW)['at'])
        for html in ('<h1>请登录</h1>',page('33'),page()+page(),page().replace('itemBase','bad')):
            with self.assertRaises(ValueError):
                damai(html,'123456',NOW)

    def test_refuses_arbitrary_urls_and_tokens(self):
        for url in ('http://detail.damai.cn/item.htm?id=1','https://localhost:8080/',
                    'https://detail.damai.cn.evil.example/item.htm?id=2',
                    'https://user@detail.damai.cn/item.htm?id=1','https://m.damai.cn/pay?id=1',
                    URL+'&id=123',URL+'&itemId=123',URL+'bad',URL+'&token=private',URL+'&%73id=private',
                    URL+'%2f',URL+' '+URL, URL.replace('item.htm','auth.htm'), URL.replace('123456','１２')):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.search(url)
        for body in ({'url':URL}, {'query':'x','cookie':'x'}, {'query':None},
                     {'query':'a'*1025}, {'query':'X\nY'}, []):
            with self.assertRaises(ValueError):
                self.index.find(body)
        self.fetch.assert_not_called()

    def test_manual_film_never_logs_in(self):
        link='https://www.taopiaopiao.com/showDetail.htm?showId=77'
        self.assertEqual(self.search(link)['rows'],[dict(source='manual',title='',at=None,url=link)])
        self.fetch.assert_not_called()

    def test_calendar_local_search_dedupe_rounds_and_fallback(self):
        self.fetch.return_value=calendar()
        self.assertEqual(self.search('')['rows'][0], self.initial)
        self.assertEqual(len(self.index.preview()),2)
        rows=self.search('上海 云间')['rows']
        self.assertEqual([r['at'] for r in rows], [SALE, SALE+3600, NOW-10800])
        self.assertEqual(rows[1]['source'],'calendar')
        self.assertEqual(_link(rows[1]['url'])[1],'大麦')
        self.assertNotIn('example.org',str(rows))
        self.assertEqual(self.search('无人匹配')['rows'],[])
        self.fetch.assert_called_once_with(None)

    def test_error_keeps_previous_observations_and_hides_response(self):
        self.fetch.side_effect=TimeoutError('private server error')
        found=self.search('上海')
        self.assertEqual(found['rows'],[self.initial])
        self.assertIn('暂时无法', found['note'])
        self.assertNotIn('private',str(found))
        with self.assertRaisesRegex(ValueError,'未能读取'):
            self.search(URL)

    @patch('web.ticket_discovery.HTTPSConnection')
    def test_block_redirect_wrong_content_and_size(self,connect):
        conn=connect.return_value
        response=conn.getresponse.return_value.__enter__.return_value
        for code, mime, size in ((302,'text/html',0),(200,'text/html',9999999),
                                 (200,'text/html',None),(200,'application/json',100)):
            response.status, response.length=code,size
            response.headers.get_content_type.return_value=mime
            response.read1.side_effect=[b'a'*65536]*12+[b'']
            with self.assertRaises(ValueError):
                _download('123456')
            self.assertEqual(conn.request.call_args.args,('GET','/item.htm?id=123456'))
            self.assertNotIn('Cookie',conn.request.call_args.kwargs['headers'])
        self.assertEqual(conn.request.call_count,4)
        self.assertEqual(conn.close.call_count,4)
        self.assertEqual(connect.call_args.args,('detail.damai.cn',))
        with self.assertRaises(ValueError):
            _download('123456&unsafe=1')
        self.assertEqual(conn.request.call_count,4)
