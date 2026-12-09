"""Which Council Member a Campaign Finance Board recipient is. One owner.

The CFB names a contribution's recipient by the candidate's first and last name
and an office code; the Council's discretionary disclosure names a sponsor by a
Legistar person id (BetaNYC's `council_member_id`). Databook's `ccmembers` carries
both: its `Council Member ID` IS the Legistar id (7569 is James G. Van Bramer in
both). So a recipient is resolved by NAME to a `ccmembers` id, and to nothing when
the name is ambiguous: a guess would tie one official's contributions to another's
awards.

Measured 2026-10-19 on the CFB's doing-business summary (fbkk-n4e3): 14,216 of
19,393 non-refunded contributions (2015-26) went to a person who served on the
Council. The unresolved rest went to mayoral, Comptroller, Borough President and
state candidates, which is correct.

Two rules, both measured:
  - ACCENTS ARE FOLDED. "Amanda Farías" in one source and "Amanda Farias" in the
    other resolved to nothing before (296 contributions).
  - SURNAME ALONE only for a Council-office race (office codes 5 and 55), and only
    where the surname belongs to one member: a recipient listed as "James" by the
    CFB and "Jimmy" elsewhere still resolves; two members named Diaz never do.

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import re
import unicodedata

COUNCIL_OFFICES = frozenset({"5", "55"})
_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv)\b\.?", re.I)
_INITIAL = re.compile(r"[A-Za-z]\.?")


def ascii_fold(s) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def name_norm(s) -> str:
    """The [A-Z0-9] skeleton of an organization name, the key Databook's vendor
    sub-tables and Doing Business tables already use (`vendor_name_norm`)."""
    return re.sub(r"[^A-Z0-9]", "", ascii_fold(s).upper())


def _letters(s) -> str:
    return re.sub(r"[^a-z]", "", ascii_fold(s).lower())


def _full_key(first, last) -> str:
    first = ascii_fold(first).strip().split(" ")[0] if first else ""
    return _letters(first) + "|" + _letters(_SUFFIX.sub("", ascii_fold(last)))


def _surname_key(last) -> str:
    return "|" + _letters(_SUFFIX.sub("", ascii_fold(last)))


def build_index(members) -> dict:
    """members: iterable of (member_id, full_name), e.g. `ccmembers` rows. Returns a
    key -> member_id map holding only keys that name exactly ONE member."""
    seen: dict = {}
    for mid, full in members:
        toks = [t for t in _SUFFIX.sub("", ascii_fold(full)).replace(",", " ").split()
                if not _INITIAL.fullmatch(t)]
        if len(toks) < 2 or not mid:
            continue
        last = " ".join(toks[1:])
        for key in (_full_key(toks[0], last), _surname_key(last)):
            seen.setdefault(key, set()).add(str(mid))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def resolve(index: dict, first, last, office_code) -> str | None:
    """The `ccmembers` id a CFB recipient is, or None."""
    mid = index.get(_full_key(first, last))
    if mid:
        return mid
    if str(office_code or "").strip() in COUNCIL_OFFICES:
        return index.get(_surname_key(last))
    return None
