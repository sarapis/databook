"""Council members: who sits for which district, and which of a member's Legistar posts
are CURRENT and of which KIND. Pure functions, no I/O; get_council_member owns the
fetching (the jehiah/nyc_legislation mirror of Legistar for the person, the `ccmembers`
table, NYC Open Data uvw5-9znb, for the district).

Measured on prod 2026-10-12, before this module, `get_council_member`:
- found a member by URL slug only ("Lincoln Restler" -> not found) and never printed a
  district, so "who represents District 33?" had no answer. The mirror's person file
  carries NO district; the Council's own Open Data roster does (council_member_id =
  the Legistar person ID, office_id = the City Council office record's ID: all 51
  current members matched on both, 2026-10-12).
- listed "Caucus - Jewish Caucus" and "Caucus - Progressive Caucus" under "Current
  Committee Assignments". A caucus is a member group, not a committee assignment;
  the KIND below is read from the body's own Legistar name.
- called a post current when its End year was >= this year (a string compare of the
  year), so Speaker Menin's Rules committee seat, which ended 2026-01-15, was listed
  as current in October. Current now means Start <= today <= End, by the day, in New
  York.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher

ROSTER_SOURCE = ("NYC Open Data \"City Council Members (1999 to Present)\" (uvw5-9znb), "
                 "the Council's own roster")

# Kinds in the order a profile prints them. Read from the body's Legistar NAME, the
# only field the mirror carries for a body (it has no body-type field).
KIND_ORDER = ["council", "committee", "subcommittee", "task force", "delegation",
              "conference", "caucus", "other"]
KIND_HEADINGS = {
    "committee": "Committee assignments",
    "subcommittee": "Subcommittee assignments",
    "task force": "Task forces",
    "delegation": "Borough delegation",
    "conference": "Party conference",
    "caucus": "Caucus memberships (member groups, not committee assignments)",
    "other": "Other Council bodies",
}


def slugify(name: str) -> str:
    """'Elsie Encarnación' -> 'elsie-encarnacion', 'Althea V.  Stevens' -> 'althea-v-stevens':
    the mirror's file naming (all 51 current members' roster names fold to their file)."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def body_kind(body_name: str) -> str:
    """The kind of a Legistar body, from its own name."""
    n = (body_name or "").strip().lower()
    if n == "city council":
        return "council"
    if n.startswith("caucus") or n.endswith(" caucus"):
        return "caucus"
    if n.startswith("subcommittee"):
        return "subcommittee"
    if n.startswith("committee"):
        return "committee"
    if n.startswith("task force"):
        return "task force"
    if " delegation" in n:
        return "delegation"
    if " conference" in n:
        return "conference"
    return "other"


def _day(v):
    """A date from '2026-01-15T00:00:00Z', '2026-01-01T00:00:00.000' or '01/01/2026'."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%m/%d/%Y", 10)):
        try:
            return datetime.strptime(s[:n], fmt).date()
        except ValueError:
            continue
    return None


def is_current(rec: dict, today: date) -> bool:
    start, end = _day(rec.get("Start")), _day(rec.get("End"))
    return bool(start and end and start <= today <= end)


def _title(t: str) -> str:
    t = (t or "").strip()
    return t.title() if t.isupper() else t


# ⚠⚠ A RENAMED BODY IS ONE POST (MCP defect list 2026-12-02). When the Council renames a committee, Legistar
# makes a NEW body and members keep a current record on the old one too: on 2026-12-03 seven members held both
# "Committee on Cultural Affairs, Libraries and International Intergroup Relations" (body 5105) and "... International
# Relations" (5316), and five held both "Subcommittee on Senior Centers and Food Security" (5104) and "... Food
# Insecurity" (5272), each listed twice as a current post. Neither the body id nor the record's start says which name
# is current (the 2026 hearings sit under the NEWER body's name for Cultural Affairs, 5316, but under the OLDER
# body's for Senior Centers, 5104), so the name that last MET (the
# `council_hearings` copy) is kept and the other named as Legistar's other listing. Names are one body when their
# similarity is at least RENAME_SIMILARITY: the two renames measure 0.93 and 0.98, the closest distinct pair held by
# one member ("Committee on Education" / "Committee on Higher Education") 0.86 (all current members, 2026-12-03).
RENAME_SIMILARITY = 0.9


def _same_body(a: str, b: str) -> bool:
    return a != b and SequenceMatcher(None, a.lower(), b.lower()).ratio() >= RENAME_SIMILARITY


def renamed_groups(person: dict, today: date) -> list:
    """[[body name, ...], ...]: the current posts' bodies that are one body under two or more names."""
    names = sorted({(o.get("BodyName") or "").strip() for o in person.get("OfficeRecords") or []
                    if is_current(o, today) and (o.get("BodyName") or "").strip()})
    groups: list = []
    for n in names:
        g = next((g for g in groups if body_kind(g[0]) == body_kind(n) and any(_same_body(n, m) for m in g)), None)
        if g is None:
            groups.append([n])
        else:
            g.append(n)
    return [g for g in groups if len(g) > 1]


def current_posts(person: dict, today: date, last_met: dict | None = None) -> dict:
    """{kind: [(title, body name), ...]} for the posts that cover `today`, one per body. A body listed under two
    names (`renamed_groups`) is shown once, under the name that met last per `last_met` ({body name: date or
    datetime of its newest meeting}) with the other names said; with no meeting to decide, under both names
    joined. A committee recorded twice under one name is one post (a chair's title kept); the City Council's own
    records keep every title (they are the member's roles)."""
    last_met = last_met or {}
    shown_as: dict = {}
    for g in renamed_groups(person, today):
        met = [(last_met[n], n) for n in g if last_met.get(n) is not None]
        if met:
            lead = max(met)[1]
            rest = [n for n in g if n != lead]
            label = f"{lead} (Legistar also lists this post under another name: {'; '.join(rest)})"
        else:
            label = " / ".join(g) + " (one body listed under two names on Legistar)"
        for n in g:
            shown_as[n] = label
    out: dict = {}
    seen: dict = {}
    for o in person.get("OfficeRecords") or []:
        if not is_current(o, today):
            continue
        body = (o.get("BodyName") or "").strip()
        if not body:
            continue
        label = shown_as.get(body, body)
        title = _title(o.get("Title"))
        if label in seen and body_kind(body) != "council":
            posts, i = seen[label]
            if "chair" in title.lower() and "chair" not in posts[i][0].lower():
                posts[i] = (title, label)
            continue
        posts = out.setdefault(body_kind(body), [])
        seen[label] = (posts, len(posts))
        posts.append((title, label))
    for posts in out.values():
        # chairs first, then by body name
        posts.sort(key=lambda p: (0 if "chair" in p[0].lower() else 1, p[1]))
    return out


def member_row(person: dict, today: date) -> dict | None:
    """One `council_members` row from a mirror person file (the `council_member` follow, docs/FOLLOWING-EXPANSION-PLAN.md
    §7): the file's slug, the Legistar full name (how a bill's sponsors are named), whether they sit on the Council
    today, and the committees and subcommittees they sit on today. A renamed body keeps BOTH of its names here
    (`renamed_groups`): a hearing is filed under either one, and membership must match whichever it uses."""
    name = re.sub(r"\s+", " ", str(person.get("FullName") or "")).strip()
    slug = str(person.get("Slug") or "").strip() or slugify(name)
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return None
    recs = person.get("OfficeRecords") or []
    current = any(is_current(o, today) and body_kind(o.get("BodyName")) == "council" for o in recs)
    committees = sorted({(o.get("BodyName") or "").strip() for o in recs
                         if is_current(o, today) and body_kind(o.get("BodyName")) in ("committee", "subcommittee")} - {""})
    return {"slug": slug, "name": name, "person_id": str(person.get("ID") or ""), "current": current,
            "committees": committees}


def last_council_term(person: dict):
    """The newest City Council office record (for a former member), or None."""
    recs = [o for o in person.get("OfficeRecords") or [] if body_kind(o.get("BodyName")) == "council"]
    recs.sort(key=lambda o: _day(o.get("End")) or date.min)
    return recs[-1] if recs else None


# ── the district roster (ccmembers) ──────────────────────────────────────────

def _key(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (k or "").lower())


_FIELDS = {
    "name": ("councilmembername", "name"),
    "person_id": ("councilmemberid",),
    "district": ("district",),
    "start": ("termstart",),
    "end": ("termend",),
    "office_id": ("officeid",),
}


def parse_roster(rows) -> list:
    """Rows of `ccmembers` (any column spelling: the CSV's 'Council Member ID', Socrata's
    'council_member_id') -> [{name, person_id, district, start, end, office_id}]."""
    out = []
    for r in rows or []:
        norm = {_key(k): v for k, v in dict(r).items()}
        rec = {}
        for field, keys in _FIELDS.items():
            rec[field] = next((norm[k] for k in keys if k in norm and norm[k] not in (None, "")), None)
        try:
            rec["district"] = int(str(rec["district"]).strip()) if rec["district"] is not None else None
        except ValueError:
            rec["district"] = None
        rec["person_id"] = str(rec["person_id"]).strip() if rec["person_id"] is not None else None
        rec["office_id"] = str(rec["office_id"]).strip() if rec["office_id"] is not None else None
        rec["name"] = re.sub(r"\s+", " ", str(rec["name"] or "")).strip()
        rec["start"], rec["end"] = _day(rec["start"]), _day(rec["end"])
        if rec["name"] and rec["district"]:
            out.append(rec)
    return out


def _covers(rec, today):
    return bool(rec["start"] and rec["end"] and rec["start"] <= today <= rec["end"])


def member_for_district(roster, district: int, today: date):
    """The roster row sitting for `district` today, or None."""
    rows = [r for r in roster if r["district"] == int(district) and _covers(r, today)]
    rows.sort(key=lambda r: r["start"], reverse=True)
    return rows[0] if rows else None


def term_for_person(roster, person_id, today: date):
    """The person's roster row covering today, else their newest one; None if absent."""
    rows = [r for r in roster if r["person_id"] == str(person_id)]
    if not rows:
        return None
    cur = [r for r in rows if _covers(r, today)]
    return max(cur or rows, key=lambda r: r["end"] or date.min)


def _words(s):
    return [w for w in slugify(s).split("-") if w]


def find_by_name(roster, term: str, today: date) -> list:
    """Roster people whose name holds every word of `term` (accents and case folded),
    one row per person (their current term, else newest), sitting members first."""
    words = _words(term)
    if not words:
        return []
    people = {}
    for r in roster:
        if all(w in _words(r["name"]) for w in words):
            people.setdefault(r["person_id"] or r["name"], []).append(r)
    out = []
    for rows in people.values():
        cur = [r for r in rows if _covers(r, today)]
        out.append(max(cur or rows, key=lambda r: r["end"] or date.min))
    out.sort(key=lambda r: (not _covers(r, today), -(r["end"] or date.min).toordinal(), r["name"]))
    return out
