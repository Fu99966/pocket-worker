"""Local selection only. Neither model clients nor adapters run in this module."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

DEFAULT_PATH = Path.home() / 'Library/Application Support/PocketWorker/model.json'
ROOM_SEATS = {'propose': '提案', 'review': '评审', 'deliver': '交付'}
_LIMIT = 8192
_ERROR = '无法安全读取模型配置，请检查 model.json 的内容和权限。'
_ADAPTER_ERROR = '请指定可信、可直接执行的文件绝对路径，不支持软链接或附加参数。'
_HELP = """口袋打工人 · 切换对话模型
  ./model status                        查看当前选择
  ./model codex [模型ID]                 使用本机 Codex，不填 ID 用默认模型
  ./model ollama qwen3:4b               使用本机 Ollama 的指定模型
  ./model command 名称 /绝对路径/可执行文件
  ./model off                           关闭所有模型调用，笔记仅做本机摘录
  ./model help                          显示帮助

Agent Room 三个席位默认跟随主模型，可分别设置 propose 提案、review 评审、deliver 交付。
  ./model room status
  ./model room propose codex [模型ID]
  ./model room review ollama qwen3:4b
  ./model room deliver command 名称 /绝对路径/可执行文件
  ./model room review default           让指定席位重新跟随主模型

主模型会收到语音笔记的本次转写。讨论时各席位会依次收到当前问题、
本次讨论的最近三轮问答，以及前面席位的本轮结果。只配置你信任的模型。
重新设置主模型后，旧席位配置失效，三个席位都跟随新的主模型。
切换后，值班台会清空当前对话。选中模型不代表它已连接。
仅接入可信程序，它会收到对话文本。不要在命令中填写密钥或令牌。
自定义程序不接收命令行参数，从标准输入读取 JSON
{"messages":[{"role":"user","content":"你好"}]}
并将纯文本回复写到标准输出。"""


@dataclass(frozen=True)
class Choice:
    provider: str
    name: str
    executable: str = ''


_CODEX = Choice('codex', 'Codex')
_OFF = Choice('off', '已关闭')


def _validate(choice, check_file=True):
    if choice in (_CODEX, _OFF):
        return
    name, exe = choice.name, choice.executable
    if choice.provider == 'codex' and not exe and re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,95}', name):
        return
    if choice.provider == 'ollama' and not exe and len(name) <= 128:
        if re.fullmatch(r'[a-zA-Z0-9_][\w.-]*(?:/[\w][\w.-]*)*(?::[\w][\w.-]*)?', name, re.ASCII):
            return
    if choice.provider != 'command' or not re.fullmatch(r'[\w][\w .+-]{0,63}', name):
        raise ValueError('模型名称无效，请运行 ./model help 查看用法。')
    path = Path(exe)
    if (not path.is_absolute() or not exe.isprintable() or len(exe.encode()) > 4096
            or path.name in ('sh', 'bash', 'dash', 'csh', 'tcsh', 'fish', 'ksh', 'zsh')):
        raise ValueError(_ADAPTER_ERROR)
    if check_file:
        try:
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode) or not os.access(path, os.X_OK):
                raise ValueError(_ADAPTER_ERROR)
        except OSError:
            raise ValueError(_ADAPTER_ERROR) from None


@contextmanager
def _directory(path, create=False):
    # Keep all file operations anchored to one directory, including atomic replacement.
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if create:
            raise
        yield None
        return
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(_ERROR)
        yield fd
    finally:
        os.close(fd)


def _decode(pairs):
    values = dict(pairs)
    if len(pairs) != len(values) or not all(isinstance(v, str) for v in values.values()):
        raise ValueError(_ERROR)
    generation = values.pop('for_main', None)
    if generation is not None and not re.fullmatch('[0-9a-f]{64}', generation):
        raise ValueError(_ERROR)
    if values.keys() != {'provider', 'name', 'executable'}:
        raise ValueError(_ERROR)
    return Choice(**values), generation


def _existing(directory, name, room=False):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as src:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > _LIMIT):
            raise ValueError(_ERROR)
        data = src.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError(_ERROR)
    decoded = json.loads(data.decode('utf-8'), object_pairs_hook=_decode)
    if not isinstance(decoded, tuple):
        raise ValueError(_ERROR)
    choice, generation = decoded
    if room != (generation is not None):
        raise ValueError(_ERROR)
    # An explicit switch is still possible if the previous adapter was removed.
    _validate(choice, check_file=False)
    return choice, generation


def _read(path, default, for_main=None):
    path = Path(path)
    try:
        with _directory(path) as directory:
            if directory is None:
                return default
            existing = _existing(directory, path.name, room=for_main is not None)
            if existing is None or existing[1] != for_main:
                return default
            _validate(existing[0])
            return existing[0]
    except (OSError, ValueError, RecursionError):
        raise ValueError(_ERROR) from None


def read_choice(path=DEFAULT_PATH) -> Choice:
    """Only a missing configuration defaults to Codex. Errors never select a provider."""
    return _read(path, _CODEX)


def room_path(path, seat):
    if seat not in ROOM_SEATS:
        raise ValueError('请选择 propose、review 或 deliver。')
    return Path(path).with_name('room-' + seat + '.json')


def _main_generation(path):
    # Bind explicit destinations to this exact selection, even across off/on cycles.
    # Switching to a local model must never silently retain an earlier cloud seat.
    try:
        info = Path(path).lstat()
        stamp = info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns
    except FileNotFoundError:
        stamp = None
    except OSError:
        raise ValueError(_ERROR) from None
    choice = read_choice(path)
    return hashlib.sha256(repr((choice, stamp)).encode()).hexdigest()


def read_seats(path=DEFAULT_PATH):
    """An absent override inherits the main model. A broken one fails closed."""
    try:
        generation = _main_generation(path)
        return {seat: _read(room_path(path, seat), None, generation) for seat in ROOM_SEATS}
    except ValueError:
        raise ValueError('房间模型配置不可用，请检查席位配置的内容和权限。') from None


def _store(path, choice, for_main=None):
    _validate(choice)
    try:
        with _directory(path, create=True) as directory:
            _existing(directory, path.name, room=for_main is not None)  # Refuse malformed files.
            temp = '.model-' + secrets.token_hex(12)
            fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as dest:
                    values = asdict(choice)
                    if for_main is not None:
                        values['for_main'] = for_main
                    json.dump(values, dest, ensure_ascii=False)
                    dest.flush()
                    os.fsync(dest.fileno())
                os.replace(temp, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            except BaseException:
                os.unlink(temp, dir_fd=directory)
                raise
    except (OSError, ValueError, RecursionError):
        raise ValueError('无法安全保存模型配置，请检查 model.json 的内容和权限。') from None


def _choice(args):
    if args == ['codex']:
        return _CODEX
    if len(args) == 2 and args[0] in ('codex', 'ollama'):
        return Choice(args[0], args[1])
    if len(args) == 3 and args[0] == 'command':
        return Choice('command', args[1], args[2])
    raise ValueError('命令或参数有误，请运行 ./model help 查看用法。')


def _room_command(args, path):
    if args == ['status']:
        main_choice = read_choice(path)
        if main_choice == _OFF:
            print('主模型已关闭，所有席位暂停调用。')
        for name, override in read_seats(path).items():
            choice = override or main_choice
            inherited = '' if override else '，跟随主模型'
            print(f'{ROOM_SEATS[name]}  {choice.name}（{choice.provider}{inherited}）')
        return
    if len(args) < 2:
        raise ValueError('请运行 ./model room status 或 ./model help。')
    seat, rest = args[0], args[1:]
    selected = room_path(path, seat)
    if rest == ['default']:
        try:
            with _directory(selected) as directory:
                if directory is not None and _existing(directory, selected.name, room=True) is not None:
                    os.unlink(selected.name, dir_fd=directory)
        except (OSError, ValueError, RecursionError):
            raise ValueError('无法安全恢复席位配置，请检查配置文件。') from None
        print(f'{ROOM_SEATS[seat]} 已恢复跟随主模型。')
    else:
        choice = _choice(rest)
        if read_choice(path) == _OFF:
            raise ValueError('模型已关闭，先选择主模型，再单独设定各席位。')
        _store(selected, choice, _main_generation(path))
        print(f'{ROOM_SEATS[seat]} 已指定 {choice.name}（{choice.provider}）。')
    print('讨论将向所选模型发送本次问题、最近三轮问答与前序结果。只接入可信模型。')


def main(argv, path=DEFAULT_PATH):
    if not argv or argv in (['help'], ['-h'], ['--help']):
        print(_HELP)
        return 0
    try:
        if argv[0] == 'room':
            _room_command(argv[1:], path)
            return 0
        if argv == ['status']:
            choice = read_choice(path)
        else:
            choice = _OFF if argv == ['off'] else _choice(argv)
            _store(Path(path), choice)
            print('配置已保存，三个席位已恢复跟随主模型。值班台切换模型时会清空当前对话。')
        print(f'当前选择 {choice.name}（{choice.provider}）')
        if choice.provider == 'command':
            print('自定义程序会收到对话文本，请确保该程序可信。')
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
