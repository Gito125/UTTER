"""CLI entry point for the UTTER speech engine worker."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from utter_engine import __version__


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
    parser.parse_args(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
