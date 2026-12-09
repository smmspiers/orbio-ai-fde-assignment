"""Matching applicants' free text against reference data: case, accents and typos don't matter."""

import re
import unicodedata

from rapidfuzz import fuzz, process

FUZZY_CUTOFF = 88  # out of 100; below this a typo is more likely a different word
MIN_FUZZY_LENGTH = 4  # "DF" or "MTY" must match exactly: fuzzy hits on short text are noise


def fold(text: str) -> str:
    """Lower case, no accents, punctuation as spaces, single spaces: "¡Ciudad de México!" →
    "ciudad de mexico"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", plain).split())


def closest(text: str, choices: list[str]) -> str | None:
    """The folded choice nearest to folded ``text``, if it's close enough to be a typo."""
    if len(text) < MIN_FUZZY_LENGTH:
        return None
    match = process.extractOne(text, choices, scorer=fuzz.ratio, score_cutoff=FUZZY_CUTOFF)
    return match[0] if match else None
