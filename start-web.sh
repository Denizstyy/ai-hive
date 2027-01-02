#!/usr/bin/env bash
# Optional browser dashboard; the desktop app is the main interface.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="http://127.0.0.1:${AI_HIVE_PORT:-8765}"
"${AI_HIVE_PYTHON:-python3}" "$ROOT/hive/lifecycle.py" start
echo "AI HIVE web paneli: $URL"
if command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 || true; fi
