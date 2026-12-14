"""Offline transports. Only temporary Python stand-ins and mocked loopback HTTP."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import ANY, patch

from web import models
from web.model_choice import Choice


class ModelTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cancel = threading.Event()
        self.messages = [
            {'role': 'user', 'content': '我喜欢蓝色。'},
            {'role': 'assistant', 'content': '记住了。'},
            {'role': 'user', 'content': '我喜欢什么颜色？\n$(echo test)'},
        ]
        self.codex = Choice('codex', 'Codex')
        self.ollama = Choice('ollama', 'qwen3:4b')
        self.start_patch(patch.dict(os.environ, {
            'HOME': work.name, 'CODEX_HOME': str(self.root / 'mock-codex'),
            'OPENAI_API_KEY': 'private-marker', 'LOCAL_KEY': 'private-marker',
        }))
        self.start_patch(patch.object(models, '_CODEX_BINS', ()))
        self.which = self.start_patch(patch.object(models.shutil, 'which', return_value=None))
        self.http = self.start_patch(patch.object(models.http.client, 'HTTPConnection'))
        self.connection = self.http.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def start_patch(self, replacement):
        self.addCleanup(replacement.stop)
        return replacement.start()

    def program(self, source):
        exe = self.root / '适配器 test;print'
        exe.write_text('#!/usr/bin/env python3\nimport sys, os, json, time\n' + source,
                       encoding='utf-8')
        exe.chmod(0o700)
        return Choice('command', '测试', str(exe))

    def ask(self, choice):
        return models.ask(choice, self.messages, self.cancel)

    def test_command_receives_only_stdin_in_an_empty_temporary_directory(self):
        choice = self.program("""
print(json.dumps(dict(args=sys.argv, data=json.load(sys.stdin), files=os.listdir('.'),
                      cwd=os.getcwd(), leaked=[k for k in ('OPENAI_API_KEY', 'LOCAL_KEY',
                                                         'CODEX_HOME') if k in os.environ])))
""")
        with patch.object(subprocess, 'Popen', wraps=subprocess.Popen) as popen:
            self.assertEqual(models.connect(choice), choice)
            popen.assert_not_called()
            result = json.loads(self.ask(choice))
            self.assertFalse(popen.call_args.kwargs.get('shell'))
        self.assertEqual(result['args'], [choice.executable])
        self.assertEqual(result['data'], {'messages': self.messages})
        self.assertEqual(result['files'], [])
        self.assertEqual(result['leaked'], [])
        self.assertFalse(Path(result['cwd']).exists())

    def test_command_failures_do_not_echo_raw_errors_or_partial_output(self):
        for source in ("print('private-marker', file=sys.stderr); print('private-marker'); sys.exit(3)",
                       "print('  ')", "sys.stdout.buffer.write(b'\\xff')",
                       f"print('x' * {models._LIMIT + 1})"):
            with self.subTest(source=source), self.assertRaises(models.ModelError) as ctx:
                self.ask(self.program('sys.stdin.read()\n' + source))
            self.assertNotIn('private-marker', str(ctx.exception))
        answer = self.ask(self.program("sys.stdin.read(); print('蓝' * 2600)"))
        self.assertEqual(answer, '蓝' * 2399 + '…')

    def test_cancel_before_spawn_and_during_wait_reaps_process(self):
        choice = self.program('time.sleep(4)')
        self.cancel.set()
        with patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaises(models.ModelError):
                self.ask(choice)
            spawn.assert_not_called()
        self.cancel.clear()
        processes = []
        original = subprocess.Popen

        def start(*args, **kwargs):
            processes.append(original(*args, **kwargs))
            self.cancel.set()
            return processes[-1]

        with patch.object(subprocess, 'Popen', side_effect=start):
            with self.assertRaisesRegex(models.ModelError, '结束'):
                self.ask(choice)
        self.assertIsNotNone(processes[0].poll())

    def test_timeout_reaps_stalled_process(self):
        choice = self.program('sys.stdin.read(); time.sleep(4)')
        with patch.object(models, '_TIMEOUT', .15):
            with self.assertRaisesRegex(models.ModelError, '超时'):
                self.ask(choice)

    def test_codex_discovery_and_login_fail_closed(self):
        with self.assertRaisesRegex(models.ModelError, '没有找到'):
            models.connect(self.codex)
        self.which.return_value = self.program('sys.exit(1)').executable
        with self.assertRaisesRegex(models.ModelError, '未登录'):
            models.connect(self.codex)
        with patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('mock', 5)):
            with self.assertRaises(models.ModelError):
                models.connect(self.codex)
        self.http.assert_not_called()

    def test_fake_codex_login_and_streamed_answer(self):
        args_path = self.root / 'args.json'
        fake = self.program(f"""
assert 'OPENAI_API_KEY' not in os.environ and 'LOCAL_KEY' not in os.environ
assert os.environ['CODEX_HOME'] == {os.environ['CODEX_HOME']!r}
if sys.argv[1:] == ['login', 'status']:
    assert sys.stdin.read() == ''
    sys.exit(0)
with open({str(args_path)!r}, 'w') as record:
    json.dump([sys.argv[1:], sys.stdin.read()], record)
print(json.dumps(dict(type='item.completed', item=dict(type='reasoning', text='private-marker'))))
print(json.dumps(dict(type='item.completed', item=dict(type='agent_message', text='蓝色。'))))
print(json.dumps(dict(type='turn.completed')))
""")
        self.which.return_value = fake.executable
        connected = models.connect(self.codex)
        self.assertEqual(connected, Choice('codex', 'Codex', fake.executable))
        self.assertFalse(args_path.exists())
        self.assertEqual(self.ask(connected), '蓝色。')
        args, prompt = json.loads(args_path.read_text())
        self.assertEqual((args[0], args[-1]), ('exec', '-'))
        for flag in ('--json', '--ephemeral', '--ignore-user-config', 'web_search="disabled"'):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index('--sandbox') + 1], 'read-only')
        self.assertIn('shell_tool', [args[i+1] for i, a in enumerate(args) if a == '--disable'])
        self.assertNotIn(self.messages[-1]['content'], args)
        self.assertEqual(json.loads(prompt.splitlines()[-1]), self.messages)

    def test_codex_custom_model_and_role_are_forwarded_without_changing_read_only_mode(self):
        self.which.return_value = self.program("sys.exit(0)").executable
        client = models.connect(Choice('codex', 'test-mini'))
        self.assertEqual(client.name, 'test-mini')
        messages = [dict(role='system', content='你负责评审。'), self.messages[-1]]
        stream = ('{"type":"item.completed","item":{"type":"agent_message","text":"评审完成"}}\n'
                  '{"type":"turn.completed"}')
        with patch.object(models, '_run', return_value=stream) as run:
            self.assertEqual(models.ask(client, messages, self.cancel), '评审完成')
        argv, payload, *_ = run.call_args.args
        self.assertEqual(argv[argv.index('--model') + 1], 'test-mini')
        self.assertEqual(argv[argv.index('--sandbox') + 1], 'read-only')
        self.assertIn('--ephemeral', argv)
        prompt = payload.decode()
        self.assertTrue(prompt.startswith('你负责评审。'))
        self.assertNotIn(models._SYSTEM, prompt)
        self.assertEqual(json.loads(prompt.splitlines()[-1]), messages[1:])

    def test_ollama_explicit_role_replaces_default_voice_style(self):
        messages = [dict(role='system', content='你负责提案。'), self.messages[-1]]
        self.response.read.return_value = b'{"done":true,"message":{"content":"draft"}}'
        self.assertEqual(models.ask(self.ollama, messages, self.cancel), 'draft')
        body = self.connection.request.call_args.args[2]
        self.assertEqual(json.loads(body)['messages'], messages)

    def test_codex_rejects_incomplete_failed_or_malformed_events(self):
        reply = json.dumps(dict(type='item.completed', item=dict(type='agent_message',
                                                                  text='private-marker')))
        for raw in ('bad JSON', '[]', reply, reply + '\n{"type":"turn.failed"}',
                    '{"type":"turn.completed"}'):
            with self.subTest(raw=raw), patch.object(models, '_run', return_value=raw):
                with self.assertRaises(models.ModelError) as ctx:
                    self.ask(self.codex)
                self.assertNotIn('private-marker', str(ctx.exception))

    def test_ollama_discovery_and_chat_are_loopback_only(self):
        self.response.read.return_value = b'{"models":[{"name":"qwen3:4b"}]}'
        self.assertEqual(models.connect(self.ollama), self.ollama)
        self.http.assert_called_once_with('127.0.0.1', 11434, timeout=ANY)
        self.connection.request.assert_called_once_with('GET', '/api/tags', None, ANY)
        self.connection.close.assert_called_once()
        self.response.read.return_value = b'{"done":true,"message":{"content":"  blue  "}}'
        self.assertEqual(self.ask(self.ollama), 'blue')
        self.http.assert_called_with('127.0.0.1', 11434, timeout=ANY)
        method, endpoint, body, _ = self.connection.request.call_args.args
        self.assertEqual((method, endpoint), ('POST', '/api/chat'))
        payload = json.loads(body)
        self.assertEqual(payload['model'], self.ollama.name)
        self.assertFalse(payload['stream'])
        self.assertEqual(payload['messages'][0]['role'], 'system')
        self.assertEqual(payload['messages'][1:], self.messages)
        self.assertEqual(self.connection.close.call_count, 2)

    def test_ollama_missing_redirect_invalid_timeout_and_partial_reply(self):
        self.response.read.return_value = b'{"models":[]}'
        with self.assertRaises(models.ModelError):
            models.connect(self.ollama)
        for status, raw in ((307, b'private-marker'), (200, b'[]'), (200, b'private-marker'),
                            (200, b'x' * (models._LIMIT + 1)),
                            (200, b'{"done":"false","message":{"content":"private-marker"}}'),
                            (200, b'{"done":false,"message":{"content":"private-marker"}}')):
            self.response.status = status
            self.response.read.return_value = raw
            with self.subTest(status=status), self.assertRaises(models.ModelError) as ctx:
                self.ask(self.ollama)
            self.assertNotIn('private-marker', str(ctx.exception))
        self.connection.getresponse.side_effect = TimeoutError('private-marker')
        with self.assertRaises(models.ModelError) as ctx:
            self.ask(self.ollama)
        self.assertNotIn('private-marker', str(ctx.exception))
        self.assertEqual(self.connection.close.call_count, self.http.call_count)
        self.assertEqual(self.connection.request.call_count, 8)

    def test_ollama_late_answer_discarded_after_reset(self):
        def late_reply(_limit):
            self.cancel.set()
            return b'{"done":true,"message":{"content":"private-marker"}}'

        self.response.read.side_effect = late_reply
        with self.assertRaisesRegex(models.ModelError, '结束'):
            self.ask(self.ollama)
        self.connection.close.assert_called_once()

    def test_off_and_cancelled_ollama_do_not_launch_any_transport(self):
        self.cancel.set()
        with self.assertRaises(models.ModelError):
            self.ask(self.ollama)
        self.cancel.clear()
        with self.assertRaises(models.ModelError):
            models.connect(Choice('off', '已关闭'))
        with self.assertRaises(models.ModelError):
            self.ask(Choice('off', '已关闭'))
        self.http.assert_not_called()
        self.which.assert_not_called()
