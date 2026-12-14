"""Isolated Chinese voice intent and local reminder tests. No sound or hardware."""
from datetime import datetime
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from web.voice_tasks import VoiceTasks


class VoiceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'private' / 'voice.json'
        self.now = int(datetime.fromisoformat('2026-12-14T17:09:12+08:00').timestamp())
        self.notify = Mock(return_value=True)
        self.board = dict(connected=True, live=8, fail=2, wechat=dict(state='on'))
        self.reload()

    def reload(self):
        self.tasks = VoiceTasks(self.path, self.notify, lambda: self.now)

    def say(self, text, tickets=None):
        return self.tasks.execute(text, self.board, tickets or [])

    def test_relative_reminder_and_restart(self):
        self.assertIn('10分钟', self.say('十分钟后提醒我关火。'))
        row, = self.tasks.snapshot()
        self.assertEqual(set(row), {'id', 'at', 'title', 'state'})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((row['title'], row['at'], row['state']), ('关火', self.now + 600, 'pending'))
        row['title'] = 'mutated'
        self.assertIn('关火', self.say('我有什么提醒'))
        self.now += 599
        self.tasks.tick()
        self.notify.assert_not_called()
        self.reload()
        self.now += 1
        self.tasks.tick()
        self.reload()
        self.tasks.tick()
        self.notify.assert_called_once_with('关火', '提醒时间到了')
        self.assertEqual(self.tasks.snapshot()[0]['state'], 'sent')
        self.assertIn('没有', self.say('下一个提醒'))

    def test_spoken_variants(self):
        cases = {
            '請幫我設一個三分鐘的倒計時': 180,
            '三分钟倒计时': 180,
            '我要一个五分钟的倒计时': 300,
            '倒计时１５秒': 15,
            '启动一个一分半倒计时': 90,
            '一个半小时后提醒我运动': 5400,
            '提醒我半小时后喝水': 1800,
            '二十四小时后提醒我复盘': 86400,
            '两分三十秒之后，提醒我开会！': 150,
            '一百零八秒倒计时': 108,
            '三百六十秒倒计时': 360,
        }
        for text, seconds in cases.items():
            with self.subTest(text=text):
                self.say(text)
                row, = self.tasks.snapshot()
                self.assertEqual(row['at'] - self.now, seconds)
                self.tasks.cancel(row['id'])
                self.reload()
                self.assertEqual(self.tasks.snapshot(), [])

    def test_absolute_beijing(self):
        for text, target in [
            ('明天下午两点半提醒我开会', '15T14:30'),
            ('今晚八点提醒我买票', '14T20:00'),
            ('明早七點十五分提醒我出发', '15T07:15'),
            ('后天上午十点一刻提醒我读书', '16T10:15'),
            ('明天凌晨十二点提醒我关灯', '15T00:00'),
            ('明天中午十二点提醒我吃饭', '15T12:00'),
            ('明天早上八点零五分提醒我上课', '15T08:05'),
            ('明天 13：41 提醒我散步', '15T13:41'),
            ('提醒我明天早上八点半取快递', '15T08:30'),
            ('19点35分提醒我喝茶', '14T19:35'),
        ]:
            with self.subTest(text=text):
                self.say(text)
                row, = self.tasks.snapshot()
                due = datetime.fromisoformat('2026-12-' + target + '+08:00').timestamp()
                self.assertEqual(row['at'], due)
                self.tasks.cancel(row['id'])

    def test_next_and_timer_left(self):
        self.say('一分钟后提醒我看书')
        self.say('三分钟倒计时')
        self.now += 30
        self.assertIn('看书', self.say('下一个提醒'))
        self.assertIn('2分钟30秒', self.say('倒计时还剩多久'))
        self.assertIn('2条', self.say('我有什么提醒'))
        self.now += 150
        self.tasks.tick()
        self.assertEqual(self.notify.call_count, 2)
        self.notify.assert_any_call('倒计时', '倒计时结束')

    def test_queries_no_changes(self):
        self.assertIn('17点9分', self.say('现在几点了？'))
        self.assertIn('设备在线', self.say('设备状态'))
        self.assertIn('10次', self.say('今天巡检几次'))
        self.assertIn('失败2次', self.say('有没有失败'))
        self.assertIn('已开启', self.say('微信开了吗'))
        self.board['connected'] = False
        self.assertIn('未连接', self.say('微信提醒开了吗'))
        self.assertIn('没有', self.say('最近有什么票'))
        tickets = [
            dict(at=self.now - 10, title='已开售', sale='pending'),
            dict(at=self.now + 190, title='第二场', sale='pending'),
            dict(at=self.now + 130, title='第一场', sale='pending', url='https://example.invalid'),
        ]
        for text in ('下一个开售', '最近有什么票'):
            answer = self.say(text, tickets)
            self.assertIn('第一场', answer)
            self.assertNotIn('https', answer)
        self.assertFalse(self.path.exists())
        self.notify.assert_not_called()

    def test_ambiguous_past_and_unsupported(self):
        for text in ('明天八点提醒我吃饭', '三点提醒我去开会', '昨晚八点提醒我吃饭', '下午一点提醒我取件',
                     '明天15:60提醒我买书', '明天上午14点提醒我游泳', '明天25:10提醒我运动',
                     '一分钟后提醒我', '每周四提醒我开会', '两小时后提醒我听课，三小时后提醒我上班',
                     '十分钟后提醒我https://example.invalid', '帮我抢票', '帮我自动下单', '给他发微信',
                     '微信绑定一下', '给我转账', '五分钟后提醒我验证码是123456', '删除全部', '1.5分钟倒计时', '一分钟80秒倒计时',
                     '一小时半二十分钟倒计时', '零秒倒计时', '25小时倒计时', '说' * 161, None):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.say(text)
        self.assertFalse(self.path.exists())
        self.notify.assert_not_called()

    def test_capacity_and_duplicate(self):
        for sec in range(1, 31):
            self.say(f'{sec}秒倒计时')
        with self.assertRaises(ValueError):
            self.say('一分钟倒计时')
        self.tasks.cancel(self.tasks.snapshot()[0]['id'])
        with self.assertRaises(ValueError):
            self.say('两秒倒计时')
        with self.assertRaises(ValueError):
            self.tasks.cancel('missing')
        self.assertEqual(len(self.tasks.snapshot()), 29)

    def test_missed_and_failed_no_retry(self):
        self.say('三秒倒计时')
        self.say('两分钟倒计时')
        self.now += 124
        self.notify.side_effect = RuntimeError
        self.tasks.tick()
        self.reload()
        self.tasks.tick()
        self.notify.assert_called_once()
        self.assertEqual([r['state'] for r in self.tasks.snapshot()], ['missed', 'failed'])

    def test_claim_durable_and_no_duplicate(self):
        self.say('三秒倒计时')
        self.now += 3
        with patch('web.voice_tasks.os.replace', side_effect=OSError):
            with self.assertRaises(ValueError):
                self.tasks.tick()
            self.notify.assert_not_called()
        # While notification is in flight, a second timer and a second
        # process loading the same file must both see the durable claim.
        begin, finish = threading.Event(), threading.Event()
        self.notify.side_effect = lambda *args: begin.set() or finish.wait(2)
        t = threading.Thread(target=self.tasks.tick)
        t.start()
        try:
            self.assertTrue(begin.wait(1))
            self.tasks.tick()
            VoiceTasks(self.path, self.notify, lambda: self.now).tick()
            self.tasks.cancel(self.tasks.snapshot()[0]['id'])
        finally:
            finish.set()
            t.join(2)
        self.notify.assert_called_once()
        self.assertEqual(self.tasks.snapshot(), [])

    def test_preserve_damaged_file(self):
        self.path.parent.mkdir()
        for data in ('{', '{}', '[{"sensitive":"unchanged"}]'):
            self.path.write_text(data)
            self.reload()
            with self.assertRaises(ValueError):
                self.say('三秒倒计时')
            self.assertEqual(self.path.read_text(), data)
            self.assertIn('北京', self.say('现在几点'))
