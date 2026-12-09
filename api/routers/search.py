"""
Internal global search — federates ILIKE queries across the core entity tables.

Two surfaces share one set of per-type query builders (so result shaping —
URLs, the people perm-id hash — stays identical across both):
  • GET /get/search          → results grouped by type for the /search page.
  • GET /get/search/suggest  → a flat, tight, ranked list for navbar typeahead.

Each entity type is a small, independently-capped query run concurrently. One
round-trip from Laravel; querying lives here (next to the Postgres data) rather
than in Laravel or the browser. Large tables (crol, civillistactive) rely on
pg_trgm GIN indexes — see scripts/search_indexes.sql.

Upgrade path: the {groups:[...]} / {suggestions:[...]} contracts are
engine-agnostic, so the internals can move to Postgres FTS or an external index
later without touching Laravel.
"""
import asyncio
import contextvars
import hashlib
import logging
import re
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py
from modules import schoolregister
from modules.duckpool import to_duckdb_thread
from modules.errfmt import exc_str
from modules import orgfilter
from modules import orgname  # an org's shown name: one owner
from modules import contractgrain
from modules import titlenames

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Search"])

# The exception class that means "this SQL is malformed" and nothing else —
# SQLSTATE 42601. Resolved once at import so `_rows` does not pay for it per
# query, and tolerant of asyncpg being absent (the unit suite imports this
# module without a driver) — an empty tuple simply means the `except` below can
# never match and every failure keeps the old WARNING behaviour, which is the
# safe direction to degrade in.
#
# ⚠ Do NOT widen this to the shared parent `asyncpg.exceptions.SyntaxOrAccessError`
# (verified: it is the immediate base of all three). `UndefinedTableError` (42P01)
# and `UndefinedColumnError` (42703) sit under it beside `PostgresSyntaxError`
# (42601), and the first two are a legitimate fresh-env state throughout this
# codebase — promoting them would raise a Sentry event for every derived table
# whose job has not run yet, and the alert would be muted within a week.
try:
    from asyncpg.exceptions import PostgresSyntaxError as _PostgresSyntaxError
    _SYNTAX_ERRORS = (_PostgresSyntaxError,)
except Exception:  # noqa: BLE001 — driver absent (unit suite); degrade to WARNING
    _SYNTAX_ERRORS = ()

# A missing table or column is a fresh environment, not a failure (see `_rows`).
try:
    from asyncpg.exceptions import UndefinedColumnError as _UCol, UndefinedTableError as _UTab
    _NOT_BUILT = (_UTab, _UCol)
except Exception:  # noqa: BLE001
    _NOT_BUILT = ()

# ⚠ The failures of THIS request (review 2026-11-14 M4). `_rows` answers a failed query with [], so
# the group vanishes and the answer looked complete; it was then cached by Cloudflare like any
# other /get/ 200. Each search sets a fresh list; a failed group goes out `no-store`.
_FAILED: contextvars.ContextVar = contextvars.ContextVar("search_failed", default=None)


def _failed() -> None:
    got = _FAILED.get()
    if got is not None:
        got.append(1)


def _like_escape(s: str) -> str:
    """A caller's text as a LITERAL inside an ILIKE pattern: `\\`, `%` and `_` escaped (Postgres's
    default escape character is the backslash). Unescaped, `q=%%` matched everything in nine
    tables (review 2026-11-14 L28)."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

PER_TYPE = 8        # results shown per type in the grouped /search preview
SUGGEST_PER_TYPE = 4  # per-type cap before the flat suggest list is trimmed
SUGGEST_TOTAL = 8     # max rows in the typeahead dropdown


def _slug(s: str) -> str:
    """Match the frontend's Str::slug used in /o/{id}-{slug}, /people/{id}-{slug}."""
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


async def _rows(sql: str, params: list) -> list:
    """Run a query, returning [] on any failure (one slow/failed type must not
    sink the whole federated search).

    ⚠⚠ THE DEGRADATION IS INVISIBLE BY CONSTRUCTION, so the LEVEL is the only
    thing that can distinguish a bug from a fresh environment. `global_search`
    appends a group only `if res`, so a builder that returns [] does not render
    as an empty section — it is **omitted from the payload entirely**, and the
    response is still 200. There is no shape difference between "no person is
    called that" and "the people query has been failing for eight weeks".

    That is not hypothetical: a `LIMIT` on each arm of `_people`'s `UNION ALL`
    without parenthesising the arms is a Postgres **syntax error**, so the people
    group returned [] on every search from 2026-06-19 (`0e9a614`) to 2026-08-14.
    `q=garcia` returned `total: 0` while the database held ten matching people.
    Nobody was alerted, because a `logger.warning` is a Sentry BREADCRUMB and a
    breadcrumb ships only if an ERROR follows in the same request scope — which
    never happens here, since every failure path returns 200.

    So the split below is by **what the exception can possibly mean**:

    * `PostgresSyntaxError` (SQLSTATE 42601) — the SQL is malformed. This is
      never transient, never environmental and never data-dependent: it fails
      identically on every request forever, on every deployment, from the moment
      it is written. It is *always* a code defect → **ERROR**, which the
      LoggingIntegration's EventHandler (level 40) turns into a Sentry event.
    * everything else — chiefly `UndefinedTableError` / `UndefinedColumnError`,
      which this repo deliberately treats as a legitimate fresh-environment
      state (derived tables simply do not exist until their job has run), plus
      genuine transients like a timeout → **WARNING**, as before.

    ⚠ The narrow catch is load-bearing. `PostgresSyntaxError`,
    `UndefinedTableError` and `UndefinedColumnError` all share the immediate
    base `asyncpg.exceptions.SyntaxOrAccessError` (verified, not assumed), so
    catching the PARENT would promote every absent derived table on a fresh env
    to a Sentry event and the alert would be ignored within a week. Match 42601
    and nothing else — `test_the_syntax_error_tuple_does_not_include_the_class_42_parent`
    fails if that widens.
    """
    try:
        return await PostgresModelAsync.select_safe(sql, params) or []
    except _SYNTAX_ERRORS as exc:
        # Deliberately louder than the branch below — see the docstring.
        logger.error(f"[search] query is malformed (this is a bug, not a "
                     f"missing table): {exc_str(exc)}")
        _failed()
        return []
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[search] query failed: {exc_str(exc)}")
        if not isinstance(exc, _NOT_BUILT):
            _failed()
        return []


# ---- per-type query builders -------------------------------------------------
# Each takes the prepared match params + a limit and returns shaped result dicts
# ({title, url, meta, [external]}). Shared by both /get/search and the typeahead
# so a result links to the same place from either surface.
#
# Matching/ranking (Search v2): the phrase-y types match on EITHER substring
# (ILIKE, kept for recall on fragments + codes + typo-trgm) OR full-text
# (to_tsvector @@ websearch_to_tsquery, for word-order independence + stemming),
# then rank exact > prefix > ts_rank. The to_tsvector(...) expressions are kept
# byte-identical to the expression GIN indexes (main.py SEARCH_INDEXES /
# scripts/search_fts_indexes.sql) so the planner uses them. People stay
# substring-only — English stemming/ranking hurts proper names.

_HAS_DISPLAY_NAME = None


async def _has_display_name() -> bool:
    """Probe once for `wegov_orgs.display_name` — same reasoning as orgfilter."""
    global _HAS_DISPLAY_NAME
    if _HAS_DISPLAY_NAME is None:
        rows = await _rows(
            "SELECT 1 AS ok FROM information_schema.columns "
            "WHERE table_name = 'wegov_orgs' AND column_name = 'display_name'", [])
        _HAS_DISPLAY_NAME = bool(rows)
    return _HAS_DISPLAY_NAME


async def _orgs(like, term, prefix, limit):
    # Retired (merged-away) orgs must not surface here. The clause is probed
    # once — inlining it would make this group silently return [] on a database
    # without the column, because _rows() swallows the error (cf. #146).
    live = await orgfilter.live_clause(lambda sql: _rows(sql, []))
    # `display_name` holds NYC's official name where it differs from ours (see
    # adopt_nyc_orgs.py). It is shown as the title and matched on for recall, but
    # the URL slug stays derived from `name` so existing links do not move.
    # COALESCE'd rather than assumed present: a database that has not run the
    # adoption has no such column, and _rows() swallows the error into [] — the
    # orgs group would go silently empty (#146).
    dn = "display_name" if await _has_display_name() else "NULL::text"
    rows = await _rows(f"""
        WITH q AS (SELECT plainto_tsquery('english', $5) AS tsq)
        SELECT id, name, type, {dn} AS display_name,
               ts_rank(to_tsvector('english', name), q.tsq) AS rnk
        FROM wegov_orgs, q
        WHERE (name ILIKE $1 OR "alternate_name" ILIKE $1
           OR {dn} ILIKE $1
           OR to_tsvector('english', name) @@ q.tsq
           OR to_tsvector('english', "alternate_name") @@ q.tsq){live}
        ORDER BY (name ILIKE $2) DESC, (name ILIKE $3) DESC, rnk DESC NULLS LAST, length(name), id
        LIMIT $4
    """, [like, _like_escape(term), prefix, limit, term])   # $2 is an ILIKE pattern: escaped (L28)
    return [{"title": orgname.shown(r),
             "url": f"/o/{r['id']}-{_slug(r['name'])}",
             "meta": r.get("type") or "Organization"} for r in rows]


async def _titles(like, term, prefix, limit):
    rows = await _rows("""
        WITH q AS (SELECT plainto_tsquery('english', $5) AS tsq),
        -- ⚠ One row per title CODE: the City's list repeats codes (3,328 rows for
        -- 2,591 codes, 2026-10-27), and the typeahead showed STAFF ANALYST twice.
        hit AS (
            SELECT DISTINCT ON ("Title Code") "Title Code" AS code, "Title Description" AS descr,
                   ("Title Description" ILIKE $2) AS exact, ("Title Description" ILIKE $3) AS pre,
                   ts_rank(to_tsvector('english', "Title Description"), q.tsq) AS rnk
            FROM nyccivilservicetitles, q
            WHERE "Title Description" ILIKE $1 OR "Title Code" ILIKE $1
               OR to_tsvector('english', "Title Description") @@ q.tsq
            ORDER BY "Title Code", ("Title Description" ILIKE $2) DESC, length("Title Description") DESC
        )
        SELECT code, descr FROM hit
        ORDER BY exact DESC, pre DESC, rnk DESC NULLS LAST, code
        LIMIT $4
    """, [like, _like_escape(term), prefix, limit, term])   # $2 is an ILIKE pattern: escaped (L28)
    # The full name where the titles dataset cut it at 30 characters (modules/titlenames).
    full = await titlenames.full_names(lambda sql: PostgresModelAsync.select_safe(sql, [])) if rows else {}
    out = []
    for r in rows:
        meta = f"Civil Service Title · Code {r['code']}"
        name = full.get(titlenames.pad(r["code"])) or r["descr"] or r["code"]
        out.append({"title": name, "url": f"/t/{r['code']}", "meta": meta})
    return out


async def _contracts(like, term, prefix, limit):
    # One row per CONTRACT (modules/contractgrain): `contracts` holds one row per
    # amendment, so a contract with three amendments was suggested three times.
    # Match on the amendment rows, then keep each matching contract's CURRENT row:
    # the filter inside current_sql is on the KEY, which every amendment shares.
    k = contractgrain.KEY
    match = (f"WHERE {k} IN (SELECT {k} FROM contracts WHERE contract_title ILIKE $1 OR vendor_name ILIKE $1 "
             f"OR contract_id ILIKE $1 OR to_tsvector('english', contract_title) @@ plainto_tsquery('english', $4))")
    rows = await _rows(f"""
        WITH q AS (SELECT plainto_tsquery('english', $4) AS tsq)
        SELECT c.ctr_id, c.contract_id, c.contract_title, c.vendor_name, c.agency,
               ts_rank(to_tsvector('english', c.contract_title), q.tsq) AS rnk
        FROM ({contractgrain.current_sql(match, with_key=True)}) c, q
        ORDER BY (c.contract_title ILIKE $2) DESC, rnk DESC NULLS LAST, c.contract_key
        LIMIT $3
    """, [like, prefix, limit, term])
    out = []
    for r in rows:
        title = r.get("contract_title") or r.get("contract_id") or "Contract"
        meta = " · ".join(x for x in ["Contract", r.get("vendor_name"), r.get("agency")] if x)
        # contract_id rides along: the page's address is its ctr_id, but a follow names the contract (MyFollowing::findFollowable).
        out.append({"title": title, "url": f"/procurement/contract/{r['ctr_id']}", "meta": meta,
                    "contract_id": r.get("contract_id") or None})
    return out


async def _solicitations(like, term, prefix, limit):
    rows = await _rows("""
        WITH q AS (SELECT plainto_tsquery('english', $3) AS tsq)
        SELECT "Procurement Name" AS name, "EPIN" AS epin, "Agency" AS agency,
               "RFx Status" AS status,
               ts_rank(to_tsvector('english', "Procurement Name"), q.tsq) AS rnk
        FROM solicitations, q
        WHERE "Procurement Name" ILIKE $1 OR "EPIN" ILIKE $1
           OR to_tsvector('english', "Procurement Name") @@ q.tsq
        ORDER BY ("Procurement Name" ILIKE $1) DESC, rnk DESC NULLS LAST, solicitations.ctid
        LIMIT $2
    """, [like, limit, term])
    out = []
    for r in rows:
        meta = " · ".join(x for x in ["Solicitation", r.get("agency"), r.get("status")] if x)
        out.append({"title": r["name"] or r.get("epin") or "Solicitation",
                    "url": "/procurement/solicitations", "meta": meta})
    return out


async def _schools(like, term, prefix, limit):
    # The school register (modules/schoolregister): current schools, one row per school.
    rows = await _rows(f"""
        WITH q AS (SELECT plainto_tsquery('english', $4) AS tsq)
        SELECT location_code AS code, dbn, name, level AS typ,
               ts_rank(to_tsvector('english', name), q.tsq) AS rnk
        FROM {schoolregister.TABLE}, q
        WHERE name ILIKE $1
           OR to_tsvector('english', name) @@ q.tsq
        ORDER BY (name ILIKE $2) DESC, rnk DESC NULLS LAST, code, name, typ
        LIMIT $3
    """, [like, prefix, limit, term])
    # dbn rides along: a school follow names its DBN (MyFollowing::findFollowable), the page its location code.
    return [{"title": r["name"], "url": f"/s/{r['code']}-{_slug(r['name'])}", "dbn": r.get("dbn") or None,
             "meta": " · ".join(x for x in ["School", r.get("typ")] if x)} for r in rows]


async def _projects(like, term, prefix, limit):
    # Each project carries its spine key (capital_projects: agency_key, fms_id) so the Following Find box can
    # follow it as its own page does (added 2026-12-03); `maprojid` is unique in both, joined after the LIMIT.
    rows = await _rows("""
        WITH q AS (SELECT plainto_tsquery('english', $3) AS tsq),
        hit AS (
            SELECT maprojid, description, magencyname,
                   row_number() OVER (ORDER BY (description ILIKE $1) DESC,
                       ts_rank(to_tsvector('english', description), q.tsq) DESC NULLS LAST, capitalprojectslist.ctid) AS ord
            FROM capitalprojectslist, q
            WHERE description ILIKE $1 OR projectid ILIKE $1
               OR to_tsvector('english', description) @@ q.tsq
            ORDER BY ord
            LIMIT $2)
        SELECT hit.maprojid, hit.description, hit.magencyname, k.agency_key, k.fms_id
        FROM hit LEFT JOIN LATERAL (SELECT p.agency_key, p.fms_id FROM capital_projects p
                                    WHERE p.maprojid = hit.maprojid LIMIT 1) k ON true
        ORDER BY hit.ord
    """, [like, limit, term])
    return [{"title": r.get("description") or r["maprojid"],
             "url": f"/p/{r['maprojid']}",
             "meta": " · ".join(x for x in ["Capital Project", r.get("magencyname")] if x),
             "capital_key": f"{r['agency_key']}|{r['fms_id']}" if r.get("agency_key") and r.get("fms_id") else None}
            for r in rows]


async def _facilities(like, term, prefix, limit):
    """City Planning's Facilities Database (routers/facilities.py's /facility/{uid}; added 2026-12-03): a name
    match, those starting with the words first. Its point and lot ride along for a follow (the page's own params)."""
    rows = await _rows("""
        SELECT uid, facname, facgroup, boro, latitude, longitude, bbl
        FROM facilitydb
        WHERE facname ILIKE $1
        ORDER BY (facname ILIKE $3) DESC, facname, uid
        LIMIT $2
    """, [like, limit, prefix])
    out = []
    for r in rows:
        lat, lng = r.get("latitude"), r.get("longitude")
        out.append({"title": r.get("facname") or r["uid"], "url": f"/facility/{r['uid']}",
                    "meta": " · ".join(x for x in ["Facility", (r.get("facgroup") or "").title(), (r.get("boro") or "").title()] if x),
                    "uid": r["uid"], "lat": float(lat) if lat not in (None, "") else None,
                    "lng": float(lng) if lng not in (None, "") else None,
                    "bbl": str(r.get("bbl") or "").split(".")[0] or None})
    return out


async def _notices(like, term, prefix, limit):
    # crol is 1M+ rows; both the ILIKE (trgm) and @@ (fts) clauses are index-backed.
    # Rank by relevance first, then recency among equally-relevant notices.
    rows = await _rows("""
        WITH q AS (SELECT plainto_tsquery('english', $3) AS tsq)
        SELECT "RequestID" AS rid, "ShortTitle" AS title,
               "AgencyName" AS agency, "TypeOfNoticeDescription" AS typ,
               ts_rank(to_tsvector('english', "ShortTitle"), q.tsq) AS rnk
        FROM crol, q
        WHERE "ShortTitle" ILIKE $1
           OR to_tsvector('english', "ShortTitle") @@ q.tsq
        ORDER BY rnk DESC NULLS LAST, start_date_parsed DESC NULLS LAST, crol.ctid
        LIMIT $2
    """, [like, limit, term])
    return [{"title": r.get("title") or "Notice",
             "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r['rid']}",
             "external": True,
             "meta": " · ".join(x for x in ["Notice", r.get("agency"), r.get("typ")] if x)}
            for r in rows]


async def _people(like, term, prefix, limit):
    # Search the small, fast authoritative sources for the preview; the
    # dedicated /people/search page covers the 3M+/6M+ historical tables.
    #
    # ⚠⚠ THE PARENTHESES AROUND EACH ARM ARE LOAD-BEARING, NOT STYLE. A bare
    # `LIMIT` binds to the whole UNION, so `SELECT … LIMIT $2 UNION ALL SELECT …`
    # is a Postgres SYNTAX ERROR (42601) — "syntax error at or near UNION". To
    # cap each arm independently the arm must be parenthesised.
    #
    # This shipped unparenthesised in 0e9a614 (2026-06-19) and the people group
    # returned [] on EVERY search until 2026-08-14. It was invisible for eight
    # weeks because `global_search` omits a group when its builder returns no
    # rows, so the payload for `q=garcia` was `total: 0, groups: []` while the
    # database held ten matching people — a wrong answer that looks exactly like
    # a correct one. See `_rows` for why the failure is now an ERROR.
    rows = await _rows("""
        (SELECT TRIM("First Name" || ' ' || "Last Name") AS fullname,
                COALESCE("List Agency Desc", '') AS org, "Published Date" AS dt,
                'civillistactive' AS tbl
         FROM civillistactive
         WHERE ("First Name" || ' ' || "Last Name") ILIKE $1
         LIMIT $2)
        UNION ALL
        (SELECT TRIM("First Name" || ' ' || "Last Name") AS fullname,
                COALESCE("wegov-org-name", '') AS org, '' AS dt,
                'nycgreenbook' AS tbl
         FROM nycgreenbook
         WHERE ("First Name" || ' ' || "Last Name") ILIKE $1
         LIMIT $2)
    """, [like, limit])
    prefixes = {'civillistactive': 'cla', 'nycgreenbook': 'gb'}
    out = []
    for r in rows:
        # perm-id MUST match search_people()'s scheme so the person page resolves.
        key = f"{r['fullname']}|{r['dt']}|{r['org']}|{r['tbl']}"
        h = int(hashlib.md5(key.encode()).hexdigest()[:8], 16)
        pid = prefixes.get(r['tbl'], 'xx') + str(h)
        out.append({"title": r["fullname"],
                    "url": f"/people/{pid}-{_slug(r['fullname'])}",
                    "meta": " · ".join(x for x in ["Person", r.get("org")] if x)})
    return out


# NYCHA vendors live in the DuckDB lake (not Postgres) — a separate authority
# whose vendors have no City PASSPort row. Federate them so a search finds e.g.
# ADAMS EUROPEAN CONTRACTING (a top NYCHA vendor with no City profile). Matched
# vendors link to the City profile; unmatched to the NYCHA-native profile.
_NYCHA_SLUG = "170020034-nyc-housing-authority"


async def _nycha_vendors(like, term, prefix, limit):
    from routers import nycha  # lazy: avoid import cycle; DuckDB-backed
    # One failed type must not sink the search, but it is a FAILED group, never "no NYCHA vendor":
    # the answer goes out `incomplete` and `no-store`, as a failed Postgres group does (review 2026-11-20 L22).
    try:
        rows = await to_duckdb_thread(nycha.search_vendors, term, limit)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[search] NYCHA vendors failed: {exc_str(exc)}")
        _failed()
        return []
    out = []
    for r in rows:
        name = r.get("vendor") or ""
        if r.get("vendor_id"):
            url = f"/procurement/vendor/{r['vendor_id']}"
        else:
            url = f"/o/{_NYCHA_SLUG}/procurement-nycha-vendor?name={quote(name)}"
        n = r.get("contracts") or 0
        meta = "NYCHA Vendor" + (f" · {n} contract{'' if n == 1 else 's'}" if n else "")
        out.append({"title": name, "url": url, "meta": meta})
    return out


# (key, label, builder) — order is also the typeahead's type-priority order.
# ── Exact identifiers (2026-10-27) ────────────────────────────────────────────────
# Google Analytics showed people typing contract numbers into search ("CT121520261411432",
# the contract id without its dashes) and getting nothing. An identifier that names exactly
# one page goes straight to it: the typeahead lists it first, the /search page redirects.
_CT_UNDASHED = re.compile(r"^CT1(\d{3})(\d{11})$")
_TITLE_CODE = re.compile(r"^[0-9A-Z]{5}$")


def _id_forms(term: str):
    """(contract_id forms, epin form, title code) for a term that looks like an id, else None."""
    t = re.sub(r"\s+", "", term).upper()
    # An identifier has a digit: "HEALTH" is a word, not an id.
    if len(t) < 5 or not re.fullmatch(r"[0-9A-Z-]+", t) or not re.search(r"\d", t):
        return None
    ids = {t}
    m = _CT_UNDASHED.match(t.replace("-", ""))
    if m:
        ids.add(f"CT1-{m.group(1)}-{m.group(2)}")       # the dashed form the index holds
    return sorted(ids), t.replace("-", ""), (t if _TITLE_CODE.match(t) else None)


async def exact_matches(term: str) -> list:
    """Pages an identifier names exactly: a contract (its id, dashed or not, or its PIN),
    or a civil-service title (its code). Each contract once, at its current row."""
    forms = _id_forms(term)
    if not forms:
        return []
    ids, epin, code = forms
    out = []
    # Indexed equality only (idx_contracts_contract_id, idx_contracts_epin): an
    # unindexed OR branch would cost the whole table per keystroke.
    contracts = await _rows(f"""
        SELECT c.ctr_id, c.contract_id, c.contract_title, c.vendor_name
        FROM ({contractgrain.current_sql("WHERE contract_id = $1 OR contract_id = $2 OR epin = $3 OR epin = $4", with_key=True)}) c
        ORDER BY c.contract_key LIMIT 3
    """, [ids[0], ids[-1], epin, ids[0]])
    for r in contracts:
        out.append({"title": r.get("contract_title") or r["contract_id"],
                    "url": f"/procurement/contract/{r['ctr_id']}",
                    "meta": " · ".join(x for x in [f"Contract {r.get('contract_id') or ''}".strip(), r.get("vendor_name")] if x),
                    "contract_id": r.get("contract_id") or None,
                    "type": "contracts", "type_label": "Contracts", "exact": True})
    if code:
        titles = await _rows("""SELECT DISTINCT ON ("Title Code") "Title Code" AS code, "Title Description" AS descr
                                FROM nyccivilservicetitles WHERE "Title Code" = $1 LIMIT 1""", [code])
        full = await titlenames.full_names(lambda sql: PostgresModelAsync.select_safe(sql, [])) if titles else {}
        for r in titles:
            out.append({"title": full.get(titlenames.pad(r["code"])) or r["descr"] or r["code"], "url": f"/t/{r['code']}",
                        "meta": f"Civil Service Title · Code {r['code']}",
                        "type": "titles", "type_label": "Civil Service Titles", "exact": True})
    return out


GROUPS_DEF = [
    ("organizations", "Organizations", _orgs),
    ("people", "People", _people),
    ("titles", "Civil Service Titles", _titles),
    ("contracts", "Contracts", _contracts),
    ("nycha_vendors", "NYCHA Vendors", _nycha_vendors),
    ("solicitations", "Solicitations", _solicitations),
    ("projects", "Capital Projects", _projects),
    ("schools", "Schools", _schools),
    ("facilities", "Facilities", _facilities),
    ("notices", "Notices", _notices),
]

# Typeahead surfaces only types that resolve to a real on-site detail page —
# excludes solicitations (link to a list, not a row) and notices (external).
SUGGEST_KEYS = {"organizations", "people", "titles", "contracts", "nycha_vendors", "projects", "schools", "facilities"}

# The typeahead's round-robin order. Titles FIRST (owner, 2026-10-27): Google Analytics
# shows civil-service titles and exams are about 60% of what real readers read.
SUGGEST_ORDER = ["titles", "organizations", "people", "contracts", "nycha_vendors", "projects", "schools", "facilities"]


def _prep(q: str):
    """Normalize the raw query → (term, like, prefix) or None if too short."""
    term = re.sub(r"\s+", " ", (q or "").replace("+", " ")).strip()
    if len(term) < 2:
        return None
    esc = _like_escape(term)
    return term, f"%{esc}%", f"{esc}%"


def _mark_incomplete(response, failed: list) -> bool:
    """A search with a failed query goes out `no-store`, so neither Cloudflare nor a browser keeps
    an answer missing a group (review 2026-11-14 M4). The groups that did answer are still served."""
    if failed and response is not None:
        response.headers["Cache-Control"] = "no-store"
    return bool(failed)


def _answer(body: dict, found: bool, failed: list, response):
    """The answer, or a 503 `no-store` when a query FAILED and nothing was found (review M11, owner
    2026-11-15: an internal failure is a 503 with `no-store`, never a 200 "no data"; the pattern is
    districtdata._unavailable). An empty answer with a failed query cannot say "no matches": the
    failed group may have held them. The body keeps its shape (`incomplete: true`), as reqOCE
    decodes any status. A partial answer (something found) stays a 200, `no-store`, `incomplete`.
    A table not built yet (a fresh environment) is not a failure (`_rows`)."""
    body["incomplete"] = _mark_incomplete(response, failed)
    if failed and not found:
        return JSONResponse(status_code=503, content=body, headers={"Cache-Control": "no-store"})
    return body


@router.get("/get/search")
async def global_search(q: str = Query("", description="search term"),
                        type: str = Query("all"), response: Response = None):
    prep = _prep(q)
    if not prep:
        return {"query": (q or "").strip(), "total": 0, "groups": []}
    term, like, prefix = prep

    wanted = GROUPS_DEF if type == "all" else [g for g in GROUPS_DEF if g[0] == type]
    failed: list = []
    _FAILED.set(failed)
    exact, *results = await asyncio.gather(
        exact_matches(term), *(fn(like, term, prefix, PER_TYPE) for _, _, fn in wanted))

    groups, total = [], 0
    for (key, label, _), res in zip(wanted, results):
        if res:
            total += len(res)
            groups.append({"type": key, "label": label, "count": len(res), "results": res})
    # `exact`: pages the term names exactly; the /search page redirects when there is one.
    # `incomplete`: a query failed, so a type may be missing — "no matches" cannot be told apart.
    return _answer({"query": term, "total": total, "groups": groups, "exact": exact},
                   bool(total or exact), failed, response)


@router.get("/get/search/suggest")
async def suggest(q: str = Query("", description="search term"), response: Response = None):
    """Navbar typeahead: a single flat, ranked list capped at SUGGEST_TOTAL.

    Each type contributes up to SUGGEST_PER_TYPE rows; we then interleave in
    type-priority order (orgs, people, titles, …) so the dropdown leads with the
    most navigationally useful matches rather than dumping one type."""
    prep = _prep(q)
    if not prep:
        return {"query": (q or "").strip(), "suggestions": []}
    term, like, prefix = prep

    wanted = sorted(((key, label, fn) for key, label, fn in GROUPS_DEF if key in SUGGEST_KEYS),
                    key=lambda g: SUGGEST_ORDER.index(g[0]))
    failed: list = []
    _FAILED.set(failed)
    exact, *results = await asyncio.gather(
        exact_matches(term), *(fn(like, term, prefix, SUGGEST_PER_TYPE) for _, _, fn in wanted))

    # Tag each row with its type, then round-robin across types so no single
    # type crowds out the rest before the total cap is hit.
    buckets = []
    for (key, label, _), res in zip(wanted, results):
        buckets.append([{**row, "type": key, "type_label": label} for row in res])

    suggestions = list(exact)                       # an exact identifier leads
    seen = {x["url"] for x in exact}
    buckets = [[r for r in b if r["url"] not in seen] for b in buckets]
    for i in range(SUGGEST_PER_TYPE):
        for bucket in buckets:
            if i < len(bucket):
                suggestions.append(bucket[i])
            if len(suggestions) >= SUGGEST_TOTAL:
                break
        if len(suggestions) >= SUGGEST_TOTAL:
            break

    return _answer({"query": term, "suggestions": suggestions}, bool(suggestions), failed, response)
