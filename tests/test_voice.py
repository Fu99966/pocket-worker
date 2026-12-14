"""Isolated console and push-to-talk tests. No real serial, speaker or microphone."""
from collections import deque
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from web.board import Board
from web.voice import Voice, VoiceIOError
from web.voice_tasks import VoiceTasks
import test_ticket_http


class PTTTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.board._device = self.link = Mock()
        self.link.write.side_effect = lambda b: len(b)
        self.board._feed('PW RUN ms=1234 OLED=3C pad=317/1 B1=0 page=0 live=5 fail=0 '
                         'pending=0 demo=0 busy=0 status=none release=test')
        self.board._feed('PW WX STATE OFF NONE 0')
        self.board._feed('PW VOICE CAP')
        self.epoch = self.board.voice_session()
        self.stop = threading.Event()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tasks = VoiceTasks(Path(self.tmp.name)/'voice.json',Mock())
        self.read = Mock(return_value=b'test')
        self.speaker = Mock()
        self.voice = Voice(self.board, Mock(), self.tasks, self.speaker, self.read)
        self.voice.tickets.snapshot.return_value = {'items': []}
        self.voice._asr = Mock(return_value='十分钟后提醒我喝水')

    def session(self, events):
        events = deque(events)
        def next_event(epoch, timeout):
            if not events:
                self.stop.set()
                return
            event=events.popleft()
            self.board._feed('PW VOICE ' + event)
            return Board.voice_next(self.board,epoch,0)
        with patch('web.voice.secrets.token_hex',side_effect=lambda n:'12345678' if n == 4 else '1'*24), \
                patch.object(self.board,'voice_next',side_effect=next_event):
            self.voice._session(self.stop,self.epoch)

    def test_physical_sequence_only(self):
        self.session(['READY 12345678','FILE 12345678','LISTEN 12345678',
                      'FILE aabbccdd','FILE 12345678','FILE 12345678','CLEAN 12345678'])
        self.read.assert_called_once_with('12345678')
        self.voice._asr.assert_called_once_with(b'test')
        self.assertEqual([x['title'] for x in self.tasks.snapshot()],['喝水'])
        self.assertEqual([c.args[0] for c in self.link.write.call_args_list],
            [b'PW VOICE ARM 12345678\n',b'PW VOICE DONE 12345678\n',b'PW VOICE OK\n'])
        self.assertNotIn('voice',self.board.snapshot())
        self.assertEqual(self.board.snapshot()['wechat']['state'],'off')

    def test_drop_missing_clean(self):
        self.session(['READY 12345678','LISTEN 12345678','FILE 12345678','ERROR 12345678 CLEANUP'])
        self.voice._asr.assert_not_called()
        self.assertFalse(self.tasks.snapshot())

    def test_missing_audio_still_signals_done(self):
        self.read.side_effect = VoiceIOError('读取失败')
        self.session(['READY 12345678','LISTEN 12345678','FILE 12345678','CLEAN 12345678'])
        self.link.write.assert_any_call(b'PW VOICE DONE 12345678\n')
        self.link.write.assert_called_with(b'PW VOICE FAIL\n')
        self.voice._asr.assert_not_called()

    def test_missing_down_and_unknown_command(self):
        self.session(['FILE 12345678','READY 12345678','FILE 12345678','CLEAN 12345678'])
        self.read.assert_not_called()
        self.voice._asr.return_value='帮我自动下单'
        self.assertFalse(self.voice._execute(b'test'))
        self.assertFalse(self.tasks.snapshot())

    def test_stale_connection_rejected(self):
        self.assertIsNotNone(self.epoch)
        with self.assertRaises(ValueError):
            self.board.voice_send(self.epoch,'ARM aaaaaaaa\nPW KEY')
        self.board._feed('PW BOOT PocketWorker 1.2 / F413ZH')
        self.assertIsNone(self.board.voice_session())
        with self.assertRaises(ValueError):
            self.board.voice_send(self.epoch,'ARM 12345678')
        self.link.write.assert_not_called()


class VoiceHTTP(unittest.TestCase):
    setUp = test_ticket_http.TicketHttpTests.setUp
    call = test_ticket_http.TicketHttpTests.call

    def test_only_local_for_result_and_cancellation(self):
        v = self.srv.app.voice = Mock()
        v.snapshot.return_value = {'reply':'仅供本机'}
        path='/api/voice/cancel'
        data={'id':'1'*24}
        self.assertIn('voice',self.call(route='/api/state')[1])
        self.assertEqual(self.call(data,path,Origin='http://example.org')[0],403)
        self.assertEqual(self.call({'record':True},path)[0],400)
        self.srv.lan=True
        cookie={'Cookie':'pw_console='+self.srv.app.token}
        self.assertNotIn('voice',self.call(route='/api/state',**cookie)[1])
        self.assertEqual(self.call(data,path,**cookie)[0],403)
        v.tasks.cancel.assert_not_called()
        self.srv.lan=False
        self.assertEqual(self.call(data,path)[0],200)
        v.tasks.cancel.assert_called_once_with('1'*24)
