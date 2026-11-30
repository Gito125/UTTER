"""CLI entry point for the UTTER speech engine worker."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from utter_engine import __version__
from utter_engine.server import run_stdio_server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utter-engine",
        description="Isolated local speech-to-text worker for UTTER.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"utter-engine {__version__}",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Run the length-prefixed stdio IPC worker loop (default).",
    )
    parser.parse_args(argv)
    return run_stdio_server()


if __name__ == "__main__":
    raise SystemExit(main())
