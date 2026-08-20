"""Lightweight, dependency-free language detection.

Detects the dominant Unicode *script* and maps it to a likely language. This is
always-on and ~free (pure Python, sub-millisecond) so every request gets a
``language`` tag regardless of which classifier tier fires. The tier-3 LLM
returns a more precise language when it runs (e.g. disambiguating Devanagari
between Hindi/Marathi), and the pipeline prefers that when available.

Romanized Indian text (Hinglish/Tanglish typed in Latin) is reported as
``romanized/en`` — the precise language is left to the LLM tier.
"""

from __future__ import annotations

# Unicode block ranges → language label. First match by dominant script wins.
_SCRIPT_RANGES: list[tuple[int, int, str]] = [
    (0x0900, 0x097F, "Hindi"),       # Devanagari (Hindi/Marathi/Sanskrit)
    (0x0980, 0x09FF, "Bengali"),
    (0x0A00, 0x0A7F, "Punjabi"),     # Gurmukhi
    (0x0A80, 0x0AFF, "Gujarati"),
    (0x0B00, 0x0B7F, "Odia"),
    (0x0B80, 0x0BFF, "Tamil"),
    (0x0C00, 0x0C7F, "Telugu"),
    (0x0C80, 0x0CFF, "Kannada"),
    (0x0D00, 0x0D7F, "Malayalam"),
    (0x0600, 0x06FF, "Urdu"),        # Arabic script (Urdu in Indian context)
]


def detect_language(text: str) -> str:
    """Return a best-effort language label for ``text``.

    ``en`` for predominantly ASCII/Latin (incl. romanized Indian text),
    ``unknown`` for empty input.
    """
    if not text or not text.strip():
        return "unknown"

    counts: dict[str, int] = {}
    latin = 0
    total_letters = 0
    for ch in text:
        cp = ord(ch)
        if not ch.isalpha():
            continue
        total_letters += 1
        if (0x0041 <= cp <= 0x024F) or (0x0250 <= cp <= 0x02AF):
            latin += 1
            continue
        for lo, hi, label in _SCRIPT_RANGES:
            if lo <= cp <= hi:
                counts[label] = counts.get(label, 0) + 1
                break

    if total_letters == 0:
        return "unknown"

    if counts:
        # Dominant non-Latin script wins.
        return max(counts, key=counts.get)  # type: ignore[arg-type]
    return "en"
