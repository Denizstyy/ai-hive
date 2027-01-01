#!/usr/bin/env bash
set -Eeuo pipefail
REPO="${AI_HIVE_REPO:-Denizstyy/ai-hive}"
BRANCH="${AI_HIVE_BRANCH:-main}"
BASE="https://github.com/${REPO}/archive/refs/heads/${BRANCH}.tar.gz"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
command -v curl >/dev/null || { echo "curl gerekli."; exit 1; }
command -v tar >/dev/null || { echo "tar gerekli."; exit 1; }
command -v python3 >/dev/null || { echo "Python 3 gerekli."; exit 1; }
curl -fL --retry 3 "$BASE" -o "$TMP/ai-hive.tar.gz"
tar -xzf "$TMP/ai-hive.tar.gz" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -n1)"
[ -n "$SRC" ] || { echo "Kaynak arşivi açılamadı."; exit 1; }
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter eksik. Ubuntu/Zorin: sudo apt install python3-tk"
  exit 1
fi
mkdir -p "$HOME/.local/share/ai-hive" "$HOME/.local/bin" "$HOME/.local/share/applications"
rm -rf "$HOME/.local/share/ai-hive"/*
cp -a "$SRC"/. "$HOME/.local/share/ai-hive/"
cat > "$HOME/.local/bin/ai-hive" <<'LAUNCHER'
#!/usr/bin/env bash
exec "$HOME/.local/share/ai-hive/run.sh" "$@"
LAUNCHER
chmod +x "$HOME/.local/bin/ai-hive" "$HOME/.local/share/ai-hive/run.sh" "$HOME/.local/share/ai-hive/start-web.sh"
python3 "$HOME/.local/share/ai-hive/tools/generate_icon.py" --output "$HOME/.local/share/ai-hive/assets/icon.png"
ICON_DIR="$HOME/.local/share/icons/hicolor/512x512/apps"
mkdir -p "$ICON_DIR"
cp "$HOME/.local/share/ai-hive/assets/icon.png" "$ICON_DIR/ai-hive.png"
# Refresh the desktop database so the launcher and running window share one identity.
sed "s|Exec=ai-hive|Exec=$HOME/.local/bin/ai-hive|" "$HOME/.local/share/ai-hive/linux/ai-hive.desktop" > "$HOME/.local/share/applications/ai-hive.desktop"
chmod 644 "$HOME/.local/share/applications/ai-hive.desktop" "$ICON_DIR/ai-hive.png"
gtk-update-icon-cache -f "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
echo "AI HIVE kuruldu. Uygulamalar menüsünden açabilir veya 'ai-hive' komutunu çalıştırabilirsin."
echo "Firefox eklentisi: about:debugging > This Firefox > Load Temporary Add-on > firefox/manifest.json."
