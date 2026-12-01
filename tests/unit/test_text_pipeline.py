"""Unit tests for UTTER's modular local text cleanup pipeline (ADR 0009)."""

from __future__ import annotations

from utter.text.pipeline import (
    CleanupOptions,
    apply_spoken_commands,
    apply_spoken_punctuation,
    apply_vocabulary_replacements,
    clean_transcript,
    remove_filler_words,
)


def test_filler_removal_preserves_real_words() -> None:
    raw = "Um, I need an umbrella for the human sum, uh, before we erm ship it."
    cleaned = remove_filler_words(raw)
    assert cleaned == "I need an umbrella for the human sum before we ship it."


def test_vocabulary_and_phonetic_aliases() -> None:
    raw = "Update pipe wire src and pyd object inside utter on aphelion using g streamer."
    out = apply_vocabulary_replacements(
        raw,
        vocabulary=("UTTER", "APHELION", "PyGObject", "GStreamer", "pipewiresrc"),
    )
    assert out == "Update pipewiresrc and PyGObject inside UTTER on APHELION using GStreamer."


def test_custom_arrow_alias_rule() -> None:
    raw = "Ask aggie to open atta."
    out = apply_vocabulary_replacements(
        raw,
        vocabulary=("aggie => agy", "atta => UTTER"),
    )
    assert out == "Ask agy to open UTTER."


def test_spoken_layout_commands() -> None:
    raw = "First sentence. new line second line here. new paragraph third paragraph."
    out = apply_spoken_commands(raw)
    assert out == "First sentence.\nSecond line here.\n\nThird paragraph."


def test_spoken_punctuation_off_by_default_and_works_when_enabled() -> None:
    raw = "Hello comma world question mark"
    default_out = clean_transcript(raw, CleanupOptions())
    assert default_out == "Hello comma world question mark"

    enabled_out = clean_transcript(raw, CleanupOptions(spoken_punctuation=True))
    assert enabled_out == "Hello, world?"
    assert apply_spoken_punctuation("done full stop") == "done."


def test_toggles_are_individually_controllable() -> None:
    raw = "Um, check pipe wire src new line please"
    all_off = clean_transcript(
        raw,
        CleanupOptions(
            remove_fillers=False,
            apply_vocabulary=False,
            spoken_commands=False,
            spoken_punctuation=False,
        ),
    )
    assert all_off == raw

    all_on = clean_transcript(
        raw,
        CleanupOptions(
            remove_fillers=True,
            apply_vocabulary=True,
            spoken_commands=True,
            vocabulary=("pipewiresrc",),
        ),
    )
    assert all_on == "Check pipewiresrc\nPlease"


def test_filler_punctuation_collision_and_single_pass_vocab_and_lowercase_start() -> None:
    assert remove_filler_words("Hello, um. World") == "Hello. World"

    # Single-pass replacement avoids cascading double-substitution
    out = apply_vocabulary_replacements(
        "foo and bar",
        vocabulary=("foo => bar", "bar => baz"),
    )
    assert out == "bar and baz"

    # Spoken commands without line breaks preserve lowercase canonical vocabulary on line 0
    cleaned = clean_transcript(
        "pipe wire src works on linux",
        CleanupOptions(
            remove_fillers=True,
            apply_vocabulary=True,
            spoken_commands=True,
            vocabulary=("pipewiresrc",),
        ),
    )
    assert cleaned == "pipewiresrc works on linux"
