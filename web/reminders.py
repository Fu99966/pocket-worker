"""Local-only service tasks, fully independent of the hardware and push account."""
import subprocess
import sys
from pathlib import Path

DEFAULT_PATH = Path.home()/'Library'/'Application Support'/'PocketWorker'/'tickets.json'
# User text is passed as data, never interpolated into the script.
MAC_NOTIFY = '''on run fields
    display notification (item 2 of fields) with title "口袋打工人 · 开售提醒" subtitle (item 1 of fields) sound name "Glass"
end run'''


def notify_mac(title, message, *, voice=False):
    if sys.platform != 'darwin':
        return False
    try:
        result = subprocess.run(['/usr/bin/osascript', '-', title, message],
                                input=MAC_NOTIFY.replace('开售提醒','语音提醒') if voice else MAC_NOTIFY,
                                text=True, timeout=4,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # A zero exit status means macOS accepted the request; Focus and
        # notification settings may still suppress it.
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run_timers(app, stop):
    """Leave serial reads and the rest of the console running on a file error."""
    while not stop.is_set():
        try:
            app.tickets.tick()
            app.timer_error = False
        except (OSError, ValueError):
            app.timer_error = True
        stop.wait(3 if app.timer_error else 0.4)
