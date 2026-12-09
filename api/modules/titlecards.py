"""A civil service title as a CARD (docs/AI-HELPERS-PLAN.md §6.1), and finding titles by the work.

ONE owner of the title card, so the plain search on Joining the City (H0, no model) and the job
finder (H1, an AI helper) show the same card with the same figures. Every figure is the title
rollups' (`title_summary`, build_title_rollups) or the specification's (`title_spec`,
build_title_specs), the same rows the title page reads, so site_consistency covers them. Nothing
on a card is written by a model: the job finder adds its one "why it fits" line BESIDE the card,
marked AI.

- pay: what people in the title are paid on the newest Civil List (`salaried_min_pay` to
  `salaried_max_pay`), a range, never a lone mean (the Work tab's own line);
- the job in its own words: the first sentence of the spec's duties, cut by rule (`first_sentence`);
- what it takes: the spec's qualifications, cut by rule (`shorten`), never by a model;
- the exam (open now, on the schedule, last closed, or none), jobs posted now, active lists.

Finding by the work (`by_work_sql`): the words a person types, as a Postgres full-text OR query
over the title (weight A) and the spec's duties and typical tasks (weight B), ranked by
ts_rank_cd, then by people. Only titles in the City's titles list that people hold
(`MIN_PEOPLE`), so a suggestion is a title the City actually uses.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import datetime as _dt
import re

MAX_WORDS = 12            # words of a description that are searched
MIN_PEOPLE = 5            # a title nobody holds is not suggested
MAX_CARDS = 12
DUTIES_CHARS = 220
QUAL_CHARS = 260
QUERY_CHARS = 200

# Words that say nothing about the work (a person types "I want a job working with...").
STOP = frozenset("""
a about above after again all also am an and any are as at be been being but by can could
did do does doing for from had has have having he her here hers him his how i i'd i'm if in
into is it its it's just like looking me more most my no nor not of off on once only or other
our out over own same she should so some such than that the their them then there these they
this those through to too under until up very want wanted was we were what when where which
while who whom why will with would you your job jobs work working city nyc new york position
positions role roles career careers something someone kind type good great really maybe prefer
""".split())

CARD_COLUMNS = ("s.title_code, s.title, s.people, s.salaried, s.salaried_min_pay, s.salaried_max_pay, "
                "s.band_min, s.band_max, s.open_postings, s.lists, s.next_exam_open, s.next_exam_close, "
                "s.last_exam_close, s.agencies, s.jobs_as_of, s.cl_year")
# The newest spec of each title: the one the title page shows (titleanalysis.SPEC_SQL).
_SPEC = ("LEFT JOIN LATERAL (SELECT duties, typical_tasks, qualifications FROM title_spec t "
         "WHERE t.title_code = s.title_code ORDER BY t.effective_date DESC NULLS LAST LIMIT 1) sp ON true")
CARDS_SQL = (f"SELECT {CARD_COLUMNS}, sp.duties, sp.qualifications FROM title_summary s {_SPEC} "
             "WHERE s.title_code = ANY($1::text[])")
_DOC = ("(setweight(to_tsvector('english', coalesce(s.title, '')), 'A') || "
        "setweight(to_tsvector('english', coalesce(sp.duties, '') || ' ' || coalesce(sp.typical_tasks, '')), 'B'))")


def words(text: str) -> list[str]:
    """The searchable words of a description: lower case, letters only, no stop words, at most
    MAX_WORDS, each once, in the order typed."""
    out: list[str] = []
    for w in re.findall(r"[a-z][a-z'-]{1,30}", (text or "")[:QUERY_CHARS * 3].lower()):
        w = w.strip("'-")
        if len(w) < 3 or w in STOP or w in out:
            continue
        out.append(w)
        if len(out) >= MAX_WORDS:
            break
    return out


def tsquery(ws: list[str]) -> str:
    """An OR tsquery string over the words, each a prefix (`nurs:*` finds nurse and nursing).
    Only letters reach it (words()), so nothing a reader types can break the query syntax."""
    return " | ".join(f"{re.sub(r'[^a-z]', '', w)}:*" for w in ws if re.sub(r"[^a-z]", "", w))


def by_work_sql(ws: list[str], min_pay: int | None = None, has_postings: bool = False,
                limit: int = MAX_CARDS) -> tuple[str, list]:
    """(SQL, params): titles whose name or spec matches any of the words, best first.
    `min_pay`: the lowest yearly pay the person would take, against the TOP of the range people
    in the title are paid (a title that can reach it stays in)."""
    params: list = [tsquery(ws), MIN_PEOPLE]
    cond = ["s.in_titles_dataset", "coalesce(s.people, 0) >= $2", f"{_DOC} @@ to_tsquery('english', $1)"]
    if min_pay is not None:
        params.append(int(min_pay))
        cond.append(f"coalesce(s.salaried_max_pay, s.band_max) >= ${len(params)}")
    if has_postings:
        cond.append("coalesce(s.open_postings, 0) > 0")
    params.append(max(1, min(int(limit), MAX_CARDS)))
    sql = (f"SELECT {CARD_COLUMNS}, sp.duties, sp.qualifications, "
           f"ts_rank_cd({_DOC}, to_tsquery('english', $1)) AS rank "
           f"FROM title_summary s {_SPEC} WHERE {' AND '.join(cond)} "
           f"ORDER BY rank DESC, s.people DESC NULLS LAST, s.title_code LIMIT ${len(params)}")
    return sql, params


def first_sentence(text, limit: int = DUTIES_CHARS) -> str | None:
    """The spec's duties in a line: its first sentence, cut at a word under `limit`."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    m = re.search(r"(?<=[a-z0-9)])\.\s", t)
    if m and m.end() <= limit + 1:
        return t[:m.start() + 1]
    return shorten(t, limit)


def shorten(text, limit: int = QUAL_CHARS) -> str | None:
    """Cut at the last whole word under `limit`, with an ellipsis when anything was cut."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def _iso(v):
    if v is None:
        return None
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()[:10]
    return str(v)[:10]


def _int(v):
    try:
        return None if v is None else int(round(float(v)))
    except (TypeError, ValueError):
        return None


def exam_state(r: dict, today: _dt.date | None = None) -> dict:
    """open (the window is open today), scheduled (it opens later), last (none on the schedule;
    the last window closed then) or none (never on DCAS's schedule here)."""
    today = today or _dt.date.today()
    opens, closes, last = _iso(r.get("next_exam_open")), _iso(r.get("next_exam_close")), _iso(r.get("last_exam_close"))
    if closes and closes >= today.isoformat():
        state = "open" if (opens is None or opens <= today.isoformat()) else "scheduled"
        return {"state": state, "opens": opens, "closes": closes}
    if last:
        return {"state": "last", "closed": last}
    return {"state": "none"}


def card(r: dict, today: _dt.date | None = None) -> dict:
    """One title as a card: only the record's own figures, each named."""
    code = str(r["title_code"])
    return {
        "code": code,
        "title": r.get("title") or code,
        "href": f"/t/{code}/overview",
        "jobs_href": f"/t/{code}/jobs",
        "people": _int(r.get("people")),
        "pay": ({"min": _int(r.get("salaried_min_pay")), "max": _int(r.get("salaried_max_pay")), "of": "paid"}
                if r.get("salaried_min_pay") is not None else
                {"min": _int(r.get("band_min")), "max": _int(r.get("band_max")), "of": "band"}
                if r.get("band_min") is not None else None),
        "duties": first_sentence(r.get("duties")),
        "takes": shorten(r.get("qualifications")),
        "exam": exam_state(r, today),
        "open_postings": _int(r.get("open_postings")) or 0,
        "lists": _int(r.get("lists")) or 0,
        "agencies": _int(r.get("agencies")) or 0,
        "as_of": {"civil_list": r.get("cl_year"), "jobs": _iso(r.get("jobs_as_of"))},
    }


def ordered(rows, codes: list[str], today: _dt.date | None = None) -> list[dict]:
    """Cards for `codes` in that order; a code with no record is dropped (never invented)."""
    by = {str(r["title_code"]): r for r in rows}
    return [card(by[c], today) for c in codes if c in by]


CODE = re.compile(r"^[0-9A-Z]{5}$")


def clean_code(v) -> str | None:
    """A title code as the rollups key it (five characters, zero-padded), or None."""
    t = re.sub(r"[^0-9A-Za-z]", "", str(v or "")).upper()
    if not t or len(t) > 5:
        return None
    t = t.rjust(5, "0")
    return t if CODE.match(t) else None
