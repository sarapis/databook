"""Which agency each EEPC audit document is about (handoff 2026-10-19 §7 A4).

The Equal Employment Practices Commission (EEPC, org 170010133) audits City
agencies' employment practices. Its audit documents are rows of the Government
Publications Listing (`govpublist`, filed under EEPC, "Report Type" = "Audit
Report"): 717 rows on prod 2026-10-19, dated 2000 to March 2020, ONE ROW PER STEP
of an audit (preliminary determination, response, final determination, audit
resolution, compliance certificate...), not one per audit. No column names the
audited agency. It is read, in order, from:

1. a SHORT Description, which on older rows is the agency's name in capitals
   ("NY COUNTY PUBLIC ADMINISTRATOR'S OFFICE"): 565 of 717 rows;
2. a long Description, "Audit, analysis and evaluation of X's ...";
3. the Title: "... Monitoring of X's Emp. Prac..." on newer rows, or the acronym
   after a date on older ones ("September 13, 2012 BERS Preliminary
   Determination"), or a community board ("Bk Cb No. 5 - ...").

A name resolves to an org through a hand list (api/seed/eepc_audited_agencies.csv,
one name or acronym per row; every org id checked against the register), and a
community board through the register's own names ("Brooklyn Community Board # 5").
A name the list does not hold resolves to NULL: kept, counted and listed for
review, never guessed. Dependency-free; test_eepc_audits.py loads it by path.
"""
from __future__ import annotations

import re

BOROS = {"bk": "Brooklyn", "brooklyn": "Brooklyn", "bx": "Bronx", "bronx": "Bronx",
         "mn": "Manhattan", "m": "Manhattan", "man": "Manhattan", "manhattan": "Manhattan",
         "qn": "Queens", "qns": "Queens", "queens": "Queens",
         "si": "Staten Island", "st": "Staten Island", "staten island": "Staten Island"}

_BORO = r"(Bk|Bx|Mn|M|Man|Qn|Qns|SI|St|Brooklyn|Bronx|Manhattan|Queens|Staten\s+Island)"
CB_SHORT = re.compile(rf"(?:^|\b){_BORO}\.?\s*(?:C\.?\s*B\.?|Comm\.?\s*Bd\.?|Community\s+Boards?)\s*(?:No\.?|#)?\s*(\d+)\b", re.I)

_MON = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Octobeer)[a-z]*"
DATED = re.compile(rf"^\s*(?:(?:REPLACEMENT|UPDATED)\s+)?{_MON}\.?\s+(?:\d{{1,2}},?\s*)?\d{{4}}\s*[-–]?\s*(.+)$", re.I)
NEW_TITLE = re.compile(r"(?:Monitoring|Compliance|Evaluation|Review)\s+of\s+(?:the\s+)?(.+?)"
                       r"(?:['’]s?\b|\s+Emp\.?\b|\s+Employment|\s+Sexual)", re.I)
# "'s" required: "NYC Employees' Retirement System's ..." must not stop at "Employees'".
LONG_DESC = re.compile(r"^Audit,\s+analysis\s+and\s+evaluation\s+of\s+(?:the\s+)?(.+?)['’]s\s", re.I)
# "Department of Cultural Affairs - Letter of Preliminary Determination, ..."
LEAD_NAME = re.compile(r"^((?:Department|Office|Board|Commission)\s+(?:of|for|on)\s+[^-]+?)\s*(?:-|$)", re.I)
# What follows the agency in an old dated title: the document's step.
STEP = re.compile(r"\s+(Preliminary|Response|Final|Compliance|Agency[- ]Wide|Agency|Determination|Resolution|"
                  r"Acknowledg|Memo|Certificate|Letter|Ltr|Audit|Report|Cover|Notice|Request|Corrective|Revised|"
                  r"Supplemental|Summary|Implementation|Initiation|Replacement|PARTIAL)\b.*$", re.I)


def norm(name: str) -> str:
    """The key the hand list is matched on: upper case, single spaces, no trailing
    punctuation or possessive."""
    n = " ".join((name or "").replace("’", "'").split()).upper()
    n = re.sub(r"['’]S?$", "", n)
    return n.strip(" ,.-'")


def community_board(text: str) -> str | None:
    """"Brooklyn Community Board # 5", the register's spelling, or None."""
    m = CB_SHORT.search(" ".join((text or "").replace("_", " ").split()))
    if not m:
        return None
    boro = BOROS.get(re.sub(r"\s+", " ", m.group(1)).lower())
    return f"{boro} Community Board # {int(m.group(2))}" if boro else None


def _short_description(desc: str) -> str | None:
    d = " ".join((desc or "").split())
    if d and len(d) <= 90 and not d.lower().startswith(("audit", "equal employment", "eepc")):
        return d
    return None


def audited(title: str, description: str) -> tuple[str, str]:
    """(kind, value): kind is 'cb' (value = the register's board name), 'name' (a name
    or acronym to look up in the hand list) or 'none' (nothing found; value = title)."""
    t = " ".join((title or "").replace("_", " ").split())
    short = _short_description(description)
    # A community board first: "BROOKLYN COMMUNITY BOARDS" in the description names
    # the borough only, and the title names the board ("Bk Cb No. 5").
    for text in (short, t, description):
        cb = community_board(text or "")
        if cb:
            return "cb", cb
    if short:
        return "name", norm(short)
    m = LONG_DESC.match(" ".join((description or "").split()))
    if m:
        return "name", norm(m.group(1))
    m = NEW_TITLE.search(t)
    if m:
        return "name", norm(m.group(1))
    m = DATED.match(t)
    if m:
        tok = STEP.sub("", " " + m.group(1)).strip(" ,.-")
        if tok:
            return "name", norm(tok)
    m = LEAD_NAME.match(t)
    if m:
        return "name", norm(m.group(1))
    return "none", t


# First match wins, so the specific words come first: "Response to Preliminary" is
# the agency's response, not a preliminary determination.
STEPS = (("response", "Agency response"), ("acknowledg", "Acknowledgement of compliance"),
         ("certificate", "Compliance certificate"), ("summary", "Summary compliance report"),
         ("resolution", "Audit resolution"), ("preliminary", "Preliminary determination"),
         ("final", "Final determination"), ("memo", "Agency-wide memo"), ("compliance", "Compliance"))


def step(title: str, sub_title: str = "") -> str:
    """The audit step a document records, from its title (newer rows put a whole
    audit's steps in the sub-title: those read "Audit file")."""
    t = (title or "").lower()
    if (sub_title or "").count(",") >= 2:
        return "Audit file"
    for key, label in STEPS:
        if key in t:
            return label
    return "Other"
