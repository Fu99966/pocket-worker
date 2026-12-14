"""Exercise local playback without launching say, a microphone or a model."""
import queue
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from web.speech import Speaker, _spoken_answer


class _Player:
    def __init__(self):
        self.stdin = Mock()
        self.started = threading.Event()
        self.stdin.close.side_effect = self.started.set
        self.finished = threading.Event()
        self.terminated = threading.Event()
        self.killed = threading.Event()
        self.stubborn = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.finished.set()

    def poll(self):
        return 0 if self.finished.is_set() else None

    def terminate(self):
        self.terminated.set()
        if not self.stubborn:
            self.finished.set()

    def wait(self, timeout):
        if self.stubborn:
            raise subprocess.TimeoutExpired('mock', timeout)

    def kill(self):
        self.killed.set()
        self.finished.set()


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.players = queue.Queue()
        self.stop = threading.Event()
        self.speaker = Speaker()
        fake = patch('web.speech.subprocess.Popen', side_effect=self.spawn)
        self.popen = fake.start()
        self.addCleanup(fake.stop)
        self.worker = threading.Thread(target=self.speaker.run, args=(self.stop,), daemon=True)
        self.worker.start()
        self.addCleanup(self.shutdown)

    def spawn(self, *args, **kwargs):
        player = _Player()
        self.players.put(player)
        return player

    def shutdown(self):
        self.stop.set()
        self.worker.join(1)
        self.assertFalse(self.worker.is_alive())

    def expect(self, message):
        player = self.players.get(timeout=1)
        self.assertTrue(player.started.wait(1))
        player.stdin.write.assert_called_once_with(message + '\n')
        self.popen.assert_called_with(['/usr/bin/say', '-v', 'Tingting'], text=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
        return player

    def test_b1_stops_playback_and_holds_reminders(self):
        self.speaker.say_chat('第一轮回答。')
        voice = self.expect('第一轮回答。')
        self.speaker.recording.set()
        self.speaker.say('时间到了。')
        self.assertTrue(voice.terminated.wait(.5))
        with self.assertRaises(queue.Empty):
            self.players.get(timeout=.2)
        self.speaker.recording.clear()
        self.expect('时间到了。')

    def test_reset_interrupts_chat_and_discards_only_queued_answers(self):
        self.speaker.say_chat('旧对话。')
        voice = self.expect('旧对话。')
        voice.stubborn = True
        self.speaker.say('普通提醒。')
        self.speaker.say_chat('这句不应播报。')
        self.speaker.cancel_chat()
        self.assertTrue(voice.killed.wait(.5))
        reminder = self.expect('普通提醒。')
        self.speaker.cancel_chat()
        self.assertFalse(reminder.terminated.wait(.1))
        self.speaker.say_chat('新对话。')
        reminder.finished.set()
        self.expect('新对话。')

    def test_queued_answers_can_be_cancelled_during_recording(self):
        self.speaker.recording.set()
        for n in range(8):
            self.speaker.say_chat('排队回答' + str(n))
        self.speaker.cancel_chat()
        self.speaker.say('[[rate 800]]请起身。')
        self.speaker.recording.clear()
        self.expect('请起身。')

    def test_reset_during_player_start_never_feeds_stale_text(self):
        def reset_while_starting(*args, **kwargs):
            self.speaker.cancel_chat()
            return self.spawn()

        self.popen.side_effect = reset_while_starting
        self.speaker.say_chat('旧对话。')
        player = self.players.get(timeout=1)
        self.assertTrue(player.terminated.wait(.5))
        player.stdin.write.assert_not_called()

    def test_stop_and_spawn_failure(self):
        self.popen.side_effect = [OSError('unavailable'), self.spawn()]
        self.speaker.say('第一次。')
        self.speaker.say('第二次。')
        player = self.expect('第二次。')
        self.stop.set()
        self.assertTrue(player.terminated.wait(.5))

    def test_spoken_prose_only(self):
        self.speaker.say_chat(
            '## **办法**\n- [[rate 800]]请看[文档](https://example.org/a)。\n'
            '```sh\necho example\n```\n> 也可看 `code`官网。\n'
            '![图片](https://example.org/a)\nhttps://example.org/b\n[[slnc 9999')
        self.expect('办法。请看文档。也可看官网。')
        self.assertEqual(_spoken_answer('```sh\nls\n```'), '请在网页上查看回答。')
        self.assertEqual(_spoken_answer('现在读。\n~~~python\nx=123'), '现在读。')
        long = _spoken_answer('一句话。' * 200)
        self.assertLessEqual(len(long), 128)
        self.assertTrue(long.endswith('。完整回答请看网页。'))


if __name__ == '__main__':
    unittest.main()
