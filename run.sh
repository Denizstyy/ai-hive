#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ ! -s "$ROOT/assets/icon.png" ]]; then
  python3 "$ROOT/tools/generate_icon.py" --output "$ROOT/assets/icon.png"
fi
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter bulunamadı. Ubuntu/Zorin için: sudo apt install python3-tk"
  exit 1
fi

CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/ai-hive"
mkdir -p "$CACHE_DIR"
LOG_FILE="$CACHE_DIR/bridge.log"
PID_FILE="${XDG_RUNTIME_DIR:-/tmp}/ai-hive-bridge.pid"
VERSION="$(tr -d '\r\n' < "$ROOT/VERSION")"

bridge_version() {
  local status
  status="$(curl -fsS --max-time 1 http://127.0.0.1:8765/api/status 2>/dev/null)" || return 1
  python3 -c 'import json,sys; print(json.load(sys.stdin).get("version", ""))' <<< "$status" 2>/dev/null
}

CURRENT_VERSION="$(bridge_version || true)"
if [[ "$CURRENT_VERSION" == "$VERSION" ]]; then
  echo "AI HIVE Bridge $VERSION zaten çalışıyor."
else
  # Only stop a process that this installation previously started and can identify.
  if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ "$OLD_PID" =~ ^[0-9]+$ ]] && kill -0 "$OLD_PID" 2>/dev/null &&
       tr '\0' ' ' < "/proc/$OLD_PID/cmdline" 2>/dev/null | grep -Fq "$ROOT/bridge/server.py"; then
      kill "$OLD_PID" 2>/dev/null || true
      for _ in {1..20}; do
        kill -0 "$OLD_PID" 2>/dev/null || break
        sleep .1
      done
    fi
  fi

  if [[ -n "$(bridge_version || true)" ]]; then
    echo "A 127.0.0.1:8765 portunda başka bir AI HIVE Bridge çalışıyor ve bu kurulum tarafından güvenle durdurulamıyor."
    echo "Süreci kontrol et: ss -ltnp | grep 8765"
    exit 1
  fi

  PYTHONUNBUFFERED=1 python3 "$ROOT/bridge/server.py" >"$LOG_FILE" 2>&1 &
  BRIDGE_PID=$!
  echo "$BRIDGE_PID" > "$PID_FILE"

  READY=0
  for _ in {1..40}; do
    if [[ "$(bridge_version || true)" == "$VERSION" ]]; then
      READY=1
      break
    fi
    if ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
      break
    fi
    sleep .25
  done

  if [[ "$READY" -ne 1 ]]; then
    if kill -0 "$BRIDGE_PID" 2>/dev/null; then
      kill "$BRIDGE_PID" 2>/dev/null || true
    fi
    echo "AI HIVE Bridge başlatılamadı. Log:"
    cat "$LOG_FILE" 2>/dev/null || true
    exit 1
  fi
fi

exec python3 "$ROOT/desktop.py"
