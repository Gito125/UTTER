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
        help="Toggle recording in the running UTTER instance.",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Show and focus the UTTER window.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.toggle or args.show:
        print(
            f"{APP_NAME} UI is scheduled for Phase 2 (see docs/PROGRESS.md).",
            file=sys.stderr,
        )
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
