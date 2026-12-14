"""No real service, contacts, credentials, speaker, or serial devices."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from web.room import Room, service_ready
from web.board import Board
from web.voice import Voice
from test_board import diag
import test_console


class Integration(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name)/'spaces.json'
        self.space = dict(id='test', name='工作室', members={'agent': dict(
            id='agent', name='成员甲', role='employee', kind='ai', lastSeen=0, token='hidden')},
            tasks=[dict(id='a', assignee='agent', title='样本任务', status='approved',
                        result='hidden', progress=100)], messages=['hidden'])
        self.board, self.say = Mock(), Mock()
        self.board.room_update.return_value = True, False
        self.probe = Mock(return_value=True)
        self.room = Room(self.board, self.say, self.path, space_id='test', probe=self.probe)
        self.save()

    def save(self):
        self.path.write_text(json.dumps({'spaces':{'test':self.space}}))
        self.room.tick()

    def test_boot_privacy_and_freshness(self):
        self.say.assert_not_called()
        self.board.room_update.assert_called_once_with((0, 1, 0, 0, 0, 0, 1))
        s = self.room.snapshot()
        self.assertNotIn('hidden', str(s))
        self.assertTrue(s['connected'] and s['hardware'])
        s['tasks'].clear()
        self.assertTrue(self.room.snapshot()['tasks'])
        with patch('web.room.time.time', return_value=s['updated']+7):
            self.assertFalse(self.room.snapshot()['connected'])
            with self.assertRaises(ValueError): self.room.command('汇报进度')
        self.probe.return_value = False
        self.room.tick()
        self.board.room_update.assert_called_with(None)
        self.assertEqual(self.room.snapshot()['tasks'], [])
        self.probe.return_value = True
        self.space['tasks'][0]['status'] = 'blocked'
        self.save()
        self.say.assert_not_called()

    def test_lifecycle(self):
        task = self.space['tasks'][0]
        for state, label in [('doing', ''), ('submitted', '等你验收'),
                             ('rejected', '退回'), ('blocked','卡住'),
                             ('submitted','等你验收'), ('approved','已通过验收')]:
            self.say.reset_mock()
            task['status'] = state
            self.save()
            self.room.tick()
            if label:
                self.say.assert_called_once()
                spoken = self.say.call_args.args[0]
                self.assertIn(label, spoken)
                self.assertNotIn('样本任务', spoken)
                self.assertEqual(self.room.snapshot()['done'], int(state=='approved'))
            else: self.say.assert_not_called()
        self.path.write_text('{')
        self.room.tick()
        self.assertFalse(self.room.snapshot()['connected'])
        self.save()
        self.assertTrue(self.room.snapshot()['connected'])

    def test_voice_gestures(self):
        self.board.room_update.return_value = True, True
        self.room.tick()
        self.say.assert_called_once_with(self.room.command('口袋打工人，汇报一下工作进度。'))
        for q in ['汇报进度', '还有几个任务', '任务进度怎么样了', '查一下工作进度']:
            self.assertIn('已验收1个',self.room.command(q))
        for q in ['谁在上班','有谁在线','点名','谁在工作','现在有几个人在线']:
            self.assertIn('两分钟',self.room.command(q))
        for q in ['十分钟后提醒我汇报进度','设备状态','现在几点了','最近有什么票','']:
            self.assertIsNone(self.room.command(q))
        self.assertIn('待验收', self.room.command('有几个任务待验收'))
        self.assertIn('卡住', self.room.command('水卡住了'))
        with self.assertRaisesRegex(ValueError,'只能查看'): self.room.command('派任务，做个表格')
        self.space['members']['agent']['lastSeen']=int(time.time()*1000)
        self.save()
        self.assertIn('1位员工在线',self.room.command('谁在上班'))
        voice = Voice(self.board, Mock(), Mock(), Mock())
        voice.room = self.room
        voice.tickets.snapshot.return_value = {'items':[]}
        voice.tasks.execute.return_value = '北京时间'

        voice._asr = Mock(return_value='汇报进度')
        self.assertTrue(voice._execute(b'synthetic'))
        voice.tasks.execute.assert_not_called()
        self.assertIn('已验收1个',voice.snapshot()['reply'])
        voice._asr.return_value = '现在几点了'
        self.assertTrue(voice._execute(b'synthetic'))
        voice.tasks.execute.assert_called_once()

    def test_serial_session(self):
        b=Board()
        link=b._device=Mock()
        link.write.side_effect=len
        frame=(0, 2, 2, 1, 0, 0, 1200)
        b._feed(diag())
        b._feed('PW ROOM TAP')
        self.assertEqual(b.room_update(frame),(False,False))
        link.write.assert_not_called()
        b._feed('PW ROOM CAP')
        self.assertEqual(b.room_update(frame),(False,False))
        link.write.assert_called_once_with(b'PW ROOM 0 2 2 1 0 0 999\n')
        b._feed('PW ROOM OK')
        b._feed('PW ROOM TAP')
        self.assertEqual(b.room_update(frame),(True,True))
        self.assertEqual(b.room_update(frame),(True,False))
        for bad in ['PW KEY', (0,)*6, (-1,)*7, (0,)*6+('0\nPW KEY',)]:
            with self.assertRaises(ValueError): b.room_update(bad)
        self.assertEqual(b.room_update(None),(False,False))
        link.write.assert_called_with(b'PW ROOM OFF\n')
        b._feed('PW BOOT PocketWorker 1.3')
        b._feed(diag())
        self.assertEqual(b.room_update(frame),(False,False))
        link.write.assert_called_with(b'PW ROOM OFF\n')

    @patch('web.room.http.client.HTTPConnection')
    def test_no_login(self, client):
        conn = client.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"canCreate":false}'
        self.assertTrue(service_ready())
        conn.request.assert_called_once_with('GET', '/api/host')
        response.status = 302
        self.assertFalse(service_ready())
        conn.request.side_effect = TimeoutError
        self.assertFalse(service_ready())


class Access(unittest.TestCase):
    setUp = test_console.ConsoleTest.setUp
    request = test_console.ConsoleTest.request

    def test_room_hidden_from_paired_lan(self):
        self.app.room = Mock()
        self.app.room.snapshot.return_value = {'name':'local-only'}
        self.assertEqual(self.request('/api/state')[1]['room']['name'],'local-only')
        self.server.as_phone = True
        cookie='pw_console='+self.app.token
        code, state, _ = self.request('/api/state',Cookie=cookie)
        self.assertEqual(code, 200)
        self.assertNotIn('room', state)
        self.assertNotIn('local-only',str(state))
        self.assertEqual(self.request('/api/room',{'command':'派任务'},Cookie=cookie)[0],404)
