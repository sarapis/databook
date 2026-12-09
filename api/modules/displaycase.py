"""City names as people write them, for DISPLAY only (design review 2026-12-03, M6).

The City publishes most names in capitals: "NEW YORK CITY DEPARTMENT OF TRANSPORTATION", "ACCENTURE LLP",
"RIVERSIDE PARK SOLDIERS & SAILORS MONUMENT", "THE DAKOTA INC.", a head officer "BENJAMIN DOLLER". A follow's
label and an event's sentence carry them as published. This module is the ONE rule that writes them in normal
case where the api hands follows and their updates out (routers/follows.py: the Feed, Following, the digest
emails, the public readers) and where the place payload names a building's owner (modules/yourplace.home).
Stored rows are never rewritten: the store keeps the City's spelling, so a better rule later needs no backfill.

A building's ADDRESS ("121 CENTRAL PARK WEST", "2300 ADAM C POWELL BLVD") is cased by the same rule in address
mode (address(); owner, 2026-12-04), so a building reads the same on every page, map, label and email. Its twins
are App\\Custom\\DisplayCase::name / ::address (the pages, through App\\Custom\\PlaceLabel) and
DBMapShell.ui.name / .address (the maps, through ui.place); all three are pinned to ONE table of cases,
app/tests/fixtures/display-case.json, by tests/test_display_case_twins.py and the app's DisplayCaseTest.

The rule is the app's App\\Custom\\DisplayCase::title (#1589) and follows._readable, widened for names:
- text that already has a lower-case letter is the source's own spelling and is left alone (name());
- an acronym stays upper (follows.ACRONYMS, plus business suffixes LLC, LLP… and a few more City bodies);
- a word with a digit stays as it is (05624Z0002, CTA1, DC37, a unit 12A), except an ordinal: 79TH -> 79th;
- a word of capitals with no vowel stays upper (NYPD, DSNY, TD/CSS), unless it is an abbreviation (ST, MR, JR, PL);
- a one-letter word stays upper (an initial, Avenue A);
- MC opens a name with a second capital: MCDONALD is McDonald (MAC is left alone: Macy, Machine);
- a short joining word after the first word (a house number is not a word) is lower case (of, and, the…);
- "'S" is "'s"; O'BRIEN is O'Brien.
In an address, CT is Court (in a name it stays CT) and DOB's GAR stays GAR; a lone MC is Mc (MC KEE: Mc Kee).
In a sentence (sentence()), only a RUN of two or more capital words with at least one ordinary word is recased,
so "NYPD", "Int 1200-2026" and "TD/CSS" in a mixed sentence stay exactly as they are.
"""
from __future__ import annotations

import re

# follows.ACRONYMS (the Civil List's) is the base set; kept in step here rather than imported, because
# modules/follows imports this module.
_BASE = """ACS ALS BIC BOA BOE BXDA CCHR CCRB CDA CFB CJCC CUNY CWA DA DANY DCA DCAS DDC DEP DGS DHS
DEI DJJ DOB DOC DOE DOF DOH DOHMH DOI DOP DOS DOT DSNY DSS DVS DYCD EEO EEPC EMS EMT EOC FDNY FLSA HDA HHC HMH HPD
HR HRA HUD IBO IT KCDA LPC MA MOPD NM NY NYC NYCHA NYPD OATH OCB OCME OEM OLR OMB OMLR OTI PVB TLC UFT
I II III IIIA IIIB IV V VI VII VIII IX X XI XII"""
_MORE = """LLC LLP LP PLLC PC PA NA USA US NYS NJ CT MTA SBS EDC SCA DCP DPR DFTA DOITT DOHMH MOCS CEO CFO CPA
BIN BBL PS IS MS HS JHS IBM AT&T AI ADA HVAC GIS ID TV FM AM HIV AIDS YMCA YWCA BPL NYPL QPL CBO MWBE M/WBE"""
ACRONYMS = frozenset((_BASE + " " + _MORE).split())
# Capitals with no vowel that are abbreviations, not acronyms: "ST" is "St".
_ABBREVIATIONS = {"ST": "St", "MR": "Mr", "MRS": "Mrs", "DR": "Dr", "JR": "Jr", "SR": "Sr", "BLVD": "Blvd",
                  "PKWY": "Pkwy", "HWY": "Hwy", "FT": "Ft", "MT": "Mt", "BKLYN": "Bklyn", "CTR": "Ctr",
                  # street words as PLUTO, HPD and DOB abbreviate them
                  "PL": "Pl", "RD": "Rd", "LN": "Ln", "SQ": "Sq", "PLZ": "Plz", "PK": "Pk", "TPKE": "Tpke",
                  "HTS": "Hts", "FWY": "Fwy", "BCH": "Bch", "XPWY": "Xpwy",
                  # a lone MC opens a two-word name: "MC KEE AVENUE" is "Mc Kee Avenue"
                  "MC": "Mc"}
# In an address these are street words, not the acronyms they are in a name: CT is Court, not Connecticut.
# GAR is DOB's garage marker ("774 GAR EAST 35 STREET"): kept as published, never read as a word.
_ADDRESS_WORDS = {"CT": "Ct", "GAR": "GAR"}
_SMALL = frozenset("a an and as at by for in of on or the to with de".split())
_ORDINAL = re.compile(r"^(\d+)(ST|ND|RD|TH)$")
_MC = re.compile(r"^MC[A-Z]{2,}$")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'#&]*")


def _word(w: str, first: bool, address: bool = False) -> str:
    """One capital word in normal case (w has no lower-case letter)."""
    if "'" in w:
        base, _, rest = w.partition("'")
        if rest == "S":                                   # a possessive: SUPERVISOR'S, BIN#'S, MCDONALD'S
            return _word(base, first, address) + "'s"
        if len(base) == 1 and rest.isalpha() and len(rest) > 1:      # O'BRIEN, D'ANGELO
            return base + "'" + rest[0] + rest[1:].lower()
    core = w.rstrip("#")
    if address and core in _ADDRESS_WORDS:
        return _ADDRESS_WORDS[core] + w[len(core):]
    if core in ACRONYMS or w in ACRONYMS:
        return w
    m = _ORDINAL.match(w)
    if m:
        return m.group(1) + m.group(2).lower()
    if any(c.isdigit() for c in w):
        return w                                          # 12A, 05624Z0002, CTA1
    if core in _ABBREVIATIONS:
        return _ABBREVIATIONS[core] + w[len(core):]
    if len(core) == 1:
        return w                                          # an initial; Avenue A
    if _MC.match(core):
        return "Mc" + core[2] + core[3:].lower() + w[len(core):]
    letters = re.sub(r"[^A-Z]", "", w)
    if letters and not re.search(r"[AEIOUY]", letters):
        return w                                          # NYPD, DSNY, TD
    low = w.lower()
    if not first and low in _SMALL:
        return low
    return low[0].upper() + low[1:]


def _case(s: str, address: bool) -> str:
    """Every word of an all-capitals text in normal case. The first WORD is the first token with a letter, so a
    house number before "DE KALB AVENUE" does not make DE a joining word."""
    first = True

    def sub(m):
        nonlocal first
        w = m.group(0)
        out = _word(w, first, address)
        if re.search(r"[A-Z]", w):
            first = False
        return out
    return _TOKEN.sub(sub, s)


def name(text) -> str | None:
    """A name in capitals, in normal case; mixed-case text (the source's own spelling) and None unchanged."""
    if text is None:
        return None
    s = str(text)
    if not s or s != s.upper() or not re.search(r"[A-Z]", s):
        return s
    return _case(s, False)


def address(text) -> str | None:
    """A street address in normal case, for DISPLAY only: "W 72ND ST" -> "W 72nd St", "121 CENTRAL PARK WEST" ->
    "121 Central Park West". An address in capitals is cased whole. One that mixes cases (HPD's business address
    "909 THIRD AVENUE, New York NY 10022") has each run of capital words that holds an ordinary word cased, so
    its state and ZIP stay as they are. Never key, compare or search on the result."""
    if text is None:
        return None
    s = str(text)
    if not s or not re.search(r"[A-Z]", s):
        return s
    if s == s.upper():
        return _case(s, True)

    def run(m):
        return _case(m.group(0), True) if any(_ordinary(w) for w in _TOKEN.findall(m.group(0))) else m.group(0)
    return _RUN1.sub(run, s)


def _ordinary(w: str) -> bool:
    """A capital word that is an ordinary word (not an acronym, code or no-vowel abbreviation), 3+ letters."""
    core = w.split("'")[0].rstrip("#")
    if core in ACRONYMS or any(c.isdigit() for c in core) or len(core) < 3:
        return False
    return bool(re.search(r"[AEIOUY]", core))


# A run: capital words separated only by spaces and the punctuation names carry (& , . - / ( ) ').
_RUN = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9][A-Z0-9'#&]*(?:[ \t&,./()\-]+[A-Z0-9][A-Z0-9'#&]*)+(?![A-Za-z0-9'#&])")


# A run of ONE or more capital words, for address(): "BROADWAY, New York NY 10012".
_RUN1 = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9][A-Z0-9'#&]*(?:[ \t&,./()\-]+[A-Z0-9][A-Z0-9'#&]*)*(?![A-Za-z0-9'#&])")


def sentence(text) -> str | None:
    """A sentence with each run of two or more capital words that holds an ordinary word in normal case:
    "ACCENTURE LLP: … for DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS ends" ->
    "Accenture LLP: … for Department of Information Technology and Telecommunications ends". A lone
    capital word, an id and a mixed-case sentence's own words are left as they are."""
    if not text:
        return text
    s = str(text)

    def run(m):
        words = _TOKEN.findall(m.group(0))
        if len(words) < 2 or any(c.islower() for c in m.group(0)) or not any(_ordinary(w) for w in words):
            return m.group(0)
        return name(m.group(0))
    return _RUN.sub(run, s)
