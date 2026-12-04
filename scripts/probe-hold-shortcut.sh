#!/usr/bin/env bash
# Record XDG GlobalShortcuts portal timing signals for UTTER Hold-mode diagnostics.
# Privacy: captures ONLY D-Bus shortcut signal timing & metadata (zero audio, zero transcripts).
# Reusable on Fedora 45 (GNOME 51) and Fedora 43 (GNOME 49).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_FILE=""
DURATION=""
SHORTCUT="LOGO+ALT+space"
APP_ID="dev.utter.Utter"

usage() {
  cat <<'EOF'
Usage: ./scripts/probe-hold-shortcut.sh [--out FILE] [--duration SECONDS] [--trigger TRIGGER]

Registers a GlobalShortcuts portal session for UTTER and records exact
Activated / Deactivated / Session::Closed timing signals (compositor timestamp
and local monotonic clock). Zero audio and zero transcripts are captured.
Press Ctrl+C to stop (or pass --duration SECONDS).
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      OUT_FILE="$2"
      shift 2
      ;;
    --duration)
      DURATION="$2"
      shift 2
      ;;
    --trigger)
      SHORTCUT="$2"
      shift 2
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

if [[ -z "$OUT_FILE" ]]; then
  mkdir -p "$REPO_ROOT/TMP"
  HOST_SLUG="$(hostname -s 2>/dev/null || echo host)"
  OUT_FILE="$REPO_ROOT/TMP/hold-probe-${HOST_SLUG}-$(date +%Y%m%d-%H%M%S).log"
else
  mkdir -p "$(dirname "$OUT_FILE")"
fi

{
  echo "=== UTTER GlobalShortcuts Hold Probe ==="
  echo "Date: $(date -Is)"
  echo "Host: $(hostname 2>/dev/null || echo unknown)"
  if [[ -r /etc/os-release ]]; then
    grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release || true
  fi
  echo "Desktop: ${XDG_CURRENT_DESKTOP:-unknown} (${XDG_SESSION_TYPE:-unknown})"
  echo "GNOME Shell: $(gnome-shell --version 2>/dev/null || echo unavailable)"
  echo "Packages:"
  rpm -q xdg-desktop-portal xdg-desktop-portal-gnome mutter 2>/dev/null || true
  echo "Keyboard repeat:"
  echo "  repeat=$(gsettings get org.gnome.desktop.peripherals.keyboard repeat 2>/dev/null || echo unknown)"
  echo "  delay=$(gsettings get org.gnome.desktop.peripherals.keyboard delay 2>/dev/null || echo unknown)"
  echo "  repeat-interval=$(gsettings get org.gnome.desktop.peripherals.keyboard repeat-interval 2>/dev/null || echo unknown)"
  echo "GNOME custom-keybindings: $(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings 2>/dev/null || echo unknown)"
  echo "=== Events (zero audio, zero transcripts) ==="
} > "$OUT_FILE"

echo "Recording GlobalShortcuts probe to: $OUT_FILE"

exec /usr/bin/python3 -u - "$OUT_FILE" "$APP_ID" "$SHORTCUT" "${DURATION:-0}" <<'PYEOF'
import signal
import sys
import time
import uuid

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

out_path = sys.argv[1]
app_id = sys.argv[2]
preferred_trigger = sys.argv[3]
duration_s = float(sys.argv[4])

out = open(out_path, "a", encoding="utf-8", buffering=1)
t0 = time.monotonic()
last_mono_ms = None
session_handle = None
loop = GLib.MainLoop()


def log(line: str) -> None:
    out.write(line + "\n")
    out.flush()
    print(line, flush=True)


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
sender = bus.get_unique_name().lstrip(":").replace(".", "_")

# Register host app_id so GlobalShortcuts works even outside a .desktop cgroup
try:
    bus.call_sync(
        "org.freedesktop.portal.Desktop",
        "/org/freedesktop/portal/desktop",
        "org.freedesktop.host.portal.Registry",
        "Register",
        GLib.Variant("(sa{sv})", (app_id, {})),
        None,
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )
    log(f"REGISTRY_OK app_id={app_id}")
except Exception as exc:
    log(f"REGISTRY_NOTE {exc}")


def on_signal(_conn, _sender, _path, iface, member, params):
    global last_mono_ms
    mono_ms = (time.monotonic() - t0) * 1000.0
    dt_ms = 0.0 if last_mono_ms is None else (mono_ms - last_mono_ms)
    last_mono_ms = mono_ms

    if iface == "org.freedesktop.portal.Session" and member == "Closed":
        log(f"mono_ms={mono_ms:9.2f} dt_ms={dt_ms:8.2f} EVENT=SessionClosed path={_path}")
        return

    if member in ("Activated", "Deactivated"):
        sh, sc_id, ts, opts = params.unpack()
        has_token = "activation_token" in opts and bool(opts["activation_token"])
        opt_keys = sorted(opts.keys())
        log(
            f"mono_ms={mono_ms:9.2f} dt_ms={dt_ms:8.2f} EVENT={member:<11} "
            f"id={sc_id} ts={ts} has_token={has_token} opt_keys={opt_keys}"
        )
    elif member == "ShortcutsChanged":
        sh, shortcuts = params.unpack()
        log(f"mono_ms={mono_ms:9.2f} EVENT=ShortcutsChanged shortcuts={shortcuts!r}")


for sig_name in ("Activated", "Deactivated", "ShortcutsChanged"):
    bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.GlobalShortcuts",
        sig_name,
        "/org/freedesktop/portal/desktop",
        None,
        Gio.DBusSignalFlags.NONE,
        on_signal,
    )


def on_bind_resp(_conn, _sender, _path, _iface, _sig, params):
    code, results = params.unpack()
    log(f"BIND_RESPONSE code={code} results={results!r}")


def on_create_resp(_conn, _sender, _path, _iface, _sig, params):
    global session_handle
    code, results = params.unpack()
    if code != 0 or "session_handle" not in results:
        log(f"CREATE_FAILED code={code} results={results!r}")
        loop.quit()
        return
    session_handle = str(results["session_handle"])
    log(f"SESSION_OK handle={session_handle}")
    bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Session",
        "Closed",
        session_handle,
        None,
        Gio.DBusSignalFlags.NONE,
        on_signal,
    )
    req_token = f"probe_bind_{uuid.uuid4().hex[:8]}"
    req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"
    bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Request",
        "Response",
        req_path,
        None,
        Gio.DBusSignalFlags.NONE,
        on_bind_resp,
    )
    shortcuts = [
        (
            "utter-hold",
            {
                "description": GLib.Variant("s", "Hold to dictate with UTTER"),
                "preferred_trigger": GLib.Variant("s", preferred_trigger),
            },
        )
    ]
    try:
        bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.GlobalShortcuts",
            "BindShortcuts",
            GLib.Variant(
                "(oa(sa{sv})sa{sv})",
                (
                    session_handle,
                    shortcuts,
                    "",
                    {"handle_token": GLib.Variant("s", req_token)},
                ),
            ),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
    except Exception as exc:
        log(f"BIND_CALL_ERROR {exc}")
        loop.quit()


req_token = f"probe_req_{uuid.uuid4().hex[:8]}"
sess_token = f"probe_sess_{uuid.uuid4().hex[:8]}"
req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"
bus.signal_subscribe(
    "org.freedesktop.portal.Desktop",
    "org.freedesktop.portal.Request",
    "Response",
    req_path,
    None,
    Gio.DBusSignalFlags.NONE,
    on_create_resp,
)

try:
    bus.call_sync(
        "org.freedesktop.portal.Desktop",
        "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.GlobalShortcuts",
        "CreateSession",
        GLib.Variant(
            "(a{sv})",
            (
                {
                    "handle_token": GLib.Variant("s", req_token),
                    "session_handle_token": GLib.Variant("s", sess_token),
                },
            ),
        ),
        None,
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )
except Exception as exc:
    log(f"CREATE_CALL_ERROR {exc}")
    sys.exit(1)


def shutdown(*_args):
    if session_handle:
        try:
            bus.call_sync(
                "org.freedesktop.portal.Desktop",
                session_handle,
                "org.freedesktop.portal.Session",
                "Close",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except Exception:
            pass
    log("PROBE_STOPPED")
    loop.quit()


signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)
if duration_s > 0:
    GLib.timeout_add(int(duration_s * 1000), lambda: (shutdown(), False)[1])

loop.run()
PYEOF
