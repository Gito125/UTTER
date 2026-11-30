#!/usr/bin/env bash
set -euo pipefail

# Installs UTTER's scalable icon, symbolic icon, and GNOME .desktop launcher
# into ~/.local/share so UTTER displays its logo in the GNOME Dock, Taskbar, and App Grid.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UTTER_BIN="${1:-$REPO_DIR/.venv/bin/utter}"

ICON_SCALABLE_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
ICON_SYMBOLIC_DIR="$HOME/.local/share/icons/hicolor/symbolic/apps"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$ICON_SCALABLE_DIR" "$ICON_SYMBOLIC_DIR" "$APP_DIR"

cp "$REPO_DIR/data/icons/dev.utter.Utter.svg" "$ICON_SCALABLE_DIR/dev.utter.Utter.svg"
cp "$REPO_DIR/data/icons/dev.utter.Utter-symbolic.svg" "$ICON_SYMBOLIC_DIR/dev.utter.Utter-symbolic.svg"

# Quote Exec path safely if repository path contains spaces
QUOTED_BIN="\"$UTTER_BIN\""
sed "s|@UTTER_BIN@|$QUOTED_BIN|g" "$REPO_DIR/data/dev.utter.Utter.desktop.in" > "$APP_DIR/dev.utter.Utter.desktop"
chmod +x "$APP_DIR/dev.utter.Utter.desktop"

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

echo "Installed UTTER desktop entry & icons:"
echo "  - $ICON_SCALABLE_DIR/dev.utter.Utter.svg"
echo "  - $ICON_SYMBOLIC_DIR/dev.utter.Utter-symbolic.svg"
echo "  - $APP_DIR/dev.utter.Utter.desktop"
