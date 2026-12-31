#!/usr/bin/env bash
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter bulunamadı. Ubuntu/Zorin için: sudo apt install python3-tk"
  exit 1
fi
mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive"
if curl -fsS http://127.0.0.1:8765/api/status >/dev/null 2>&1; then
  echo "AI HIVE Bridge zaten çalışıyor."
else
  python3 "$ROOT/bridge/server.py" >"${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive/bridge.log" 2>&1 &
  echo $! > "${XDG_RUNTIME_DIR:-/tmp}/ai-hive-bridge.pid"
  for i in {1..30}; do curl -fsS http://127.0.0.1:8765/api/status >/dev/null 2>&1 && break; sleep .2; done
fi
exec python3 "$ROOT/desktop.py"
