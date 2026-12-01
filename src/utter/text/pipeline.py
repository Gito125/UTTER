"""Modular, toggleable local text cleanup pipeline (ADR 0009).

All transforms are deterministic, pure Python, 100% offline, and individually
toggleable via `UtterSettings`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Common developer phonetic misrecognitions observed on APHELION Phase 1 benchmarks
DEFAULT_PHONETIC_ALIASES: dict[str, str] = {
    "ata": "UTTER",
    "atta": "UTTER",
    "pipe wire src": "pipewiresrc",
    "pipewire src": "pipewiresrc",
    "pipe wire set": "pipewiresrc",
    "g streamer": "GStreamer",
    "d streamer": "GStreamer",
    "pyg object": "PyGObject",
    "pyd object": "PyGObject",
    "pie g object": "PyGObject",
    "lib adwaita": "libadwaita",
    "gtk 4": "GTK4",
    "g t k 4": "GTK4",
    "d bus": "D-Bus",
    "dbus": "D-Bus",
    "w l copy": "wl-copy",
    "wl copy": "wl-copy",
    "py test": "pytest",
    "git ignore": "gitignore",
    "config dot toml": "config.toml",
    "faster whisper": "faster-whisper",
    "sherpa onnx": "sherpa-onnx",
    "onnx runtime": "onnxruntime",
}

_FILLER_RE = re.compile(
    r"(?i)(?:,\s*(?:um+|uh+|erm+|hmm+)\s*,|"
    r"(?:^|(?<=[\s,.;:!?(\n]))(?:um+|uh+|erm+|hmm+)(?=$|[\s,.;:!?)\n])[,]*)"
)

_SPOKEN_PARAGRAPH_RE = re.compile(r"(?i)[,\s]*\bnew paragraph\b[.,\s]*")
_SPOKEN_LINE_RE = re.compile(r"(?i)[,\s]*\bnew line\b[.,\s]*")

_SPOKEN_PUNCTUATION: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\s*\bquestion mark\b[.,!?]?"), "?"),
    (re.compile(r"(?i)\s*\bexclamation mark\b[.,!?]?"), "!"),
    (re.compile(r"(?i)\s*\bexclamation point\b[.,!?]?"), "!"),
    (re.compile(r"(?i)\s*\bfull stop\b[.,!?]?"), "."),
    (re.compile(r"(?i)\s*\bperiod\b[.,!?]?"), "."),
    (re.compile(r"(?i)\s*\bcomma\b[.,!?]?"), ","),
    (re.compile(r"(?i)\s*\bsemicolon\b[.,;:!?]?"), ";"),
    (re.compile(r"(?i)\s*\bcolon\b[.,;:!?]?"), ":"),
)


@dataclass(frozen=True, slots=True)
class CleanupOptions:
    """Per-step toggle configuration passed into the local cleanup pipeline."""

    remove_fillers: bool = True
    apply_vocabulary: bool = True
    spoken_commands: bool = True
    spoken_punctuation: bool = False
    vocabulary: tuple[str, ...] = ()
    custom_replacements: dict[str, str] = field(default_factory=dict)


def remove_filler_words(text: str) -> str:
    """Remove standalone hesitation fillers (um, uh, erm, hmm) cleanly."""
    if not text:
        return ""
    had_upper_start = text.lstrip()[:1].isupper()
    cleaned = _FILLER_RE.sub("", text)
    # Collapse duplicate spaces/commas & stray punctuation collisions (e.g. "Hello, um. World")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"([ \t]+)([,.;:!?])", r"\2", cleaned)
    cleaned = re.sub(r",[ \t]*([.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r",{2,}", ",", cleaned)
    cleaned = re.sub(r"(^|\n)[ \t]*[,;]+[ \t]*", r"\1", cleaned)
    cleaned = cleaned.strip()
    if had_upper_start and cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def parse_vocabulary_rules(
    vocabulary: tuple[str, ...] | list[str],
    custom_replacements: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    """Build ordered (source_phrase -> target_term) replacement rules.

    Vocabulary entries may be plain canonical terms (e.g., `PyGObject` to fix
    casing) or explicit alias rules written as `wrong => right`.
    """
    rules: dict[str, str] = {}
    vocab_lower = {v.strip().lower() for v in vocabulary if "=>" not in v}

    # Include default phonetic aliases whose canonical target is present in vocabulary
    # (or always include common Linux/dev terms when vocabulary is enabled)
    for alias, target in DEFAULT_PHONETIC_ALIASES.items():
        if (
            not vocab_lower
            or target.lower() in vocab_lower
            or target
            in (
                "gitignore",
                "D-Bus",
                "wl-copy",
                "pytest",
                "config.toml",
                "faster-whisper",
                "sherpa-onnx",
                "onnxruntime",
            )
        ):
            rules[alias.lower()] = target

    for entry in vocabulary:
        stripped = entry.strip()
        if not stripped:
            continue
        if "=>" in stripped:
            src, dst = stripped.split("=>", 1)
            src_clean = src.strip().lower()
            dst_clean = dst.strip()
            if src_clean and dst_clean:
                rules[src_clean] = dst_clean
        else:
            rules[stripped.lower()] = stripped

    if custom_replacements:
        for src, dst in custom_replacements.items():
            src_clean = src.strip().lower()
            dst_clean = dst.strip()
            if src_clean and dst_clean:
                rules[src_clean] = dst_clean

    # Apply longest phrases first so multi-word aliases win over single-word matches
    return sorted(rules.items(), key=lambda kv: len(kv[0]), reverse=True)


def apply_vocabulary_replacements(
    text: str,
    vocabulary: tuple[str, ...] | list[str],
    custom_replacements: dict[str, str] | None = None,
) -> str:
    """Apply single-pass case-insensitive word-boundary vocabulary & phonetic alias rules."""
    if not text:
        return ""
    rules = parse_vocabulary_rules(vocabulary, custom_replacements)
    if not rules:
        return text
    lookup = dict(rules)
    alternation = "|".join(re.escape(src_lower) for src_lower, _canonical in rules)
    pattern = re.compile(rf"(?i)(?<![\w-])(?:{alternation})(?![\w-])")

    def _replace(match: re.Match[str]) -> str:
        return lookup.get(match.group(0).lower(), match.group(0))

    return pattern.sub(_replace, text)


def apply_spoken_commands(text: str) -> str:
    """Convert spoken 'new paragraph' and 'new line' commands into real line breaks."""
    if not text:
        return ""
    out = _SPOKEN_PARAGRAPH_RE.sub("\n\n", text)
    out = _SPOKEN_LINE_RE.sub("\n", out)
    if out == text:
        return text.strip()
    # Trim spaces and capitalize fresh lines created after spoken breaks (preserving line 0 casing)
    lines: list[str] = []
    for idx, line in enumerate(out.split("\n")):
        trimmed = line.strip()
        if idx > 0 and trimmed and trimmed[0].islower():
            trimmed = trimmed[0].upper() + trimmed[1:]
        lines.append(trimmed)
    return "\n".join(lines).strip()


def apply_spoken_punctuation(text: str) -> str:
    """Convert spoken punctuation words ('comma', 'period', etc.) into symbols."""
    if not text:
        return ""
    out = text
    for pattern, symbol in _SPOKEN_PUNCTUATION:
        out = pattern.sub(symbol, out)
    # Ensure a single space after punctuation when followed by a word character
    out = re.sub(r"([,.;:!?])([^\s\n\"')\]])", r"\1 \2", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def clean_transcript(text: str, options: CleanupOptions) -> str:
    """Run all enabled local text cleanup steps in deterministic order."""
    out = text.strip()
    if not out:
        return ""
    if options.remove_fillers:
        out = remove_filler_words(out)
    if options.apply_vocabulary:
        out = apply_vocabulary_replacements(
            out,
            vocabulary=options.vocabulary,
            custom_replacements=options.custom_replacements,
        )
    if options.spoken_commands:
        out = apply_spoken_commands(out)
    if options.spoken_punctuation:
        out = apply_spoken_punctuation(out)
    return out.strip()
