"""Command-line entry point for UTTER."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from utter import APP_NAME, APP_TAGLINE, __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="utter",
        description=f"{APP_NAME} — {APP_TAGLINE}",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} {__version__}",
    )
    parser.add_argument(
        "--toggle",
        action="store_true",
        help="Show UTTER and toggle recording in the running instance.",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Show and focus the UTTER window.",
    )
    parser.add_argument(
        "--background",
        action="store_true",
        help="Start quietly in the background and preload the speech model.",
    )
    parser.add_argument(
        "--quit",
        action="store_true",
        help="Cleanly quit a running UTTER instance and exit.",
    )
    parser.add_argument(
        "--install-shortcut",
        action="store_true",
        help="Register UTTER's global Super+Alt+Space toggle shortcut in GNOME and exit.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force --install-shortcut even when UTTER is configured for Hold mode.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    # Handle --version / --help / --install-shortcut cleanly without initializing GTK
    args = parser.parse_args(raw_argv)

    if args.install_shortcut:
        from utter.config.settings import load_settings
        from utter.system.shortcuts import install_gnome_shortcut

        cfg = load_settings()
        if cfg.recording_mode == "hold" and not args.force:
            print(
                "Skipped GNOME Toggle shortcut: UTTER is in Hold mode "
                "(managed by GlobalShortcuts portal; pass --force to override)."
            )
            return 0
        ok, msg = install_gnome_shortcut(cfg.shortcut)
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    from utter.app import run_gui

    return run_gui(["utter", *raw_argv])


if __name__ == "__main__":
    raise SystemExit(main())
