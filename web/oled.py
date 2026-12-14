"""Translate the current voice conversation into two public display enums."""
import time

_MODELS = {'codex': 'CODEX', 'ollama': 'OLLAMA', 'command': 'CUSTOM'}
_HOLD = 6.0


class OledSync:
    """One independent worker. The board owns capability, cadence and acknowledgements."""
    def __init__(self, board, chat, speaker, workspace=None):
        self.board, self.chat, self.speaker = board, chat, speaker
        self.workspace = workspace
        self._last = None
        self._until = 0

    def _display(self, state, now):
        provider = state['provider']
        if provider not in _MODELS:
            off = provider == 'off' and not state.get('issue')
            self._last = None
            return 'LOCAL', 'OFF' if off else 'OFFLINE'
        model = _MODELS[provider]
        if not state['ready']:
            self._last = None
            return model, 'OFFLINE'

        stage = state['stage']
        if stage == 'answered' and self.speaker.chat_playing:
            stage = 'speaking'
        key = model, stage, state['revision']
        if key != self._last:
            self._last = key
            self._until = now + _HOLD
        if stage == 'thinking':
            return model, 'THINK'
        if stage == 'speaking':
            return model, 'SPEAK'
        if stage in ('answered', 'error') and now < self._until:
            return model, 'ANSWER' if stage == 'answered' else 'ERROR'
        return model, 'READY' if stage in ('idle', 'answered', 'error') else 'OFFLINE'

    def tick(self):
        model, phase = self._display(self.chat.snapshot(), time.monotonic())
        if self.workspace and phase not in ('SPEAK', 'THINK'):
            phase = self.workspace.display() or phase
        self.board.oled_update(model, phase)

    def run(self, stop):
        while not stop.is_set():
            self.tick()
            stop.wait(.1)
