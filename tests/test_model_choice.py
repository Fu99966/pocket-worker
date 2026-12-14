"""Isolated model selection. No adapter, model service or user configuration."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from web.model_choice import Choice, main, read_choice


class ModelChoiceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.path = self.home / 'Library/Application Support/PocketWorker/model.json'

    def run_command(self, *args, expected=0):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = main(list(args), self.path)
        self.assertEqual(result, expected, output.getvalue())
        return output.getvalue()

    def test_default_help_and_status_do_not_create_files(self):
        current = read_choice(self.path)
        self.assertEqual(current, Choice('codex', 'Codex'))
        with self.assertRaises(FrozenInstanceError):
            current.provider = 'off'
        self.assertIn('Codex', self.run_command('status'))
        self.assertIn('messages', self.run_command('help'))
        self.assertFalse(self.path.parent.exists())

    def test_executable_entry_with_temporary_home(self):
        model = Path(__file__).resolve().parents[1] / 'model'
        for args, name in ((['ollama', 'qwen3:4b'], 'qwen3:4b'), (['status'], 'qwen3:4b'),
                           (['off'], '已关闭'), (['codex'], 'Codex')):
            proc = subprocess.run([str(model), *args], cwd=self.home, timeout=10,
                                  env={'HOME': str(self.home), 'PATH': os.environ['PATH']},
                                  capture_output=True, text=True, check=True)
            self.assertIn(name, proc.stdout)
            self.assertEqual(read_choice(self.path).name, name)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_command_never_runs_and_can_be_replaced_if_removed(self):
        exe = self.home / '本地 模型'
        exe.write_text('#!/bin/sh\nexit 1\n')
        self.run_command('command', '对话', str(exe), expected=2)
        exe.chmod(0o700)
        with patch('subprocess.Popen', side_effect=AssertionError('executed')):
            self.assertIn('可信', self.run_command('command', '对话', str(exe)))
            self.assertIn('对话', self.run_command('status'))
            self.assertEqual(read_choice(self.path), Choice('command', '对话', str(exe)))
        exe.unlink()
        with self.assertRaises(ValueError):
            read_choice(self.path)
        self.run_command('off')
        self.assertEqual(read_choice(self.path), Choice('off', '已关闭'))

    def test_invalid_or_extra_arguments_leave_selection_unchanged(self):
        self.run_command('off')
        before = self.path.read_bytes()
        link = self.home / 'alias'
        link.symlink_to('/bin/echo')
        for args in (('ollama', 'http://host'), ('ollama', 'qwen;echo'), ('ollama', '../q'),
                     ('command', '模型', './adapter'), ('command', '模型', str(link)),
                     ('command', '模型', str(self.home)), ('command', '模型', '/bin/sh'),
                     ('command', '模型', '/bin/echo', 'secret-key'), ('codex', '--token'),
                     ('command', '模型\nsecret-key', '/bin/echo'), ('other',)):
            with self.subTest(args=args):
                self.assertNotIn('secret-key', self.run_command(*args, expected=2))
                self.assertEqual(self.path.read_bytes(), before)

    def test_bad_config_never_defaults_or_overwrites(self):
        self.run_command('off')
        values = json.loads(self.path.read_bytes())
        for data in (b'[]', b'{"provider":', b'\xff', b'x' * 9000,
                     json.dumps(dict(values, key='secret-key')).encode(),
                     json.dumps(dict(values, executable='/bin/echo')).encode(),
                     b'{"provider":"off",' + self.path.read_bytes()[1:]):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                read_choice(self.path)
            self.assertNotIn('secret-key', self.run_command('status', expected=2))
            self.run_command('codex', expected=2)
            self.assertEqual(self.path.read_bytes(), data)

    def test_unsafe_file_directory_symlink_and_fifo(self):
        self.run_command('off')
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            read_choice(self.path)
        self.path.chmod(0o600)
        alias = self.home / 'alias'
        alias.symlink_to(self.path.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            read_choice(alias / self.path.name)
        saved = self.path.rename(self.home / 'saved')
        self.path.symlink_to(saved)
        for _ in range(2):
            with self.assertRaises(ValueError):
                read_choice(self.path)
            self.run_command('codex', expected=2)
            self.assertTrue(self.path.is_symlink())
            saved.unlink(missing_ok=True)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            read_choice(self.path)

    def test_failed_atomic_replace_preserves_previous_content(self):
        self.run_command('ollama', 'qwen3:4b')
        with patch('web.model_choice.os.replace', side_effect=OSError('secret-key')):
            self.assertNotIn('secret-key', self.run_command('off', expected=2))
        self.assertEqual(read_choice(self.path), Choice('ollama', 'qwen3:4b'))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
