"""Smoke tests verifying the Phase 0 package skeleton."""

from __future__ import annotations

import pytest

from utter import APP_ID, APP_NAME, APP_TAGLINE, __version__
from utter.cli import main


def test_package_metadata() -> None:
    assert APP_NAME == "UTTER"
    assert APP_TAGLINE == "Speak. Transcribe. Create."
    assert APP_ID == "dev.utter.Utter"
    assert __version__


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert f"UTTER {__version__}" in captured.out
