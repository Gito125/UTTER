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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    # Handle --version / --help cleanly without initializing GTK
    parser.parse_args(raw_argv)

    from utter.app import run_gui

    return run_gui(["utter", *raw_argv])


if __name__ == "__main__":
    raise SystemExit(main())
