"""Synthetic diagnostics, simulated playback and an in-memory HTTP handler only."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from web.board import Board
from web.oled import OledSync
from web.server import Handler
from web.speech import Speaker


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        clock = Mock(monotonic=lambda: self.now, time=lambda: 0)
        for target in ('web.board.time', 'web.oled.time'):
            fake = patch(target, clock)
            fake.start()
            self.addCleanup(fake.stop)
        self.sent = []
        self.board = Board()
        self.link = self.board._device = Mock(write=Mock(side_effect=self.write))
        self.state = dict(provider='codex', ready=True, stage='idle', revision=0,
                          name='private-name', turns=[dict(answer='private-answer')],
                          pending='private-question', issue='')
        self.speaker = Mock(chat_playing=False)
        self.display = OledSync(self.board, Mock(snapshot=lambda: self.state), self.speaker)

    def write(self, payload):
        self.sent.append(payload)
        return len(payload)

    def diag(self, ms=1234, oled='3C', cap=True):
        self.board._feed(f'PW RUN ms={ms} OLED={oled} pad=12/1 B1=0 page=0 live=2 fail=0 '
                         'pending=0 demo=0 busy=0 status=none release=v1.0')
        self.board._feed('PW WX STATE READY NONE 0')
        self.board._feed('PW VOICE CAP')
        self.board._feed('PW ROOM CAP')
        if cap:
            self.board._feed('PW OLED CAP')

    def status(self):
        return self.board.snapshot()['oledChat']

    def ack(self):
        self.board._feed('PW OLED OK')

    def test_no_cap_or_unsolicited_ack_cannot_show_ready(self):
        self.board._feed('PW OLED CAP')
        self.diag(cap=False)
        self.display.tick()
        self.ack()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.status(), dict(synced=False, model='LOCAL', phase='OFFLINE'))
        self.diag(oled='NA')
        self.display.tick()
        self.assertEqual(self.sent, [])

    def test_heartbeat_ack_order_expiry_and_enums_only(self):
        self.diag()
        self.display.tick()
        self.assertFalse(self.status()['synced'])
        self.now += .1
        self.state.update(provider='command', stage='thinking', revision=1)
        self.display.tick()
        self.assertEqual(self.sent, [b'PW OLED CODEX READY\n', b'PW OLED CUSTOM THINK\n'])
        self.ack()  # A delayed receipt for READY does not confirm THINK.
        self.assertFalse(self.status()['synced'])
        self.ack()
        self.assertEqual(self.status(), dict(synced=True, model='CUSTOM', phase='THINK'))
        self.now += 1.4
        self.display.tick()
        self.assertEqual(len(self.sent), 2)
        self.now += .11
        self.display.tick()
        self.assertEqual(self.sent[2], self.sent[1])
        self.now += 3.1
        self.ack()  # Stale, cannot extend the last confirmation.
        self.assertFalse(self.status()['synced'])
        self.assertNotIn('private', repr(self.board.snapshot()))
        for model, phase in (('CUSTOM', 'SPEAK\nPW KEY'), ('CODEX', 'ready'),
                             ('unknown', 'OFF'), ('private-name', 'READY'), (None, 'READY')):
            with self.assertRaises(ValueError):
                self.board.oled_update(model, phase)
        self.assertEqual(len(self.sent), 3)

    def test_reset_on_boot_clock_rollback_link_loss_and_old_diag(self):
        self.diag()
        self.display.tick()
        self.ack()
        self.assertTrue(self.status()['synced'])
        self.diag(ms=10, cap=False)
        self.display.tick()
        self.ack()
        self.assertFalse(self.status()['synced'])
        self.assertEqual(len(self.sent), 1)
        self.diag(ms=11)
        self.display.tick()
        self.ack()
        self.board._feed('PW BOOT 1.4')
        self.ack()
        self.assertFalse(self.status()['synced'])
        self.diag()
        self.display.tick()
        self.ack()
        self.now += 13
        self.display.tick()
        self.assertFalse(self.status()['synced'])
        self.diag(cap=False)
        self.display.tick()
        self.assertEqual(len(self.sent), 3)
        self.board.close()
        self.assertFalse(self.status()['synced'])

    def test_no_interleaving_with_wx_and_recover_on_next_cap(self):
        self.diag()
        with self.board._sending:
            self.display.tick()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.board.snapshot()['wechat']['state'], 'ready')
        self.link.write.side_effect = OSError('private-device')
        self.display.tick()
        self.link.write.side_effect = self.write
        self.display.tick()
        self.assertEqual(self.sent, [])
        self.diag()
        self.display.tick()
        self.assertEqual(len(self.sent), 1)
        self.ack()
        self.assertTrue(self.status()['synced'])

    def test_playback_and_result_holds_follow_real_transitions(self):
        def phase(after=0, **changes):
            self.now += after
            self.state.update(changes)
            return self.display._display(self.state, self.now)

        self.assertEqual(phase(ready=False), ('CODEX', 'OFFLINE'))
        self.assertEqual(phase(ready=True), ('CODEX', 'READY'))
        self.assertEqual(phase(stage='thinking'), ('CODEX', 'THINK'))
        self.assertEqual(phase(stage='answered', revision=1), ('CODEX', 'ANSWER'))
        self.speaker.chat_playing = True
        self.assertEqual(phase(), ('CODEX', 'SPEAK'))
        self.assertEqual(phase(10), ('CODEX', 'SPEAK'))
        self.speaker.chat_playing = False
        self.assertEqual(phase(), ('CODEX', 'ANSWER'))
        self.assertEqual(phase(5.95), ('CODEX', 'ANSWER'))
        self.assertEqual(phase(.1), ('CODEX', 'READY'))
        self.assertEqual(phase(revision=2), ('CODEX', 'ANSWER'))
        self.speaker.chat_playing = True
        self.assertEqual(phase(stage='thinking'), ('CODEX', 'THINK'))
        self.assertEqual(phase(stage='error'), ('CODEX', 'ERROR'))
        self.assertEqual(phase(6.1), ('CODEX', 'READY'))
        self.assertEqual(phase(provider='ollama', stage='idle'), ('OLLAMA', 'READY'))
        self.assertEqual(phase(provider='off', ready=False), ('LOCAL', 'OFF'))
        self.assertEqual(phase(issue='配置错误'), ('LOCAL', 'OFFLINE'))

    def test_api_is_local_only_even_for_paired_clients(self):
        self.diag()
        self.display.tick()
        self.ack()
        for local in (True, False):
            handler = Mock(path='/api/state', local=local)
            handler.app = Mock(board=self.board, chat=None, voice=None, room=None)
            Handler.do_GET(handler)
            code, data = handler.send.call_args.args
            self.assertEqual(code, 200)
            if local:
                self.assertEqual(data['oledChat'], dict(synced=True, model='CODEX', phase='READY'))
            else:
                self.assertNotIn('oledChat', data)


class PlayerMarkerTests(unittest.TestCase):
    @patch('web.speech.subprocess.Popen')
    def test_queued_or_interrupted_answer_and_local_notifications_are_not_speaking(self, spawn):
        speaker = Speaker()
        player = spawn.return_value.__enter__.return_value
        started = threading.Event()
        player.stdin.close.side_effect = started.set
        player.poll.return_value = None
        stop = threading.Event()
        worker = threading.Thread(target=speaker.run, args=(stop,), daemon=True)
        speaker.say_chat('私密回答')
        self.assertFalse(speaker.chat_playing)
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            deadline = time.monotonic() + 1
            while not speaker.chat_playing and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(speaker.chat_playing)
            speaker.recording.set()
            self.assertFalse(speaker.chat_playing)
            speaker.say('本地提醒')
            started.clear()
            speaker.recording.clear()
            self.assertTrue(started.wait(1))
            self.assertFalse(speaker.chat_playing)
        finally:
            stop.set()
            worker.join(1)
            self.assertFalse(worker.is_alive())
