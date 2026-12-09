"""Text cut for a reader (the contribution digest and the reminder email; owner, 2026-11-03).

Never mid-word: a cut ends at a sentence, or at a word with an ellipsis. Dependency-free,
so tests load it by path.
"""
from __future__ import annotations

import re

# A sentence ends at . ! or ? followed by space and a capital, a digit, a quote or a bracket,
# except after the abbreviations a closing note uses.
_END = re.compile(r"[.!?](?=\s+[\"'(\[A-Z0-9])")
_ABBREV = ("e.g.", "i.e.", "vs.", "etc.", "approx.", "no.", "St.", "Dr.")
_INITIALS = re.compile(r"(?:^|\s)(?:[A-Z]\.){2,}$")            # U.S., N.Y.


def clip(text: str | None, limit: int) -> str:
    """`text` whole if it fits, else cut at the last word that fits, with an ellipsis."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut else text[:limit]
    return cut.rstrip(" ,;:–—-(") + "…"


def sentences(text: str | None) -> list:
    """`text` split into sentences, keeping each one's end mark."""
    text = " ".join((text or "").split())
    out, start = [], 0
    for m in _END.finditer(text):
        piece = text[start:m.end()]
        if any(piece.endswith(a) for a in _ABBREV) or _INITIALS.search(piece):
            continue
        out.append(piece.strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def first_sentence(text: str | None, limit: int = 220) -> str:
    """The first sentence, clipped at a word if it alone is longer than `limit`."""
    s = sentences(text)
    return clip(s[0], limit) if s else ""


def short_question(text: str | None, limit: int = 110) -> str:
    """A question's short title: its first sentence that asks something, else its first sentence."""
    s = sentences(text)
    asks = next((x for x in s if x.endswith("?")), None)
    return clip(asks or (s[0] if s else ""), limit)
