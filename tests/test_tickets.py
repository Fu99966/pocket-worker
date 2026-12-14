"""No board, web listener or real notifications."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from web.tickets import Tickets


class TicketTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'private' / 'sales.json'
        self.clock = 1800000000
        self.notify = Mock(return_value=True)
        self.data = dict(action='save', at=self.clock + 1200, lead=10,
                         title='首映', url='https://detail.damai.cn/item.htm?id=1')
        self.reload()

    def reload(self):
        self.t = Tickets(self.path, self.notify, lambda: self.clock)

    def save(self, **overrides):
        return self.t.action({**self.data, **overrides})['items'][0]

    def row(self):
        return self.t.snapshot()['items'][0]

    def test_tick_persistence_and_ack(self):
        row = self.save()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(row['platform'], '大麦')
        self.assertTrue(row['read'])
        row['title'] = 'mutated'
        self.assertEqual(self.row()['title'], '首映')
        self.clock += 599
        self.t.tick()
        self.notify.assert_not_called()
        self.clock += 1
        self.t.tick()
        self.assertEqual(self.row()['early'], 'sent')
        self.assertFalse(self.row()['read'])
        self.t.action(dict(action='ack', id=row['id']))
        self.reload()
        self.assertTrue(self.row()['read'])
        self.t.tick()
        self.save(id=row['id'], title='音乐节', lead=1)
        self.clock += 540
        self.t.tick()
        self.assertEqual(self.notify.call_count, 1)
        self.clock += 60
        self.t.tick()
        self.reload()
        self.t.tick()
        self.assertFalse(self.row()['read'])
        self.assertEqual(self.row()['sale'], 'sent')
        self.assertEqual(self.notify.call_count, 2)
        self.assertEqual(self.notify.call_args.args[0], '音乐节')
        self.assertNotIn('https://', str(self.notify.call_args_list))

    def test_off_skipped_and_cancel(self):
        row = self.save(at=self.clock + 10)
        self.assertEqual(row['early'], 'skipped')
        self.t.tick()
        self.notify.assert_not_called()
        row = self.save(id=row['id'], lead=0, url='https://M.TAOPIAOPIAO.COM:443/#/film?id=1')
        self.assertEqual(row['platform'], '淘票票')
        self.assertEqual(row['early'], 'off')
        self.assertEqual(row['url'], 'https://m.taopiaopiao.com/#/film?id=1')
        self.t.action(dict(action='delete', id=row['id']))
        self.reload()
        self.clock += 1200
        self.t.tick()
        self.notify.assert_not_called()
        self.assertFalse(self.t.snapshot()['items'])

    def test_duplicate_timeouts(self):
        self.save()
        with self.assertRaises(ValueError):
            self.save(title='重复任务')
        self.clock += 1201
        self.t.tick()
        self.assertEqual(self.row()['early'], 'missed')
        self.assertEqual(self.row()['sale'], 'sent')
        self.notify.assert_called_once()
        self.save(id=self.row()['id'], at=self.clock + 1200)
        self.clock += 1321
        self.reload()
        self.t.tick()
        self.assertEqual(self.row()['sale'], 'missed')
        self.assertFalse(self.row()['read'])
        self.notify.assert_called_once()

    def test_edit_with_early_pending_during_wake(self):
        row = self.save()
        self.clock += 602
        self.save(id=row['id'], title='修改名称')
        self.t.tick()
        self.assertEqual(self.row()['early'], 'sent')
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0], '修改名称')

    def test_failure_never_retries(self):
        self.save()
        self.notify.side_effect = [False, RuntimeError()]
        for phase in ('early', 'sale'):
            self.clock += 600
            self.t.tick()
            self.reload()
            self.t.tick()
            self.assertEqual(self.row()[phase], 'failed')
        self.assertEqual(self.notify.call_count, 2)

    def test_parallel_tick_and_delete(self):
        row = self.save(lead=0)
        self.clock += 1200
        arrived = threading.Event()
        release = threading.Event()
        self.notify.side_effect = lambda *_: arrived.set() or release.wait(3)
        thread = threading.Thread(target=self.t.tick)
        thread.start()
        try:
            self.assertTrue(arrived.wait(2))
            self.t.tick()
            self.assertFalse(self.row()['read'])
            self.t.action(dict(action='delete', id=row['id']))
        finally:
            release.set()
            thread.join(3)
        self.notify.assert_called_once()
        self.reload()
        self.assertFalse(self.t.snapshot()['items'])

    def test_no_disk_no_notification(self):
        self.save()
        self.clock += 1200
        with patch('web.tickets.os.replace', side_effect=OSError):
            with self.assertRaises(ValueError):
                self.t.tick()
        self.assertEqual(self.row()['sale'], 'pending')
        self.notify.assert_not_called()
        self.reload()
        self.assertEqual(self.row()['sale'], 'pending')
        self.t.tick()
        self.notify.assert_called_once()

    def test_invalid_file_is_preserved(self):
        row = self.save()
        for bad in ('{}', '{', json.dumps([{**row, 'url': 'https://attacker.invalid'}]),
                    json.dumps([row, row]), json.dumps([{**row, 'sale': []}])):
            self.path.write_text(bad)
            self.reload()
            for op in (self.t.snapshot, self.t.tick, self.save):
                with self.assertRaises(ValueError):
                    op()
            self.assertEqual(self.path.read_text(), bad)
        self.notify.assert_not_called()

    def test_bad_links(self):
        links = ['http://damai.cn/', 'https://domain.damai.cn.any/', 'https://damai.cn@abc.net/',
                 'https://damai.cn:8443/', 'https://.damai.cn', 'https://-foo.damai.cn/',
                 'https://user:pass@damai.cn/', 'https://ＦＯＯ.damai.cn/', 'https://[broken',
                 'https://evil.test\\@damai.cn', 'https://damai.cn/\u200b', 'https://damai.cn/%0d',
                 'https://damai.cn/#?%74oken=X', 'https://damai.cn/?next=https%253a%252f%252fx',
                 'https://damai.cn/?url=evil.test', 'https://damai.cn?access_token=X',
                 'https://damai.cn/?goto=evil.test', 'https://taopiaopiao.com/#/?sid=123',
                 'https://taopiaopiao.com/' + 'a' * 1024, 'javascript:noop()', 10]
        for url in links:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.save(url=url)
        self.assertFalse(self.path.exists())

    def test_schema_and_cap(self):
        for fields in ({'at': self.clock}, {'lead': True}, {'lead': 29}, {'id': None},
                       {'at': 2**63}, {'at': 2.3}, {'platform': '大麦'}, {'title': ' '},
                       {'title': '错\n误'}, {'title': '字'*61}, {'title': '\ud800'},
                       {'action': 'ack'}, {'action': 'delete'}, {'action': 'buy'}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.save(**fields)
        for offset in range(30):
            self.save(at=self.clock + 60 - offset)
        self.assertEqual(self.row()['at'], self.clock + 31)
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(len(self.t.snapshot()['items']), 30)
