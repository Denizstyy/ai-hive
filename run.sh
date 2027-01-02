#!/usr/bin/env bash
# Starts the AI HIVE desktop app. The app itself starts and checks the bridge.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${AI_HIVE_PYTHON:-python3}"

fail() {
  echo "AI HIVE: $1" >&2
  # Started from the menu there is no terminal, so show the problem as well.
  if [[ ! -t 2 ]] && command -v notify-send >/dev/null 2>&1; then
    notify-send -i ai-hive "AI HIVE açılamadı" "$1" || true
  fi
  exit 1
}

command -v "$PYTHON" >/dev/null 2>&1 || fail "Python 3 bulunamadı. Kurmak için: sudo apt install python3"
"$PYTHON" -c 'import tkinter' >/dev/null 2>&1 || fail "Tkinter bulunamadı. Kurmak için: sudo apt install python3-tk"
case "${1:-}" in
  start|stop|restart|status) exec "$PYTHON" "$ROOT/hive/lifecycle.py" "$1" ;;
  uninstall) shift; exec bash "$ROOT/uninstall.sh" "$@" ;;
  update) exec "$PYTHON" "$ROOT/updater.py" ;;
esac
exec "$PYTHON" "$ROOT/desktop.py" "$@"
