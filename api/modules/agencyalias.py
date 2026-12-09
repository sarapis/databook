"""`contracts.agency` -> `wegov_orgs` id, for the strings exact matching cannot reach.

⚠⚠ WHY. `oce.py::_resolve_org_id` matches the agency string against
`wegov_orgs.name` / `alternate_name` by EXACT upper/trim equality, deliberately:
its own docstring says a fuzzy match "could deep-link an agency to the wrong org
profile". That caution is correct — see below — but it left 11 of 46 distinct
agency strings resolving to nothing: **3,838 contracts, $23,171.9M**, measured
2026-09-01. The consequence was worse than a missing hyperlink: querying an
agency by its CURRENT name returned "0 contracts" for agencies holding billions,
and a zero reads as "this agency has no contracts" rather than "your string did
not match ours".

⚠⚠ CURATED, NEVER FUZZY, AND THE MEASUREMENT IS THE ARGUMENT. Nearest-neighbour
trigram similarity gets the two LARGEST strings WRONG:

    0.44  DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS ($7.4B)
          -> "Department of Records and Information Services"     ** different agency **
    0.52  DCASDIVISION OF MUNICIPAL SUPPLY SERVICE ($8.0B)
          -> "Municipal Division of Transitional Services"        ** different agency **

A threshold set anywhere useful would confidently misfile **$15.4B** — the two
biggest items. Eleven curated rows are a morning's work; a similarity score here
is a liability. Same rule as #148 and the DOS crosswalk: an ambiguous name stays
unlinked rather than pointing at an arbitrary entity.

⚠ This is a MAPPING layer. It must never rewrite `contracts.agency` — those are
the upstream PASSPort values and CheckbookNYC parity may depend on them.
"""
import csv
import os
import re

_SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     'seed', 'agency_org_aliases.csv')

_rows = None
_by_agency = None


def key(agency_name) -> str:
    """The lookup key. Folded identically on both sides — a different folding
    here would silently resolve nothing, which is the defect this module exists
    to remove. Collapses internal whitespace so a double space cannot miss."""
    return ' '.join((agency_name or '').split()).upper()


def _load(logger=None):
    """⚠ Skips `#` comment lines — every file in api/seed/ carries a comment
    header, and a parser that does not expect one reads the header as a data row
    (that exact bug shipped once in the NYCHA seed)."""
    global _rows, _by_agency
    if _rows is not None:
        return _rows
    try:
        with open(_SEED, newline='', encoding='utf-8') as fh:
            rows = list(csv.DictReader(l for l in fh if not l.lstrip().startswith('#')))
    except Exception as exc:  # noqa: BLE001
        # ⚠ ERROR, not warning: an absent seed silently restores the $23.2B blind
        # spot, and an empty map is indistinguishable from "every agency resolves".
        # Degrade rather than raise — a missing seed must cost hyperlinks, never
        # take down every org profile.
        if logger:
            logger.error("agency alias seed unreadable (%s): %s", _SEED, exc)
        _rows, _by_agency = [], {}
        return _rows
    _rows = [r for r in rows if (r.get('agency') or '').strip()
             and str(r.get('wegov_org_id') or '').strip().isdigit()]
    _by_agency = {key(r['agency']): int(r['wegov_org_id']) for r in _rows}
    return _rows


def rows(logger=None):
    _load(logger)
    return list(_rows)


def org_id_for(agency_name, logger=None):
    """The org id a stored `contracts.agency` string names, or None."""
    _load(logger)
    return _by_agency.get(key(agency_name))


async def resolve_many(pg, agency_names, logger=None):
    """{stored agency string: org id} for MANY names — the WHOLE two-tier rule.

    ⚠⚠ THIS IS THE ONE OWNER, and it exists because a THIRD spelling had
    already shipped. `oce._resolve_org_id` did exact-then-alias for ONE name,
    this module did the alias tier, and `/oce/agencies` carried its OWN inline
    correlated subquery that never consulted the seed at all — so the curated
    rows mapping DoITT -> OTI, DCASDIVISION -> DCAS and NEW YORK CITY POLICE
    DEPARTMENT -> Police Department were bypassed on the surface consumers read.
    Measured 2026-09-16 before the fix: **7 of 182** master-agreement rows
    resolved, and every large agency missed.

    ⚠ TIER ORDER IS LOAD-BEARING: an exact match WINS, so the seed can only add
    resolution where there was none and can never move an agency that already
    resolved. Same order as the single-name path, which now delegates here.

    ⚠ ONE query, not one per name — callers resolve whole tables, and a per-row
    await is the correlated-subquery cost this repo measured at 1,165ms against
    4.9ms for the uncorrelated form.

    ⚠ `ORDER BY id` + `setdefault` so the LOWEST id wins, byte-identical to the
    single-name path's `ORDER BY id LIMIT 1`. Both `Public Design Commission`
    rows share a name and only the id ordering keeps the live one winning.
    """
    names = [n for n in {(x or "").strip() for x in (agency_names or [])} if n]
    if not names:
        return {}
    from modules import orgfilter
    live = await orgfilter.live_clause(lambda sql: pg.select_safe(sql, []), "AND", "")
    rows = await pg.select_safe(
        """
        SELECT id, UPPER(TRIM(name)) AS n, UPPER(TRIM(COALESCE("alternate_name",''))) AS a
        FROM wegov_orgs
        WHERE (UPPER(TRIM(name)) = ANY($1)
           OR UPPER(TRIM(COALESCE("alternate_name",''))) = ANY($1)){live}
        ORDER BY id
        """.replace("{live}", live),
        [[n.upper() for n in names]],
    ) or []
    by_upper = {}
    for r in rows:
        for k in (r.get("n"), r.get("a")):
            if k:
                by_upper.setdefault(k, r["id"])
    out = {}
    for n in names:
        hit = by_upper.get(n.upper())
        if hit is None:
            hit = org_id_for(n, logger)
        if hit is not None:
            out[n] = hit
    return out


def agency_strings_for_term(term, logger=None):
    """Stored `contracts.agency` strings a user's search TERM should also reach.

    This is the reverse direction, and it is what makes
    `search_contracts(agency="Technology and Innovation")` return the 1,381
    contracts filed under "DEPARTMENT OF INFORMATION TECHNOLOGY AND
    TELECOMMUNICATIONS" instead of zero.

    ⚠ TWO MATCHING RULES, and the split is deliberate. An acronym is matched
    EXACTLY against the `aka` list; only names of 4+ characters are matched as a
    substring. A substring match on a 3-letter token is not a measurement in this
    repo — `%UI%` matches BUILDING and `%ABA%` matches DATABASE — and "OTI" or
    "DCA" inside a longer word would drag in unrelated agencies.
    """
    _load(logger)
    t = ' '.join((term or '').split()).strip()
    if not t:
        return []
    tu = t.upper()
    out = []
    for r in _rows:
        akas = [a.strip().upper() for a in (r.get('aka') or '').split(';') if a.strip()]
        hit = tu in akas                                   # exact: acronyms
        if not hit and len(tu) >= 4:                       # substring: real names only
            hit = (tu in (r.get('org_name') or '').upper()
                   or tu in (r.get('agency') or '').upper())
        if hit:
            out.append(r['agency'])
    return out


# ---------------------------------------------------------------------------
# The OTHER shape: tables the normalizer has already mapped.
#
# ⭐ `nycjobs` and `payrolldata` need NO seed, and building one would have been
# the wrong fix. Both carry a `wegov-org-id` stamped at ingest, and measured
# 2026-09-02 it is complete and valid: 59/59 job agencies and 170/170 payroll
# agencies resolve to a LIVE org, 0 dangling. It even AGREES with the curated
# contracts map above — jobs "TECHNOLOGY & INNOVATION" -> 170010858, payroll
# "CONSUMER AFFAIRS" -> 170010866. `contracts` has no such column (it is an
# extractor table, not normalizer-processed), which is precisely why the seed
# above exists and this does not.
#
# ⚠⚠ THE GAP IS LARGER HERE THAN IN CONTRACTS, and in the same reassuring
# direction. Measured against each agency's own canonical org name:
#     nycjobs      36 of 59 agencies unreachable   2,075 of 2,923 postings (71%)
#     payrolldata 136 of 170 agencies unreachable  4,929,787 of 6,775,830 rows (73%)
# `DEPT OF ED PEDAGOGICAL` alone is 1,315,181 rows, and the Department of
# Education is split across FIVE payroll strings — so searching the canonical
# name missed nearly three million DOE rows.
#
# ⚠ IT ALSO UNIFIES, which is a real behaviour change and not a side effect:
# filtering by org id gathers those five DOE strings (and the CUNY community
# colleges) under one agency, so totals GROW. That is the intent — but a caller
# wanting one payroll sub-agency still gets it, because the raw ILIKE is kept.
_ORG_TERM_MAX = 12

_ORG_SQL = """
    SELECT id::text AS id FROM wegov_orgs
    WHERE retired_at IS NULL
      AND (upper(trim(coalesce(alternate_name, ''))) = upper(trim($1))
           OR (length(trim($1)) >= 4
               AND (name ILIKE $2 OR coalesce(display_name, '') ILIKE $2)))
    LIMIT 200
"""


async def org_ids_for_term(pg, term, logger=None):
    """Live org ids a search TERM names, for tables carrying `wegov-org-id`.

    ⚠ SAME TWO MATCHING RULES as agency_strings_for_term: an acronym matches
    EXACTLY against alternate_name, and only terms of 4+ characters match a name
    as a substring. A substring match on a short token is not a measurement here.

    ⚠⚠ CAPPED AT _ORG_TERM_MAX, AND THE CAP FAILS SAFE. A generic word is not an
    agency name: measured, "office" matches 117 live orgs and "department" 50,
    while real agency terms are small ("education" 10, "sanitation" 6). Above the
    cap this returns [] and the caller falls back to its raw ILIKE — i.e. exactly
    today's behaviour — so the cap can only ever reduce this feature's reach and
    can never broaden a search into nonsense or break one that already worked.
    """
    t = ' '.join((term or '').split())
    if not t:
        return []
    try:
        rows = await pg(_ORG_SQL, [t, f"%{t}%"])
    except Exception as exc:  # noqa: BLE001
        # Degrade to the raw ILIKE rather than raising: an org lookup failing must
        # cost the expansion, never the search. ERROR, not warning — silently
        # losing the expansion restores a 73% blind spot.
        if logger:
            logger.error("org id lookup failed for %r: %s", t, exc)
        return []
    ids = {r['id'] for r in (rows or []) if r.get('id')}

    # ⚠ THE SEED'S `aka` LIST FEEDS THIS ROUTE TOO, so a term that works on
    # contracts works on jobs and payroll. Measured: the register's
    # alternate_name for OTI is the LEGACY acronym "DOITT", so the exact-acronym
    # arm above resolves DOITT and NOT "OTI" -- the current one. Without this the
    # two mechanisms would disagree about the same agency, which is the shape of
    # defect this whole area exists to remove.
    ids |= {str(_by_agency[key(a)]) for a in agency_strings_for_term(term, logger)
            if key(a) in _by_agency}

    out = sorted(ids)
    return [] if len(out) > _ORG_TERM_MAX else out


# ---------------------------------------------------------------------------
# SEARCH: a reader's term -> the live orgs it names, and how.
#
# ⚠⚠ THE DEFECTS THIS EXISTS FOR (MCP `search_organizations`, measured on prod
# 2026-10-12). The tool ran its own `name ILIKE '%term%' OR alternate_name ILIKE
# '%term%'` over live rows, ordered by name:
#   "OTI"             -> Office of Prosecutor & Special Narcotics, and NOT OTI:
#                        "OTI" is a substring of "NarcOTIcs", and OTI's acronym
#                        on file is still the legacy DOITT;
#   "Gender Equality" -> "No organizations found": the record of that name was
#                        retired and merged into Commission on Gender Equity
#                        (170011004), and a live-only search cannot see it;
#   "Mayor"           -> America's Mayor Republican Club first.
# So the search now resolves the way every other org lookup does, through this
# module: the register's acronym EXACTLY, the curated `aka` list, a 3-character
# term only as a WHOLE WORD (never inside one), and a retired record's name
# answering with the LIVE record it was merged into — never the retired row.

_SEARCH_SQL = """
    SELECT id, name, display_name, alternate_name, type{retired}
    FROM wegov_orgs
    WHERE upper(trim(coalesce(alternate_name, ''))) = upper($1)
       OR upper(trim(name)) = upper($1)
       OR upper(trim(coalesce(display_name, ''))) = upper($1)
       OR name ~* $2 OR coalesce(display_name, '') ~* $2
       OR coalesce(alternate_name, '') ~* $2
       OR id = ANY($3::int[])
    ORDER BY id
    LIMIT 1000
"""

_MERGE_HOPS = 5


# Every apostrophe a name is spelled with. ⚠ The register holds "Mayor’s Office of
# Contract Services" with a CURLY one; a reader types a straight one, and the search
# answered nothing (found 2026-12-02). Each matches all of them.
APOSTROPHES = "'’‘ʼ`´"
_APOS_CLASS = "[" + APOSTROPHES + "]"


def fold_apostrophes(s):
    """`s` with every apostrophe spelled as a straight one, for comparing names."""
    return ''.join("'" if c in APOSTROPHES else c for c in (s or ''))


def _regex_escape(t):
    """Escape a literal for a Postgres ARE: every non-alphanumeric gets a
    backslash, which ARE reads as that character literally; an apostrophe
    matches any spelling of one."""
    return ''.join(c if c.isalnum() or c == ' ' else _APOS_CLASS if c in APOSTROPHES else '\\' + c
                   for c in t)


def term_pattern(term):
    """The name-match regex for a term. ⚠ A term under 4 characters matches only
    as a WHOLE WORD (bounded by a non-alphanumeric or the string's end), because
    a substring match on a short token is not a measurement: "OTI" is inside
    "NarcOTIcs". From 4 characters it is a substring, as everywhere in this
    module ("Gender Equ" still finds "Gender Equity")."""
    t = ' '.join((term or '').split())
    esc = _regex_escape(t)
    if len(t) >= 4:
        return esc
    return f"(^|[^[:alnum:]]){esc}([^[:alnum:]]|$)"


def _seed_hits(term, logger=None):
    """{org id: how the curated seed names it} — `aka` exactly; a 4+ character
    term also inside the register name or the published string the row maps."""
    _load(logger)
    t = fold_apostrophes(' '.join((term or '').split())).upper()
    out = {}
    if not t:
        return out
    for r in _rows:
        oid = int(r['wegov_org_id'])
        akas = [a.strip() for a in (r.get('aka') or '').split(';') if a.strip()]
        hit = next((a for a in akas if fold_apostrophes(a).upper() == t), None)
        if hit:
            out[oid] = (True, f"also known as {hit}")
        elif len(t) >= 4 and t in fold_apostrophes(r.get('agency') or '').upper() and oid not in out:
            same = t in fold_apostrophes(r.get('org_name') or '').upper()
            out[oid] = (False, None if same else f"also published as \"{r['agency']}\"")
    return out


_REGISTRY_NAMES_SQL = """
    SELECT org_id, alternate_or_former_names AS names
    FROM nyc_org_enrichment
    WHERE alternate_or_former_names ~* $1
"""


async def _registry_name_hits(pg, term, logger=None):
    """{org id: (exact, via)} for the former and other names NYC's organization
    registry (OTI t3jq-9nkf, `nyc_org_enrichment`) gives an org. ⚠ "Consumer
    Affairs" and "Art Commission" found nothing (2026-12-02): they are the former
    names of the Department of Consumer and Worker Protection and the Public Design
    Commission, and the register's own fields carry only the current names.
    The same matching rule as a name: a short term only as a whole word. A database
    without the table answers {} (the search still runs on the register)."""
    t = ' '.join((term or '').split())
    if not t:
        return {}
    pat = term_pattern(t)
    try:
        rows = await pg.select_safe(_REGISTRY_NAMES_SQL, [pat]) or []
    except Exception as exc:  # noqa: BLE001
        if logger:
            logger.warning("org search: the registry's former names are unavailable: %s", exc)
        return {}
    rx = re.compile(pat.replace('[^[:alnum:]]', r'[^0-9A-Za-z]'), re.I)
    tf = fold_apostrophes(t).upper()
    out = {}
    for r in rows:
        try:
            oid = int(r['org_id'])
        except (TypeError, ValueError, KeyError):
            continue
        for n in (r.get('names') or '').split(';'):
            n = n.strip()
            if not n or not rx.search(n):
                continue
            exact = fold_apostrophes(n).upper() == tf
            if oid not in out or (exact and not out[oid][0]):
                out[oid] = (exact, f"former or other name \"{n}\" (NYC's organization registry)")
    return out


def akas_for(org_id, logger=None):
    """The curated other names of one org (its `aka` lists), in seed order."""
    _load(logger)
    seen = []
    for r in _rows:
        if str(r.get('wegov_org_id')) == str(org_id):
            for a in (r.get('aka') or '').split(';'):
                a = a.strip()
                if a and a.upper() not in {s.upper() for s in seen}:
                    seen.append(a)
    return seen


async def search_orgs(pg, term, logger=None):
    """Every LIVE org a reader's term names, ranked: [dict] with `id`, `name`,
    `display_name`, `alternate_name`, `type`, `group` and `rank` (orgfilter's
    type group), `exact` and `via` (how the term reached it, or None).

    Ranked exact matches first (an acronym, an `aka`, a full name, a retired
    record's full name), then City government before other government before
    everything else (orgfilter.type_group), then names that START with the
    term, then the shorter name.

    Returns `(rows, retired_unresolved)`.

    ⚠ A RETIRED row is never returned as a result (CLAUDE.md: retired orgs are
    additive, every query serving orgs filters them). Its match is carried to
    the live record it was merged into, and `via` names the retired record; a
    retired row with no live successor comes back in `retired_unresolved`, so
    the caller can say so rather than answer "not found".
    """
    from modules import orgname
    try:
        from modules import orgfilter
    except ImportError:
        import orgfilter
    t = ' '.join((term or '').split())
    if not t:
        return [], []
    has_retired = bool(await orgfilter.live_clause(lambda sql: pg.select_safe(sql, []), "AND", ""))
    retired_cols = (", retired_at, merged_into" if has_retired else
                    ", NULL::timestamptz AS retired_at, NULL::int AS merged_into")
    seed = _seed_hits(t, logger)
    for oid, hit in (await _registry_name_hits(pg, t, logger)).items():
        if oid not in seed or (hit[0] and not seed[oid][0]):
            seed[oid] = hit
    try:
        rows_ = await pg.select_safe(_SEARCH_SQL.format(retired=retired_cols),
                                     [t, term_pattern(t), sorted(seed)]) or []
    except Exception as exc:  # noqa: BLE001
        # ⚠ Raise, do not return []: an empty list reads as "no such organization",
        # which is the very answer this function exists to stop giving wrongly.
        if logger:
            logger.error("org search failed for %r: %s", t, exc)
        raise
    tu = fold_apostrophes(t).upper()

    def _exact(r):
        return tu in {fold_apostrophes(r.get(k) or '').strip().upper()
                      for k in ('alternate_name', 'name', 'display_name')}

    found = {}       # id -> (exact, via)
    retired = []
    for r in rows_:
        oid = r['id']
        if r.get('retired_at'):
            retired.append(r)
            continue
        exact = _exact(r) or seed.get(oid, (False, None))[0]
        via = seed.get(oid, (False, None))[1]
        if (r.get('alternate_name') or '').strip().upper() == tu:
            via = None                      # its own acronym needs no explaining
        found[oid] = (exact, via)

    # A retired record's name answers with the record it was merged into.
    unresolved = []
    if retired:
        succ = {}
        for r in retired:
            nxt, hops = r.get('merged_into'), 0
            while nxt and hops < _MERGE_HOPS:
                got = await pg.select_safe(
                    f"SELECT id, merged_into{', retired_at' if has_retired else ''} "
                    "FROM wegov_orgs WHERE id = $1", [nxt]) or []
                if not got:
                    nxt = None
                    break
                if not got[0].get('retired_at'):
                    break
                nxt, hops = got[0].get('merged_into'), hops + 1
            if nxt and hops < _MERGE_HOPS:
                succ[r['id']] = (nxt, r)
            else:
                unresolved.append({"id": r['id'], "name": r.get('name')})
        for _rid, (sid, r) in succ.items():
            exact = _exact(r)
            via = f"former record \"{r.get('name')}\" (ID {r['id']}) was merged into this one"
            prev = found.get(sid)
            if prev is None or (exact and not prev[0]):
                found[sid] = (exact or (prev[0] if prev else False), via)
        missing = [sid for sid in found if sid not in {r['id'] for r in rows_}]
        if missing:
            rows_ = list(rows_) + (await pg.select_safe(
                "SELECT id, name, display_name, alternate_name, type FROM wegov_orgs "
                "WHERE id = ANY($1::int[])", [sorted(missing)]) or [])

    out = []
    for r in rows_:
        if r['id'] not in found or r.get('retired_at'):
            continue
        exact, via = found.pop(r['id'])
        rank, group = orgfilter.type_group(r.get('type'))
        label = orgname.shown(r)
        prefix = any(fold_apostrophes(r.get(k) or '').strip().upper().startswith(tu) for k in ('name', 'display_name'))
        out.append({"id": r['id'], "name": r.get('name'), "display_name": r.get('display_name'),
                    "label": label, "alternate_name": r.get('alternate_name'), "type": r.get('type'),
                    "rank": rank, "group": group, "exact": bool(exact), "via": via,
                    "_key": (not exact, rank, not prefix, len(label), r['id'])})
    out.sort(key=lambda d: d["_key"])
    for d in out:
        del d["_key"]
    return out, unresolved


# ---------------------------------------------------------------------------
# GROUPING: one organisation is one row.
#
# ⚠⚠ THE DEFECT THIS EXISTS FOR. Every agency chart in the procurement section
# groups on the PUBLISHED STRING and then links by the RESOLVED ORG — two
# identities, and the City publishes more strings than it has agencies. Measured
# 2026-09-16 over all 46 distinct `contracts.agency` values, exactly two
# organisations are carried by two strings each:
#
#     DCAS   "DCASDIVISION OF MUNICIPAL SUPPLY SERVICE"        1,111  $8,734.1M
#            "DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES"  1,322  $1,585.1M
#     MOCJ   "OFFICE OF CRIMINAL JUSTICE (128)"                  218  $1,986.4M
#            "OFFICE OF CRIMINAL JUSTICE (002)"                  531  $1,702.5M
#
# So `/procurement/agencies` listed DCAS twice, both rows linking to the SAME
# org profile and neither showing its total; and the Digital Services Overview's
# "Value by agency" pie took its top 8 BEFORE merging, which published DCAS at
# $190.7M (rank 8) with a further $109.9M of the same organisation folded into
# the grey "3 others" — a 36.6% understatement of the seventh-largest agency.
#
# ⭐ MERGING ADDS NO CLAIM. Both strings already resolve to one org id through
# the curated seed, and every one of these surfaces already links them to one
# profile — so the merge asserts exactly what the page asserts. NOT merging is
# what publishes a contradiction: two rows saying "two agencies" above two
# identical hyperlinks saying "one". The seed says so in its own words for the
# pair it curated: *"The AGENCY named is the same in both, which is the grain
# this map resolves."*
# ⭐ And this module's payroll half already settled the same question the other
# way round — "it ALSO UNIFIES, which is a real behaviour change and not a side
# effect ... totals GROW. That is the intent."
#
# ⚠ UNRESOLVED ROWS NEVER MERGE WITH EACH OTHER. A missing org id means "we do
# not know which organisation this is", which is not evidence that two such
# strings are the same one — the same discipline as `resolve_many` leaving an
# ambiguous name unlinked rather than pointing it at an arbitrary entity.
# ⚠ AND THE CAP MUST COME AFTER. A `LIMIT 8` in SQL cuts the split rows, so the
# merge can no longer see the tail it needs — which is how $109.9M ended up
# inside "3 others". Count before you cap, this repo's oldest display rule.


async def org_names(pg, org_ids, logger=None):
    """{org id: the name that org's OWN PAGE titles itself with}.

    ⚠ `coalesce(display_name, name)`, because that is `Organizations::dispName()`
    — so a merged row's label is byte-identical to the title a reader lands on.
    The capital section paid for this rule once already: a link whose label does
    not match its destination reads as a link to somewhere else.
    """
    ids = sorted({int(i) for i in (org_ids or []) if i is not None})
    if not ids:
        return {}
    from modules import orgname
    rows_ = await pg.select_safe(
        f"SELECT id, {orgname.sql()} AS n "
        "FROM wegov_orgs WHERE id = ANY($1)", [ids]) or []
    return {r["id"]: r["n"] for r in rows_ if r.get("n")}


async def group_by_org(pg, rows_in, name_key, sum_keys, logger=None,
                       label_key=None, set_keys=()):
    """Merge agency rows that name ONE organisation. Returns NEW dicts.

    Each returned row carries `org_id` (may be None) and `spellings`, the list of
    published strings it covers — served so a consumer can disclose a merge and
    so a guard can see one happened.

    ⚠⚠ `set_keys` EXISTS BECAUSE A COUNT OF DISTINCT THINGS CANNOT BE ADDED. The
    data lens carries a per-agency count of product FAMILIES; summing two groups'
    counts double-counts every family both agencies buy. Pass the still-unreduced
    sets here, union them, and let the caller take the length afterwards.

    ⚠ THE LABEL RULE IS CONDITIONAL, and deliberately so. A group of ONE keeps
    the publisher's own string, so 44 of the 46 agencies read exactly as they
    always have and this section keeps PASSPort's vocabulary. Only a MERGED group
    is relabelled, with the organisation's registered name — because labelling a
    merged row with one of its parts would read as if the other part had been
    left out, which is the opposite of what happened.

    ⚠ SO A MERGED LABEL IS TITLE CASE among UPPERCASE ones, and that is left
    visible on purpose. PASSPort publishes its agency names in caps and the
    register does not; the case difference is the one honest marker that this row
    is ours rather than the publisher's, and shouting it to match would claim a
    published spelling that does not exist. `/procurement/agencies` names the
    covered spellings underneath; the chart legends rely on the label matching
    the org page's own title, which is the rule that matters more there.

    ⚠ ORDER IS THE CALLER'S. Rows come back in the input order of whichever row
    gave the group its size, because a merge can only move a row up and every
    caller sorts differently (`/oce/agencies` by name, count or amount).
    """
    rows_in = list(rows_in or [])
    if not rows_in:
        return []
    lk = label_key or (sum_keys[0] if sum_keys else None)
    omap = await resolve_many(pg, [r.get(name_key) for r in rows_in], logger)

    groups, order = {}, []
    for i, r in enumerate(rows_in):
        nm = (r.get(name_key) or "").strip()
        oid = omap.get(nm)
        # ⚠ An unresolved row is its OWN group, keyed on its position, so two
        # unknown strings can never be folded together.
        gk = ("org", oid) if oid is not None else ("row", i)
        g = groups.get(gk)
        if g is None:
            g = groups[gk] = {"rows": [], "org_id": oid, "pos": i, "best": None}
            order.append(gk)
        g["rows"].append(r)

    merged_ids = [g["org_id"] for g in groups.values()
                  if g["org_id"] is not None and len(g["rows"]) > 1]
    names = await org_names(pg, merged_ids, logger) if merged_ids else {}

    out = []
    for gk in order:
        g = groups[gk]
        members = g["rows"]
        best = max(members, key=lambda r: _num(r.get(lk))) if lk else members[0]
        row = dict(best)
        for k in (sum_keys or []):
            row[k] = sum(_num(r.get(k)) for r in members)
        for k in (set_keys or ()):
            u = set()
            for r in members:
                u |= set(r.get(k) or ())
            row[k] = u
        row["org_id"] = g["org_id"]
        row["spellings"] = [(r.get(name_key) or "").strip() for r in members]
        if len(members) > 1:
            row[name_key] = names.get(g["org_id"]) or best.get(name_key)
        out.append((g["pos"], row))
    out.sort(key=lambda t: t[0])
    return [r for _, r in out]


async def identities(pg, agency_names, logger=None):
    """{published string: {group, org_id, label, spellings}} — the agency IDENTITY of
    each string, for callers that group rows themselves (2026-10-20, audit C6/C12/P11).

    ⚠⚠ WHY A SECOND ENTRY POINT BESIDE `group_by_org`. That function merges rows
    already summed per spelling, which is right for sums and wrong for anything
    DISTINCT: a per-agency count of vendors or products cannot be added across two
    spellings. A caller that groups raw rows (licenses `_agg`, a dropdown, a
    "N agencies" count) keys on `group` instead, before it aggregates.

    `group` is "org:<id>" for a resolved string, else "name:<the string>" — an
    unresolved string is its OWN identity, so two unknown strings never fold
    together (same rule as `group_by_org`). `label` follows `group_by_org`'s rule:
    a group of one keeps the publisher's string; a merged group takes the org's
    registered name (`org_names`), so its label matches the page it links to.
    """
    names = sorted({(n or "").strip() for n in (agency_names or []) if (n or "").strip()})
    if not names:
        return {}
    omap = await resolve_many(pg, names, logger)
    by_org = {}
    for n in names:
        oid = omap.get(n)
        if oid is not None:
            by_org.setdefault(oid, []).append(n)
    merged = [o for o, sp in by_org.items() if len(sp) > 1]
    labels = await org_names(pg, merged, logger) if merged else {}
    out = {}
    for n in names:
        oid = omap.get(n)
        if oid is None:
            out[n] = {"group": "name:" + n, "org_id": None, "label": n, "spellings": [n]}
            continue
        sp = by_org[oid]
        label = (labels.get(oid) or sp[0]) if len(sp) > 1 else n
        out[n] = {"group": f"org:{oid}", "org_id": oid, "label": label, "spellings": list(sp)}
    return out


def identity_count(idents, agency_names) -> int:
    """How many AGENCIES (identities, not spellings) a list of published strings names."""
    groups = set()
    for n in agency_names or []:
        n = (n or "").strip()
        if n:
            groups.add((idents.get(n) or {}).get("group") or "name:" + n)
    return len(groups)


def options(idents):
    """One dropdown option per agency: [{value, label, org_id, spellings}], by label.
    `value` is the label; `spellings_for` turns it (or any spelling) back into the
    published strings a filter must match."""
    seen, out = set(), []
    for i in idents.values():
        if i["group"] in seen:
            continue
        seen.add(i["group"])
        out.append({"value": i["label"], "label": i["label"], "org_id": i["org_id"],
                    "spellings": list(i["spellings"])})
    return sorted(out, key=lambda o: o["label"].upper())


def spellings_for(idents, value):
    """Every published string of the agency `value` names — `value` being a label or
    any one spelling — so filtering on one spelling returns the whole organisation
    (the Contracts filter returned 340 of DCAS's 399 contracts, audit C12). A value
    naming no known agency filters on itself, exactly as before."""
    v = (value or "").strip()
    if not v:
        return set()
    out = set()
    for n, i in idents.items():
        if n == v or i["label"] == v:
            out.update(i["spellings"])
    return out or {v}


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0
