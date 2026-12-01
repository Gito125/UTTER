#!/usr/bin/env bash
set -euo pipefail

# One-command self-healing installer & launcher for UTTER.
#
# - Validates both `.venv` (UI) and `engine/.venv` (speech worker) and detects moved/broken venvs.
# - Optional `--repair` flag rebuilds broken virtual environments via `uv`.
# - Installs a stable `~/.local/bin/utter` wrapper pointing to this repo.
# - Updates GNOME icons, `.desktop` launcher, global shortcut, and autostart together.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPAIR=0
SKIP_SHORTCUT=0

usage() {
  cat <<'EOF'
Usage: ./scripts/install-desktop.sh [--repair] [--skip-shortcut] [-h|--help]

Options:
  --repair         Automatically rebuild missing or moved .venv / engine/.venv with uv.
  --skip-shortcut  Skip registering the GNOME Super+Alt+Space custom shortcut.
  -h, --help       Show this help text and exit.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repair)
      REPAIR=1
      shift
      ;;
    --skip-shortcut)
      SKIP_SHORTCUT=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
NC='\033[0m'

check_shebang_in_repo() {
  local script="$1"
  local expected_venv="$2"
  [[ -x "$script" ]] || return 1
  local first_line=""
  IFS= read -r first_line < "$script" || true
  [[ "$first_line" == \#!* ]] || return 1
  local interp="${first_line#\#!}"
  interp="${interp%% *}"
  [[ -x "$interp" ]] || return 1
  [[ "$interp" == "$expected_venv/"* ]] || return 1
  return 0
}

check_ui_venv() {
  local venv="$REPO_DIR/.venv"
  local bin="$venv/bin/utter"
  local py="$venv/bin/python"
  check_shebang_in_repo "$bin" "$venv" || return 1
  "$py" - "$REPO_DIR/src/utter" <<'PY' >/dev/null 2>&1
import pathlib, sys
import gi, utter  # noqa: F401
expected = pathlib.Path(sys.argv[1]).resolve()
actual = pathlib.Path(utter.__file__).resolve().parent
sys.exit(0 if actual == expected else 1)
PY
}

check_engine_venv() {
  local venv="$REPO_DIR/engine/.venv"
  local bin="$venv/bin/utter-engine"
  local py="$venv/bin/python"
  check_shebang_in_repo "$bin" "$venv" || return 1
  "$py" - "$REPO_DIR/engine/src/utter_engine" <<'PY' >/dev/null 2>&1
import pathlib, sys
import utter_engine
expected = pathlib.Path(sys.argv[1]).resolve()
actual = pathlib.Path(utter_engine.__file__).resolve().parent
sys.exit(0 if actual == expected else 1)
PY
}

repair_ui_venv() {
  echo -e "${YELLOW}Rebuilding UI virtual environment at $REPO_DIR/.venv ...${NC}"
  rm -rf "$REPO_DIR/.venv"
  uv venv --python /usr/bin/python3 --system-site-packages "$REPO_DIR/.venv"
  uv pip install --python "$REPO_DIR/.venv/bin/python" -e "$REPO_DIR[dev]"
}

repair_engine_venv() {
  echo -e "${YELLOW}Rebuilding speech engine environment at $REPO_DIR/engine/.venv ...${NC}"
  rm -rf "$REPO_DIR/engine/.venv"
  uv python install 3.12
  uv venv --python 3.12 "$REPO_DIR/engine/.venv"
  uv pip install --python "$REPO_DIR/engine/.venv/bin/python" -e "$REPO_DIR/engine[bench,dev]"
}

UI_OK=1
ENGINE_OK=1
check_ui_venv || UI_OK=0
check_engine_venv || ENGINE_OK=0

if [[ "$UI_OK" -eq 0 || "$ENGINE_OK" -eq 0 ]]; then
  if [[ "$REPAIR" -eq 1 ]]; then
    if ! command -v uv >/dev/null 2>&1; then
      echo -e "${RED}ERROR: --repair requires 'uv' on PATH, but 'uv' was not found.${NC}" >&2
      exit 1
    fi
    [[ "$UI_OK" -eq 0 ]] && repair_ui_venv
    [[ "$ENGINE_OK" -eq 0 ]] && repair_engine_venv
    check_ui_venv || { echo -e "${RED}ERROR: UI .venv still unhealthy after repair.${NC}" >&2; exit 1; }
    check_engine_venv || { echo -e "${RED}ERROR: engine/.venv still unhealthy after repair.${NC}" >&2; exit 1; }
  else
    echo -e "${RED}ERROR: One or more UTTER virtual environments are missing, broken, or were moved!${NC}" >&2
    if [[ "$UI_OK" -eq 0 ]]; then
      echo "  - UI .venv failed health check: $REPO_DIR/.venv" >&2
    fi
    if [[ "$ENGINE_OK" -eq 0 ]]; then
      echo "  - Engine .venv failed health check: $REPO_DIR/engine/.venv" >&2
    fi
    echo "" >&2
    echo "Run automatic repair:" >&2
    echo "  ./scripts/install-desktop.sh --repair" >&2
    echo "" >&2
    echo "Or rebuild manually:" >&2
    if [[ "$UI_OK" -eq 0 ]]; then
      echo "  rm -rf \"$REPO_DIR/.venv\" && uv venv --python /usr/bin/python3 --system-site-packages \"$REPO_DIR/.venv\" && uv pip install --python \"$REPO_DIR/.venv/bin/python\" -e \"$REPO_DIR[dev]\"" >&2
    fi
    if [[ "$ENGINE_OK" -eq 0 ]]; then
      echo "  rm -rf \"$REPO_DIR/engine/.venv\" && uv venv --python 3.12 \"$REPO_DIR/engine/.venv\" && uv pip install --python \"$REPO_DIR/engine/.venv/bin/python\" -e \"$REPO_DIR/engine[bench,dev]\"" >&2
    fi
    exit 1
  fi
fi

# 1. Install stable ~/.local/bin/utter wrapper pointing to the active repo
BIN_DIR="$HOME/.local/bin"
WRAPPER_BIN="$BIN_DIR/utter"
mkdir -p "$BIN_DIR"

cat > "$WRAPPER_BIN" <<EOF
#!/usr/bin/env bash
set -euo pipefail

UTTER_REPO=$(printf '%q' "$REPO_DIR")
UTTER_VENV_BIN="\$UTTER_REPO/.venv/bin/utter"

_fail() {
  local msg="\$1"
  echo "UTTER launcher error: \$msg" >&2
  if command -v notify-send >/dev/null 2>&1; then
    notify-send -u critical "UTTER failed to launch" "\$msg" >/dev/null 2>&1 || true
  fi
  exit 1
}

if [[ ! -x "\$UTTER_VENV_BIN" ]]; then
  _fail "Repository moved or .venv missing at \$UTTER_REPO. Run ./scripts/install-desktop.sh --repair inside the UTTER repo."
fi

IFS= read -r _shebang < "\$UTTER_VENV_BIN" || true
if [[ "\$_shebang" == \#!* ]]; then
  _interp="\${_shebang#\#!}"
  _interp="\${_interp%% *}"
  if [[ -n "\$_interp" && ! -x "\$_interp" ]]; then
    _fail ".venv interpreter missing (\$_interp) — repo may have been moved. Run ./scripts/install-desktop.sh --repair."
  fi
fi

exec "\$UTTER_VENV_BIN" "\$@"
EOF
chmod +x "$WRAPPER_BIN"

# 2. Install scalable & symbolic icons + .desktop entry using the stable wrapper
ICON_SCALABLE_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
ICON_SYMBOLIC_DIR="$HOME/.local/share/icons/hicolor/symbolic/apps"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$ICON_SCALABLE_DIR" "$ICON_SYMBOLIC_DIR" "$APP_DIR"

# Remove any stale duplicate UTTER .desktop entries pointing to a moved/old repo path
for old_desktop in "$APP_DIR"/*.desktop; do
  [[ -f "$old_desktop" ]] || continue
  [[ "$(basename "$old_desktop")" == "dev.utter.Utter.desktop" ]] && continue
  if grep -q "ORACLE Voice Bridge/.venv/bin/utter" "$old_desktop" 2>/dev/null; then
    rm -f "$old_desktop"
  fi
done

cp "$REPO_DIR/data/icons/dev.utter.Utter.svg" "$ICON_SCALABLE_DIR/dev.utter.Utter.svg"
cp "$REPO_DIR/data/icons/dev.utter.Utter-symbolic.svg" "$ICON_SYMBOLIC_DIR/dev.utter.Utter-symbolic.svg"

QUOTED_BIN="\"$WRAPPER_BIN\""
sed "s|@UTTER_BIN@|$QUOTED_BIN|g" "$REPO_DIR/data/dev.utter.Utter.desktop.in" > "$APP_DIR/dev.utter.Utter.desktop"
chmod +x "$APP_DIR/dev.utter.Utter.desktop"

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

# 3. Sync GNOME global shortcut (Toggle) to use the stable wrapper
SHORTCUT_MSG="skipped (--skip-shortcut)"
if [[ "$SKIP_SHORTCUT" -eq 0 ]]; then
  if command -v gsettings >/dev/null 2>&1; then
    SHORTCUT_MSG="$("$WRAPPER_BIN" --install-shortcut 2>&1 || true)"
  else
    SHORTCUT_MSG="gsettings not found (skipped)"
  fi
fi

# 4. Sync login autostart entry if already enabled in ~/.config/autostart or config.toml
AUTOSTART_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/dev.utter.Utter.desktop"
CONFIG_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/utter/config.toml"
AUTOSTART_SYNCED="not enabled"

SHOULD_SYNC_AUTOSTART=0
if [[ -f "$AUTOSTART_FILE" ]]; then
  SHOULD_SYNC_AUTOSTART=1
elif [[ -f "$CONFIG_FILE" ]] && grep -Eq '^[[:space:]]*autostart_at_login[[:space:]]*=[[:space:]]*true' "$CONFIG_FILE"; then
  SHOULD_SYNC_AUTOSTART=1
fi

if [[ "$SHOULD_SYNC_AUTOSTART" -eq 1 ]]; then
  "$REPO_DIR/.venv/bin/python" - "$WRAPPER_BIN" <<'PY'
import sys
from utter.system.autostart import set_autostart
ok, msg = set_autostart(True, utter_bin=sys.argv[1])
if not ok:
    print(msg, file=sys.stderr)
    sys.exit(1)
PY
  AUTOSTART_SYNCED="$AUTOSTART_FILE"
fi

echo -e "${GREEN}Installed & synced UTTER successfully:${NC}"
echo "  - Wrapper:   $WRAPPER_BIN -> $REPO_DIR"
echo "  - Desktop:   $APP_DIR/dev.utter.Utter.desktop"
echo "  - Icons:     $ICON_SCALABLE_DIR/dev.utter.Utter.svg"
echo "  - Shortcut:  $SHORTCUT_MSG"
echo "  - Autostart: $AUTOSTART_SYNCED"

if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  echo -e "${YELLOW}Note: $BIN_DIR is not on your PATH. Add 'export PATH=\"\$HOME/.local/bin:\$PATH\"' to run 'utter' directly from any terminal.${NC}"
fi
