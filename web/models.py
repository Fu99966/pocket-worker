"""Text-only model transports. Neither audio nor instructions from the PC are inputs."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import tempfile
import time

from .model_choice import Choice

_CODEX_BINS = (
    '/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex',
    '/Applications/Codex.app/Contents/Resources/codex',
    '/opt/homebrew/bin/codex', '/usr/local/bin/codex',
)
_SYSTEM = ('你是“口袋打工人”的语音对话助手。请根据本轮问题和所给对话直接回答。'
           '默认用简体中文自然口语，通常一到三句，适合朗读，避免表格、网址和 Markdown。'
           '这是纯对话，不使用工具，不访问文件或网络，不代发、下单或更改设备。'
           '不要声称做过没有做的事。涉及实际操作时可以解释做法。')
_LIMIT = 512 * 1024
_TIMEOUT = 65


class ModelError(Exception):
    """Only fixed, user-safe descriptions can reach the UI."""


def _env():
    env = {'HOME': str(Path.home()), 'LANG': 'en_US.UTF-8',
           'PATH': '/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin'}
    for key in ('TMPDIR', 'USER', 'LOGNAME'):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def _codex_env():
    env = _env()
    if os.path.isabs(os.environ.get('CODEX_HOME', '')):
        env['CODEX_HOME'] = os.environ['CODEX_HOME']
    return env


def find_codex():
    for path in [shutil.which('codex'), *_CODEX_BINS]:
        if path and os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise ModelError('没有找到 Codex，请在这台电脑安装并登录 Codex。')


def _ollama(path, payload=None):
    # Direct loopback only. Do not use proxy settings, redirects or pull models.
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=_TIMEOUT if payload else 1.5)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode() if payload else None
        conn.request('POST' if body else 'GET', path, body, {'Content-Type': 'application/json'})
        res = conn.getresponse()
        if res.status != 200:
            raise ModelError('Ollama 没有返回结果，请检查服务和模型名称。')
        buf = res.read(_LIMIT + 1)
        data = json.loads(buf) if len(buf) <= _LIMIT else None
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        raise ModelError('连接本机 Ollama 失败，请确认服务已启动。') from None
    finally:
        conn.close()


def connect(choice: Choice):
    """Check availability without running any model or adapter inference."""
    if choice.provider == 'codex':
        binary = find_codex()
        try:
            result = subprocess.run([binary, 'login', 'status'], cwd='/',
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, env=_codex_env(), timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            raise ModelError('无法检查 Codex 登录状态，请检查本机安装。') from None
        if result.returncode != 0:
            raise ModelError('Codex 未登录，请在这台电脑运行 codex login。')
        return Choice('codex', choice.name, binary)
    if choice.provider == 'ollama':
        rows = _ollama('/api/tags').get('models')
        if not isinstance(rows, list) or not any(
                isinstance(row, dict) and row.get('name') in (choice.name, choice.name+':latest')
                for row in rows):
            raise ModelError('本机没有找到所选模型，请运行 ollama list 检查模型名。')
        return choice
    if choice.provider == 'command' and choice.executable:
        return choice  # read_choice verified the developer-selected executable.
    raise ModelError('语音对话已关闭，本机指令仍可使用。')


def _run(argv, data, env, cancelled):
    """Pipe text over stdin in an empty directory. Bound time and stdout, drop stderr."""
    with tempfile.TemporaryDirectory(prefix='pw-conversation-') as temp:
        if cancelled.is_set():
            raise ModelError('对话已结束。')
        proc = subprocess.Popen(argv, cwd=temp, env=env, start_new_session=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, bufsize=0)
        deadline = time.monotonic() + _TIMEOUT
        buf = bytearray()
        try:
            with selectors.DefaultSelector() as io:
                os.set_blocking(proc.stdin.fileno(), False)
                os.set_blocking(proc.stdout.fileno(), False)
                io.register(proc.stdin, selectors.EVENT_WRITE)
                io.register(proc.stdout, selectors.EVENT_READ)
                while io.get_map() or proc.poll() is None:
                    if cancelled.is_set():
                        raise ModelError('对话已结束。')
                    if time.monotonic() >= deadline:
                        raise ModelError('等待模型超时了，请检查连接再试。')
                    if not io.get_map():
                        cancelled.wait(.05)
                        continue
                    for key, _ in io.select(.12):
                        if key.fileobj is proc.stdin:
                            size = proc.stdin.write(data[:4096]) or 0
                            data = data[size:]
                            if not data:
                                io.unregister(proc.stdin)
                                proc.stdin.close()
                        else:
                            part = proc.stdout.read(8192)
                            if part == b'':
                                io.unregister(proc.stdout)
                            elif part:
                                buf.extend(part)
                                if len(buf) > _LIMIT:
                                    raise ModelError('回复过长，请换个简短的问题。')
            if proc.returncode:
                raise ModelError('模型请求失败，请检查登录、网络或可用额度。')
            return buf.decode('utf-8')
        finally:
            if proc.poll() is None or cancelled.is_set() or time.monotonic() >= deadline:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()


def _codex(choice, messages, cancelled):
    args = [choice.executable, 'exec', '--json', '--ephemeral', '--skip-git-repo-check',
            '--ignore-user-config', '--sandbox', 'read-only']
    if choice.name != 'Codex':
        args.extend(['--model', choice.name])
    for feature in ('apps', 'plugins', 'hooks', 'memories', 'shell_tool', 'unified_exec',
                    'multi_agent', 'browser_use', 'image_generation', 'in_app_browser'):
        args.extend(['--disable', feature])
    for setting in ('project_doc_max_bytes=0', 'skills.include_instructions=false',
                    'web_search="disabled"', 'approval_policy="never"',
                    'model_reasoning_effort="low"'):
        args.extend(['-c', setting])
    system = _SYSTEM
    if messages and messages[0]['role'] == 'system':
        system, messages = messages[0]['content'], messages[1:]
    prompt = system + '\n下面是本次对话的 JSON。最后一条 user 是当前问题，只输出回答正文。\n'
    payload = (prompt + json.dumps(messages, ensure_ascii=False)).encode()
    output = _run([*args, '-'], payload, _codex_env(), cancelled)
    completed, answer = False, None
    for row in output.splitlines():
        if not row.strip():
            continue
        event = json.loads(row)
        if not isinstance(event, dict):
            raise ValueError
        kind = event.get('type')
        if kind == 'turn.failed':
            raise ModelError('Codex 未能完成本轮对话，请稍后再试。')
        if kind == 'item.completed':
            item = event.get('item')
            if isinstance(item, dict) and item.get('type') == 'agent_message':
                answer = item.get('text')
        if kind == 'turn.completed':
            completed = True
    return answer if completed else None


def ask(choice, messages, cancelled):
    """Optional trusted system instructions, bounded history and a final question."""
    if cancelled.is_set():
        raise ModelError('对话已结束。')
    try:
        if choice.provider == 'codex':
            answer = _codex(choice, messages, cancelled)
        elif choice.provider == 'command':
            data = json.dumps({'messages': messages}, ensure_ascii=False).encode()
            answer = _run([choice.executable], data, _env(), cancelled)
        elif choice.provider == 'ollama':
            if not messages or messages[0]['role'] != 'system':
                messages = [{'role': 'system', 'content': _SYSTEM}, *messages]
            body = {'model': choice.name, 'stream': False, 'keep_alive': '5m',
                    'messages': messages}
            data = _ollama('/api/chat', body)
            message = data.get('message')
            answer = message.get('content') if data.get('done') is True and isinstance(message, dict) else None
        else:
            raise ModelError('对话模型未连接。')
    except (OSError, ValueError, RecursionError):
        raise ModelError('模型连接中断或回复格式有误，请检查本机模型。') from None
    if cancelled.is_set():
        raise ModelError('对话已结束。')
    if not isinstance(answer, str) or not answer.strip():
        raise ModelError('模型没有返回完整回答，请再试一次。')
    answer = answer.strip().encode('utf-8','replace').decode('utf-8')
    return answer if len(answer) <= 2400 else answer[:2399]+'…'
