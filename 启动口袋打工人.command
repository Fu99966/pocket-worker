#!/bin/bash
set -eu
cd "$(dirname "$0")"
if curl --noproxy '*' --max-time 1 -fsS http://127.0.0.1:8787/health 2>/dev/null | grep -q pocket-worker; then
  open 'http://127.0.0.1:8787/'
  exit
fi
base="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3.12"
if ! test -x "$base"; then base="$(command -v python3)"; fi
if ! .work/web-env/bin/python -c 'import serial,segno' 2>/dev/null; then
  "$base" -m venv .work/web-env
  .work/web-env/bin/python -m pip install -r web/requirements.txt
fi
( sleep 1; open 'http://127.0.0.1:8787/' ) &
echo '网页服务运行时请保留本窗口。按 Control+C 停止服务。'
exec .work/web-env/bin/python -B -m web.server
