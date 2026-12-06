from __future__ import annotations

import re

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
SANSKRIT_MARKERS = ("॥", "ः", "ॐ", "श्लोक", "तथा", "अस्ति", "भवति", "इति")


def detect_text_language(text: str) -> str:
    """Detect whether visible text is English, Hindi (Devanagari), Hinglish (mixed), or Sanskrit."""
    if not text or not text.strip():
        return "unknown"

    dev_chars = len(DEVANAGARI_RE.findall(text))
    latin_words = len(LATIN_WORD_RE.findall(text))

    if dev_chars > 0:
        if any(m in text for m in SANSKRIT_MARKERS) and latin_words == 0:
            return "sa"
        if latin_words >= 2:
            return "hi-en"
        return "hi"

    if latin_words > 0:
        return "en"

    # Symbols/numbers only (e.g. equations)
    return "math"
