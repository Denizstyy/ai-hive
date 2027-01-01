#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive"
PID_FILE="${XDG_RUNTIME_DIR:-/tmp}/ai-hive-bridge.pid"
if curl -fsS http://127.0.0.1:8765/api/status 2>/dev/null | grep -q '"version":"1.6.0"'; then
  echo "AI HIVE web server zaten çalışıyor."
else
  if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ "$OLD_PID" =~ ^[0-9]+$ ]] && kill -0 "$OLD_PID" 2>/dev/null &&
       tr '\0' ' ' < "/proc/$OLD_PID/cmdline" 2>/dev/null | grep -Fq "$ROOT/bridge/server.py"; then
      kill "$OLD_PID" 2>/dev/null || true
      sleep .4
    fi
  fi
  python3 "$ROOT/bridge/server.py" >"${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive/bridge.log" 2>&1 &
  echo $! > "$PID_FILE"
  for i in {1..40}; do
    curl -fsS http://127.0.0.1:8765/api/status 2>/dev/null | grep -q '"version":"1.6.0"' && break
    sleep .25
  done
fi
curl -fsS http://127.0.0.1:8765/ >/dev/null || { echo "Web arayüzü başlatılamadı. Log: ${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive/bridge.log"; exit 1; }
echo "AI HIVE hazır: http://127.0.0.1:8765"
if command -v xdg-open >/dev/null 2>&1; then xdg-open http://127.0.0.1:8765 >/dev/null 2>&1 || true; fi
