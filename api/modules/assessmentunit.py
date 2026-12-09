"""Assessment units: WHERE an open-source or AI-coding assessment is filed (owner ruling 5).

docs/OPPORTUNITIES-PLAN.md §2.5 (owner, 2026-10-20): "When a publisher has product lines,
open-source and AI-coding assessments are tagged to the PRODUCT LINE. When it has none, or
only one, they are tagged to the PUBLISHER." And: "When a publisher gains a second line, its
publisher-level assessments go to the review queue to be re-homed onto a line. They never
silently apply to the new line."

An assessment row records the unit it was MADE about (`unit_kind` + its name):
  line       `product_line` names a line (license_family.product_line); its publisher is
             whatever publisher that line belongs to NOW (a reviewed publisher change
             carries its assessments with it);
  publisher  `family` names the publisher, made when it had at most one line.

What a row IS today (its STATE) is computed against license_family at read time, never
stored, so a family rebuild that adds a line can never leave a stale unit on a page:
  line       a line row, and its publisher has more than one line: shown on that line;
  publisher  the publisher has at most one line (either kind of row): shown on the publisher;
  rehome     a PUBLISHER row, and the publisher now has more than one line: NOT shown; queued
             (classification_review_candidate, kind 'assessment-rehome') for a reviewer to
             choose its line;
  orphan     its line or publisher no longer exists: NOT shown; queued the same way.

⚠ Only `line` and `publisher` states may reach a page or the MCP (RENDERED). Every reader
selects through `resolved_sql()`, never the raw table: test_assessment_units.py fails on a
reader that does not.

⚠ Dependency-free on purpose: tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import re

LINE, PUBLISHER = "line", "publisher"
UNIT_KINDS = (LINE, PUBLISHER)
REHOME, ORPHAN = "rehome", "orphan"
RENDERED = (LINE, PUBLISHER)          # the only states a reader may show

# The review-queue kind (classification_review_candidate.kind) for an assessment that has
# lost its unit. Shares the table's fixed DDL (modules/classificationcases.DDL).
REHOME_KIND = "assessment-rehome"

# The assessments filed this way, and the table each lives in. `key` is the column that
# tells two assessments of one unit apart (a candidate name; an AI-coding assessment has
# one per unit). Step 5 adds `ai-coding`.
ASSESSMENTS = {
    "oss": {"table": "license_replacement_candidate", "key": "candidate",
            "label": "Open-source candidate"},
    # One per unit per tier ('ai' from the classifier, 'curated' from a reviewer).
    "ai-coding": {"table": "ai_coding_assessment", "key": "tier",
                  "label": "AI-coding assessment"},
}

# ⭐ THE AI-CODING ASSESSMENT (docs/OPPORTUNITIES-PLAN.md ruling 2, step 5): could a small
# City team build and maintain this with AI coding tools (forms, case tracking, dashboards,
# simple workflows; not platforms or regulated systems of record), including by
# customising a good open-source alternative? One row per unit per tier:
#   tier 'ai'      the classifier's proposal (classify_ai_coding.py); shown marked AI;
#   tier 'curated' a reviewer's confirmation or correction (the ai-coding queue); shown
#                  marked Reviewed, and preferred over the AI row for its unit.
AI_TABLE = "ai_coding_assessment"
AI_VERDICTS = ("strong", "possible", "no")
AI_KINDS = ("build-fresh", "customise-open-source")
AI_DDL = """
CREATE TABLE IF NOT EXISTS ai_coding_assessment (
    family       text NOT NULL,
    product_line text NOT NULL DEFAULT '',
    unit_kind    text NOT NULL DEFAULT 'publisher',
    verdict      text NOT NULL,
    kind         text NOT NULL DEFAULT '',
    oss_base     text NOT NULL DEFAULT '',
    scope_notes  text NOT NULL DEFAULT '',
    evidence     text NOT NULL DEFAULT '',
    tier         text NOT NULL DEFAULT 'ai',
    model        text NOT NULL DEFAULT '',
    source       text NOT NULL DEFAULT 'classifier',
    assessed_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (family, product_line, tier),
    CHECK (verdict IN ('strong', 'possible', 'no')),
    CHECK (kind IN ('', 'build-fresh', 'customise-open-source')),
    CHECK (tier IN ('ai', 'curated'))
)"""
AI_SEED = "api/seed/ai_coding_assessment_curated.csv"


def units(fam_value: dict, line_value: dict, lines: dict) -> list:
    """[(publisher, line, unit_kind, names to match, committed value)], one per assessment
    unit: each line of a publisher with more than one, else the publisher (its name, then
    its one line's). Publishers in scope only (fam_value)."""
    out = []
    for pub in sorted(fam_value):
        ls = sorted(lines.get(pub) or {pub})
        if len(ls) > 1:
            out += [(pub, ln, LINE, [ln], line_value.get(ln, 0.0)) for ln in ls]
        else:
            names = [pub] + ([ls[0]] if ls[0] != pub else [])
            out.append((pub, ls[0], PUBLISHER, names, fam_value.get(pub, 0.0)))
    return out


async def ai_coding_for(conn, product_line: str = "", publisher: str = "", lines: dict | None = None) -> dict:
    """THE READER for an entry's AI-coding assessment (as candidates_for): {"unit",
    "publisher", "product_line", "line_known", "assessment": the reviewed row if any, else
    the AI row, else None}. Every caller renders it with its tier's provenance mark
    (`tier` 'ai' -> AI, 'curated' -> Reviewed). `lines` (lines_of) may be passed by a
    caller resolving many entries at once (the opportunities list)."""
    if lines is None:
        lines = await _lines_now(conn)
    try:
        kind, pub, line = unit_for_new(publisher, product_line, lines)
    except ValueError:
        return {"unit": None, "publisher": publisher, "product_line": product_line,
                "line_known": False, "assessment": None}
    if not await conn.fetchval(f"SELECT to_regclass('public.{AI_TABLE}') IS NOT NULL"):
        return {"unit": kind, "publisher": pub, "product_line": line, "line_known": True,
                "assessment": None}
    cond = ("unit_state = 'line' AND product_line = $1" if kind == LINE
            else "unit_state = 'publisher' AND publisher = $1")
    row = await conn.fetchrow(rendered_sql(AI_TABLE) + f" AND {cond} "
                              "ORDER BY (tier = 'curated') DESC LIMIT 1", line if kind == LINE else pub)
    return {"unit": kind, "publisher": pub, "product_line": line, "line_known": True,
            "assessment": dict(row) if row else None}


def fold(name: str) -> str:
    """publishers.fold: case, punctuation and spaces folded."""
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


def unit_name(unit_kind: str, publisher: str, product_line: str) -> str:
    """The name a unit is known by (and a seed row is keyed on)."""
    return product_line if unit_kind == LINE else publisher


def lines_of(rows) -> dict:
    """{publisher: {line, ...}} from license_family rows (family, product_line, is_generic).
    A generic row is not a product and holds no line."""
    out: dict = {}
    for r in rows:
        if r.get("is_generic") or not (r.get("product_line") or "").strip():
            continue
        out.setdefault(r["family"], set()).add(r["product_line"])
    return out


def resolve(unit_kind: str, publisher: str, product_line: str, lines: dict) -> tuple:
    """(state, publisher now, line) for one assessment row, against `lines` (lines_of).

    The Python twin of resolved_sql(); test_assessment_units.py runs both on one fixture."""
    if unit_kind == LINE:
        owner = next((p for p, ls in lines.items() if product_line in ls), None)
        if owner is None:
            return ORPHAN, publisher, product_line
        if len(lines[owner]) > 1:
            return LINE, owner, product_line
        return PUBLISHER, owner, product_line
    n = len(lines.get(publisher, ()))
    if n == 0:
        return ORPHAN, publisher, ""
    if n == 1:
        return PUBLISHER, publisher, ""
    return REHOME, publisher, ""


def unit_for_new(publisher: str, product_line: str, lines: dict) -> tuple:
    """(unit_kind, publisher, product_line) a NEW assessment is filed under: the line when
    its publisher has more than one, else the publisher. A line-less assessment of a
    multi-line publisher is refused (ValueError): it would sit where no rule may put it."""
    if product_line:
        owner = next((p for p, ls in lines.items() if product_line in ls), None)
        if owner is None:
            raise ValueError(f"no product line is called {product_line!r}")
        if len(lines[owner]) > 1:
            return LINE, owner, product_line
        return PUBLISHER, owner, ""
    if len(lines.get(publisher, ())) > 1:
        raise ValueError(f"{publisher!r} has {len(lines[publisher])} product lines: an assessment "
                         f"of it must name its line")
    return PUBLISHER, publisher, ""


# The lines CTE every reader shares. Product lines with at least one non-generic product.
LINES_CTE = """
    au_lines AS (
        SELECT family, product_line FROM license_family
         WHERE NOT is_generic AND product_line <> ''
         GROUP BY family, product_line),
    au_n AS (SELECT family, count(*) AS n_lines FROM au_lines GROUP BY family)"""


def resolved_sql(table: str, where: str = "TRUE") -> str:
    """SELECT every row of `table` (an assessment table: family, product_line, unit_kind)
    with its STATE computed now: `publisher` (the publisher it belongs to today), `n_lines`
    and `unit_state` (line | publisher | rehome | orphan). `where` filters the raw rows
    (alias `a`). Callers that render filter `unit_state IN ('line','publisher')`."""
    return f"""
    WITH {LINES_CTE},
    au_rows AS (
        SELECT a.*, CASE WHEN a.unit_kind = 'line' THEN l.family ELSE a.family END AS publisher
          FROM {table} a
          LEFT JOIN au_lines l ON a.unit_kind = 'line' AND l.product_line = a.product_line
         WHERE {where})
    SELECT r.*, coalesce(n.n_lines, 0) AS n_lines,
           CASE WHEN r.publisher IS NULL OR n.n_lines IS NULL THEN 'orphan'
                WHEN n.n_lines <= 1 THEN 'publisher'
                WHEN r.unit_kind = 'line' THEN 'line'
                ELSE 'rehome' END AS unit_state
      FROM au_rows r LEFT JOIN au_n n ON n.family = r.publisher"""


def rendered_sql(table: str, where: str = "TRUE") -> str:
    """resolved_sql, only the rows a reader may show."""
    return f"SELECT * FROM ({resolved_sql(table, where)}) au WHERE unit_state IN ('line', 'publisher')"


def rehome_key(assessment: str, publisher: str, key: str) -> str:
    """classification_review_candidate.item_key for an assessment that lost its unit."""
    return f"{assessment}|{publisher}|{key}"


def parse_rehome_key(item_key: str) -> tuple:
    parts = (item_key or "").split("|", 2)
    if len(parts) != 3 or parts[0] not in ASSESSMENTS:
        raise ValueError(f"{item_key!r} is not an assessment re-home case")
    return tuple(parts)


# ── the ONE reader and the ONE writer other modules use ────────────────────────

async def _lines_now(conn) -> dict:
    if not await conn.fetchval("SELECT to_regclass('public.license_family') IS NOT NULL"):
        return {}
    return lines_of([dict(r) for r in await conn.fetch(
        "SELECT DISTINCT family, product_line, is_generic FROM license_family")])


async def candidates_for(conn, product_line: str = "", publisher: str = "", *,
                         tiers: tuple = ("curated",), lines: dict | None = None) -> dict:
    """THE READER for anything that shows an entry's open-source candidates (the
    opportunity model, step 2; the public list, step 3). An entry inherits through its
    product (ruling 5): give the licence product's LINE when known, else its publisher.

    Returns {"unit": 'line'|'publisher'|None, "publisher", "product_line",
             "line_known": bool, "candidates": [reviewed rows, best first]}.
    A publisher with several lines and no line given has no publisher-level assessment by
    construction: candidates is [] and line_known False (the page says the line is unknown).
    Only rows at a rendered state are returned, and by default only REVIEWED (tier
    'curated') ones. `tiers` may add 'auto' (the catalogue's automatic match, which the
    caller shows marked AI); a person's 'suggested' or a 'rejected' row is NEVER
    returned, whatever is asked (moderation: test_assessment_units.py).
    `lines` (lines_of) may be passed by a caller resolving many entries at once."""
    tiers = tuple(t for t in tiers if t in READ_TIERS) or ("curated",)
    if lines is None:
        lines = await _lines_now(conn)
    try:
        kind, pub, line = unit_for_new(publisher, product_line, lines)
    except ValueError:
        if product_line and not publisher:
            return {"unit": None, "publisher": "", "product_line": product_line,
                    "line_known": False, "candidates": []}
        return {"unit": None, "publisher": publisher, "product_line": "",
                "line_known": False, "candidates": []}
    t = ASSESSMENTS["oss"]["table"]
    if not await conn.fetchval(f"SELECT to_regclass('public.{t}') IS NOT NULL"):
        rows = []
    elif kind == LINE:
        rows = await conn.fetch(rendered_sql(t, _tier_where(tiers))
                                + " AND unit_state = 'line' AND product_line = $1"
                                + _BEST, line)
    else:
        rows = await conn.fetch(rendered_sql(t, _tier_where(tiers))
                                + " AND unit_state = 'publisher' AND publisher = $1"
                                + _BEST, pub)
    return {"unit": kind, "publisher": pub, "product_line": line, "line_known": True,
            "candidates": [dict(r) for r in rows]}


async def candidates_for_many(conn, entries, *, tiers: tuple = ("curated",)) -> list:
    """candidates_for for many (product_line, publisher) entries, in order, in a fixed
    number of queries (the license_family lines once, the candidates once) instead of three
    per entry. The ai-coding queue resolves every unit it lists (883 on 2026-11-18): one
    call each held the Workspace menu and /my for 3.3 s. Same rules and the same answer
    per entry as candidates_for: test_assessment_units.py compares the two."""
    tiers = tuple(t for t in tiers if t in READ_TIERS) or ("curated",)
    lines = await _lines_now(conn)
    t = ASSESSMENTS["oss"]["table"]
    by_unit: dict = {}
    if await conn.fetchval(f"SELECT to_regclass('public.{t}') IS NOT NULL"):
        # One ORDER BY over every rendered row, grouped in that order: each unit's rows
        # come out in the order candidates_for's own query gives them.
        for r in await conn.fetch(rendered_sql(t, _tier_where(tiers)) + _BEST):
            key = (LINE, r["product_line"]) if r["unit_state"] == LINE else (PUBLISHER, r["publisher"])
            by_unit.setdefault(key, []).append(r)
    out = []
    for product_line, publisher in entries:
        try:
            kind, pub, line = unit_for_new(publisher, product_line, lines)
        except ValueError:
            out.append({"unit": None, "publisher": "", "product_line": product_line,
                        "line_known": False, "candidates": []} if product_line and not publisher
                       else {"unit": None, "publisher": publisher, "product_line": "",
                             "line_known": False, "candidates": []})
            continue
        rows = by_unit.get((LINE, line) if kind == LINE else (PUBLISHER, pub), ())
        out.append({"unit": kind, "publisher": pub, "product_line": line, "line_known": True,
                    "candidates": [dict(r) for r in rows]})
    return out


# The candidate tiers a reader may ever ask for: reviewed, and the automatic catalogue
# match (shown marked AI). Never 'suggested' (unmoderated) or 'rejected'.
READ_TIERS = ("curated", "auto")


def _tier_where(tiers) -> str:
    return "a.tier IN (" + ", ".join(f"'{t}'" for t in tiers if t in READ_TIERS) + ")"


_BEST = (" ORDER BY (tier = 'curated') DESC, CASE confidence WHEN 'strong' THEN 0 WHEN 'partial' THEN 1 "
         "WHEN 'adjacent' THEN 2 ELSE 3 END, gov_adopters DESC NULLS LAST, candidate")

SUGGESTED = "suggested"         # tier of a person's suggestion: never rendered, queued
REJECTED = "rejected"           # a reviewer's NO to a suggestion: tier and seed confidence
# Accepted and rejected suggestions, one row per "<unit>|<candidate>" (the queue's item id),
# in the candidates seed's columns; build_license_procurement.py loads it beside that seed.
SUGGEST_SEED = "api/seed/license_replacement_suggestions.csv"
# Per person, like contributions and task answers (annotate/taskanswers RATE_PER_HOUR).
SUGGEST_RATE_PER_HOUR = 30
MAX_CANDIDATE, MAX_LICENCE, MAX_URL, MAX_WHY = 120, 80, 2000, 2000


async def suggest_candidate(conn, *, candidate: str, url: str, why: str, author: str,
                            product_line: str = "", publisher: str = "",
                            candidate_kind: str = "oss-replacement",
                            confidence: str = "partial", licence: str = "") -> dict:
    """THE WRITER for a person's suggested open-source replacement (steps 3-4, "Add to
    this entry"). Files it at its unit (unit_for_new: refuses a line-less suggestion for a
    publisher with several lines) as tier 'suggested', source = `author` (e.g.
    'person:42'). A suggestion renders NOWHERE (readers take tier 'curated' only): it is an
    item of the license-replacements queue, where a reviewer decides it, or, for a person
    the project trusts, the caller records the accept at once through
    reviewqueue.record (the queue's apply_live turns it into the unit's curated row) and
    it is spot-checked like every trusted answer. `url` is required: a public claim about
    a named City product carries its source (reviewqueue.Item's rule). A person may
    revise their OWN pending suggestion; another person's pending one for the same
    candidate is never overwritten (its evidence and credit stay its author's).
    Returns {"unit", "publisher", "product_line", "item_id"}: item_id is the queue item."""
    candidate, url = (candidate or "").strip(), (url or "").strip()
    why, licence = (why or "").strip(), (licence or "").strip()
    if not candidate:
        raise ValueError("name the open-source product")
    if not re.match(r"^https?://", url):
        raise ValueError("a suggestion needs its source: an http(s) link")
    if confidence not in ("strong", "partial", "adjacent"):
        raise ValueError(f"confidence {confidence!r} is not strong, partial or adjacent")
    for value, cap, what in ((candidate, MAX_CANDIDATE, "the product's name"), (licence, MAX_LICENCE, "the licence"),
                             (url, MAX_URL, "the link"), (why, MAX_WHY, "the reason")):
        if len(value) > cap:
            raise ValueError(f"{what} is longer than {cap} characters")
    kind, pub, line = unit_for_new(publisher, product_line, await _lines_now(conn))
    if kind == PUBLISHER and not line:
        line = next(iter(sorted((await _lines_now(conn)).get(pub, ()))), "")
    t = ASSESSMENTS["oss"]["table"]
    recent = await conn.fetchval(
        f"""SELECT count(*) FROM {t} WHERE tier = '{SUGGESTED}' AND source = $1
               AND searched_at > now() - interval '1 hour'""", author)
    if (recent or 0) >= SUGGEST_RATE_PER_HOUR:
        raise ValueError(f"{SUGGEST_RATE_PER_HOUR} suggestions an hour is the limit; try again later")
    wrote = await conn.fetchval(
        f"""INSERT INTO {t} (family, candidate, candidate_kind, confidence, licence, url, why,
                             tier, product_line, unit_kind, source)
            VALUES ($1, $2, $3, $4, $5, $6, $7, '{SUGGESTED}', $8, $9, $10)
            ON CONFLICT (family, product_line, candidate, tier) DO UPDATE
               SET url = EXCLUDED.url, why = EXCLUDED.why, confidence = EXCLUDED.confidence
             WHERE {t}.source = EXCLUDED.source
            RETURNING 1""",
        pub, candidate, candidate_kind, confidence, licence, url, why,
        line, kind, author)
    if not wrote:
        raise ValueError(f"someone has already suggested {candidate} for this entry; "
                         "it is waiting for a reviewer")
    return {"unit": kind, "publisher": pub, "product_line": line,
            "item_id": f"{unit_name(kind, pub, line)}|{candidate}"}


# ── re-homing: a reviewer chose the line ───────────────────────────────────────

# The decisions of the assessment-rehome queue, one row per case: `case` (rehome_key),
# `product_line` (the line chosen), `why`. Applied by build_license_procurement.py ON TOP
# of the candidates seed, so a re-homed row stays on its line through every rebuild.
REHOME_SEED = "api/seed/license_assessment_rehome.csv"
REHOME_QUEUE = "assessment-rehome"


def load_rehome_seed(path: str) -> list:
    """[(assessment, publisher, key, line)] from the re-home seed (comments skipped)."""
    import csv
    import os
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    out = []
    for row in csv.DictReader(lines):
        case, line = (row.get("case") or "").strip(), (row.get("product_line") or "").strip()
        if case and line:
            try:
                out.append((*parse_rehome_key(case), line))
            except ValueError:
                continue
    return out


async def rehome(conn, assessment: str, publisher: str, key: str, line: str) -> int:
    """Move ONE reviewed assessment onto `line` (unit_kind line). Returns rows moved; 0 when
    the row is gone or already there. Never overwrites a row the line already has."""
    spec = ASSESSMENTS[assessment]
    t, k = spec["table"], spec["key"]
    res = await conn.execute(
        f"""UPDATE {t} a SET unit_kind = 'line', product_line = $3
             WHERE a.tier = 'curated' AND a.family = $1 AND a.{k} = $2
               AND NOT (a.unit_kind = 'line' AND a.product_line = $3)
               AND NOT EXISTS (SELECT 1 FROM {t} b WHERE b.tier = 'curated' AND b.family = $1
                                 AND b.{k} = $2 AND b.product_line = $3 AND b.unit_kind = 'line'
                                 AND b.ctid <> a.ctid)""",
        publisher, key, line)
    try:
        return int(str(res).split()[-1])
    except (ValueError, IndexError):
        return 0


async def apply_rehomes(conn, seed_path: str) -> int:
    """Apply every re-home decision: the seed's, then each recorded Workspace decision
    (review_decision, newest per case), so a nightly reload of the candidates seed never
    puts a re-homed row back on its publisher. Returns rows moved."""
    rules = load_rehome_seed(seed_path)
    if await conn.fetchval("SELECT to_regclass('public.review_decision') IS NOT NULL"):
        for r in await conn.fetch(
                "SELECT item_id, value FROM review_decision WHERE queue = $1 AND verb = 'amend'",
                REHOME_QUEUE):
            try:
                rules.append((*parse_rehome_key(r["item_id"]), (r["value"] or "").strip()))
            except ValueError:
                continue
    n = 0
    for assessment, publisher, key, line in rules:
        if line:
            n += await rehome(conn, assessment, publisher, key, line)
    return n


async def requeue(conn, curated_where: str = "tier = 'curated'") -> dict:
    """Write every reviewed assessment that has lost its unit (state rehome or orphan) to
    classification_review_candidate as kind 'assessment-rehome', replacing this kind's rows.
    Run by the builders after they write (build_license_families, build_license_procurement),
    so a publisher that gains a second line re-queues its publisher-level assessments the
    same night. Returns {assessment: count}."""
    out = {}
    if not await conn.fetchval("SELECT to_regclass('public.license_family') IS NOT NULL"):
        return out
    cases = []
    for name, spec in ASSESSMENTS.items():
        t = spec["table"]
        if not await conn.fetchval(f"SELECT to_regclass('public.{t}') IS NOT NULL"):
            continue
        have = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = $1", t)}
        if "unit_kind" not in have:
            continue
        rows = await conn.fetch(
            f"SELECT * FROM ({resolved_sql(t, curated_where)}) au "
            f"WHERE unit_state IN ('rehome', 'orphan')")
        for r in rows:
            k = r[spec["key"]] or ""
            reason = ("its publisher now has %d product lines: choose the one it is about" % r["n_lines"]
                      if r["unit_state"] == REHOME
                      else "its product line or publisher no longer exists: choose where it belongs")
            title = f"{spec['label']} {k or '(none found)'} for {r['publisher'] or r['family']}"
            cases.append((rehome_key(name, r["family"], k), title, reason, f"{name}-assessment"))
        out[name] = len(rows)
    async with conn.transaction():
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS classification_review_candidate ("
            "kind text, item_key text, title text, value numeric, reason text, rule text, source text, "
            "detected_at timestamptz DEFAULT now(), PRIMARY KEY (kind, item_key))")
        await conn.execute("DELETE FROM classification_review_candidate WHERE kind = $1", REHOME_KIND)
        if cases:
            await conn.executemany(
                "INSERT INTO classification_review_candidate (kind, item_key, title, value, reason, source) "
                "VALUES ($1, $2, $3, NULL, $4, $5) ON CONFLICT (kind, item_key) DO NOTHING",
                [(REHOME_KIND, k, t, reason, src) for k, t, reason, src in cases])
    return out
