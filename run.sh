#!/usr/bin/env bash
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ ! -s "$ROOT/assets/icon.png" ]]; then
  python3 "$ROOT/tools/generate_icon.py" --output "$ROOT/assets/icon.png"
fi
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter bulunamadı. Ubuntu/Zorin için: sudo apt install python3-tk"
  exit 1
fi
mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive"
PID_FILE="${XDG_RUNTIME_DIR:-/tmp}/ai-hive-bridge.pid"
STATUS="$(curl -fsS http://127.0.0.1:8765/api/status 2>/dev/null || true)"
VERSION="$(tr -d '\r\n' < "$ROOT/VERSION")"
if [[ "$STATUS" == *'"version":"'"$VERSION"'"'* ]]; then
  echo "AI HIVE Bridge $VERSION zaten çalışıyor."
else
  if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ "$OLD_PID" =~ ^[0-9]+$ ]] && kill -0 "$OLD_PID" 2>/dev/null &&
       tr '\0' ' ' < "/proc/$OLD_PID/cmdline" 2>/dev/null | grep -Fq "$ROOT/bridge/server.py"; then
      kill "$OLD_PID" 2>/dev/null || true
      sleep .4
    fi
  fi
  if curl -fsS http://127.0.0.1:8765/api/status >/dev/null 2>&1; then
    echo "Eski AI HIVE Bridge durdurulamadı. 127.0.0.1:8765 portunu kullanan süreci kontrol et."
    exit 1
  fi
  python3 "$ROOT/bridge/server.py" >"${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive/bridge.log" 2>&1 &
  echo $! > "$PID_FILE"
  for i in {1..30}; do
    curl -fsS http://127.0.0.1:8765/api/status | grep -q '"version":"'"$VERSION"'"' && break
    sleep .2
  done
  curl -fsS http://127.0.0.1:8765/api/status | grep -q '"version":"'"$VERSION"'"' || {
    echo "AI HIVE Bridge başlatılamadı. Log: ${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive/bridge.log"
    exit 1
  }
fi
exec python3 "$ROOT/desktop.py"
