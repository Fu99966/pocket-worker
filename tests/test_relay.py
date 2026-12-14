"""Synthetic discussions, temporary configuration and local stand-in models only."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, call

from web.model_choice import Choice, main, room_path
from web.models import ModelError
from web.relay import Relay


class RelayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'config' / 'model.json'
        self.probe = Mock(side_effect=lambda choice: choice)
        self.respond = Mock(side_effect=['先写开头', '补充预算', '定稿'])
        self.cancel = threading.Event()
        self.events = []
        self.relay = Relay(self.path, self.probe, self.respond)

    def select(self, *args, expected=0):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main(list(args), path=self.path)
        self.assertEqual(code, expected, output.getvalue())
        return output.getvalue()

    def discuss(self, question='写一篇社团招募稿', history=None, capture=None):
        return self.relay.discuss(question, history or [], self.events.append, self.cancel, capture)

    def test_default_same_model_explicit_roles_no_files_or_requests_until_submit(self):
        self.assertIn('跟随主模型', self.select('room', 'status'))
        status = self.relay.snapshot()
        self.assertTrue(status['enabled'])
        self.assertFalse(status['multi'])
        self.assertEqual([s['role'] for s in status['seats']], ['提案', '评审', '交付'])
        self.assertTrue(all(s['inherited'] for s in status['seats']))
        self.assertFalse(self.path.parent.exists())
        self.probe.assert_not_called()
        self.respond.assert_not_called()
        self.assertEqual(self.discuss(), '定稿')
        self.assertEqual(self.probe.call_args_list, [call(Choice('codex', 'Codex'))] * 3)
        self.assertEqual([(e['role'], e['state']) for e in self.events],
                         [(r, s) for r in ('提案', '评审', '交付') for s in ('running', 'done')])

    def test_causal_three_model_handoff_followup_and_history_scope(self):
        self.select('codex', 'model-a')
        self.select('room', 'review', 'ollama', 'local:4b')
        self.select('room', 'deliver', 'codex', 'model-b')
        status = self.relay.snapshot()
        self.assertTrue(status['multi'])
        self.assertEqual(status['summary'], 'model-a')
        self.assertEqual([s['inherited'] for s in status['seats']], [True, False, False])
        previous = [dict(question=f'问题{i}', answer=f'回答{i}', notes='不应发送') for i in range(4)]
        self.assertEqual(self.discuss('精简一下', previous), '定稿')
        self.assertEqual(self.probe.call_args_list, [call(Choice('codex', 'model-a')),
                         call(Choice('ollama', 'local:4b')), call(Choice('codex', 'model-b'))])
        expected = {'本轮要求': '精简一下',
                    '最近问答': [dict(question=f'问题{i}', answer=f'回答{i}') for i in range(1, 4)]}
        for index, role in enumerate(('提案', '评审', '交付')):
            args = self.respond.call_args_list[index].args
            system, message = args[1]
            self.assertEqual(system['role'], 'system')
            self.assertIn('你负责' + role, system['content'])
            self.assertEqual(message['role'], 'user')
            self.assertEqual(json.loads(message['content']), expected)
            expected[role] = self.events[index * 2 + 1]['text']
        self.select('room', 'review', 'default')
        self.assertTrue(self.relay.snapshot()['seats'][1]['inherited'])
        self.select('codex', 'model-b')
        self.assertFalse(self.relay.snapshot()['multi'])

    def test_only_the_current_transcript_goes_to_primary_model(self):
        self.select('room', 'review', 'ollama', 'local:4b')
        self.respond.side_effect = ['周五排练']
        text = '帮我记一下，周五排练。'
        self.assertEqual(self.relay.summarize(text, self.cancel), '周五排练')
        self.probe.assert_called_once_with(Choice('codex', 'Codex'))
        system, message = self.respond.call_args.args[1]
        self.assertIn('整理这条语音笔记', system['content'])
        self.assertEqual(json.loads(message['content']), {'转写': text})

    def test_off_globally_disables_even_explicit_seats_and_extracts_actions(self):
        self.select('room', 'review', 'ollama', 'local:4b')
        self.select('off')
        status = self.relay.snapshot()
        self.assertFalse(status['enabled'])
        self.assertEqual(status['summary'], '本机摘录')
        text = '嗯，展览主题是海。展览主题是海。随口说说。今天天晴。明天要交初稿。周五确定布展。'
        self.assertEqual(self.relay.summarize(text, self.cancel),
                         '本机摘录 · 展览主题是海。 明天要交初稿。 周五确定布展。')
        with self.assertRaisesRegex(ValueError, '关闭'):
            self.discuss()
        self.probe.assert_not_called()
        self.respond.assert_not_called()

    def test_main_switch_never_sends_to_an_old_cloud_seat_even_after_off_on(self):
        self.select('room', 'review', 'codex', 'cloud-review')
        self.assertTrue(self.relay.snapshot()['multi'])
        self.select('ollama', 'local:4b')
        self.assertTrue(all(s['inherited'] for s in self.relay.snapshot()['seats']))
        self.assertEqual(self.discuss(), '定稿')
        self.assertEqual(self.probe.call_args_list, [call(Choice('ollama', 'local:4b'))] * 3)
        self.select('room', 'review', 'codex', 'cloud-review')
        self.assertTrue(self.relay.snapshot()['multi'])
        self.select('off')
        self.select('ollama', 'local:4b')
        self.assertFalse(self.relay.snapshot()['multi'])
        self.assertNotIn('cloud-review', self.select('room', 'status'))
        self.select('room', 'review', 'default')
        self.assertFalse(room_path(self.path, 'review').exists())

    def test_offline_note_and_malformed_seat_do_not_silently_switch_models(self):
        self.probe.side_effect = ModelError('未登录')
        self.assertEqual(self.relay.summarize('明天录音', self.cancel), '本机摘录 · 明天录音')
        self.select('room', 'review', 'codex', 'model-c')
        seat = room_path(self.path, 'review')
        self.assertEqual(seat.stat().st_mode & 0o777, 0o600)
        unbound = json.loads(seat.read_text())
        del unbound['for_main']
        seat.write_text(json.dumps(unbound))
        self.assertFalse(self.relay.snapshot()['enabled'])
        seat.write_text('private-marker')
        self.assertFalse(self.relay.snapshot()['enabled'])
        with self.assertRaisesRegex(ValueError, '房间模型配置'):
            self.discuss()
        self.select('room', 'review', 'default', expected=2)
        self.assertEqual(seat.read_text(), 'private-marker')
        self.respond.assert_not_called()

    def test_private_input_and_private_intermediate_text_never_forwarded(self):
        for text in ('号码是一二三四五六七八九幺两', '密码是…', 'SK-abcdefghijkl', 'api key'):
            with self.subTest(text=text):
                self.assertTrue(self.relay.summarize(text, self.cancel).startswith('本机摘录 · '))
                with self.assertRaisesRegex(ValueError, '凭据'):
                    self.discuss(text)
        self.probe.assert_not_called()
        self.respond.side_effect = ['口令是…']
        with self.assertRaisesRegex(ValueError, '停止传递'):
            self.discuss(history=[dict(question='密钥是什么', answer='不能说')])
        self.assertEqual(self.respond.call_count, 1)
        self.assertNotIn('密钥', self.respond.call_args.args[1][-1]['content'])
        self.assertEqual(self.events[-1]['state'], 'error')
        self.assertNotIn('口令是', self.events[-1]['text'])

    def test_review_failure_keeps_proposal_and_stops_before_delivery(self):
        self.respond.side_effect = ['提案正文', RuntimeError('private-marker')]
        with self.assertRaisesRegex(ValueError, '没有收到模型回复'):
            self.discuss()
        self.assertEqual(self.respond.call_count, 2)
        self.assertEqual(self.events[1]['text'], '提案正文')
        self.assertEqual(self.events[-1]['role'], '评审')
        self.assertEqual(self.events[-1]['state'], 'error')
        self.assertNotIn('private-marker', str(self.events))

    def test_cancellation_and_model_change_around_probe_or_answer_fail_closed(self):
        version = self.relay.capture()
        self.select('room', 'review', 'codex', 'model-c')
        with self.assertRaisesRegex(ValueError, '改变'):
            self.discuss(capture=version)
        self.assertEqual(self.relay.summarize('换模型', self.cancel, version), '本机摘录 · 换模型')
        self.probe.assert_not_called()

        def switch(choice):
            self.select('off')
            self.select('codex')
            return choice
        self.probe.side_effect = switch
        with self.assertRaisesRegex(ValueError, '改变'):
            self.discuss()
        self.respond.assert_not_called()
        self.probe.side_effect = lambda choice: choice

        def cancel(*args):
            self.cancel.set()
            return '丢弃这个迟到的结果'
        self.respond.side_effect = cancel
        with self.assertRaisesRegex(ValueError, '取消'):
            self.discuss()
        self.assertNotIn('迟到', str(self.events))
        with self.assertRaisesRegex(ValueError, '取消'):
            self.relay.summarize('不应被处理', self.cancel)
        self.assertEqual(self.respond.call_count, 1)

    def test_invalid_room_command_does_not_overwrite_existing_choice(self):
        self.select('room', 'propose', 'codex', 'model-a')
        version = self.relay.capture()
        for args in (('propose', 'codex', '--token'), ('review', 'codex', '../bad'),
                     ('../../bad', 'codex'), ('deliver', 'command', '名字', 'relative'),
                     ('propose', 'codex', 'bad;echo'), ('review', 'off')):
            self.select('room', *args, expected=2)
            self.assertEqual(self.relay.capture(), version)

    def test_real_subprocess_handoff_uses_only_stdin_and_hides_paths(self):
        for i, program in enumerate(("print('初稿')", "print(data['提案']+'有些长')",
                                     "print(data['评审']+'，因此删去两句')")):
            path = self.root / ('private-adapter-' + str(i))
            path.write_text('#!/usr/bin/env python3\nimport json,sys\n'
                            'messages=json.load(sys.stdin)["messages"]\n'
                            'data=json.loads(messages[-1]["content"])\n' + program + '\n')
            path.chmod(0o700)
            self.select('room', ('propose', 'review', 'deliver')[i], 'command', f'角色{i}', str(path))
        self.relay = Relay(self.path)
        self.assertEqual(self.discuss(), '初稿有些长，因此删去两句')
        self.assertNotIn('private-adapter', str(self.relay.snapshot()) + str(self.events))
