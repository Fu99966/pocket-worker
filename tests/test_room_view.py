"""Synthetic snapshots only. No live service, board or user files."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from web.room_view import read_room, summary


NOW = 1_800_000_000_000


def room():
    return dict(id='secret-room', name='工作室', inviteCode='secret-code',
                messages=['secret-msg'], logs=['secret-log'], members={
                    'secret-human': dict(kind='human', name='secret-owner', role='admin'),
                    'secret-1': dict(kind='ai', role='supervisor', name='组长',
                                     lastNextAt=NOW - 119_999, token='secret-key'),
                    'secret-2': dict(kind='ai', role='employee', name='小蓝',
                                     bridge=dict(at=NOW - 1, text='secret-bridge')),
                    'secret-3': dict(kind='ai', role='employee', name='小绿',
                                     lastSeen=NOW - 120_000),
                }, tasks=[])


class RoomSummaryTest(unittest.TestCase):
    def test_allowlist_active_boundary_and_counts(self):
        space = room()
        for index, status in enumerate(('approved', 'doing', 'todo', 'rejected',
                                        'submitted', 'blocked')):
            space['tasks'].append(dict(id='secret-id', title=status, status=status,
                                       updatedAt=index, progress=index * 22,
                                       assignee=['secret-human', 'secret-1', None][index % 3],
                                       result='secret-result', notes=['secret-note']))
        source = deepcopy(space)
        result = summary(space, NOW)
        self.assertEqual(space, source)
        self.assertNotIn('secret', json.dumps(result))
        self.assertEqual(result.pop('members'), [
            dict(name='组长', role='supervisor', online=True),
            dict(name='小蓝', role='employee', online=True),
            dict(name='小绿', role='employee', online=False),
        ])
        tasks = result.pop('tasks')
        self.assertEqual(result, dict(name='工作室', total=3, online=2, doing=1,
                                      review=1, todo=1, blocked=2, done=1))
        self.assertEqual(tasks[0], dict(title='blocked', status='blocked',
                                        progress=100, assignee='待认领'))
        self.assertEqual(tasks[1]['assignee'], '组长')
        self.assertEqual(tasks[2]['assignee'], '人工成员')

    def test_latest_unfinished_first_counts_not_truncated(self):
        space = room()
        space['tasks'] = [dict(title=str(i), status='approved' if i > 1 else 'doing',
                               createdAt=i) for i in range(40)]
        result = summary(space, NOW)
        self.assertEqual((len(result['tasks']), result['done'], result['doing']), (30, 38, 2))
        self.assertEqual([t['title'] for t in result['tasks'][:3]], ['1', '0', '39'])

    def test_invalid_fields_cannot_escape_into_output(self):
        for task in (dict(title={'token': 'secret'}, status='todo'),
                     dict(title='x', status=['todo']), dict(title='x', status='unknown'),
                     dict(title='x', status='doing', progress=float('nan'))):
            with self.assertRaises(ValueError):
                summary(dict(room(), tasks=[task]), NOW)


class RoomReadTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'spaces.json'
        self.space = room()
        self.spaces = {self.space['id']: self.space}
        self.write()

    def write(self):
        self.path.write_text(json.dumps(dict(spaces=self.spaces)), encoding='utf-8')

    def test_single_room_and_explicit_selection_only(self):
        self.assertEqual(read_room(self.path), ('secret-room', self.space))
        self.spaces['other'] = dict(room(), id='other', name='另一个房间')
        self.write()
        for value in (None, '', 'missing', '../other'):
            with self.assertRaises(ValueError) as exc:
                read_room(self.path, value)
            self.assertNotIn('secret', str(exc.exception))
        self.assertEqual(read_room(self.path, 'other'), ('other', self.spaces['other']))

    def test_invalid_or_mismatched_space(self):
        for value in (dict(self.space, id='other'), dict(self.space, tasks={}), {}):
            self.spaces['secret-room'] = value
            self.write()
            with self.assertRaises(ValueError):
                read_room(self.path)
        for text in ('{', '{}', '[]', '{"spaces":{},"spaces":{}}'):
            self.path.write_text(text, encoding='utf-8')
            with self.assertRaises(ValueError):
                read_room(self.path)

    def test_links_missing_large_fifo_and_permissions(self):
        with patch('web.room_view.os.open', side_effect=PermissionError('secret')):
            with self.assertRaises(ValueError) as exc:
                read_room(self.path)
            self.assertNotIn('secret', str(exc.exception))
        with patch('web.room_view._MAX_BYTES', 8):
            with self.assertRaises(ValueError):
                read_room(self.path)
        alias = self.path.parent / 'data'
        alias.symlink_to(self.path.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            read_room(alias / 'spaces.json')
        target = self.path.rename(self.path.with_suffix('.bak'))
        with self.assertRaises(ValueError):
            read_room(self.path)
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            read_room(self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            read_room(self.path)
