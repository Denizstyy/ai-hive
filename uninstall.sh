#!/usr/bin/env bash
# Removes AI HIVE. User data is kept unless --purge is given.
set -Eeuo pipefail

main() {
  local home="${HOME:?HOME tanımlı değil}"
  local data="${XDG_DATA_HOME:-$home/.local/share}" python="${AI_HIVE_PYTHON:-python3}"
  local state="${XDG_STATE_HOME:-$home/.local/state}/ai-hive"
  local connector="${AI_HIVE_EXTENSION_DIR:-$home/AI-HIVE-Firefox}" name
  case "${1:-}" in ""|--purge) ;; *) echo "Kullanım: uninstall.sh [--purge]" >&2; exit 2 ;; esac

  if [[ -f "$data/ai-hive/hive/lifecycle.py" ]]; then
    "$python" "$data/ai-hive/hive/lifecycle.py" stop || true
  fi
  rm -rf "${data:?}/ai-hive" "${data:?}/ai-hive.new" "${data:?}/ai-hive.previous"
  rm -f "${home:?}/.local/bin/ai-hive" "${data:?}/applications/ai-hive.desktop" \
    "${data:?}/icons/hicolor/512x512/apps/ai-hive.png" "${data:?}/icons/hicolor/scalable/apps/ai-hive.svg"
  # Only the files that the installer put there; the folder goes only if empty.
  if grep -qs 'aihive-connector@local.ai' "$connector/manifest.json"; then
    for name in manifest.json background.js content.js bridge-token.json; do
      rm -f "${connector:?}/$name"
    done
    rmdir "$connector" 2>/dev/null || true
  fi
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q "$data/applications" 2>/dev/null || true
  fi
  if [[ "${1:-}" == --purge ]]; then
    rm -rf "${state:?}" "${XDG_CACHE_HOME:-${home:?}/.cache}/ai-hive"
    echo "AI HIVE, ayarları ve sohbet geçmişi kaldırıldı."
  else
    echo "AI HIVE kaldırıldı. Ayarlar ve geçmiş duruyor: $state (silmek için: --purge)"
  fi
}

main "$@"
