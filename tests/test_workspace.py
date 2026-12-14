"""Synthetic speech + board handoff, storage, failures and loopback boundaries."""
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import test_ticket_http
from web.board import Board
from web.relay import Relay
from web.speech import Speech
from web.voice import Voice
from web.workspace import Workspace


def wait(store):
    end = time.monotonic() + 3
    while store.snapshot()['busy'] and time.monotonic() < end:
        time.sleep(.01)
    state = store.snapshot(full=True)
    assert not state['busy']
    return state['items']


class WorkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'workspace.sqlite3'
        self.say = Mock()
        self.say.chat_playing = False
        self.ask = Mock(return_value='模型输出')
        self.relay = Relay(self.path.with_name('model.json'), lambda c:c, self.ask)
        self.store = self.open()
        self.board = Board()
        self.board._device = self.mock = Mock()
        self.mock.write.side_effect = lambda b: len(b)
        self.board._feed('PW RUN ms=1234 OLED=3C pad=317/1 B1=0 page=0 live=5 fail=0 '
                         'pending=0 demo=0 busy=0 status=none release=test')
        self.board._feed('PW VOICE CAP')
        self.voice = Voice(self.board, Mock(), Mock(), self.say, Mock(return_value=b'wave'))
        self.voice.workspace = self.store
        self.voice.chat = Mock()
        self.voice._asr = Mock(return_value='十分钟后提醒我喝水')

    def open(self):
        store = Workspace(self.say, self.path, self.relay)
        self.addCleanup(store.close)
        return store

    def feed(self, lines):
        events = iter(lines)
        stop = threading.Event()
        def read(epoch, timeout):
            event = next(events, None)
            if event is None:
                stop.set()
                return None
            self.board._feed('PW VOICE '+event)
            return Board.voice_next(self.board, epoch, 0)
        with patch('web.voice.secrets.token_hex',side_effect=lambda n:'12345678' if n==4 else 'a'*24), \
                patch.object(self.board,'voice_next',side_effect=read):
            self.voice._session(stop,self.board.voice_session())

    def test_pad_note_is_not_a_command_and_durable(self):
        self.board._feed('PW PAD CAP')
        self.feed(['READY 12345678','LISTEN 12345678 PAD_NOTE','FILE 12345678','CLEAN 12345678'])
        item, = wait(self.store)
        self.assertEqual((item['mode'],item['text'],item['result']),('note','十分钟后提醒我喝水','模型输出'))
        self.voice.chat.control.assert_not_called()
        self.voice.tasks.execute.assert_not_called()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.store.close()
        other = self.open()
        self.assertEqual(wait(other), [item])
        self.assertNotIn('items',other.snapshot())
        self.assertEqual(other.action(dict(action='delete',id=item['id']))['items'],[])

    def test_double_is_armed_token_scoped_and_listen_is_locked(self):
        self.board._feed('PW PAD CAP')
        self.feed(['DOUBLE 12345678','READY 12345678','DOUBLE 00000000','DOUBLE 12345678',
                   'DOUBLE 12345678','LISTEN 12345678 PAD_ROOM','DOUBLE 12345678',
                   'FILE 12345678','CLEAN 12345678'])
        self.mock.write.assert_any_call(b'PW VOICE MODE ROOM\n')
        self.assertEqual(self.store.mode,'room')
        item, = wait(self.store)
        self.assertEqual(item['mode'],'room')
        self.assertEqual([s['role'] for s in item['steps']], ['提案','评审','交付'])
        self.assertEqual(self.ask.call_count,3)
        self.say.say_chat.assert_called_once_with('模型输出')
        self.board._feed('PW BOOT PocketWorker 1.5 / F413ZH')
        self.assertFalse(self.board.snapshot()['padCapture'])

    def test_room_double_round_trip_same_lease_no_recording(self):
        self.store.toggle()
        self.board._feed('PW PAD CAP')
        clock = [time.monotonic()]
        def gestures():
            yield 'READY 12345678'
            yield 'DOUBLE 12345678'
            self.assertEqual(self.store.mode, 'note')
            clock[0] += 2
            yield 'DOUBLE 12345678'
        # Keep the timestamps in Board._feed and Voice._session on one clock.
        with patch('time.monotonic', side_effect=lambda: clock[0]):
            self.feed(gestures())
        self.assertEqual(self.store.mode, 'room')
        self.assertEqual([c.args[0] for c in self.say.say.call_args_list],
                         ['回到语音笔记。', '进入讨论室。'])
        self.assertEqual(wait(self.store), [])
        self.voice._asr.assert_not_called()
        self.ask.assert_not_called()

    def test_no_cap_no_pad_and_no_clean_no_delivery(self):
        self.feed(['READY 12345678','DOUBLE 12345678','LISTEN 12345678 PAD_ROOM','FILE 12345678'])
        self.assertEqual(self.store.mode,'note')
        self.board._feed('PW PAD CAP')
        self.feed(['READY 12345678','LISTEN 12345678 PAD_NOTE','FILE 12345678','ERROR 12345678 CLEANUP'])
        self.assertEqual(wait(self.store),[])
        self.ask.assert_not_called()
        self.voice._asr.assert_not_called()
        with self.assertRaises(ValueError):
            self.board.voice_send(self.board.voice_session(),'MODE ROOM\nPW DIAG')

    def test_stale_mode_does_not_send_to_extra_seats(self):
        self.store.toggle()
        self.board._feed('PW PAD CAP')
        self.feed(['READY 12345678','LISTEN 12345678 PAD_NOTE','FILE 12345678','CLEAN 12345678'])
        item, = wait(self.store)
        self.assertEqual((item['mode'],item['status']),('note','error'))
        self.assertIn('模式切换',item['issue'])
        self.ask.assert_not_called()
        with self.assertRaises(ValueError):
            self.store.action(dict(action='submit',mode='note',text='不应提交'))

    def test_stale_room_after_exit_is_local_only(self):
        self.board._feed('PW PAD CAP')
        self.feed(['READY 12345678','LISTEN 12345678 PAD_ROOM','FILE 12345678','CLEAN 12345678'])
        item, = wait(self.store)
        self.assertEqual((item['mode'],item['status'],item['steps']),('note','error',[]))
        self.ask.assert_not_called()

    def test_link_loss_after_clean_keeps_transcript_without_model_submission(self):
        self.board._feed('PW PAD CAP')
        def asr(wave):
            self.board._feed('PW BOOT PocketWorker 1.5 / F413ZH')
            return '写下周五的想法'
        self.voice._asr.side_effect = asr
        self.feed(['READY 12345678','LISTEN 12345678 PAD_NOTE','FILE 12345678','CLEAN 12345678'])
        item, = wait(self.store)
        self.assertEqual((item['text'],item['status']),('写下周五的想法','error'))
        self.assertIn('设备已断开',item['issue'])
        self.ask.assert_not_called()
        self.voice.chat.control.assert_not_called()

    def test_retry_queue_full_preserves_excerpt(self):
        self.store.submit('不要发送密码',self.store.capture())
        item, = wait(self.store)
        self.assertTrue(item['result'].startswith('本机摘录'))
        with patch('web.workspace._QUEUE_LIMIT',0), self.assertRaisesRegex(ValueError,'未改动'):
            self.store.action(dict(action='retry',id=item['id']))
        self.assertEqual(wait(self.store),[item])
        self.ask.assert_not_called()

    def test_topic_and_history_ordering(self):
        self.store.submit('笔记秘密',self.store.capture())
        self.store.toggle()
        for i in range(5):
            self.store.submit('问题'+str(i),self.store.capture())
        rows = wait(self.store)
        self.assertEqual(len(rows),6)
        material=json.loads(self.ask.call_args.args[1][-1]['content'])
        self.assertEqual([r['question'] for r in material['最近问答']], ['问题1','问题2','问题3'])
        self.assertNotIn('笔记秘密',str(material))
        self.store.action(dict(action='new'))
        self.store.submit('不继承',self.store.capture())
        wait(self.store)
        self.assertEqual(json.loads(self.ask.call_args.args[1][-1]['content'])['最近问答'],[])

    def test_interrupted_not_resent_after_restart(self):
        self.store.submit('第一条',self.store.capture())
        saved = wait(self.store)[0]
        saved['status']='running'
        self.store.close()
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE entries SET data=?',(json.dumps(saved),))
        other = self.open()
        item, = wait(other)
        self.assertEqual(item['status'],'error')
        self.assertEqual(self.ask.call_count,1)
        other.action(dict(action='retry',id=item['id']))
        self.assertEqual(wait(other)[0]['status'],'done')
        self.assertEqual(self.ask.call_count,2)

    def test_raw_first_cancel_delete_and_no_late_result(self):
        started = threading.Event()
        release = threading.Event()
        def slow(*args):
            started.set()
            release.wait(2)
            return '迟来的回复'
        self.ask.side_effect = slow
        self.store.toggle()
        self.store.submit('等一下',self.store.capture())
        self.assertTrue(started.wait(1))
        item = self.store.snapshot(True)['items'][0]
        self.assertEqual(item['text'],'等一下')
        self.assertEqual(self.store.display(),'THINK')
        self.store.action(dict(action='cancel',id=item['id']))
        self.assertEqual(wait(self.store)[0]['status'],'error')
        self.store.action(dict(action='delete',id=item['id']))
        release.set()
        self.store.close()
        self.assertEqual(wait(self.open()),[])
        self.say.say_chat.assert_not_called()

    def test_database_symlink_fail_closed(self):
        self.store.close()
        original = self.path.with_suffix('.bak')
        self.path.rename(original)
        self.path.symlink_to(original)
        other = self.open()
        self.assertTrue(other.snapshot()['issue'])
        with self.assertRaises(ValueError):
            other.submit('不要写入链接',other.capture())

    def test_silence_prompt_is_retained_after_ready(self):
        self.board._feed('PW PAD CAP')
        self.voice._asr.side_effect = ValueError('没听清')
        self.feed(['READY 12345678','LISTEN 12345678 PAD_NOTE','FILE 12345678','CLEAN 12345678'])
        self.voice._status('ready')
        self.assertEqual(self.voice.snapshot()['padIssue'],'没听清')
        self.voice._status('listen',source='PAD')
        self.assertEqual(self.voice.snapshot()['padIssue'],'')
        self.ask.assert_not_called()

    def test_long_asr_chunks_preserve_samples_and_reject_overrun(self):
        asr = Speech.__new__(Speech)
        asr._engine = engine = Mock()
        engine.create_stream.return_value.result.text = '一段'
        def wav(seconds):
            buf = io.BytesIO()
            with wave.open(buf,'wb') as f:
                f.setparams((1,2,16000,0,'NONE','NONE'))
                f.writeframes(b'\x01\x02\xff\xfd' * (8000*seconds))
            return buf.getvalue()
        parts = asr(wav(60)).splitlines()
        self.assertGreaterEqual(len(parts),4)
        calls = engine.create_stream.return_value.accept_waveform.call_args_list
        self.assertEqual(len(calls),len(parts))
        self.assertEqual(sum(len(c.args[1])-6000 for c in calls),60*16000)
        with self.assertRaises(ValueError):
            asr(wav(63))


class PrivateHttp(unittest.TestCase):
    setUp = test_ticket_http.TicketHttpTests.setUp
    call = test_ticket_http.TicketHttpTests.call

    def test_loopback_only(self):
        path='/api/workspace'
        store = Workspace(None,self.path.with_suffix('.db'),Relay(self.path.with_suffix('.cfg'),lambda c:c,Mock(return_value='摘要内容')))
        self.srv.app.workspace=store
        self.addCleanup(store.close)
        payload = dict(action='submit',text='测试记录',mode='note')
        self.assertEqual(self.call(payload,route=path,Origin='http://other.invalid')[0],403)
        self.assertEqual(self.call(payload,route=path)[0],200)
        self.assertEqual(wait(store)[0]['result'],'摘要内容')
        self.assertEqual(self.call(route=path)[1]['items'][0]['text'],'测试记录')
        self.assertNotIn('测试记录',str(self.call(route='/api/state')[1]))
        self.assertEqual(self.call(dict(action='mode',mode='bad'),route=path)[0],400)
        self.srv.lan=True
        cookie={'Cookie':'pw_console='+self.srv.app.token}
        self.assertNotIn('workspace',self.call(route='/api/state',**cookie)[1])
        self.assertEqual(self.call(route=path,**cookie)[0],403)
        self.assertEqual(self.call(payload,route=path,**cookie)[0],403)
