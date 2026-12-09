"""When a name people matched by hand may become one of an org's names in the
register WITHOUT a second look (import_curated_org_names.py), and when it must
go to the Databook Maintenance `org-names` queue instead.

The normalizer holds 1,131 org names that people matched consistently but the
register does not give that org (measured 2026-10-09). The register is the
definitive list of names (owner, 2026-10-09), so they belong there, but not
blindly: the same measurement found consistent hand matches that are WRONG.

  "COMMUNITY BOARD NO.3-QUEEN"     -> Bronx Community Board # 3       (0.68)
  "NYC Board of Correction"        -> New York City Loft Board        (0.50)
  "NEW YORK CITY FIRE PENSION FUND"-> New York City Fire Museum       (0.42)
  "NYC Office of the Comptroller"  -> NYS Office of the Comptroller   (0.97!)
  "NYC Department of Transportation"-> NYS Department of Transportation (0.97!)

The number is the normalizer's matcher score for the name against that org's
register names. A low score catches the first three. The last two score high
because the matcher gives "NYC" no weight and "NYC" vs "NYS" is one letter, so
similarity alone is not enough: a name is a CLEAR variant only when it is
similar AND says nothing that contradicts the org, a city/state or a borough.
"""

import re

MIN_SIMILARITY = 0.9

_STATE = re.compile(r"\bnys\b|\bnew york state\b|\bstate of new york\b|\bstate\b", re.I)
_CITY = re.compile(r"\bnyc\b|\bnew york city\b|\bcity of new york\b", re.I)
_BOROUGHS = {
    "bronx": re.compile(r"\bbronx\b|\bbx\b|-bron", re.I),
    "brooklyn": re.compile(r"\bbrooklyn\b|\bkings\b|\bbk\b|-broo", re.I),
    "queens": re.compile(r"\bqueens\b|-quee", re.I),
    "manhattan": re.compile(r"\bmanhattan\b|\bnew york county\b|\bmn\b|-manh", re.I),
    "staten island": re.compile(r"\bstaten island\b|\brichmond\b|\bsi\b|-stat|-rich", re.I),
}


def jurisdiction(text: str):
    """'state', 'city' or None, from what the name itself says."""
    t = text or ""
    if _STATE.search(t):
        return "state"
    if _CITY.search(t):
        return "city"
    return None


def boroughs(text: str) -> set:
    return {b for b, rx in _BOROUGHS.items() if rx.search(text or "")}


def fold(text: str) -> str:
    return " ".join((text or "").split()).lower()


def bare(name: str) -> str:
    """The name without a trailing bracketed acronym or a leading "NYC":
    "Police Department (NYPD)" and "NYC Department of Buildings" are the
    register's "Police Department" and "Department of Buildings" exactly, but
    the acronym alone kept 62 of them under 0.9 (2026-10-09)."""
    n = re.sub(r"\s*\([A-Za-z&./ -]{2,12}\)\s*$", "", name or "").strip()
    return re.sub(r"^(nyc|new york city)\s+", "", n, flags=re.I).strip()


def contradiction(name: str, org_names):
    """What in `name` contradicts the org's register names (a city/state, a
    borough, a number), or "". Independent of similarity: "COMMUNITY BOARD
    NO.10-BRON" matched to Queens Community Board # 10 is a low score AND a wrong
    borough, and only the second says it is wrong (2026-10-09: ~25 such boards)."""
    org_names = [n for n in (org_names or ()) if n]
    if not org_names:
        return ""
    mine = jurisdiction(name)
    theirs = {jurisdiction(n) for n in org_names} - {None}
    if mine == "state" and "state" not in theirs:
        return "the name says State, the org's names do not"
    if mine != "state" and theirs == {"state"}:
        return "the org's names say State, the name does not"
    if mine == "city" and "state" in theirs and "city" not in theirs:
        return "the name says City, the org's names say State"
    n_mine = set(re.findall(r"\d+", name))
    n_theirs = set().union(*(set(re.findall(r"\d+", n)) for n in org_names))
    if n_mine and n_theirs and not (n_mine & n_theirs):
        return "the name's number is not the org's (community board # 1 vs # 11)"
    b_mine = boroughs(name)
    b_theirs = set().union(*(boroughs(n) for n in org_names))
    if b_mine and b_theirs and not (b_mine & b_theirs):
        return f"the name says {', '.join(sorted(b_mine))}, the org {', '.join(sorted(b_theirs))}"
    return ""


# "N0.9": the Civil List types a zero for the O once (Manhattan's board 9).
_CB = re.compile(r"community\s*board\s*(?:n[o0]\.?|#|number)?\s*(\d{1,2})", re.I)
_BOROUGH_NAME = {"bronx": "Bronx", "brooklyn": "Brooklyn", "queens": "Queens",
                 "manhattan": "Manhattan", "staten island": "Staten Island"}


def community_board(name: str, register: dict):
    """The register's community board a name spells out ("COMMUNITY BOARD
    NO.10-BRON" -> "Bronx Community Board # 10"), as (name, org id), or None."""
    m = _CB.search(name or "")
    b = boroughs(name)
    if not m or len(b) != 1:
        return None
    want = fold(f"{_BOROUGH_NAME[next(iter(b))]} Community Board # {int(m.group(1))}")
    for k, oid in register.items():
        if fold(k) == want and oid:
            return k, str(oid)
    return None


def clear_variant(name: str, org_names, similarity: float,
                  min_similarity: float = MIN_SIMILARITY):
    """(True, "") when `name` may become one of the org's names without review;
    else (False, why). `org_names` are the register's names for that org."""
    org_names = [n for n in (org_names or ()) if n]
    if not org_names:
        return False, "the org has no names in the register to compare with"
    exact = fold(bare(name)) in {fold(n) for n in org_names}
    if not exact and (similarity is None or similarity < min_similarity):
        return False, "not similar enough to the org's names"
    mine = jurisdiction(name)
    theirs = {jurisdiction(n) for n in org_names} - {None}
    if mine == "state" and "state" not in theirs:
        return False, "the name says State, the org's names do not"
    if mine != "state" and theirs == {"state"}:
        return False, "the org's names say State, the name does not"
    if mine == "city" and "state" in theirs and "city" not in theirs:
        return False, "the name says City, the org's names say State"
    n_mine = set(re.findall(r"\d+", name))
    n_theirs = set().union(*(set(re.findall(r"\d+", n)) for n in org_names))
    if n_mine and n_theirs and not (n_mine & n_theirs):
        return False, "the name's number is not the org's (community board # 1 vs # 11)"
    b_mine = boroughs(name)
    b_theirs = set().union(*(boroughs(n) for n in org_names))
    if b_mine and b_theirs and not (b_mine & b_theirs):
        return False, f"the name says {', '.join(sorted(b_mine))}, the org {', '.join(sorted(b_theirs))}"
    return True, ""


# ── which hand matches the review queue should still ask about ──────────────
# Owner, 2026-10-09: the hand matches are already live; a person looks only at
# the ones a rule says are probably wrong. Each rule is a pattern the owner's own
# review of the list found.

_BODY = re.compile(r"\b(board|committee|commission|council|advisory|task force|panel|"
                   r"authority|fund|foundation|conservancy|alliance|association)\b", re.I)
_PLACEHOLDER = re.compile(r"\b(unknown|n/?a|none|other|misc|miscellaneous|various|tbd|"
                          r"unassigned|all agencies)\b", re.I)
_GENERIC_MAYOR = re.compile(r"(nyc )?((the )?mayor.?s office|office of the mayor)( \(otm\))?", re.I)
_SPECIFIC_MAYOR = re.compile(r"mayor.?s office (of|for|to)\b|, mayor.?s office (of|for|to)\b", re.I)
_STOP = {"of", "and", "the", "for", "&", "nyc", "new", "york", "city", "de", "to", "on", "a", "in"}
_BOROUGH_CODES = re.compile(r"^(BX|BK|MN|QN|SI)CB$", re.I)
# Words every second agency name has: on their own they say nothing about WHICH org.
_GENERIC = {"department", "office", "board", "council", "county", "services", "service",
            "administration", "mayor", "public", "commission", "authority", "agency",
            "bureau", "division", "committee", "corporation", "fund", "development",
            "management", "affairs", "york", "city", "dept", "assoc", "association", "local"}


def group_name(name: str) -> bool:
    """One name for SEVERAL orgs (all of a borough's community boards, the three
    library systems). The register has no entry for these yet (owner: later)."""
    n = (name or "").strip()
    return bool(_BOROUGH_CODES.match(n)
                or (re.search(r"\blibraries\b", n, re.I) and "court" not in n.lower())
                or re.fullmatch(r"community boards( \(all\))?", n, re.I))


def initials(name: str, keep_stop: bool = False) -> str:
    words = [w for w in re.split(r"[^A-Za-z]+", name or "") if w]
    return "".join(w[0] for w in words if keep_stop or w.lower() not in _STOP).upper()


def initials_index(register: dict) -> dict:
    """{initials: {org id}} over the register's multi-word names."""
    out = {}
    for name, oid in register.items():
        if oid and len(name.split()) >= 3:
            for k in {initials(name), initials(name, True)}:
                if len(k) >= 3:
                    out.setdefault(k, set()).add(oid)
    return out


def likely_wrong(name: str, person: dict, org_names, similarity: float,
                 suggestions=(), by_initials=None) -> list:
    """Why this hand match is probably wrong ([] when nothing says so).
    `person` is {"core_text", "org_id"}; `suggestions` the closest register
    names [{"core_text", "org_id", "score"}]; `by_initials` initials_index()."""
    why = []
    n, matched, oid = (name or "").strip(), (person or {}).get("core_text") or "", str((person or {}).get("org_id") or "")
    sim = float(similarity or 0.0)
    clash = contradiction(n, org_names)
    if clash:
        why.append(clash)                               # city/state, borough, number
    if _GENERIC_MAYOR.fullmatch(matched.strip()) and _SPECIFIC_MAYOR.search(n) and not _GENERIC_MAYOR.fullmatch(n):
        why.append("a specific Mayor's office matched to the generic Mayor's Office")
    m = _BODY.search(n)
    if m and sim < 0.5 and m.group(1).lower() not in matched.lower():
        why.append(f"the name is a {m.group(1).lower()}, the org it is matched to is not")
    code = re.sub(r"[^A-Za-z]", "", n)
    if by_initials and code and len(n) <= 8 and " " not in n:
        hits = by_initials.get(code.upper(), set())
        if hits and oid not in hits:
            why.append("its initials are another org's in the register")
    if _PLACEHOLDER.search(n):
        why.append("a placeholder, probably not an organization")
    # Another org, and not just a second register entry spelled like this one's
    # (Municipal Water Finance Authority vs NYC Municipal Water Finance Authority).
    own = {fold(bare(x)) for x in (org_names or ())}
    others = [x for x in suggestions or () if x.get("org_id") and str(x["org_id"]) != oid
              and fold(bare(x["core_text"])) not in own and len(x["core_text"]) > 3]
    top = next((x for x in suggestions or () if x.get("org_id")), None)
    if top and str(top["org_id"]) != oid and float(top.get("score") or 0) >= max(0.85, sim + 0.1):
        why.append(f"the register has a closer name for another org: {top['core_text']!r}")
    elif sim < 0.9 and any(float(x.get("score") or 0) >= max(0.75, sim) for x in others):
        # "City University": its Construction Fund and CUNY both 0.75
        tie = next(x for x in others if float(x.get("score") or 0) >= max(0.75, sim))
        why.append(f"another org's name is just as close: {tie['core_text']!r}")
    mine = {w for w in re.findall(r"[a-z]{4,}", fold(n)) if w not in _STOP and w not in _GENERIC}
    theirs = set(re.findall(r"[a-z]{4,}", " ".join(fold(x) for x in (org_names or ()))))
    for x in others:
        if float(x.get("score") or 0) < 0.7:
            continue
        key = sorted((mine - theirs) & set(re.findall(r"[a-z]{4,}", fold(x["core_text"]))))
        if key:
            # "OFFICE OF RACIAL EQUITY" -> "Office of Equity", beside the Mayor's
            # Office of Equity and RACIAL Justice
            why.append(f"the name says {', '.join(key)!r}, which another org's name has: {x['core_text']!r}")
            break
    return why
