#!/usr/bin/env bash
# AI HIVE installer. Safe to run again: it updates an existing installation,
# keeps user data and restores the old version if the new one does not start.
set -Eeuo pipefail

TMP=""
die() { echo "HATA: $1" >&2; exit 1; }
cleanup() { if [[ -n "$TMP" ]]; then rm -rf "${TMP:?}"; fi; }

main() {
  local repo="${AI_HIVE_REPO:-Denizstyy/ai-hive}" branch="${AI_HIVE_BRANCH:-main}"
  local python="${AI_HIVE_PYTHON:-python3}" source="${AI_HIVE_SOURCE:-}" missing=() result reason
  trap cleanup EXIT

  [[ "$(uname -s)" == Linux ]] || die "AI HIVE yalnızca Linux'u destekler."
  [[ "$(id -u)" -ne 0 || -n "${AI_HIVE_ALLOW_ROOT:-}" ]] ||
    die "sudo kullanma; kurulum kendi kullanıcı hesabına yapılır."

  echo "[1/3] Bağımlılıklar kontrol ediliyor…"
  if command -v "$python" >/dev/null 2>&1; then
    "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 veya daha yenisi gerekli."
    "$python" -c 'import tkinter' >/dev/null 2>&1 || missing+=(python3-tk)
  else
    missing+=(python3 python3-tk)
  fi
  if [[ -z "$source" ]]; then
    command -v curl >/dev/null 2>&1 || missing+=(curl)
    command -v tar >/dev/null 2>&1 || missing+=(tar)
  fi
  if (( ${#missing[@]} )); then
    die "Eksik paketler var, hiçbir şey değiştirilmedi. Önce şunu çalıştır:
  sudo apt install ${missing[*]}"
  fi
  command -v firefox >/dev/null 2>&1 || echo "UYARI: Firefox bulunamadı. AI sekmelerini bağlamak için gerekecek."

  if [[ -z "$source" ]]; then
    echo "[2/3] AI HIVE indiriliyor…"
    TMP="$(mktemp -d)"
    curl -fsSL --retry 3 --connect-timeout 15 \
      "https://github.com/${repo}/archive/refs/heads/${branch}.tar.gz" -o "$TMP/ai-hive.tar.gz" ||
      die "İndirme başarısız. İnternet bağlantını kontrol et. Mevcut kurulum değiştirilmedi."
    mkdir "$TMP/source"
    tar -xzf "$TMP/ai-hive.tar.gz" -C "$TMP/source" --strip-components=1 ||
      die "Arşiv açılamadı. Mevcut kurulum değiştirilmedi."
    source="$TMP/source"
  else
    echo "[2/3] Yerel kaynak kullanılıyor: $source"
  fi

  echo "[3/3] Kuruluyor ve Bridge başlatılıyor…"
  if ! result="$("$python" "$source/updater.py" --install "$source")"; then
    reason="$("$python" -c 'import json,sys; print(json.loads(sys.argv[1]).get("error",""))' "$result" 2>/dev/null || true)"
    die "Kurulum tamamlanamadı; varsa önceki sürüm geri yüklendi.
  ${reason}"
  fi

  echo
  echo "AI HIVE $(cat "${XDG_DATA_HOME:-$HOME/.local/share}/ai-hive/VERSION") kuruldu."
  echo "Açmak için uygulama menüsünde AI HIVE'a tıkla veya şunu çalıştır: ~/.local/bin/ai-hive"
  echo "Firefox eklentisi: ${AI_HIVE_EXTENSION_DIR:-$HOME/AI-HIVE-Firefox}/manifest.json"
  echo "  about:debugging#/runtime/this-firefox > Geçici Eklenti Yükle > bu dosyayı seç."
  echo "Güncellediysen: açık AI HIVE penceresini kapatıp aç, aynı Firefox sayfasında eklentiye"
  echo "  Yeniden yükle de, sonra AI sekmelerini F5 ile yenile."
}

# Everything is inside main, so a download that is cut off runs nothing.
main "$@"
