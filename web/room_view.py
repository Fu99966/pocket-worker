"""Read a local Agent_room snapshot. Only summary() may be returned to clients."""
import json
import math
import os
from pathlib import Path
import re
import stat

_MAX_BYTES = 16 * 1024 * 1024
_COUNTS = {
    'todo': 'todo', 'doing': 'doing', 'submitted': 'review',
    'blocked': 'blocked', 'rejected': 'blocked', 'approved': 'done',
}
_INVALID = '房间数据格式不正确'


def _label(value, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(_INVALID)
    return ' '.join(value.split())[:limit].encode('utf-8', 'replace').decode()


def _timestamp(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError(_INVALID)
    return value


def summary(space, now_ms):
    """Expose only AI names, activity, task labels and aggregate counts."""
    _timestamp(now_ms)
    if (not isinstance(space, dict) or not isinstance(space.get('members'), dict)
            or not isinstance(space.get('tasks'), list)):
        raise ValueError(_INVALID)

    members, names = [], {}
    for key, member in space['members'].items():
        if not isinstance(member, dict) or member.get('id', key) != key:
            raise ValueError(_INVALID)
        if member.get('kind') == 'human':
            names[key] = '人工成员'
            continue
        role = member.get('role')
        if member.get('kind') != 'ai' or role not in ('supervisor', 'employee'):
            raise ValueError(_INVALID)
        bridge = member.get('bridge') or {}
        if not isinstance(bridge, dict):
            raise ValueError(_INVALID)
        # server.js publicMember().active includes CLI polling and bridge heartbeats.
        last = max(_timestamp(member.get('lastSeen', 0)),
                   _timestamp(member.get('lastNextAt', 0)),
                   _timestamp(bridge.get('at', 0)))
        names[key] = _label(member.get('name'), 40)
        members.append(dict(name=names[key], role=role,
                            online=last > 0 and 0 <= now_ms - last < 120_000))

    counts = dict.fromkeys(_COUNTS.values(), 0)
    tasks = []
    for task in space['tasks']:
        if not isinstance(task, dict):
            raise ValueError(_INVALID)
        status = task.get('status')
        progress = task.get('progress', 0)
        assignee = task.get('assignee')
        if (not isinstance(status, str) or status not in _COUNTS
                or type(progress) not in (int, float)
                or (isinstance(progress, float) and not math.isfinite(progress))
                or (assignee is not None and not isinstance(assignee, str))):
            raise ValueError(_INVALID)
        counts[_COUNTS[status]] += 1
        at = _timestamp(task.get('updatedAt', task.get('createdAt', 0)))
        item = dict(title=_label(task.get('title'), 120), status=status,
                    progress=max(0, min(100, int(progress))),
                    assignee=names.get(assignee, '待认领'))
        tasks.append((status == 'approved', -at, item))
    tasks.sort(key=lambda row: row[:2])
    return dict(name=_label(space.get('name'), 60), total=len(members),
                online=sum(m['online'] for m in members), members=members,
                tasks=[row[2] for row in tasks[:30]], **counts)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError(_INVALID)
    return result


def _load(path):
    # Open the directory and file without following links. A FIFO must not hang polling.
    if not isinstance(path, Path) or not path.is_absolute() or path.name != 'spaces.json':
        raise ValueError('请指定本机 spaces.json 文件')
    try:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                raise ValueError(_INVALID)
            data = stream.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError(_INVALID)
        return json.loads(data.decode('utf-8'), object_pairs_hook=_unique_object)
    except (OSError, ValueError, RecursionError):
        raise ValueError('无法读取房间数据，请检查文件、权限和格式') from None


def read_room(path: Path, space_id: str | None = None) -> tuple[str, dict]:
    """Internal only. Never log or serialize the returned raw space to a client."""
    data = _load(path)
    spaces = data.get('spaces') if isinstance(data, dict) else None
    if not isinstance(spaces, dict) or not spaces:
        raise ValueError('未找到可用房间')
    if space_id is None:
        if len(spaces) != 1:
            raise ValueError('发现多个房间，请明确指定房间')
        space_id = next(iter(spaces))
    if not isinstance(space_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', space_id):
        raise ValueError('房间编号无效')
    space = spaces.get(space_id)
    if not isinstance(space, dict) or space.get('id') != space_id:
        raise ValueError('未找到指定房间')
    summary(space, 0)  # Reject malformed member/task data before returning a room.
    return space_id, space
