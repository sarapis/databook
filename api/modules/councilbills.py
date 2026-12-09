"""Council bills (Introductions) and local laws: the rules the legislation MCP tools
and the daily copy share. Pure functions, no I/O; `refresh_council_legislation.py`
builds the `council_bills` table with `row_from_bill`, and the tools in
mcp_server.py read it and print through the functions here (scripts/council-legislation-refresh.sh).

Measured 2026-10-12 on the public MCP, before the fix (the numbers are the
2026-10-12 MCP defect list's; survey docs/ask-areas/council-legislation.md):

⚠⚠ A LOCAL LAW'S YEAR IS THE YEAR IT WAS ENACTED, NOT THE YEAR ITS BILL WAS
INTRODUCED (1). `get_local_laws(2026)` kept bills INTRODUCED in 2026 that were later
enacted and printed "NYC Local Laws — 2026 (17 found)"; intro.nyc listed 147 local
laws of 2026 that day, most from 2024-25 bills (Local Law 23 of 2026 is Int
0994-2024). The local-law number "2026/023" is the key: `split_local_law`.

⚠⚠ "PASSED" IS THE COUNCIL'S VOTE, AND THE MAYOR'S ACTION IS ITS OWN LINE (2, 23).
Legistar's `PassedDate` is the date the bill became law: for Int 0994-2024 it is
2026-01-17, the City Charter rule date, while the Council voted 2025-12-18 and the
Mayor RETURNED IT UNSIGNED on 2026-01-20. A bill not yet passed carries
"0001-01-01". Both are read from the history instead: `enactment`.

⚠ EVERY VOTE IS COUNTED (24). The tool counted Affirmative / Negative / Absent
(+Medical, Parental) and printed 40 / 7 / 3 for Int 0994-2024's 51 recorded votes;
the mirror holds 13 vote values (Abstain, Excused, Non-voting, Conflict, ...).
`vote_line` names every value present and the total.

⚠ A BILL NUMBER IS PADDED TO FOUR DIGITS, AND "Int " IS NOT PART OF IT (33).
`parse_intro` accepts "30", "0030", "Int 30", "Int. No. 30-A", "Int 0030-2026".

⚠ A CUT IS SAID (33, 34): `cut` appends how long the text was.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

try:
    import datetext                                     # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext

NY = ZoneInfo("America/New_York")

MIRROR = "jehiah/nyc_legislation"
# One request for the whole mirror: GitHub's archive endpoint is not the REST API, so
# neither its 1,000-entry directory listing cap nor its 60-requests-an-hour
# unauthenticated limit applies (measured 2026-10-12: 95 MB, 13.7 s, 13,033 bills).
TARBALL_URL = f"https://codeload.github.com/{MIRROR}/tar.gz/refs/heads/master"
SOURCE_LABEL = "NYC Council Legistar, via the jehiah/nyc_legislation mirror (intro.nyc)"

TABLE = "council_bills"
SYNC_TABLE = "council_legislation_sync"
# The copy is refreshed four times a day; older than this, every answer says so.
STALE_HOURS = 36

# Vote values in the order they are printed; any other value is printed after them.
VOTE_ORDER = ["Affirmative", "Negative", "Abstain", "Absent", "Excused", "Medical",
              "Maternity", "Paternity", "Parental", "Bereavement", "Conflict",
              "Non-voting", "Suspended"]
VOTE_WORDS = {"Affirmative": "Yes", "Negative": "No"}

COUNCIL_APPROVED = "Approved by Council"
SIGNED = "Signed Into Law by Mayor"
UNSIGNED = "Returned Unsigned by Mayor"
CHARTER_RULE = "City Charter Rule Adopted"
VETOED = "Vetoed by Mayor"
OVERRIDDEN = "Overridden by Council"
SENT_TO_MAYOR = "Sent to Mayor by Council"

_INTRO_RE = re.compile(
    r"^\s*(?:int(?:ro(?:duction)?)?\.?\s*(?:no\.?\s*)?)?(\d{1,4})(?:-([a-z]))?(?:\s*-\s*(\d{4}))?\s*$", re.I)


def now_ny(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(NY)


def current_year(now: datetime | None = None) -> int:
    """This year in New York (the default for a year nobody named; never a session
    that has ended: defect 30)."""
    return now_ny(now).year


def parse_intro(text) -> tuple[str, int | None] | None:
    """("0030", 2026) from "Int 0030-2026"; ("0030", None) from "30" or "Int. No. 30-A".
    None for anything that is not a bill number."""
    m = _INTRO_RE.match(str(text or ""))
    if not m:
        return None
    n = int(m.group(1))
    if n <= 0:
        return None
    return f"{n:04d}", (int(m.group(3)) if m.group(3) else None)


def split_local_law(ll) -> tuple[int, int] | None:
    """(2026, 23) from "2026/023"; None when absent or malformed."""
    m = re.match(r"^\s*(\d{4})/(\d{1,4})\s*$", str(ll or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def local_law_text(ll) -> str:
    p = split_local_law(ll)
    return f"Local Law {p[1]} of {p[0]}" if p else (f"Local Law {ll}" if ll else "")


def day(value) -> str | None:
    """'YYYY-MM-DD' from a Legistar timestamp, or None for empty and for Legistar's
    placeholder "0001-01-01" (never printed as a date: defect 23)."""
    s = str(value or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", s) or s.startswith("0001"):
        return None
    return s


def cut(text, n: int, more_url: str | None = None) -> str:
    """`text` whole, or its first `n` characters with the cut said."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(t) <= n:
        return t
    head = t[:n].rsplit(" ", 1)[0]
    return head + f"… [cut at {n} of {len(t)} characters" + (f"; full text: {more_url}]" if more_url else "]")


def tally(votes) -> dict:
    """{vote value: count} over one roll call, every value kept."""
    out: dict = {}
    for v in votes or []:
        k = (v.get("Vote") if isinstance(v, dict) else None) or "Unrecorded"
        out[k] = out.get(k, 0) + 1
    return out


def vote_line(counts: dict) -> str:
    """"40 Yes / 7 No / 1 Abstain / 3 Absent; 51 votes recorded" — Yes, No and
    Abstain always; every other value present by its own name."""
    counts = dict(counts or {})
    total = sum(counts.values())
    parts = []
    for k in ["Affirmative", "Negative", "Abstain"]:
        parts.append(f"{counts.pop(k, 0)} {VOTE_WORDS.get(k, k)}")
    for k in VOTE_ORDER:
        if k in counts:
            parts.append(f"{counts.pop(k)} {k}")
    for k in sorted(counts):
        parts.append(f"{counts[k]} {k}")
    return " / ".join(parts) + f"; {total} votes recorded"


# ⚠ A REPEATED HISTORY ENTRY IS ONE EVENT (MCP defect list 2026-12-02). Legistar can record one action twice:
# Int 1201-2026 holds "Withdrawn" by the City Council at 13:25 (the clerk's entry) and again at 13:30 (the Stated
# Meeting's agenda entry), and the tool printed both. Two entries with the same day, action and body are one event;
# the entry kept is the one carrying a roll call, else the agenda entry (EventID), else the later. Two entries that
# EACH carry a roll call are two votes and both stay.
def dedupe_history(history) -> list:
    """`history` in its own order with repeated entries (same day, action and body) shown once."""
    out: list = []
    at: dict = {}
    for h in history or []:
        k = (day(h.get("Date")), (h.get("Action") or "").strip().lower(), (h.get("BodyName") or "").strip().lower())
        voted = bool(h.get("Votes") or h.get("Tally"))
        i = at.get(k)
        if i is None:
            at[k] = len(out)
            out.append(h)
            continue
        kept = out[i]
        kept_voted = bool(kept.get("Votes") or kept.get("Tally"))
        if voted and kept_voted:
            out.append(h)                         # two roll calls: two votes
        elif voted or (not kept_voted and (h.get("EventID") or not kept.get("EventID"))):
            out[i] = h
    return out


# ⚠ "(BY REQUEST OF …)" AND "(IN CONJUNCTION WITH …)" ARE NOT SPONSORS (MCP defect list 2026-12-02). Legistar lists
# them among a bill's sponsors (Int 0994-2024: "(by request of the Brooklyn Borough President)"; Int 0978-2026: two
# "(in conjunction with the … Borough President)"), and the tool counted them: 31 sponsors for 30 people.
_SPONSOR_NOTE = re.compile(r"^\(\s*(by request of|in conjunction with)\b", re.I)


def split_sponsors(names) -> tuple[list, list]:
    """(sponsors, notes): the people who sponsor a bill, and Legistar's parenthesised "(by request of …)" /
    "(in conjunction with …)" entries, without their parentheses."""
    people, notes = [], []
    for n in names or []:
        n = (n or "").strip()
        if not n:
            continue
        if _SPONSOR_NOTE.match(n):
            notes.append(n.strip("() ").strip())
        else:
            people.append(n)
    return people, notes


def enactment(history) -> dict:
    """What the Council and the Mayor did, from the bill's history (never from
    `PassedDate`, which is the date it became law). Keys: council_vote_date,
    council_tally, sent_to_mayor, mayor_action (signed | returned unsigned |
    vetoed | veto overridden | charter rule | None), mayor_action_date,
    charter_rule_date, override_date."""
    out = {"council_vote_date": None, "council_tally": None, "sent_to_mayor": None,
           "mayor_action": None, "mayor_action_date": None, "charter_rule_date": None,
           "override_date": None}
    for h in history or []:
        a = (h.get("Action") or "").strip()
        d = day(h.get("Date"))
        if a == COUNCIL_APPROVED:
            out["council_vote_date"] = d
            t = h.get("Tally") if isinstance(h.get("Tally"), dict) else tally(h.get("Votes"))
            out["council_tally"] = t or None
        elif a == SENT_TO_MAYOR:
            out["sent_to_mayor"] = d
        elif a == SIGNED:
            out["mayor_action"], out["mayor_action_date"] = "signed", d
        elif a == UNSIGNED:
            out["mayor_action"], out["mayor_action_date"] = "returned unsigned", d
        elif a == VETOED:
            out["mayor_action"], out["mayor_action_date"] = "vetoed", d
        elif a == OVERRIDDEN:
            out["override_date"] = d
        elif a == CHARTER_RULE:
            out["charter_rule_date"] = d
    if out["mayor_action"] == "vetoed" and out["override_date"]:
        out["mayor_action"] = "veto overridden"
    if out["mayor_action"] is None and out["charter_rule_date"]:
        out["mayor_action"] = "charter rule"
    return out


def enactment_lines(e: dict, local_law=None, enactment_date=None) -> list:
    """The Council's vote and the Mayor's action, each in words with its date."""
    lines = []
    if e.get("council_vote_date"):
        v = f"Council vote: **passed {e['council_vote_date']}**"
        if e.get("council_tally"):
            v += f" ({vote_line(e['council_tally'])})"
        lines.append(v)
    else:
        lines.append("Council vote: **not passed by the full Council** (no \"Approved by Council\" in its history)")
    ma, md = e.get("mayor_action"), e.get("mayor_action_date")
    law = local_law_text(local_law)
    became = day(enactment_date) or e.get("charter_rule_date")
    if ma == "signed":
        lines.append(f"Mayor: **signed** {md}" + (f"; became {law}" if law else ""))
    elif ma == "returned unsigned":
        lines.append(f"Mayor: **returned unsigned** {md} (not signed)"
                     + (f"; became {law} without the Mayor's signature under the City Charter rule"
                        + (f" on {became}" if became else "") if law else ""))
    elif ma == "charter rule":
        lines.append("Mayor: **did not sign**; became law under the City Charter rule"
                     + (f" on {became}" if became else "") + (f" as {law}" if law else ""))
    elif ma == "veto overridden":
        lines.append(f"Mayor: **vetoed** {md}; **veto overridden by the Council** {e.get('override_date')}"
                     + (f"; became {law}" if law else ""))
    elif ma == "vetoed":
        lines.append(f"Mayor: **vetoed** {md}; no override recorded")
    elif e.get("sent_to_mayor"):
        lines.append(f"Mayor: sent to the Mayor {e['sent_to_mayor']}; no action recorded yet")
    elif law:
        lines.append(f"Became {law}" + (f" on {became}" if became else "") + "; the Mayor's action is not in its history")
    return lines


def _trim_history(history) -> list:
    out = []
    for h in history or []:
        ev = {"Date": day(h.get("Date")), "Action": (h.get("Action") or "").strip(),
              "BodyName": h.get("BodyName") or ""}
        if h.get("Votes"):
            ev["Tally"] = tally(h["Votes"])
        out.append(ev)
    return out


def row_from_bill(d: dict) -> dict | None:
    """One `council_bills` row from a mirror Introduction file (the same JSON intro.nyc
    serves). None for a file that is not a bill."""
    # "Int 0994-2024"; pre-2000 files carry a version ("Int 0804-1996-A") and one 2026
    # file is lower case ("int 0201-2026"): 39 of 13,033 files, 2026-10-12.
    m = re.match(r"^\s*int\s+(\d{1,4})-(\d{4})(?:-[a-z])?\s*$", str(d.get("File") or ""), re.I)
    if not m:
        return None
    f = f"Int {int(m.group(1)):04d}-{m.group(2)}"
    hist = d.get("History") or []
    e = enactment(hist)
    ll = split_local_law(d.get("LocalLaw"))
    return {
        "file": f, "intro_number": f"{int(m.group(1)):04d}", "intro_year": int(m.group(2)),
        "name": (d.get("Name") or "").strip(), "title": (d.get("Title") or "").strip(),
        "summary": (d.get("Summary") or "").strip(),
        "status": d.get("StatusName") or "", "committee": d.get("BodyName") or "",
        "intro_date": day(d.get("IntroDate")), "enactment_date": day(d.get("EnactmentDate")),
        "local_law": d.get("LocalLaw") or None,
        "ll_year": ll[0] if ll else None, "ll_number": ll[1] if ll else None,
        "council_vote_date": e["council_vote_date"],
        "mayor_action": e["mayor_action"], "mayor_action_date": e["mayor_action_date"],
        "sponsors": [s.get("FullName", "") for s in (d.get("Sponsors") or []) if s.get("FullName")],
        "history": _trim_history(hist),
        "last_modified": d.get("LastModified") or None,
    }


def bill_url(file: str) -> str:
    m = re.match(r"^Int (\d{4})-(\d{4})$", file or "")
    return f"https://intro.nyc/{m.group(1)}-{m.group(2)}" if m else "https://intro.nyc"


def staleness(synced_at, loaded_at, now: datetime | None = None) -> str | None:
    """A sentence when the copy is older than STALE_HOURS, else None."""
    if loaded_at is None:
        return None
    now = now or datetime.now(timezone.utc)
    if loaded_at.tzinfo is None:
        loaded_at = loaded_at.replace(tzinfo=timezone.utc)
    hours = (now - loaded_at).total_seconds() / 3600
    if hours <= STALE_HOURS:
        return None
    return (f"⚠ This copy is STALE: last loaded {datetext.date_time(loaded_at)} New York "
            f"({hours / 24:.1f} days ago; it refreshes four times a day). Bills introduced or acted on since are missing.")


def as_of_line(synced_at, loaded_at) -> str:
    when = synced_at or loaded_at
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)        # timestamptz read back naive is UTC
    w = datetext.date_time(when) + " New York" if when else "unknown"
    return f"_Source: {SOURCE_LABEL}; Legistar data as of {w}._"


UNAVAILABLE = ("The local copy of NYC Council legislation (`council_bills`) is not loaded, so this "
               "cannot be answered from Databook right now. Search the Council's own records at "
               "https://intro.nyc or https://legistar.council.nyc.gov/Legislation.aspx.")
