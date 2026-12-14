"""Voice -> model -> answer using fake audio/CLI and a private temporary config."""
import contextlib
import io
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import Mock

from web.chat import Conversation
from web.model_choice import main
from web.models import ModelError
from web.room import Room
from web.voice import Voice
from web.voice_tasks import VoiceTasks
import test_voice
import test_ticket_http


class DialogTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.path = self.root/'choice.json'
        self.probe = Mock(side_effect=lambda c:c)
        self.respond = Mock(return_value='你好。')
        self.speaker = Mock()
        self.chat = Conversation(self.speaker, self.path, self.probe, self.respond)
        self.addCleanup(self.chat.close)
        self.chat.refresh()
        self.voice = Voice(Mock(), Mock(), VoiceTasks(self.root/'tasks.json',Mock()), self.speaker)
        self.voice.tickets.snapshot.return_value = {'items':[]}
        self.voice.board.snapshot.return_value = {'connected':True, 'live':1, 'fail':0}
        self.voice.chat = self.chat
        self.voice.room = Room(Mock(), Mock(),self.root/'spaces.json',probe=lambda:False)

    def choose(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(list(args),self.path),0)

    def say(self, text, capture=None):
        self.voice._asr = Mock(return_value=text)
        return self.voice._execute(b'unshared-recording',capture)

    def finish(self):
        self.chat._worker.join(timeout=2)
        self.assertFalse(self.chat._worker.is_alive())
        return self.chat.snapshot()

    def test_continuation_and_controls(self):
        self.assertTrue(self.say('你是什么模型'))
        self.speaker.say.assert_called_with('现在用的是Codex。')
        self.assertTrue(self.say('给我起个小名'))
        self.assertEqual(self.finish()['turns'],[dict(question='给我起个小名',answer='你好。')])
        self.assertTrue(self.say('再换一个'))
        self.finish()
        self.assertEqual(self.respond.call_args.args[1],[
            dict(role='user',content='给我起个小名'),dict(role='assistant',content='你好。'),
            dict(role='user',content='再换一个')])
        self.assertTrue(self.say('再说一遍'))
        self.assertEqual(self.speaker.say_chat.call_count,3)
        self.assertTrue(self.say('新对话'))
        self.assertFalse(self.chat.snapshot()['turns'])
        self.assertEqual(self.respond.call_count,2)
        self.assertTrue(self.say('圆周率为什么大于3.1'))
        self.finish()
        self.assertEqual(len(self.respond.call_args.args[1]),1)
        self.assertFalse(self.path.exists())

    def test_only_explicit_nonlocal_speech_routes(self):
        for text in ['现在几点了','设备状态','三分钟倒计时','最近有什么票','十分钟后提醒我喝水']:
            self.assertTrue(self.say(text))
        for text in ['一分钟后提醒我','三点提醒我拍视频','验证码是1234','一三八零零一三八零零零',
                     '汇报进度','我有一个密钥','', '微信绑定一下', '1.5分钟倒计时','。']:
            self.assertFalse(self.say(text), text)
        self.respond.assert_not_called()
        self.assertFalse(self.chat.snapshot()['turns'])
        self.assertTrue(self.say('介绍一座城市'))
        self.finish()
        self.assertEqual(self.respond.call_args.args[1],[dict(role='user',content='介绍一座城市')])

    def test_clear_while_thinking(self):
        entered, release = threading.Event(), threading.Event()
        def slow(*_):
            entered.set()
            release.wait(2)
            return '旧回答'
        self.respond.side_effect = slow
        self.assertTrue(self.say('刚才的问题'))
        self.assertTrue(entered.wait(1))
        state = self.chat.snapshot()
        self.assertEqual(state['stage'],'thinking')
        self.assertFalse(self.say('下一轮先别发'))
        self.assertEqual(self.respond.call_count,1)
        with self.assertRaises(ValueError):
            self.chat.reset(state['revision']-1)
        self.chat.reset(state['revision'])
        release.set()
        s = self.finish()
        self.assertFalse(s['pending'] or s['turns'])
        self.speaker.say_chat.assert_not_called()

    def test_switch_before_and_during_dispatch(self):
        self.assertTrue(self.say('之前的信息'))
        self.finish()
        previous = self.chat.capture()
        self.choose('ollama','test:1b')
        self.chat.refresh()
        self.assertFalse(self.say('换模型前录的内容', previous))
        self.assertFalse(self.chat.snapshot()['turns'])
        self.respond.side_effect=lambda *_: (self.choose('off') or '不允许旧答案')
        self.speaker.say_chat.reset_mock()
        self.assertTrue(self.say('新的内容'))
        self.assertEqual(self.finish()['provider'],'off')
        self.speaker.say_chat.assert_not_called()
        self.assertEqual(len(self.respond.call_args.args[1]),1)
        self.assertFalse(self.say('不会偷换到其他模型'))
        self.assertTrue(self.say('现在几点了'))
        self.choose('codex')
        self.chat.refresh()
        self.assertEqual(self.chat.snapshot()['name'],'Codex')
        self.assertFalse(self.chat.snapshot()['turns'])

    def test_fail_closed_and_recovery(self):
        self.path.write_text('bad config')
        self.assertFalse(self.say('这个不能发'))
        self.assertFalse(self.chat.snapshot()['ready'])
        self.respond.assert_not_called()
        self.path.unlink()
        self.probe.side_effect=ModelError('Codex 未登录。')
        self.chat.refresh()
        self.assertIn('未登录',self.chat.snapshot()['issue'])
        self.assertFalse(self.say('暂停发送'))
        self.respond.assert_not_called()
        self.choose('codex')
        self.probe.side_effect=lambda c:c
        self.chat.refresh()
        self.respond.side_effect=RuntimeError('private-marker')
        self.assertTrue(self.say('这次失败'))
        state=self.finish()
        self.assertEqual(state['stage'],'error')
        self.assertNotIn('private-marker',str(state))
        self.assertFalse(state['turns'])
        self.respond.side_effect=None
        self.assertTrue(self.say('重试'))
        self.assertEqual(self.finish()['stage'],'answered')
        self.assertEqual(len(self.respond.call_args.args[1]),1)

    def test_bounded_context(self):
        for i in range(10):
            self.assertTrue(self.say('问题'+str(i)))
            self.finish()
        self.assertEqual(len(self.chat.snapshot()['turns']),6)
        self.assertEqual(self.chat.snapshot()['turns'][0]['question'],'问题4')
        self.assertEqual(len(self.respond.call_args.args[1]),13)
        self.assertNotIn('executable',self.chat.snapshot())


class HardwareSequence(unittest.TestCase):
    setUp = test_voice.PTTTests.setUp
    session = test_voice.PTTTests.session

    def test_only_enter_model_after_clean_and_rearm_immediately(self):
        release=threading.Event()
        answer=Mock(side_effect=lambda *_: release.wait(2) and '回答')
        chat=self.voice.chat=Conversation(self.speaker,Path(self.tmp.name)/'m.json',lambda c:c,answer)
        self.addCleanup(chat.close)
        chat.refresh()
        self.voice._asr.return_value='你好'
        self.session(['READY 12345678','LISTEN 12345678','FILE 12345678','ERROR 12345678 CLEANUP'])
        answer.assert_not_called()
        self.stop.clear()
        self.session(['READY 12345678','LISTEN 12345678','FILE 12345678','CLEAN 12345678'])
        self.link.write.assert_called_with(b'PW VOICE OK\n')
        self.assertEqual(chat.snapshot()['stage'],'thinking')
        n = self.link.write.call_count
        release.set()
        chat._worker.join(timeout=2)
        self.assertEqual(n,self.link.write.call_count)
        self.speaker.say_chat.assert_called_once_with('回答')


class LocalOnly(unittest.TestCase):
    setUp=test_ticket_http.TicketHttpTests.setUp
    call=test_ticket_http.TicketHttpTests.call

    def test_local_chat_reset_only(self):
        c=self.srv.app.chat=Mock()
        c.snapshot.return_value = dict(revision=10,turns=[{'answer':'仅限本机'}])
        path='/api/chat/reset'
        body={'revision':10}
        self.assertIn('chat',self.call(route='/api/state')[1])
        self.assertEqual(self.call(body,path,Origin='https://example.invalid')[0],403)
        for b in [{}, {'revision':False},{'revision':10,'command':'noop'}]:
            self.assertEqual(self.call(b,path)[0],400)
        for p in ['/api/chat','/api/chat/submit','/api/chat/model']:
            self.assertEqual(self.call({'text':'hello'},p)[0],404)
        self.srv.lan=True
        cookie={'Cookie':'pw_console='+self.srv.app.token}
        self.assertNotIn('chat',self.call(route='/api/state',**cookie)[1])
        self.assertEqual(self.call(body,path,**cookie)[0],403)
        c.reset.assert_not_called()
        self.srv.lan=False
        self.assertEqual(self.call(body,path)[0],200)
        c.reset.assert_called_once_with(10)
        c.reset.side_effect=ValueError('private')
        self.assertEqual(self.call(body,path)[0],409)
        c.submit.assert_not_called()
