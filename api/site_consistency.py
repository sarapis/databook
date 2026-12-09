"""Does the site agree with itself? A weekly, read-only check against prod.

WHY THIS EXISTS (audit of 2026-10-20, ~57 defects on the Digital Services site)
--------------------------------------------------------------------------------
Every page matched its OWN payload. The defects were disagreements BETWEEN places:
the Home list ranked on committed value while the Products table ranked on FY paid;
an agency pie blended registered amounts into committed money; the masters list
read a snapshot the job had superseded; one agency appeared twice under two
spellings; a banned word sat in a PHP string. Tests pin code; this measures the
OUTCOME on the live site, so a class of defect that slips past a code guard still
turns a check red within a week.

Run (in its own container, like every batch job; it writes nothing):
    docker compose run --rm --no-deps -T api python site_consistency.py </dev/null
Weekly by scripts/site-consistency.sh (healthchecks: HC_URL_SITE_CONSISTENCY).

Exit 0: every check passed. Exit 1: a check failed. Exit 2: a check could not run.
⚠ A check that cannot run FAILS LOUDLY (exit 2): a monitor that silently skips is
indistinguishable from one that passed (CLAUDE.md, "Measure the outcome").

Adding a check: when a page repeats a figure another page owns (a band, a strip, a
"top N", a count beside money), add a `@check` that compares the two. Keep each
check to ONE comparison, with the evidence in its message.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))

API = os.environ.get("CONSISTENCY_API", "http://api:8000")
SITE = os.environ.get("CONSISTENCY_SITE", "http://nginx")
HOST = os.environ.get("CONSISTENCY_HOST", "databook.nyc")
UA = "databook-site-consistency/1 (+https://databook.nyc; weekly self-check)"
DS = "/sites/digital-services"

CHECKS = []


class Skip(Exception):
    """The check could not run. Counted as a failure to run (exit 2), never a pass."""


def check(fn):
    CHECKS.append(fn)
    return fn


_cache: dict = {}


def api(path):
    if path not in _cache:
        req = urllib.request.Request(API + path, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as r:
            _cache[path] = json.load(r)
    return _cache[path]


def page(path):
    """A rendered page, fetched past Cloudflare with a same-site Referer (the
    Digital Services pages bounce query strings without one) and spaced out, as
    the section shares one rate cap."""
    if path not in _cache:
        time.sleep(1.5)
        req = urllib.request.Request(SITE + path, headers={
            "Host": HOST, "User-Agent": UA, "Referer": f"https://{HOST}/"})
        with urllib.request.urlopen(req, timeout=120) as r:
            if r.status != 200:
                raise Skip(f"{path} answered {r.status}")
            _cache[path] = r.read().decode("utf-8", "replace")
    return _cache[path]


def text(h):
    h = re.sub(r"<(script|style)\b.*?</\1>", " ", h, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def db_rows(sql):
    import psycopg
    import dbcreds
    kw = dbcreds.settings({})
    kw["dbname"] = kw.pop("database")          # psycopg's name for it
    with psycopg.connect(**kw) as c:
        c.execute("SET default_transaction_read_only = on")
        with c.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()


def money_m(s):
    """'$395.0M' / '$1.2B' / '$974K' -> millions."""
    m = re.match(r"\$([\d.,]+)\s*([KMB])", s.strip())
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"K": 1e-3, "M": 1, "B": 1e3}[m.group(2)]


# ── rankings: a list and the table it previews rank by the same number ─────────

@check
def home_families_lead_with_the_products_tables_first_row():
    """Home's "Largest publishers" and the Products table open on the same
    family (both rank by FY paid once it is loaded; F1)."""
    lic = api("/oce/licenses")
    money = lic.get("summary", {}).get("money", {})
    fams = lic.get("families") or []
    if not fams:
        raise Skip("no families in /oce/licenses")
    if money.get("paid_last_fy") is not None:
        top = max(fams, key=lambda f: (f.get("paid_last_fy") or 0, f.get("value") or 0))["key"]
    else:
        top = fams[0]["key"]
    home = page(DS)
    i = home.find("Largest publishers")
    if i < 0:
        raise Skip("Home has no Largest publishers band")
    m = re.search(r'class="ds-rank-name">([^<]+)<', home[i:])
    shown = html.unescape(m.group(1)).strip() if m else None
    assert shown == top, f"Home's list opens on {shown!r}; the Products table's first row is {top!r}"


@check
def data_concentration_ranks_by_what_its_table_ranks_by():
    """The Data page's "largest product" share is measured on FY paid when the
    payload carries it (P1, the #844 class)."""
    c = api("/oce/licenses/data").get("content") or {}
    rows = c.get("rows") or []
    paid = (c.get("money") or {}).get("paid_last_fy")
    if not rows or paid is None:
        raise Skip("Data payload has no rows or FY paid")
    top1 = max((r.get("paid_last_fy") or 0) for r in rows)
    want = round(100 * top1 / paid, 1) if paid else 0.0
    # What the READER sees: the page's own sentence, measured against the rows.
    m = re.search(r"the largest alone is\s*([\d.]+)\s*%", text(page(f"{DS}/data")))
    if not m:
        raise Skip("the Data page states no 'largest alone' share")
    assert abs(float(m.group(1)) - want) <= 0.15, \
        f"the Data page says the largest product is {m.group(1)}%; by FY paid it is {want}%"


# ── money: committed never carries registered amounts ─────────────────────────

@check
def the_agency_pie_is_committed_money():
    """No agency's slice exceeds the committed total, and the slices never add to
    more than it (H1: OTI $12.71B against $9.24B committed citywide)."""
    a = api("/oce/digital-reform/all")
    committed = (a.get("stats") or {}).get("committed_total")
    vals = ((a.get("charts") or {}).get("agencies") or {}).get("values") or []
    if committed is None or not vals:
        raise Skip("no committed_total or agency slices")
    assert sum(vals) <= committed * 1.001, \
        f"agency slices add to ${sum(vals)/1e6:,.1f}M, more than committed ${committed/1e6:,.1f}M"


# ── schools: one set of projects for the count and the money ────────────────────

@check
def the_home_schools_card_counts_the_schools_pages_projects():
    """The home page's Schools card and /schools count the SAME projects: the SCA
    schedules file, with "under construction now" as its stated subset (both read
    modules/schoolfigures.projects_sql; the home card through the cached globstats).
    Until 2026-10-23 both showed 965 under construction beside the schedules' money."""
    home = api("/pipeline/globstats")
    rows = (api("/get/schools/sdstats/all") or {}).get("rows") or []
    if not rows or home.get("prj_no") is None:
        raise Skip("no school project figures served")
    t = rows[0]
    for k in ("prj_no", "prj_active_no"):
        assert home.get(k) == t.get(k), f"home {k} {home.get(k)} vs /schools {t.get(k)}"
    active, total = t.get("prj_active_no") or 0, t.get("prj_no") or 0
    assert active <= total or total == 0, \
        f"{active} under construction is not a subset of {total} projects"


@check
def the_capital_planning_map_counts_the_schools_pages_projects():
    """The Capital Planning map (/map/capital-planning, modules/scamap) and /schools count the SAME SCA
    projects: the map's total over every building (placed or not) is the schedules' project count, and its
    "under construction now" is SCA's own list, the /schools tiles' prj_active_no (2026-11-18)."""
    rows = (api("/get/schools/sdstats/all") or {}).get("rows") or []
    b = api("/get/map/sca/buildings") or {}
    a = api("/get/map/sca/active") or {}
    if not rows or not b.get("available") or not a.get("available"):
        raise Skip("no school project figures or map payloads served")
    t = rows[0]
    assert b["counts"]["projects"] == t.get("prj_no"), \
        f"map {b['counts']['projects']} projects vs /schools {t.get('prj_no')}"
    assert a["counts"]["projects"] == t.get("prj_active_no"), \
        f"map {a['counts']['projects']} under construction vs /schools {t.get('prj_active_no')}"
    placed = b["counts"]["projects_placed"] + sum(u["projects"] for u in b.get("unplaced") or [])
    assert placed == b["counts"]["projects"], f"placed + unplaced {placed} vs {b['counts']['projects']}: a building fell off"


# ── identity: one organisation is one row ────────────────────────────────────

class _ReadOnlyPg:
    """The `pg` that `agencyalias.resolve_many` takes, over this script's read-only
    connection (asyncpg's `$n` placeholders become psycopg's named `%(pn)s`).

    ⚠ NAMED, not `%s`: asyncpg lets a query reuse `$1` (resolve_many matches ANY($1)
    against two columns), and positional `%s` would then need the value twice, so
    psycopg refused the query ("2 placeholders but 1 parameters") on every run."""

    async def select_safe(self, sql, params=None):
        named = {f"p{i + 1}": v for i, v in enumerate(params or [])}
        return db_dicts(re.sub(r"\$(\d+)", r"%(p\1)s", sql), named or None)


def _dup_orgs(labels):
    """Labels that name one organisation, resolved by the WHOLE two-tier rule the
    pages merge by (`resolve_many`: register exact match, then the alias seed).
    The seed alone misses a canonical spelling ("OFFICE OF TECHNOLOGY AND
    INNOVATION") and a merged row's register-cased label, so DoITT/OTI passed."""
    import asyncio
    import agencyalias
    labels = [lab for lab in labels if (lab or "").strip()]
    if not labels:
        return []
    omap = asyncio.run(agencyalias.resolve_many(_ReadOnlyPg(), labels))
    if not omap:
        raise Skip(f"none of {len(labels)} agency labels resolved to an organisation")
    seen, dups = {}, []
    for lab in labels:
        oid = omap.get(lab.strip())
        if oid is None:
            continue
        if oid in seen:
            dups.append(f"{seen[oid]!r} and {lab!r} (org {oid})")
        seen[oid] = lab
    return dups


@check
def each_agency_list_names_an_organisation_once():
    """Every agency list the section serves shows one row per organisation (C6, M5,
    M10, P11: DoITT, DCAS, OEM and OCJ each appeared twice)."""
    lists = {
        "contracts agency pie": ((api("/oce/digital-reform/all").get("charts") or {}).get("agencies") or {}).get("labels") or [],
        "licences by agency": [r.get("key") for r in (api("/oce/licenses").get("by_agency") or [])],
        "data by agency": [r.get("key") or r.get("label") for r in
                           ((api("/oce/licenses/data").get("content") or {}).get("by_agency") or [])],
    }
    if not any(lists.values()):
        raise Skip("no agency lists served")
    bad = {k: _dup_orgs(v) for k, v in lists.items()}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, "; ".join(f"{k}: {', '.join(v[:4])}" for k, v in bad.items())


# ── sources: a superseded source is not read ─────────────────────────────────

@check
def the_masters_list_counts_what_checkbook_reports():
    """The masters list reports Checkbook's figure for (nearly) every master Checkbook
    has one for (M1: 986 shown against 1,155 found)."""
    m = api("/oce/digital-reform/masters")
    tracked = (m.get("checkbook") or m.get("drawdown") or {}).get("tracked")
    # ⚠ Over the masters THE LIST holds: the owner's technology rulings (group H) take
    # masters out of scope, and their Checkbook figures are not the list's to report.
    listed = {re.sub(r"[^A-Z0-9]", "", (r.get("contract_id") or "").upper()) for r in (m.get("rows") or [])}
    listed.discard("")
    found_ids = {r[0] for r in db_rows("SELECT master_id FROM checkbook_master_spent WHERE found")}
    found = len(listed & found_ids)
    if tracked is None or not listed or not found_ids:
        raise Skip("no drawdown.tracked, no listed masters, or no checkbook_master_spent rows")
    assert tracked >= 0.98 * found, \
        f"the list tracks {tracked} masters; Checkbook has a figure for {found} of the {len(listed)} it lists"


# ── scope: "only registered contracts are counted" is true, and the rest are stated ──

# A licence contract whose every record is still in approval: the same dedupe as
# routers/licenses._CONTRACTS, then the chosen row's PASSPort status.
_LICENCE_IN_APPROVAL_SQL = """
    WITH c AS (SELECT DISTINCT ON (contract_id) contract_id, status FROM contracts
               WHERE contract_id IS NOT NULL
               ORDER BY contract_id, coalesce(current_amount,0) DESC, coalesce(award_amount,0) DESC)
    SELECT count(*) FROM digital_contract_enrichment e JOIN c ON c.contract_id = e.contract_id
    WHERE e.is_license AND c.status IS DISTINCT FROM 'Registered'"""


@check
def the_products_page_counts_registered_licences_and_states_the_rest():
    """Products says "Only registered contracts are counted": the in-approval licence
    contracts it leaves out are the ones PASSPort holds, and its tile says how many
    (follow-up to M3: 51 were counted on 2026-10-20)."""
    s = api("/oce/licenses").get("summary") or {}
    ia = (s.get("in_approval") or {}).get("contracts")
    if ia is None:
        raise Skip("/oce/licenses serves no summary.in_approval")
    held = db_rows(_LICENCE_IN_APPROVAL_SQL)[0][0]
    assert ia == held, f"/oce/licenses leaves out {ia} in-approval licence contracts; PASSPort holds {held}"
    if ia:
        t = text(page(f"{DS}/products"))
        assert f"{ia:,} in approval, not counted" in t, f"the Products tile does not state the {ia:,} left out"


@check
def the_storys_licence_count_is_the_products_count():
    """The Story's "across N contracts" is the Products tile's licence contracts less its
    master agreements (both read /oce/licenses; the Story caches its own copy for 24h)."""
    s = api("/oce/licenses").get("summary") or {}
    masters = (s.get("money") or {}).get("masters")
    if s.get("contracts") is None or masters is None:
        raise Skip("/oce/licenses serves no contracts or money.masters")
    want = int(s["contracts"]) - int(masters)
    m = re.search(r"Software licenses alone come to \$[\d.,]+\s*[KMB] across ([\d,]+) contracts",
                  text(page(f"{DS}/story")))
    if not m:
        raise Skip("the Story has no licences sentence")
    shown = int(m.group(1).replace(",", ""))
    assert shown == want, f"the Story says {shown:,} licence contracts; Products has {want:,} (less masters)"


def db_dicts(sql, params=None):
    import psycopg
    from psycopg.rows import dict_row
    import dbcreds
    kw = dbcreds.settings({})
    kw["dbname"] = kw.pop("database")
    with psycopg.connect(**kw) as c:
        c.execute("SET default_transaction_read_only = on")
        with c.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()


@check
def every_owner_ruling_is_applied_to_the_technology_scope():
    """The technology scope the Masters, Products and Overview pages share agrees with the
    owner's rulings (modules/techrules): no row a ruling decides is still counted as
    technology (Group H, 2026-10-20: a ruling applied row by row left its siblings in)."""
    import techrules
    import apply_tech_rules as atr      # its SQL, so the check reads what the job reads
    has = db_rows("SELECT count(*) FROM information_schema.columns "
                  "WHERE table_name = 'checkbook_master_enrichment' AND column_name = 'curated'")[0][0]
    cur = "coalesce(ce.curated, false)" if has else "false"
    rows = db_dicts(atr.PASSPORT_ROWS.format(only="")) \
        + db_dicts(atr.CHECKBOOK_ROWS.format(only="", curated=cur))
    if not rows:
        raise Skip("no technology rows")
    left = [r for r in rows if not r.get("curated") and techrules.evaluate(r)["outcome"] == "decided"]
    worth = sum(float(r.get("value") or 0) for r in left) / 1e6
    assert not left, (f"{len(left)} technology rows (${worth:,.1f}M) fall under an owner ruling and are still "
                      f"counted, e.g. {[r['contract_id'] for r in left[:5]]}: run apply_tech_rules.py --apply")


@check
def batch_figures_are_fresh():
    """The tables the pages read were rebuilt recently (each source's own date,
    never ingestion_log's 'success')."""
    limits = [
        ("master_paid_total", "SELECT max(computed_at) FROM master_paid_total", 40),
        ("checkbook_master_spent", "SELECT max(checked_at) FROM checkbook_master_spent", 40),
    ]
    now = dt.datetime.now(dt.timezone.utc)
    stale = []
    for name, sql, days in limits:
        ts = db_rows(sql)[0][0]
        if ts is None:
            stale.append(f"{name}: empty")
        elif (now - ts).days > days:
            stale.append(f"{name}: {(now - ts).days} days old (limit {days})")
    # The lake master_paid_total was computed against. It is rebuilt MONTHLY (cron, the 15th:
    # master-orders-refresh.sh), so its lake can be ~a month plus the lake's own lag old on the
    # day before the next run: 14 failed every month from ~the 26th (2026-11-30: as of 11-12).
    # The lake itself is watched daily by lake-staleness.sh.
    lake = db_rows("SELECT max(lake_as_of) FROM master_paid_total")[0][0]
    if lake:
        age = (now.date() - dt.date.fromisoformat(str(lake)[:10])).days
        if age > 40:
            stale.append(f"spending lake as of {lake}: {age} days old (limit 40)")
    assert not stale, "; ".join(stale)


# ── product families: one family per name, and no URL that used to work 404s ──

@check
def no_two_families_differ_only_by_spacing_or_punctuation():
    """Every family name has its own folded key (familyslug.fold_key): `Elastic
    Search` and `Elasticsearch` were two families until Group H P-a."""
    import familyslug
    names = [r[0] for r in db_rows("SELECT DISTINCT family FROM license_family")]
    if not names:
        raise Skip("license_family is empty")
    seen: dict = {}
    for n in names:
        seen.setdefault(familyslug.fold_key(n), []).append(n)
    dup = [v for v in seen.values() if len(v) > 1]
    assert not dup, f"{len(dup)} family names differ only by spacing/punctuation: {dup[:6]}"


@check
def every_retired_family_slug_redirects_to_a_live_family():
    """Each slug in license_family_alias answers `moved_to` a family the Products
    payload lists, so an absorbed family's page 301s instead of 404ing."""
    aliases = db_rows("SELECT old_slug, new_slug FROM license_family_alias")
    live = {f.get("slug") for f in (api("/oce/licenses").get("families") or []) if f.get("slug")}
    if not live:
        raise Skip("no family slugs in /oce/licenses")
    bad, dead = [], 0
    for old, new in aliases:
        if old in live:
            bad.append(f"{old} is live and also an alias")
            continue
        if new not in live:
            # The publisher it folded into holds no licence contract in scope (a
            # technology ruling took them out): neither URL has anything to show, and
            # "no such family" is the honest answer for both. Counted, not failed.
            dead += 1
            continue
        got = api(f"/oce/licenses/family/{old}")
        if got.get("moved_to") != new:
            bad.append(f"{old}: moved_to={got.get('moved_to')!r}, expected live {new!r}")
    assert not bad, (f"{len(bad)} of {len(aliases) - dead} retired slugs with a live target do not "
                     f"redirect ({dead} fold into a publisher with no contract in scope): {bad[:6]}")


@check
def no_publisher_is_a_reseller():
    """A family is the company that MAKES the product (Group H P-b), never a reseller
    (modules/publishers.RESELLERS: Dell Marketing, CDW, SHI, Carahsoft…). A line the
    rule could not decide (the classifier named a reseller, e.g. "Carahsoft") stands
    alone in the review list and is checked by the next check, not this one."""
    import publishers
    names = [r[0] for r in db_rows(
        "SELECT DISTINCT family FROM license_family WHERE NOT is_generic "
        "AND publisher_basis NOT IN ('review', 'unresolved')")]
    if not names:
        raise Skip("license_family is empty")
    bad = [n for n in names if publishers.is_reseller(n)]
    assert not bad, f"{len(bad)} reseller(s) shown as a publisher: {bad[:6]}"


@check
def every_undecided_line_stands_alone_and_is_queued():
    """A line the publisher rule could not decide is its own publisher (never merged on
    a guess), and every such line is in classification_review_candidate."""
    queued = {r[0] for r in db_rows(
        "SELECT item_key FROM classification_review_candidate WHERE kind = 'publisher'")}
    undecided = {r[0]: r[1] for r in db_rows(
        "SELECT DISTINCT product_line, family FROM license_family "
        "WHERE publisher_basis IN ('review', 'unresolved')")}
    merged = sorted(ln for ln, fam in undecided.items() if fam != ln)
    missing = sorted(set(undecided) - queued)
    assert not merged, f"{len(merged)} undecided line(s) merged into another publisher: {merged[:6]}"
    assert not missing, f"{len(missing)} undecided line(s) not in the review list: {missing[:6]}"


@check
def the_publisher_count_is_the_same_on_products_and_in_the_payload():
    """The Products tile's "Publishers" figure is the payload's family count, and the
    Products table lists that many rows' worth of publishers."""
    lic = api("/oce/licenses")
    n = (lic.get("summary") or {}).get("families")
    if n is None:
        raise Skip("/oce/licenses serves no summary.families")
    m = re.search(r"Publishers ([\d,]+) Across", text(page(f"{DS}/products")))
    if not m:
        raise Skip("the Products page has no Publishers tile")
    shown = int(m.group(1).replace(",", ""))
    assert shown == n, f"the Products tile says {shown:,} publishers; /oce/licenses has {n:,}"


# ── assessments sit at their unit (owner ruling 5, modules/assessmentunit) ─────

def _assessment_rows(where="TRUE"):
    import assessmentunit as au
    return db_rows(f"SELECT family, product_line, unit_kind, candidate, publisher, unit_state, n_lines "
                   f"FROM ({au.resolved_sql('license_replacement_candidate', where)}) x")


@check
def no_assessment_sits_on_a_publisher_with_several_lines():
    """A reviewed open-source assessment filed on a PUBLISHER whose publisher now has more
    than one product line renders nowhere (not on the publisher page's tables, not in its
    payload) and is in the assessment-rehome queue, so a reviewer chooses its line."""
    import assessmentunit as au
    rows = _assessment_rows("a.tier = 'curated'")
    if not rows:
        raise Skip("license_replacement_candidate has no reviewed row")
    lost = [r for r in rows if r[5] in (au.REHOME, au.ORPHAN)]
    queued = {r[0] for r in db_rows(
        f"SELECT item_key FROM classification_review_candidate WHERE kind = '{au.REHOME_KIND}'")}
    missing = [au.rehome_key("oss", r[0], r[3] or "") for r in lost
               if au.rehome_key("oss", r[0], r[3] or "") not in queued]
    bad = [r for r in rows if r[5] == au.PUBLISHER and r[6] > 1]
    assert not bad, f"{len(bad)} assessment(s) render on a publisher with several lines: {bad[:4]}"
    # The AI-coding assessment is filed the same way (step 5): none on such a publisher either.
    if db_rows(f"SELECT to_regclass('public.{au.AI_TABLE}') IS NOT NULL")[0][0]:
        ai_bad = db_rows(f"SELECT family, tier FROM ({au.resolved_sql(au.AI_TABLE)}) x "
                         f"WHERE unit_state = '{au.PUBLISHER}' AND n_lines > 1")
        assert not ai_bad, f"{len(ai_bad)} AI-coding assessment(s) render on a publisher with several lines: {ai_bad[:4]}"
    assert not missing, f"{len(missing)} assessment(s) lost their unit and are not queued: {missing[:6]}"
    slugs = dict(db_rows("SELECT DISTINCT family, slug FROM license_family WHERE slug <> ''"))
    shown = []
    for r in lost:
        slug = slugs.get(r[4] or r[0])
        if not slug:
            continue
        got = api(f"/oce/licenses/family/{slug}")
        if any((c.get("candidate") or "") == (r[3] or "") and not c.get("product_line")
               for c in got.get("candidates") or []):
            shown.append(f"{r[0]} -> {r[3]}")
    assert not shown, f"{len(shown)} assessment(s) waiting to be re-homed still render: {shown[:6]}"


@check
def each_publisher_page_shows_the_assessments_at_their_unit():
    """The figure repeated in three places: how many reviewed candidates a publisher has
    (the database, its /oce/licenses/family payload, and its page), and on the page one
    section per product line they are filed on."""
    import assessmentunit as au
    rows = [r for r in _assessment_rows("a.tier = 'curated'") if r[5] in au.RENDERED]
    if not rows:
        raise Skip("no reviewed candidate renders")
    slugs = dict(db_rows("SELECT DISTINCT family, slug FROM license_family WHERE slug <> ''"))
    by_pub: dict = {}
    for r in rows:
        by_pub.setdefault(r[4], []).append(r)
    bad = []
    for pub, rs in sorted(by_pub.items()):
        slug = slugs.get(pub)
        if not slug:
            continue
        got = api(f"/oce/licenses/family/{slug}")
        if not got.get("available"):
            continue                          # no licence contract in scope: no page
        cands = got.get("candidates") or []
        if len(cands) != len(rs):
            bad.append(f"{pub}: {len(rs)} in the database, {len(cands)} in its payload")
            continue
        lines = {r[1] for r in rs if r[5] == au.LINE}
        t = text(page(f"{DS}/products/{slug}"))
        for ln in sorted(lines):
            if f"{ln} product line" not in t:
                bad.append(f"{pub}: no section for its {ln} product line")
    assert not bad, f"{len(bad)} publisher page(s) disagree with their assessments: {bad[:6]}"


@check
def every_ai_coding_value_on_a_publisher_page_carries_its_mark():
    """Ruling 1: an AI value is shown marked AI, a reviewed one Reviewed. For every publisher
    whose payload serves an AI-coding assessment, its page's AI-coding section carries one
    mark per row, and the count of AI marks equals the payload's AI (unreviewed) rows."""
    import assessmentunit as au
    pubs = {r[0] for r in db_rows(
        f"SELECT DISTINCT publisher FROM ({au.rendered_sql(au.AI_TABLE)}) x")} \
        if db_rows(f"SELECT to_regclass('public.{au.AI_TABLE}') IS NOT NULL")[0][0] else set()
    if not pubs:
        raise Skip("no AI-coding assessment is published yet")
    slugs = dict(db_rows("SELECT DISTINCT family, slug FROM license_family WHERE slug <> ''"))
    bad = []
    for pub in sorted(pubs)[:40]:
        slug = slugs.get(pub)
        got = api(f"/oce/licenses/family/{slug}") if slug else {}
        rows = got.get("ai_coding") or []
        if not got.get("available") or not rows:
            continue
        h = page(f"{DS}/products/{slug}")
        i = h.find('id="section-ai-coding"')
        if i < 0:
            bad.append(f"{pub}: no AI-coding section")
            continue
        sec = h[i:h.find("</table>", i)]
        n_ai = sec.count("db-prov--ai")
        n_rev = sec.count("db-prov--reviewed")
        want_ai = sum(1 for r in rows if r.get("tier") != "curated")
        if (n_ai, n_rev) != (want_ai, len(rows) - want_ai):
            bad.append(f"{pub}: {n_ai} AI / {n_rev} Reviewed marks for {want_ai} AI / "
                       f"{len(rows) - want_ai} reviewed rows")
    assert not bad, f"{len(bad)} publisher page(s) show an AI-coding value without its mark: {bad[:6]}"


# ── opportunities: one list, the same sets its owners count ───────────────────

@check
def the_opportunities_list_counts_the_renewal_queue_and_the_solicitations():
    """/oce/opportunities holds every contract the Renewal Review Queue counts and every
    upcoming technology solicitation the solicitations endpoint counts, no more, no
    fewer (docs/OPPORTUNITIES-PLAN.md step 2)."""
    o = (api("/oce/opportunities?limit=1").get("counts") or {})
    q = ((api("/oce/digital-reform/all").get("expiring") or {}).get("summary") or {}).get("count")
    s = api("/oce/digital-reform/solicitations")
    if q is None or not s.get("available") or "renewal" not in o:
        raise Skip("the queue, the solicitations or the opportunities list served no count")
    tech = (s.get("counts") or {}).get("technology")
    assert (o["renewal"], o["upcoming"]) == (q, tech), \
        f"opportunities list {o['renewal']:,} renewals / {o['upcoming']:,} upcoming; " \
        f"the queue counts {q:,}, the solicitations {tech:,}"


@check
def the_opportunities_page_states_the_lists_counts():
    """The public list says what /oce/opportunities counts (the renewals, the upcoming
    solicitations, the decisions ahead and the overdue ones, and the default view's matches):
    the page renders the one reader's numbers, which are the Workspace's (the check above).
    The default view (owner, 2026-10-21) is the decisions AHEAD, both types; overdue entries
    are a filter of their own, so ahead + overdue (+ undated) must be every entry, and the
    Overdue filter must show exactly the overdue count. docs/OPPORTUNITIES-PLAN.md step 4."""
    o = api("/oce/opportunities?when=ahead&limit=1")
    c = o.get("counts") or {}
    if "renewal" not in c or "overdue" not in c:
        raise Skip("the opportunities list served no count, or no overdue split (api not deployed)")
    assert c["decision_ahead"] + c["overdue"] + c["undated"] == c["total"], \
        f"ahead {c['decision_ahead']:,} + overdue {c['overdue']:,} + undated {c['undated']:,} is not {c['total']:,}"
    assert int(o.get("filtered_total") or 0) == c["decision_ahead"], \
        f"when=ahead matches {o.get('filtered_total')}; the counts say {c['decision_ahead']:,} decisions ahead"
    t = text(page(f"{DS}/opportunities"))
    want = (f"In the list: {c['renewal']:,} contracts up for renewal and {c['upcoming']:,} upcoming "
            f"technology solicitations")
    assert want in t, f"the page does not say {want!r}"
    split = f"{c['decision_ahead']:,} with a decision ahead and {c['overdue']:,} overdue"
    assert split in t, f"the page does not say {split!r}"
    for path, n, what in ((f"{DS}/opportunities", c["decision_ahead"], "the default view"),
                          (f"{DS}/opportunities?when=overdue", c["overdue"], "the Overdue filter")):
        m = re.search(r"([\d,]+) (?:entries match|entry matches)", text(page(path)))
        assert m and int(m.group(1).replace(",", "")) == n, \
            f"{what} shows {m.group(1) if m else 'no count'}; the api counts {n:,}"


@check
def the_opportunities_page_shows_each_entrys_rating():
    """Sorted by rating, the public list shows the api's 1-10 ratings in the api's order
    (owner, 2026-10-21: a fixed rating replaced the raw score; modules/opportunities.rating)."""
    o = api("/oce/opportunities?when=ahead&sort=score&limit=50")
    rows = o.get("rows") or []
    if not rows or "rating" not in rows[0]:
        raise Skip("the opportunities list served no rated entry (api not deployed)")
    want = [r["rating"] for r in rows if r.get("rating") is not None]
    got = [int(x) for x in re.findall(r"\b(\d{1,2}) / 10\b", text(page(f"{DS}/opportunities?sort=score")))]
    assert got == want, f"the page shows ratings {got[:12]}…; the api ranks {want[:12]}…"


@check
def nothing_unmoderated_is_on_an_opportunity_page():
    """A contribution waiting for a reviewer is never public: no pending submission's words
    on its entry's page, and no suggested (unmoderated) open-source candidate in the list's
    payload for its unit. docs/OPPORTUNITIES-PLAN.md step 4, owner ruling 3."""
    pend = db_rows("""SELECT target_kind, target_id, body FROM annotation_submission
                       WHERE status = 'pending' AND coalesce(length(body), 0) >= 20
                         AND target_kind IN ('opportunity', 'contract', 'solicitation')
                       ORDER BY created_at DESC LIMIT 10""")
    for kind, tid, body in pend:
        path = (f"{DS}/opportunities/{tid.replace(':', '/', 1)}" if kind == "opportunity" else
                f"{DS}/opportunities/{'renewal' if kind == 'contract' else 'upcoming'}/{tid}")
        try:
            t = text(page(path))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue                                # not an entry of today's list
            raise Skip(f"{path} answered {e.code}")     # a 429 or 500 is not "not shown"
        needle = " ".join(body.split())[:60]            # folded as text() folds the page
        assert needle not in t, f"{path} shows a PENDING contribution: {body[:60]!r}"
    # rows: family, product_line, unit_kind, candidate, publisher, unit_state, n_lines
    shown = {(r[3].lower(), r[4]) for r in _assessment_rows("a.tier IN ('curated', 'auto')")}
    sugg = {(r[3].lower(), r[1]) for r in _assessment_rows("a.tier = 'suggested'")
            if (r[3].lower(), r[4]) not in shown}
    if sugg:
        rows = api("/oce/opportunities?limit=500").get("rows") or []
        for e in rows:
            line = (e.get("product") or {}).get("product_line") or ""
            for c in (e.get("oss") or {}).get("candidates") or []:
                assert (c["candidate"].lower(), line) not in sugg, \
                    f"{e['kind']} {e['id']} lists the unmoderated suggestion {c['candidate']}"


def _all_opportunities(qs=""):
    """Every entry of /oce/opportunities (pages of 500), in the order the query asks."""
    rows, page = [], 1
    while True:
        got = api(f"/oce/opportunities?limit=500&page={page}{qs}")
        rows += got.get("rows") or []
        if page >= int(got.get("total_pages") or 0):
            return rows, got
        page += 1


@check
def each_entrys_opportunity_summary_is_its_units_assessments():
    """docs/OPPORTUNITIES-PLAN.md step 7, owner ruling 5: an entry shows the assessments of its
    product line, else of its publisher. Every entry of one unit carries the SAME open-source
    candidates and the SAME AI-coding assessment; and what it shows as Reviewed is what the
    publisher page's payload files on that unit (/oce/licenses/family: reviewed candidates,
    and the AI-coding row, reviewed when there is one)."""
    rows, _ = _all_opportunities()
    if not rows:
        raise Skip("the opportunities list served no entry")
    by_unit: dict = {}
    first: dict = {}
    for e in rows:
        key = tuple((e.get("oss") or {}).get("key") or ())
        if not key:
            continue
        sig = (tuple(sorted((c["candidate"].lower(), c.get("provenance")) for c in e["oss"]["candidates"])),
               json.dumps({k: (e.get("ai_coding") or {}).get(k) for k in ("verdict", "kind", "tier")}, sort_keys=True))
        by_unit.setdefault(key, {}).setdefault(sig, []).append(f"{e['kind']} {e['id']}")
        first.setdefault(key, e)
    split = {k: [v[0] for v in sigs.values()] for k, sigs in by_unit.items() if len(sigs) > 1}
    assert not split, f"{len(split)} unit(s) whose entries disagree about its assessments: {list(split.items())[:4]}"
    bad, checked = [], 0
    for key, e in sorted(first.items()):
        prod, oss = e.get("product") or {}, e.get("oss") or {}
        if not prod.get("slug") or checked >= 60:
            continue
        fam = api(f"/oce/licenses/family/{prod['slug']}")
        if not fam.get("available"):
            continue
        checked += 1
        line = (prod.get("product_line") or "") if oss.get("unit") == "line" else ""
        want = {c["candidate"].lower() for c in fam.get("candidates") or []
                if (c.get("product_line") or "") == line and str(c.get("candidate_kind") or "").startswith("oss-")
                and c.get("confidence") != "none" and c.get("candidate")}
        got = {c["candidate"].lower() for c in oss.get("candidates") or [] if c.get("provenance") == "reviewed"}
        if want != got:
            bad.append(f"{key}: the publisher page files {sorted(want)} as reviewed, the entry shows {sorted(got)}")
        fa = next((a for a in fam.get("ai_coding") or [] if (a.get("product_line") or "") == line), None)
        ea = e.get("ai_coding")
        if (fa is None) != (ea is None) or (fa and (fa.get("verdict"), fa.get("tier")) != (ea.get("verdict"), ea.get("tier"))):
            bad.append(f"{key}: AI coding on the publisher page {fa and (fa.get('verdict'), fa.get('tier'))}, "
                       f"on the entry {ea and (ea.get('verdict'), ea.get('tier'))}")
    if not checked:
        raise Skip("no entry's unit has a publisher page to compare with")
    assert not bad, f"{len(bad)} entr(y/ies) whose Opportunity summary is not its unit's assessments: {bad[:5]}"


@check
def the_workspace_counts_what_the_list_counts():
    """Step 7: the Workspace's Opportunities task reads the list in its own order
    (`sort=workspace`: the planning window first) and must hold exactly the entries the
    public list counts, kind by kind, with the planning window at its head. /my's count is
    the same opportunities.counts over the same entries (test_opportunities_workspace.py)."""
    rows, got = _all_opportunities("&sort=workspace")
    c = got.get("counts") or {}
    if "total" not in c:
        raise Skip("the opportunities list served no count")
    pub = api("/oce/opportunities?limit=1").get("counts") or {}
    assert c == pub, f"the Workspace's order counts {c}, the public list {pub}"
    assert len(rows) == int(got.get("filtered_total") or 0) == c["total"], \
        f"the Workspace's queue holds {len(rows):,} entries; the list counts {c['total']:,}"
    for k in ("renewal", "upcoming"):
        n = sum(1 for e in rows if e["kind"] == k)
        assert n == c[k], f"the Workspace's queue holds {n:,} {k} entries; the list counts {c[k]:,}"
    lo, hi = (got.get("rules") or {}).get("planning_window_months") or [6, 12]
    win = [(e["decision"].get("months_away") is not None and lo <= e["decision"]["months_away"] <= hi) for e in rows]
    head = win.index(False) if False in win else len(win)
    assert head == sum(win) == c["planning_window"], \
        f"{sum(win):,} entries are in the planning window but the queue leads with {head:,} (counted {c['planning_window']:,})"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _status(path):
    """(status, Location) of a request past nginx, never following a redirect."""
    time.sleep(1.0)
    req = urllib.request.Request(SITE + path, headers={"Host": HOST, "User-Agent": UA,
                                                       "Referer": f"https://{HOST}/"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as r:
            return r.status, r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location") or ""


@check
def every_old_workspace_address_301s_to_a_live_new_one():
    """Step 6: the four old Digital Services tasks became two. Every old Workspace address
    (App\\Custom\\WorkspaceMoves::MAP, the one owner of the map) answers 301, to the new
    task's page for the same item, and that page answers (a sign-in redirect for a visitor,
    never a 404 or a 500)."""
    rows, _ = _all_opportunities()
    cid = next((e["id"] for e in rows if e["kind"] == "renewal" and re.fullmatch(r"[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}", e["id"])), None)
    epin = next((e["id"] for e in rows if e["kind"] == "upcoming" and re.fullmatch(r"[0-9A-Za-z]{6,20}", e["id"])), None)
    if not (cid and epin):
        raise Skip("no renewal and upcoming entry to try the item addresses with")
    moves = [("/review/renewals?expiring_flag=non_competitive", "/review/opportunities?flag=non_competitive&kind=renewal"),
             ("/review/renewals/export", "/review/opportunities/export"),
             (f"/review/renewals/{cid}", f"/review/opportunities/renewal/{cid}"),
             ("/review/solicitations", "/review/opportunities?kind=upcoming"),
             (f"/review/solicitations/{epin}", f"/review/opportunities/upcoming/{epin}"),
             ("/review/open-source", "/review/assessments"),
             (f"{DS}/contracts/review", "/review/opportunities?kind=renewal"),
             (f"{DS}/contracts/review/export", "/review/opportunities/export"),
             ("/my/resources", "/glossary"), ("/review/glossary", "/glossary")]
    bad = []
    for old, new in moves:
        st, loc = _status(old)
        path, want = urllib.parse.urlsplit(loc), urllib.parse.urlsplit(new)
        got = path.path + (f"?{path.query}" if path.query else "")
        same = path.path == want.path and urllib.parse.parse_qs(path.query) == urllib.parse.parse_qs(want.query)
        if st != 301 or not same:
            bad.append(f"{old}: {st} to {got or 'nowhere'}, expected 301 to {new}")
            continue
        st2, loc2 = _status(new)
        if not (st2 == 200 or (st2 == 302 and "sign" in loc2)):
            bad.append(f"{new}: answered {st2} {loc2}")
    assert not bad, f"{len(bad)} old Workspace address(es) do not move to a live page: {bad}"


@check
def no_suggested_replacement_sits_on_a_publisher_with_several_lines():
    """A person's suggestion files at the product line when its publisher has several
    (owner ruling 5, assessmentunit.suggest_candidate): none sits on such a publisher."""
    bad = [(r[0], r[3]) for r in _assessment_rows("a.tier = 'suggested'")
           if r[2] == "publisher" and (r[6] or 0) > 1]
    assert not bad, f"{len(bad)} suggestion(s) on a publisher with several lines: {bad[:5]}"


# ── wording: what a reader sees ──────────────────────────────────────────────

BANNED = re.compile(r"\b(ceilings?|headroom|authori[sz]ed limits?)\b", re.I)
WORDING_PAGES = [DS, f"{DS}/story", f"{DS}/contracts", f"{DS}/products", f"{DS}/data",
                 f"{DS}/master-agreements", f"{DS}/agencies", f"{DS}/vendors", f"{DS}/reconcile", f"{DS}/opportunities",
                 f"{DS}/call-centers", "/glossary", "/procurement"]


# The glossary names the retired term on purpose, to say why it was retired.
WORDING_ALLOWED = [re.compile(r'called this figure the "authori[sz]ed limit"', re.I),
                   # …and lists it under "Also:" so a search for the old name finds the entry.
                   re.compile(r"Also: authori[sz]ed limit \(former name\), ceiling", re.I)]
_JS_STRING = re.compile(r"""(['"`])((?:\\.|(?!\1).)*?)\1""", re.S)


def reader_strings(h):
    """What a reader can see: the visible text, plus the string literals inside the
    page's scripts (chart tooltips and notes are built there). Not comments, not
    a JSON key, not an identifier."""
    yield text(re.sub(r"<!--.*?-->", " ", h, flags=re.S))
    for js in re.findall(r"<script\b[^>]*>(.*?)</script>", h, flags=re.S | re.I):
        js = re.sub(r"/\*.*?\*/", " ", js, flags=re.S)
        js = re.sub(r"(?<![:\\'\"])//[^\n]*", " ", js)
        for m in _JS_STRING.finditer(js):
            s = m.group(2)
            after = js[m.end():m.end() + 3].lstrip()
            if after.startswith(":") and re.fullmatch(r"[A-Za-z_]\w*", s):
                continue                       # an object key, never shown
            if " " in s:                       # a phrase a reader could see
                yield s


@check
def no_page_uses_a_retired_term():
    """"Ceiling", "headroom" and "authorized limit" are retired (a master's figure is
    a registered amount, #857), in visible text AND in strings a page's scripts
    show (H3: a PHP-built sentence; M7: a chart tooltip)."""
    hits = []
    for p in WORDING_PAGES:
        for s in reader_strings(page(p)):
            for a in WORDING_ALLOWED:
                s = a.sub(" ", s)
            m = BANNED.search(s)
            if m:
                hits.append(f"{p}: …{s[max(0, m.start() - 50):m.end() + 50].strip()}…")
                break
    assert not hits, "; ".join(hits[:8])


# ── civil service titles: one owner, build_title_rollups (TITLE-EXPLORER-PLAN step 2) ──

def _title_summary():
    rows = db_dicts("SELECT title_code, people, positions, cl_year FROM title_summary")
    if not rows:
        raise Skip("title_summary is empty or missing: run build_title_rollups.py --apply")
    return {r["title_code"]: r for r in rows}


@check
def the_titles_tiles_count_the_rollups_positions():
    """/titles's "Titles in use" and "Budgeted positions" tiles state the explorer's DEFAULT
    scope (Titles::main, since c5a305e9 2026-11-17): titles in the City's list with people or
    budgeted positions, and those titles' positions in the newest Position Schedule. Both are
    title_summary's over that set. (The old "Scheduled Positions" tile summed every code,
    DOE, CUNY and Transit included; it is gone, and this check skipped weekly looking for it.)"""
    t = text(page("/titles"))
    m = re.search(r"Titles in use\s+([\d,]+).*?Budgeted positions\s+([\d,]+)", t)
    if not m:
        raise Skip("/titles shows no Titles in use / Budgeted positions tiles")
    shown = (int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    want = tuple(db_rows(
        "SELECT count(*), coalesce(sum(positions), 0) FROM title_summary WHERE in_titles_dataset "
        "AND (coalesce(people, 0) > 0 OR coalesce(positions, 0) > 0)")[0])
    assert shown == want, f"/titles says {shown} (titles in use, budgeted positions); title_summary has {want}"


@check
def the_low_pay_page_states_the_explorers_totals():
    """The Civil Service Reform site's Low-paying titles Page, on its defaults, states the
    totals /get/titles/analysis returns for the same filters (one query, two readers), its OWN
    defaults included: only titles in the City's titles list (Titles::lowPay, listed=1)."""
    t = (api("/get/titles/analysis?min_people=100&max_pay=60000&listed=1&limit=1") or {}).get("totals")
    if not t:
        raise Skip("/get/titles/analysis returns no totals")
    m = re.search(r"([\d,]+) titles?\s*,\s*held by\s*([\d,]+)\s*(?:people|salaried staff)", text(page("/sites/civil-service-reform/titles/low-pay")))
    if not m:
        raise Skip("the Low-paying titles Page states no totals")
    shown = (int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    assert shown == (t["titles"], t["people"]), f"the Page says {shown}; the explorer's query says {(t['titles'], t['people'])}"


@check
def the_titles_coverage_table_counts_the_explorers_salaried_staff():
    """The Civil Service Reform Titles page's coverage table (modules/titlecoverage, 2026-11-14)
    states the salaried staff it covers: in titles the City lists, and in all codes. Each is the
    explorer's own total for the same basis (/get/titles/analysis, listed=1 and listed=0)."""
    m = re.search(r"Salaried staff: people on the \d{4} Civil List paid an annual rate, ([\d,]+) in titles the City lists\s+and ([\d,]+) in all codes",
                  text(page("/sites/civil-service-reform/titles")))
    if not m:
        raise Skip("the Titles page states no coverage totals")
    shown = (int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    want = tuple((api(f"/get/titles/analysis?listed={x}&limit=1") or {}).get("totals", {}).get("people") for x in (1, 0))
    assert shown == want, f"the Titles page says {shown}; the explorer says {want} (listed, all)"


@check
def the_exams_page_counts_the_titles_without_an_exam_the_explorer_counts():
    """The site's "How often the City offers exams" Page, on its defaults, states the
    explorer query's count of titles with no exam window in five years. ⚠ The query
    carries the Page's OWN defaults (Titles::examsAnalysis): since the Page counts only
    titles the City has examined (`examined=1`), a check without it compared a different
    set and failed every week (test_the_exams_check_queries_the_pages_own_defaults)."""
    t = (api("/get/titles/analysis?min_people=100&listed=1&examined=1&limit=1") or {}).get("totals")
    if not t or t.get("without_exam_5y") is None:
        raise Skip("/get/titles/analysis returns no without_exam_5y")
    m = re.search(r"([\d,]+) of these ([\d,]+) titles had no exam window", text(page("/sites/civil-service-reform/exams")))
    if not m:
        raise Skip("the exams Page states no count")
    shown = (int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    assert shown == (t["without_exam_5y"], t["titles"]), f"the Page says {shown}; the query says {(t['without_exam_5y'], t['titles'])}"


@check
def each_title_headers_newest_year_is_the_rollups_people():
    """The people-by-year series' newest calendar year (drawn on a title's Overview and
    Employees tab since 2026-10-26; before that, a chart in the /t/{id} header) is the
    people count title_summary owns, for the 10 titles with the most people."""
    summ = _title_summary()
    top = sorted((r for r in summ.values() if r["people"]), key=lambda r: -r["people"])[:10]
    off = []
    for r in top:
        series = api(f"/get/titles/{r['title_code']}/stats-civillist_salaries_by_year").get("rows") or []
        shown = next((int(x["employees"]) for x in series if str(x["year"]) == str(r["cl_year"])), None)
        if shown != r["people"]:
            off.append((r["title_code"], shown, r["people"]))
    assert not off, f"people-by-year series vs title_summary (code, series, rollup) for {r['cl_year']}: {off}"


@check
def each_titles_eligible_list_figure_is_its_candidates_tabs_total():
    """The title Overview's "Eligible list" figure (title_summary.list_eligibles, the
    rollup's) is the Candidates tab's own total (/get/titles/{id}/civillistactive, paged
    since #1019), for the 10 titles with the most names on active lists."""
    rows = db_dicts("SELECT title_code, list_eligibles FROM title_summary "
                    "WHERE list_eligibles > 0 ORDER BY list_eligibles DESC LIMIT 10")
    if not rows:
        raise Skip("title_summary has no title with an active list: run build_title_rollups.py --apply")
    off = []
    for r in rows:
        total = api(f"/get/titles/{r['title_code']}/civillistactive?offset=0").get("total")
        if total != r["list_eligibles"]:
            off.append((r["title_code"], total, r["list_eligibles"]))
    assert not off, f"Candidates tab total vs title_summary.list_eligibles (code, tab, rollup): {off}"


@check
def each_titles_job_opportunities_tab_totals_its_open_postings():
    """A title's Job Opportunities tab (/get/titles/{id}/nycjobs: one row per open posting
    since the titles review, 2026-11-18) totals the open postings title_summary owns (the
    tab's badge and lead, the Overview), for the 10 titles with the most. Both apply
    modules/jobpostings; the rollup on its build day, the tab on today, so the check runs
    only against a rollup built today. ⚠ The rollup builds only from its post-ingest hooks,
    not daily (it last built 2026-11-18 as of 11-23), so this usually reports could-not-run
    until the tab counts on the build day (handoffs/CONTINUATION-2026-11-18-titles-design-review.md §5)."""
    rows = db_dicts("SELECT title_code, open_postings, built_at::date = current_date AS today "
                    "FROM title_summary WHERE open_postings > 0 ORDER BY open_postings DESC LIMIT 10")
    if not rows:
        raise Skip("title_summary has no title with an open posting: run build_title_rollups.py --apply")
    if not all(r["today"] for r in rows):
        raise Skip("title_summary was not built today, so its open postings are as of another day")
    off = []
    for r in rows:
        total = api(f"/get/titles/{r['title_code']}/nycjobs?offset=0").get("total")
        if total != r["open_postings"]:
            off.append((r["title_code"], total, r["open_postings"]))
    assert not off, f"Job Opportunities tab total vs title_summary.open_postings (code, tab, rollup): {off}"


@check
def each_titles_positions_tab_totals_the_rollups_positions():
    """The Positions tab's newest publication (/get/titles/{id}/positions-history) totals the
    budgeted positions title_summary owns (the Overview's and the tab lead's), for the 10
    titles with the most positions."""
    rows = db_dicts("SELECT title_code, positions FROM title_summary WHERE positions > 0 "
                    "ORDER BY positions DESC LIMIT 10")
    if not rows:
        raise Skip("title_summary has no positions: run build_title_rollups.py --apply")
    off = []
    for r in rows:
        h = api(f"/get/titles/{r['title_code']}/positions-history")
        total = sum(x["positions"] or 0 for x in (h.get("newest") or {}).get("rows") or [])
        if total != r["positions"]:
            off.append((r["title_code"], total, r["positions"]))
    assert not off, f"Positions tab vs title_summary.positions (code, tab, rollup): {off}"


# ── run ──────────────────────────────────────────────────────────────────────


@check
def the_organizations_overview_counts_its_lists():
    """The Organizations overview (/organizations) says how many records City Agencies
    and All Organizations hold, and the kinds add up to the second: each figure is the
    length of the list it links to (orgfilter.overview over /get/orgs/all's predicate)."""
    ov = api("/get/orgs/overview")
    if not ov.get("available"):
        raise Skip("/get/orgs/overview is not available")
    lists = {"agencies": len(api("/get/orgs/agencies").get("rows") or []),
             "total": len(api("/get/orgs/all").get("rows") or [])}
    assert lists["total"], "/get/orgs/all returned no rows"
    said = {k: ov.get(k) for k in lists}
    assert said == lists, f"the overview says {said}; the lists hold {lists}"
    kinds = sum(g["count"] for g in ov.get("groups") or [])
    assert kinds == lists["total"], f"the kinds add up to {kinds}; All Organizations lists {lists['total']}"
    shown = text(page("/organizations"))
    for k in lists:
        assert f"{lists[k]:,}" in shown, f"/organizations does not show the {k} count {lists[k]:,}"


CB_NAMES_SQL = """SELECT trim("AGENCY NAME"), coalesce(nullif(trim("wegov-org-id"), ''), '-'), count(*)
                  FROM civillist WHERE "AGENCY NAME" ILIKE '%community%board%' GROUP BY 1, 2"""


@check
def every_community_boards_civil_list_rows_carry_that_board():
    """A Civil List row whose agency name spells out a board ("COMMUNITY BOARD NO.3-MANHA")
    carries that board's org id, so its people show on that board's Workforce tab, and on
    the provisionals and title rollups built from the same id (2026-10-30: 35 boards' rows
    sat on the board with the same number in another borough; apply_community_board_names.py)."""
    import curatednames
    register = {n: str(i) for n, i in db_rows(
        "SELECT name, id FROM wegov_orgs WHERE type = 'Community Board'")}
    rows = db_rows(CB_NAMES_SQL)
    if not rows or not register:
        raise Skip("no community-board rows in civillist, or no boards in the register")
    spelled = [(n, oid, k, curatednames.community_board(n, register)) for n, oid, k in rows]
    read = [x for x in spelled if x[3]]
    assert len(read) * 2 > len(rows), \
        f"only {len(read)} of {len(rows)} board names were read as a board: the check reads too little"
    off = sorted((n, oid, cb[1], k) for n, oid, k, cb in read if oid != cb[1])
    people = sum(x[3] for x in off)
    assert not off, (f"{len(off)} board names ({people:,} Civil List rows) carry another org's id "
                     f"(name, carries, spells out, rows): {off[:6]}")

def main():
    failed, errored = [], []
    for fn in CHECKS:
        name = fn.__name__
        try:
            fn()
            print(f"PASS  {name}")
        except AssertionError as e:
            failed.append(name)
            print(f"FAIL  {name}: {e}")
        except Skip as e:
            errored.append(name)
            print(f"ERROR {name}: could not run: {e}")
        except Exception as e:                                  # noqa: BLE001
            errored.append(name)
            print(f"ERROR {name}: {type(e).__name__}: {e}")
            traceback.print_exc(limit=2)
    print(f"{len(CHECKS)} checks: {len(CHECKS) - len(failed) - len(errored)} passed, "
          f"{len(failed)} failed, {len(errored)} could not run")
    return 1 if failed else (2 if errored else 0)




# ── Finances (2026-10-27, docs/FINANCES-SECTION-PLAN.md) ─────────────────────────

def _stat_values(h):
    """Every stat tile's value on a rendered page, in order, as a reader sees it."""
    out = []
    for v in re.findall(r'<div class="db-stat-value">(.*?)</div>', h, flags=re.S):
        # The figure only: a provenance mark's panel text follows it in the same div.
        m = re.match(r"\s*(—|\$?[\d.,]+[KMB%]?)", text(v))
        out.append(m.group(1) if m else text(v).strip())
    return out


@check
def the_finances_overview_states_each_pages_lead():
    """/finances computes nothing: each band is the partial its page leads with, so the
    overview's tiles are, in order, the Budget page's, the Revenue page's and the
    Payroll page's first tiles (same year: the last full one)."""
    ov = _stat_values(page("/finances"))
    pages = [("/finances/budget", 7), ("/finances/revenue", 4), ("/finances/payroll", 4)]
    if len(ov) != sum(n for _, n in pages):
        raise Skip(f"/finances shows {len(ov)} tiles, not the {sum(n for _, n in pages)} of three full bands")
    i = 0
    for path, n in pages:
        lead = _stat_values(page(path))[:n]
        assert lead == ov[i:i + n], f"{path} leads with {lead}; the overview's band says {ov[i:i + n]}"
        i += n


@check
def omb_adopted_is_checkbooks_adopted():
    """The explorer's Adopted stage (OMB, the June publication) and the "How the year
    went" adopted figure (Checkbook) are one number: they matched to the dollar when
    measured (FY2026 $117.79B citywide; EEPC $1,606,048)."""
    st = api("/oce/budget/stages")
    fy = st.get("fiscal_year")
    omb = ((st.get("stages") or {}).get("Adopted") or {}).get("total")
    if not st.get("available") or not fy or omb is None:
        raise Skip("/oce/budget/stages has no Adopted stage")
    cb = ((api(f"/oce/budget/summary?fiscal_year={fy}") or {}).get("totals") or {}).get("adopted")
    if not cb:
        raise Skip(f"Checkbook has no FY{fy} adopted budget")
    assert abs(omb - cb) <= cb * 0.005, f"FY{fy} adopted: OMB ${omb/1e9:,.2f}B, Checkbook ${cb/1e9:,.2f}B"


@check
def each_finance_agency_list_names_an_organisation_once():
    """The Budget, Revenue and Payroll agency lists merge an organisation's spellings
    (agencyalias.group_by_org): no organisation is two rows, and no row is nameless."""
    for path in ("/oce/budget/agencies?limit=200", "/oce/revenue/agencies?limit=200",
                 "/oce/payroll/agencies?limit=200"):
        d = api(path)
        if not d.get("available") or not d.get("data"):
            raise Skip(f"{path} returned no rows")
        # A row with neither an organisation nor a name is the whole year collapsed into
        # one blank identity (Payroll FY2026, 2026-11-30: the City published no agency
        # names and this check skipped as "resolved nothing"). That is a failure.
        blank = [r for r in d["data"] if not r.get("org_id") and not str(r.get("agency") or "").strip()]
        assert not blank, f"{path} has {len(blank)} row(s) with no organisation and no agency name"
        ids = [str(r["org_id"]) for r in d["data"] if r.get("org_id")]
        if not ids:
            raise Skip(f"{path} resolved no row to an organisation: nothing to compare")
        dup = sorted({i for i in ids if ids.count(i) > 1})
        assert not dup, f"{path} lists organisation(s) {dup} more than once"


@check
def the_budget_page_names_each_unit_once():
    """/finances/budget lists OMB's units, then Checkbook's lines that no OMB unit
    carries. On 2026-10-28, 65 of those 74 "Checkbook only" lines were units already
    listed from OMB (all 59 community boards, OATH, two Public Administrators):
    Checkbook's row had no org, or another org, than OMB's. A Checkbook line holding
    money that carries the NAME of one of OMB's units that year is that defect back."""
    st = api("/oce/budget/stages")
    fy = st.get("fiscal_year")
    if not st.get("available") or not st.get("agencies"):
        raise Skip("/oce/budget/stages has no agencies")
    cb = api(f"/oce/budget/agencies?fiscal_year={fy}&limit=200")
    if not cb.get("available") or not cb.get("data"):
        raise Skip(f"/oce/budget/agencies has no FY{fy} rows")
    key = lambda s: " ".join(str(s or "").split()).upper()
    omb_orgs = {str(a["org_id"]) for a in st["agencies"] if a.get("org_id")}
    omb_names = {key(a["agency_name"]) for a in st["agencies"]}
    only = [r for r in cb["data"] if str(r.get("org_id") or "") not in omb_orgs
            and (r.get("adopted") or r.get("modified") or r.get("spent"))]
    twice = sorted({sp for r in only for sp in (r.get("spellings") or [r.get("agency")]) if key(sp) in omb_names})
    assert not twice, f"FY{fy}: Checkbook line(s) {twice} name an OMB unit but are listed apart from it"


@check
def omb_modified_is_checkbooks_modified_citywide():
    """The explorer's modified budget (OMB's, from the next year's Adopted publication:
    ombbudget.MODIFIED_RULE) and Checkbook's agree CITYWIDE: FY2026 $129.23B against
    $129.36B, measured 2026-10-29. Agency by agency they do not (23 of 139 off by more
    than 1% that day, Manhattan DA +12%: Checkbook keeps modifying after June), so this
    check is citywide only (docs/BUDGET-EXPLORER-PLAN.md K1)."""
    got = db_rows("SELECT fiscal_year - 1, sum(prior_modified) FROM budget_stage_code "
                  "WHERE stage = 'Adopted' GROUP BY fiscal_year ORDER BY fiscal_year DESC LIMIT 1")
    if not got or not got[0][1]:
        raise Skip("budget_stage_code has no Adopted publication")
    fy, omb = int(got[0][0]), float(got[0][1])
    cb = ((api(f"/oce/budget/summary?fiscal_year={fy}") or {}).get("totals") or {}).get("modified")
    if not cb:
        raise Skip(f"Checkbook has no FY{fy} modified budget")
    assert abs(omb - cb) <= cb * 0.01, f"FY{fy} modified: OMB ${omb/1e9:,.2f}B, Checkbook ${cb/1e9:,.2f}B"


@check
def a_units_page_states_the_agencys_figure_for_it():
    """An agency's unit list and that unit's own page are one figure: both read
    build_budget_stages.py's tables, the list per unit, the page per budget code (the
    build refuses a swap where codes do not add up to their unit)."""
    st = api("/oce/budget/stages")
    top = next((a for a in st.get("agencies") or [] if a.get("org_id") and a.get("kind") == "agency"), None)
    if not st.get("available") or not top:
        raise Skip("/oce/budget/stages has no agency with an org")
    ag = api(f"/oce/budget/stages/org/{top['org_id']}")
    units = (ag.get("units") or [])[:3]
    if not ag.get("available") or not units:
        raise Skip(f"org {top['org_id']} has no units")
    for u in units:
        page_ = api(f"/oce/budget/stages/org/{top['org_id']}/unit/{u['unit_number']}?fiscal_year={ag['fiscal_year']}")
        adopted = ((page_.get("stages") or {}).get("Adopted") or {}).get("total")
        assert page_.get("available") and adopted is not None, f"unit {u['unit_number']} page is unavailable"
        listed = u["ps"] + u["otps"]
        assert abs(adopted - listed) <= 1, f"unit {u['unit_number']}: list ${listed:,.0f}, page ${adopted:,.0f}"
        codes = sum(((c["stages"].get("Adopted") or {}).get("total") or 0) for c in page_.get("codes") or [])
        assert abs(codes - adopted) <= 1, f"unit {u['unit_number']}: codes ${codes:,.0f}, unit ${adopted:,.0f}"


@check
def the_explorers_tabs_state_one_adopted_budget():
    """The explorer's Budget, Plans and Funding source tabs show an agency's adopted
    budget three times, from three tables (budget_stage_agency, and build_budget_plans.py's
    funding split): one figure. The build refuses funds that do not total the stages."""
    st = api("/oce/budget/stages")
    top = next((a for a in st.get("agencies") or [] if a.get("org_id") and a.get("kind") == "agency"), None)
    if not st.get("available") or not top:
        raise Skip("/oce/budget/stages has no agency with an org")
    ag = api(f"/oce/budget/stages/org/{top['org_id']}")
    adopted = ((ag.get("stages") or {}).get("Adopted") or {}).get("total")
    if not ag.get("available") or adopted is None:
        raise Skip(f"org {top['org_id']} has no adopted budget")
    fund = ((ag.get("funding") or {}).get("stages") or {}).get("Adopted")
    if fund:
        assert abs(fund["total"] - adopted) <= 1, f"funding tab ${fund['total']:,.0f}, budget tab ${adopted:,.0f}"
    step = next((s for s in (ag.get("plans") or {}).get("steps") or [] if s["key"] == "Adopted"), None)
    if step:
        assert abs(step["total"] - adopted) <= 1, f"plans tab ${step['total']:,.0f}, budget tab ${adopted:,.0f}"
    if not fund and not step:
        raise Skip("no funding split or plans built yet")


# ── The Work tab (docs/WHERE-I-WORK-PLAN.md §6 step 1): its figures are the title and org pages' ──
# /get/work/{title}/{org} is the Work tab's whole payload, keyed on public ids only, so the check
# reads it the way the page does, for the largest (title, agency) pairs.

def _work_pairs(n=5):
    rows = db_dicts("SELECT title_code, org_id, people FROM title_agency WHERE org_id IS NOT NULL AND people > 0 "
                    "ORDER BY people DESC LIMIT %s", (int(n),))
    if not rows:
        raise Skip("title_agency is empty or missing: run build_title_rollups.py --apply")
    return rows


def _work(code, org):
    try:
        w = api(f"/get/work/{code}/{org}")
    except urllib.error.HTTPError as e:
        raise Skip(f"/get/work/{code}/{org} answered {e.code}")
    if not w.get("available") or not (w.get("job") or {}).get("available"):
        raise Skip(f"/get/work/{code}/{org} read no job part")
    return w["job"]


@check
def the_work_tabs_title_city_wide_is_the_title_rollups():
    """My job's "People in this title, City-wide" is title_summary.people (the title page's header)."""
    summ = _title_summary()
    off = []
    for r in _work_pairs():
        shown = (_work(r["title_code"], r["org_id"])["city"] or {}).get("people")
        want = (summ.get(r["title_code"]) or {}).get("people")
        if shown != want:
            off.append((r["title_code"], shown, want))
    assert not off, f"Work tab City-wide people vs title_summary (code, work, rollup): {off}"


@check
def the_work_tabs_title_at_your_agency_is_the_title_pages_agency_row():
    """My job's "In this title at your agency" is the title page's row for that agency (title_agency)."""
    off = []
    for r in _work_pairs():
        shown = (_work(r["title_code"], r["org_id"])["here"] or {}).get("people")
        if shown != r["people"]:
            off.append((r["title_code"], r["org_id"], shown, r["people"]))
    assert not off, f"Work tab agency people vs title_agency (code, org, work, rollup): {off}"


@check
def the_work_tabs_city_wide_pay_chart_is_the_title_pages_pay_spread():
    """My job's City-wide pay bands are the title page's own pay spread (/get/titles/{c}/pay-spread)."""
    off = []
    for r in _work_pairs():
        shown = _work(r["title_code"], r["org_id"]).get("pay_city") or {}
        if not shown.get("available"):
            raise Skip(f"the Work tab read no City-wide pay for {r['title_code']}")
        want = api(f"/get/titles/{r['title_code']}/pay-spread")
        if [(b["from"], b["to"], b["people"]) for b in shown.get("bands") or []] != [(b["from"], b["to"], b["people"]) for b in want.get("bands") or []]:
            off.append(r["title_code"])
    assert not off, f"Work tab City-wide pay bands differ from the title page's pay spread for: {off}"


# ⚠ LAST in the file: anything defined below this never registers in a real run
# (the Finances checks did, 2026-10-27: 33 ran, not 36). test_every_check_is_registered_before_the_script_runs.
if __name__ == "__main__":
    sys.exit(main())
