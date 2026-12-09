"""Software-licence analysis over AI-classified digital contracts.

Powers the (unlisted) Licenses page. Everything here reads
`digital_contract_enrichment` (populated by classify_digital_contracts.py) joined
to `contracts`, grouped by `license_family` (built by build_license_families.py).

⚠⚠ THREE MEASUREMENT TRAPS, each already paid for once:

1. `contracts` HOLDS MULTIPLE ROWS PER contract_id. A naive join returned 1,109
   rows for 950 licence contracts, inflating value ~6% and the expiring count
   ~18%. Every query here goes through the `_CONTRACTS` CTE, which is
   DISTINCT ON (contract_id). Do not join `contracts` directly.

2. `license_product` IS FREE TEXT AND FRAGMENTS. 525 distinct strings for 948
   contracts. Grouping is the `license_family` table, never the raw column.
   If that table is missing this module DEGRADES to the raw product rather than
   failing -- the page still renders, it is just ungrouped.

3. GENERIC VALUES ARE NOT PRODUCTS. `Various`, `Unknown`, `EHR System` etc. are
   flagged is_generic and must never be ranked as if they were software. They
   are reported as a single "(unidentified)" line so the reader can see how much
   is unclassified rather than having it silently blended in.

⚠ Everything here is AI-derived: is_license agreed only 92% between two models
on a 40-contract sample, and no row is human-curated. The page carries the
Analysis banner for this reason. Do not present these numbers as an inventory.
"""
import csv
import io
import asyncio
import logging
import os
import re
import time

from fastapi import APIRouter, Query, Response
from postgrex import PostgresModelAsync

from modules import contractterm
from modules import licenseclass
from modules import licensewindow
# ⚠ ONE pipeline query for the section — see the module. The aggregate belongs to
# the Overview now; these rows are loaded only for the family-level title match.
from modules import pipelinevehicles
# ⚠ ONE owner for the "Bought through" merge (contract vendors + notice
# awarded-to, skeleton-deduped). The counts-vs-cap and no-suffix-stripping rules
# live there; do not reimplement the merge here.
from modules import resellers
from modules import agencyalias
from modules import contractkind
from modules import familyslug
from modules import assessmentunit  # owner ruling 5: an assessment's unit, resolved now
from modules import vendorids
from modules import procmethod  # route labels: one owner (test_identity_grouping)
from modules import masterfigures  # a master's figures: their source and as-of, one owner
from modules import spendgrain  # City payments only: never a prime-reported sub row
from modules.duckpool import to_duckdb_thread
from modules.errfmt import exc_str
# ⚠ IMPORTED, NOT REIMPLEMENTED. `_fy_of` is the site's one definition of the NYC
# fiscal year and `_persistent_spending_connection` / `get_spending_files` are how
# every other reader reaches the Checkbook lake. A second copy of any of the three
# would measure a different system and publish its answer as this one's — the
# suffix-list defect, in production code rather than in a harness.
from routers.oce import (COMPETITIVE_PROCUREMENT_METHODS, NONCOMPETITIVE_REVIEW_METHODS, _fy_of,
                         _persistent_spending_connection, get_spending_files)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/oce/licenses",
    tags=["Procurement (OCE)"],
    responses={404: {"description": "Not found"}},
)

_CACHE = {}
_CACHE_TTL = 60 * 60 * 6  # 6h; the underlying classification changes rarely.

# ⚠ One row per contract. See trap 1 in the module docstring.
_CONTRACTS = """
    SELECT DISTINCT ON (contract_id)
           contract_id, normalized_contract_id, epin, contract_title, agency,
           vendor_name, award_amount, current_amount, start_date, end_date,
           pending_end_date, procurement_method, contract_type, status
    FROM contracts
    WHERE contract_id IS NOT NULL
    ORDER BY contract_id, coalesce(current_amount,0) DESC, coalesce(award_amount,0) DESC
"""

# PRODUCT LINES (former families) that are a legacy/mainframe platform. Editorial, and
# kept here rather than in the curated CSV because it is a claim about the TECHNOLOGY
# ERA, not about which strings name the same product. A publisher is legacy only when
# every one of its lines is (Group H: families are publishers now).
_LEGACY_FAMILIES = {
    "Broadcom (CA)", "LRS", "LRS PageCenter", "Information Builders (WebFOCUS)",
    "Rocket Software", "Rocket Terminal", "Attachmate", "PageCenter", "Micro Focus", "IBM",
}

# ⚠ `other` is NOT a vocabulary tag -- it is the classifier's ABSTENTION SENTINEL
# (classify_license_purchases.py builds its enum as `caps + ["other"]`). It has no
# catalogue category, so it cannot live in license_capability_vocab.csv, whose
# guard requires every row to map to a real catalogue category. Naming it once
# here keeps the string out of two templates and one rollup.
_OTHER_CAPABILITY = "other"
_OTHER_CAPABILITY_LABEL = "Function not identified"

# ⚠⚠ FAMILY-level consolidation thresholds — NOT the capability ones below. A family
# bought by this many agencies on this many separate contracts is a candidate for a
# single citywide agreement. Named because the page renders the rule (a threshold a
# reader cannot see is indistinguishable from an opinion) and because the per-row flag
# and the count must come from the same numbers: they used to be one inline expression
# feeding a separate table, and the table has now merged into the family table.
_FAMILY_FRAG_MIN_AGENCIES = 3
_FAMILY_FRAG_MIN_CONTRACTS = 3

# When a function is flagged as worth consolidating. ⚠ Both factors are required:
# office-productivity spans 18 agencies on 2 products, which is a citywide
# agreement working as intended, while network-security spans 18 agencies on 32
# products, which is the actual finding.
#
# ⚠ AND THE BADGE IS CAPPED. With only the product/agency floors, 26 of 46
# functions carried the flag -- more than half the table, which is not a signal, it
# is wallpaper. The value floor and the top-N cap exist so the badge keeps meaning
# "look at this one"; the page states the rule where the badge appears, because a
# threshold a reader cannot see is indistinguishable from an opinion.
_FRAG_MIN_PRODUCTS = 5
_FRAG_MIN_AGENCIES = 3
_FRAG_MIN_VALUE = 500_000
_FRAG_MAX_BADGED = 10

# Pipeline vehicles below this are noise on a page about $1.37B; the count and
# combined ceiling are still reported over the FULL set, so the cap is disclosed
# rather than hidden.
_PIPELINE_DISPLAY_FLOOR = 1_000_000

_CAP_LABELS = None


def _seed_path(name):
    """api/seed/<name>, from api/routers/licenses.py."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "seed", name)


def _row_capability(r, classes) -> str:
    """One licence row's function: its PRODUCT LINE's tag where the line has one (the
    former family's judgement), else its publisher's. Same layering as
    licenseclass.resolve_row, so a merged publisher never re-labels its lines."""
    line = r.get("product_line") or ""
    if line and line != r.get("family"):
        cap = ((classes or {}).get(line) or {}).get("capability") or ""
        if cap:
            return cap
    return ((classes or {}).get(r.get("family") or "") or {}).get("capability") or ""


def _capability_labels():
    """capability tag -> display label, read from the vocabulary seed.

    ⚠⚠ THE LABEL BELONGS WITH THE VOCABULARY, NOT IN A TEMPLATE MAP. Two Blade
    templates each carried their own partial copy of this mapping and both had
    fallen behind the seed: 18 of the 46 tags in use rendered as raw kebab-case
    keys (`project-tracking`, `hr-workforce`, `statistics-analysis`) beside
    properly labelled ones, on a published page. Labelling a new tag required
    editing two views nobody thought to open, so it never happened.

    ⚠ Degrades to the raw key rather than raising. A missing or malformed seed
    must leave the function view populated-but-plainly-labelled, never empty --
    the #146 shape, where a serving query silently returns nothing.
    """
    global _CAP_LABELS
    if _CAP_LABELS is not None:
        return _CAP_LABELS
    labels = {_OTHER_CAPABILITY: _OTHER_CAPABILITY_LABEL}
    try:
        path = _seed_path("license_capability_vocab.csv")
        with open(path, newline="", encoding="utf-8") as fh:
            lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
        for r in csv.DictReader(lines):
            cap = (r.get("capability") or "").strip()
            lab = (r.get("label") or "").strip()
            if cap and lab:
                labels[cap] = lab
    except Exception as exc:  # noqa: BLE001
        logger.warning("capability labels unavailable: %s", exc_str(exc))
    _CAP_LABELS = labels
    return labels


# ⚠⚠ THE MEMBERSHIP OF THE DATA LENS LIVES IN THE SEED, NOT HERE. The
# tempting derivation — catalogue_category == 'data-analytics' — drops
# `geospatial-gis`, the LARGEST member ($38.5M vs BI's $21.0M on prod
# 2026-09-14), because its catalogue home is `geospatial`. A rule that silently
# omits the biggest row is the "regex doing a semantic job" defect; the seed
# states membership and this reads it. A guard proves the router has no tuple
# of its own.
_DATA_LENS = "analyse"
_DATA_LENS_CAPS = None


def _data_lens_caps():
    """The capability tags that make up the "tools for working with data" lens.

    ⚠ Degrades to the EMPTY set rather than a hardcoded fallback. An empty lens
    renders a page that plainly has no tool rows, which is visibly broken; a
    silent fallback list would render a page that looks right and disagrees with
    the seed — the harder failure to notice, and the one this repo keeps finding.
    """
    global _DATA_LENS_CAPS
    if _DATA_LENS_CAPS is not None:
        return _DATA_LENS_CAPS
    caps = set()
    try:
        with open(_seed_path("license_capability_vocab.csv"), newline="",
                  encoding="utf-8") as fh:
            lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
        for r in csv.DictReader(lines):
            if (r.get("data_lens") or "").strip() == _DATA_LENS:
                cap = (r.get("capability") or "").strip()
                if cap:
                    caps.add(cap)
    except Exception as exc:  # noqa: BLE001
        logger.warning("data lens vocabulary unavailable: %s", exc_str(exc))
    _DATA_LENS_CAPS = caps
    return caps


# How many notices the family page lists. Matches oce._notices_for_epins, so the
# two notice panels on this site cap and link identically.
_NOTICE_CAP = 25


async def _notices_for_family(name: str) -> tuple:
    """City Record notices whose BODY names this product, from the offline
    crosswalk. Returns (rows, total).

    ⚠ NOT evidence of procurement activity, and the page must not imply it is. A
    notice naming a product may be a hearing agenda. The accurate id-based link
    is oce._notices_for_epins, which joins on the EPIN and is a different panel.

    ⚠ Read from `notice_product_links`, never matched live. Ranking a live body
    match makes the query O(matches) — measured, "construction" goes 150ms/7,893
    rows to 831ms/15,321 — and this page has no ranking need at all.

    Guarded: the table is absent until build_notice_product_links.py has run, and
    a family page must render perfectly well without the panel.
    """
    if not name:
        return [], 0
    try:
        rows = await PostgresModelAsync.select_safe(
            """
            SELECT request_id, title, agency, notice_type, start_date,
                   vendor, amount, pin, ctr_id,
                   count(*) OVER () AS total
            FROM notice_product_links
            WHERE family = $1
            ORDER BY amount DESC NULLS LAST, start_date DESC NULLS LAST, request_id
            LIMIT $2
            """,
            [name, _NOTICE_CAP],
        )
    except Exception as exc:  # noqa: BLE001
        # WARNING, not ERROR: an absent table is the legitimate state before the
        # first batch run, exactly as routers/search.py reasons about
        # UndefinedTableError. A malformed query here would be a code defect, but
        # this statement is static.
        logger.warning("[licenses] notice links unavailable: %s", exc_str(exc))
        return [], 0
    total = int(rows[0]["total"]) if rows else 0
    # ⚠ `vendor`/`amount` are SPARSE — only award-type notices carry them (531 of
    # 3,782 links when this shipped), so the view must render a blank cell rather
    # than imply zero. `amount` is already NULL for a blank or 0 source value; a
    # rendered "$0.00" would be a claim the data does not make.
    #
    # ⚠⚠ AMOUNT-BEARING NOTICES COME FIRST, AND THE CAP IS WHY. Ordered by date
    # alone, the informative rows fell off the end of a 25-row panel: Microsoft's
    # $67.5M ELA (Dell Marketing) sat at position **1,184 of 1,220**, and the
    # $57.0M citywide master at 396 — so the panel showed recent small notices
    # and hid every large award. Adding the column is what made that visible.
    #
    # Measured before choosing this ordering, because it is a trade: of the 430
    # families with links, **181 carry no amount at all** (so nothing changes for
    # them — every value is NULL and it falls through to date), **248 carry
    # between 1 and 25** (so ALL their awards fit inside the cap and recency
    # still fills the remaining slots), and exactly **ONE** — Microsoft, with 53 —
    # has more amounts than the cap and therefore loses recency. One family in
    # 430, and it is the family where the amounts are the point.
    #
    # ⚠ The page's cap sentence must describe THIS order. It said "the 25 most
    # recent of 1,220", which this ordering would make false.
    return [{
        "title": r.get("title") or "Notice",
        "type": r.get("notice_type") or "",
        "agency": r.get("agency") or "",
        "date": str(r.get("start_date") or "")[:10],
        "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r['request_id']}",
        "vendor": r.get("vendor") or "",
        "amount": float(r["amount"]) if r.get("amount") is not None else None,
        "pin": r.get("pin") or "",
        # The resolved procurement record, when the notice's PIN matches a
        # registered contract. Lets a reader go product -> notice -> contract.
        "ctr_id": str(r.get("ctr_id")) if r.get("ctr_id") else "",
    } for r in rows], total


async def _notice_resellers() -> tuple:
    """Awarded-to vendors from City Record notices naming each product, grouped
    per family — the notice half of the family table's "Bought through" column.

    Returns (by_family, meta). `by_family` maps family -> vendor rows ranked by
    award amount (largest first, NULLs last) then notice count, matching the
    family page's own notice-panel ordering (#288). `meta` reports availability
    and the measured coverage, so the page can STATE its sources from served
    figures instead of hardcoding "531 notices" — the typed-figure defect.

    ⚠ WARNING, not ERROR, on failure: the table is legitimately absent until
    build_notice_product_links.py has first run (the same triage as
    _notices_for_family above). The column then serves contract vendors only,
    and meta["available"] is False so the VIEW can stop claiming notice
    coverage it does not have — a note describing a source that silently
    dropped out would be the stale-disclosure defect.
    """
    try:
        rows = await PostgresModelAsync.select_safe(
            """
            SELECT family, vendor, count(*) AS notices, max(amount) AS max_amount
            FROM notice_product_links
            WHERE vendor IS NOT NULL AND vendor <> ''
            GROUP BY family, vendor
            """)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] notice resellers unavailable: %s", exc_str(exc))
        return {}, {"available": False, "families": 0, "links": 0}
    by_fam = {}
    links = 0
    for r in rows or []:
        links += int(r["notices"] or 0)
        by_fam.setdefault(r["family"], []).append({
            "vendor": r["vendor"],
            "notices": int(r["notices"] or 0),
            "max_amount": float(r["max_amount"]) if r.get("max_amount") is not None else None,
        })
    for lst in by_fam.values():
        lst.sort(key=lambda v: (-(v["max_amount"] or 0), -v["notices"], v["vendor"]))
    return by_fam, {"available": True, "families": len(by_fam), "links": links}


async def _table_exists(name: str) -> bool:
    """Probe once per call. Same pattern as oce.py's enrichment guard: a missing
    derived table must degrade the page, never 500 it."""
    try:
        r = await PostgresModelAsync.select_safe(
            "SELECT to_regclass($1) AS t", [f"public.{name}"])
        return bool(r and r[0].get("t"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("license table probe failed: %s", exc_str(exc))
        return False


def _term_years(start, end):
    """Contract length in years, or None. ⚠ DELEGATES to modules/contractterm,
    which is the one owner now that the call-center lens needs the same rule.
    Kept as a thin alias so every call site in this file reads unchanged."""
    return contractterm.years(start, end)


def _is_expiring(end_date, today, pending_end_date=None) -> bool:
    """Expiring == ends in the future but before the shared horizon.

    ⚠ The definition itself lives in modules/licensewindow.py, because the Renewal
    Queue expresses the same window in SQL. It used to be typed out here AND there
    — matching by coincidence, with nothing to keep them matching.
    """
    return licensewindow.is_expiring(end_date, today, pending_end_date)


async def _load():
    """One pass over the joined set; every analysis is computed from it in
    Python. Cheaper and far easier to keep consistent than nine GROUP BYs that
    can drift apart on their filters."""
    have_family = await _table_exists("license_family")
    have_enr = await _table_exists("digital_contract_enrichment")
    if not have_enr:
        return {"available": False, "reason": "digital_contract_enrichment is missing"}

    fam_join = ("LEFT JOIN license_family lf ON lf.product_raw = e.license_product"
                if have_family else "")
    fam_sel = ("coalesce(lf.family, e.license_product) AS family, "
               "coalesce(lf.is_generic, false) AS is_generic, "
               "coalesce(lf.curated, false) AS fam_curated, "
               "coalesce(lf.slug, '') AS slug, "
               # ⚠ `family` is the PUBLISHER (Group H); `product_line` the former family.
               # Both columns exist from the first P-b build: ALTER before the api rebuild.
               "coalesce(nullif(lf.product_line, ''), lf.family, e.license_product) AS product_line, "
               "coalesce(lf.publisher_basis, '') AS publisher_basis"
               if have_family else
               "e.license_product AS family, false AS is_generic, "
               "false AS fam_curated, '' AS slug, "
               "e.license_product AS product_line, '' AS publisher_basis")

    rows = await PostgresModelAsync.select_safe(f"""
        WITH c AS ({_CONTRACTS})
        SELECT c.contract_id, c.normalized_contract_id, c.epin, c.contract_title,
               c.agency, c.vendor_name,
               c.award_amount, c.current_amount, c.start_date, c.end_date, c.pending_end_date,
               c.procurement_method, c.contract_type,
               coalesce({masterfigures.sql_registered("c")}, false) AS registered, c.status,
               e.license_product AS product, e.license_purpose AS purpose,
               e.build_vs_buy, e.model AS ai_model, {fam_sel}
        FROM digital_contract_enrichment e
        JOIN c ON c.contract_id = e.contract_id
        {fam_join}
        WHERE e.is_license
    """) or []
    rows = [dict(r, source="passport") for r in rows]
    # ⚠⚠ ONLY REGISTERED CONTRACTS ARE COUNTED, as the page says (audit 2026-10-20 follow-up,
    # the M3 class). A contract id whose every record is still In Progress / Pending /
    # Draft is in approval: PASSPort has registered nothing, its money is nulled (#607), and
    # it was counted among the licence contracts, families and agencies (51 on prod
    # 2026-10-20, none with a Registered record). They leave the scope and are STATED
    # apart (`in_approval`), never dropped silently. The dedupe ranks by amount, and an
    # unregistered row's amount is nulled, so a contract with any registered record keeps it.
    in_approval = [{"contract_id": r.get("contract_id"), "agency": r.get("agency"),
                    "status": r.get("status") or "", "family": r.get("family") or ""}
                   for r in rows if not r.get("registered")]
    rows = [r for r in rows if r.pop("registered", False)]

    # ⚠⚠ MASTER AGREEMENTS PASSPort DOES NOT HOLD (owner, 2026-09-30): DOE procures
    # outside PASSPort and older DCAS agreements predate it. discover_checkbook_masters.py
    # lists every master Checkbook registers; classify_checkbook_masters.py gives each
    # the SAME technology/licence verdict as PASSPort's contracts. They enter as
    # master-agreement rows (registered amount, paid through their orders), shaped like
    # a PASSPort row: MM/DD/YYYY text dates, Checkbook's purpose as the title, and
    # `source = 'checkbook'` so a page can say where the row came from. Absent tables
    # (a database the jobs have not run on) add nothing.
    # ⚠⚠ THE REGISTERED AMOUNT IS CHECKBOOK'S CURRENT ONE, from checkbook_master_spent (audit
    # M4, 2026-10-20), never checkbook_masters' own columns: those are version 1 of each
    # record, written once on 2026-09-30. The snapshot's figure is kept only where Checkbook
    # no longer finds the master, so the row is not dropped (test_master_sources.py).
    if await _table_exists("checkbook_masters") and await _table_exists("checkbook_master_enrichment"):
        cfam_join = fam_join.replace("e.license_product", "ce.license_product")
        cfam_sel = fam_sel.replace("e.license_product", "ce.license_product")
        cb = await PostgresModelAsync.select_safe(f"""
            SELECT m.contract_id, m.contract_id AS normalized_contract_id, m.pin AS epin,
                   m.purpose AS contract_title, m.agency, m.vendor AS vendor_name,
                   CASE WHEN s.found THEN s.cb_current_amount ELSE m.original_amount END AS award_amount,
                   CASE WHEN s.found THEN s.cb_current_amount ELSE m.current_amount END AS current_amount,
                   to_char(to_date(nullif(m.start_date, ''), 'YYYY-MM-DD'), 'MM/DD/YYYY') AS start_date,
                   to_char(to_date(nullif(m.end_date, ''), 'YYYY-MM-DD'), 'MM/DD/YYYY') AS end_date,
                   m.award_method AS procurement_method, m.contract_type,
                   ce.license_product AS product, ce.license_purpose AS purpose,
                   ce.build_vs_buy, ce.model AS ai_model, {cfam_sel}
            FROM checkbook_masters m
            JOIN checkbook_master_enrichment ce ON ce.contract_id = m.contract_id
            LEFT JOIN checkbook_master_spent s
                   ON s.master_id = regexp_replace(upper(m.contract_id), '[^A-Z0-9]', '', 'g')
            {cfam_join}
            WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license
        """) or []
        rows += [dict(r, source="checkbook") for r in cb]

    # ⚠ HOW MUCH DOES THE DEDUP TIEBREAK DECIDE? 124 of these contracts have
    # more than one row in `contracts` (amendment history), and 117 of those
    # record MORE THAN ONE procurement_method. So the route breakdown -- and to
    # a lesser degree the value -- depends on which row we keep. Measured, not
    # assumed: picking a different row moved the top route's share 57% -> 61%.
    # The page must state this rather than present a resolved number as fact.
    amb = {}
    try:
        # ⚠ This probe deliberately does NOT dedup; see the marker on the join.
        arow = await PostgresModelAsync.select_safe("""
            WITH lic AS (SELECT DISTINCT contract_id FROM digital_contract_enrichment
                         WHERE is_license)
            SELECT
              count(*) FILTER (WHERE nrows > 1) AS multi_row,
              count(*) FILTER (WHERE nmethod > 1) AS multi_method,
              count(*) FILTER (WHERE namount > 1) AS multi_amount
            FROM (
              SELECT c.contract_id, count(*) AS nrows,
                     count(DISTINCT coalesce(c.procurement_method,'')) AS nmethod,
                     count(DISTINCT coalesce(c.current_amount,0)) AS namount
              -- RAW-CONTRACTS-JOIN-OK: counting the duplicate rows IS the point
              -- here, so this one must not go through the dedup CTE.
              FROM contracts c JOIN lic l ON l.contract_id = c.contract_id
              GROUP BY c.contract_id) q
        """)
        if arow:
            amb = {k: int(v or 0) for k, v in dict(arow[0]).items()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("license ambiguity probe failed: %s", exc_str(exc))

    # Family -> one-line product summary (describe_license_families.py).
    # ⚠ Separate table because license_family is TRUNCATEd on every rebuild.
    # Absent table just means no summaries render.
    descriptions = {}
    try:
        drows = await PostgresModelAsync.select_safe(
            "SELECT family, summary, curated FROM license_family_description")
        descriptions = {d["family"]: {"summary": d["summary"],
                                      "curated": bool(d["curated"])}
                        for d in (drows or [])}
    except Exception as exc:  # noqa: BLE001
        logger.info("license descriptions unavailable: %s", exc_str(exc))

    # Public list prices for the benchmarkable hosting class.
    # ⚠ THIS SEED WAS INERT UNTIL NOW -- written, guarded by a test, and read by
    # nothing. A guard that validates a file proves the file is well-formed, not
    # that anything consumes it; the two failures look identical from the test
    # output. Same class as the never-called register_untracked_tables().
    rate_cards = {}
    try:
        import csv as _csv
        seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "seed", "license_rate_cards.csv")
        if os.path.exists(seed):
            with open(seed, newline="", encoding="utf-8") as fh:
                lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
            for r in _csv.DictReader(lines):
                fam = (r.get("family") or "").strip()
                if fam and (r.get("list_price_usd") or "").strip():
                    rate_cards[fam] = {
                        "unit": (r.get("unit") or "").strip(),
                        "list_price_usd": (r.get("list_price_usd") or "").strip(),
                        "source_url": (r.get("source_url") or "").strip(),
                        "as_of": (r.get("as_of") or "").strip(),
                        "note": (r.get("note") or "").strip(),
                    }
    except Exception as exc:  # noqa: BLE001
        logger.info("rate cards unavailable: %s", exc_str(exc))

    # Purchase class + curated replacement candidates + catalogue provenance.
    # ⚠ ONLY tier='curated' is read. Auto matches exist in the same table and must
    # never reach a page -- an unreviewed candidate rendering as a claim is the
    # #146 failure, made impossible here by the WHERE clause rather than by
    # remembering to filter.
    classes, candidates, cat_meta = {}, {}, {}
    try:
        crows = await PostgresModelAsync.select_safe(
            "SELECT family, class, lever, why, capability, tier FROM license_family_class")
        classes = {c["family"]: dict(c) for c in (crows or [])}
    except Exception as exc:  # noqa: BLE001
        logger.info("license classes unavailable: %s", exc_str(exc))
    # WHO MAKES IT. ⚠ Degrades to {} on an absent table, exactly like the maps
    # above, so a database where build_license_procurement.py has not yet run
    # renders "Maker not yet identified" rather than raising -- the #146 shape.
    makers = {}
    try:
        mrows = await PostgresModelAsync.select_safe(
            """SELECT family, maker, maker_kind, maker_vendor_id, parent, formerly,
                      hq, ticker, website, source_url, as_of, why
               FROM license_family_maker""")
        makers = {m["family"]: dict(m) for m in (mrows or [])}
    except Exception as exc:  # noqa: BLE001
        logger.info("license makers unavailable: %s", exc_str(exc))
    # PRODUCT-grain overrides of the family class. ⚠ Absent table or absent row
    # both mean "use the family answer", so this degrades to the previous
    # behaviour instead of emptying the class view — the #146 failure shape.
    prod_classes = {}
    try:
        prows = await PostgresModelAsync.select_safe(
            "SELECT product_norm, product, class, lever, why, tier FROM license_product_class")
        prod_classes = {p["product_norm"]: dict(p) for p in (prows or [])}
    except Exception as exc:  # noqa: BLE001
        logger.info("license product classes unavailable: %s", exc_str(exc))
    try:
        # ⭐ AT ITS UNIT (owner ruling 5, modules/assessmentunit): keyed by the publisher it
        # belongs to NOW, each row carrying its `product_line` and `unit` ('line' when it
        # is about one line of a publisher that has several; 'publisher' otherwise). A
        # publisher-level row whose publisher has gained a line is NOT read: it waits in
        # the assessment-rehome queue and never silently covers the new line.
        rrows = await PostgresModelAsync.select_safe(
            f"""SELECT publisher AS family, product_line, unit_state AS unit, candidate,
                      candidate_kind, confidence, licence, gov_adopters, url, why
               FROM ({assessmentunit.rendered_sql('license_replacement_candidate', "a.tier = 'curated'")}) au
               ORDER BY CASE confidence WHEN 'strong' THEN 0 WHEN 'partial' THEN 1
                                        WHEN 'adjacent' THEN 2 ELSE 3 END,
                        gov_adopters DESC NULLS LAST, product_line, candidate""")
        for r in (rrows or []):
            c = dict(r)
            if c["unit"] != assessmentunit.LINE:
                c["product_line"] = ""          # filed on the publisher: no line claimed
            candidates.setdefault(r["family"], []).append(c)
    except Exception as exc:  # noqa: BLE001
        logger.info("license candidates unavailable: %s", exc_str(exc))
    # ⭐ AI-CODING ASSESSMENTS (owner ruling 2, plan step 5), at their unit like the
    # candidates: per unit the REVIEWED row when there is one, else the classifier's
    # (tier 'ai', which every page shows with the AI mark: test_assessment_units.py).
    ai_coding = {}
    try:
        arows = await PostgresModelAsync.select_safe(
            f"""SELECT DISTINCT ON (publisher, CASE WHEN unit_state = 'line' THEN product_line ELSE '' END)
                      publisher AS family, product_line, unit_state AS unit, verdict, kind, oss_base,
                      scope_notes, evidence, tier, model, assessed_at::text AS assessed_at
               FROM ({assessmentunit.rendered_sql(assessmentunit.AI_TABLE)}) au
               ORDER BY publisher, CASE WHEN unit_state = 'line' THEN product_line ELSE '' END,
                        (tier = 'curated') DESC""")
        for r in (arows or []):
            a = dict(r)
            if a["unit"] != assessmentunit.LINE:
                a["product_line"] = ""
            ai_coding.setdefault(r["family"], []).append(a)
    except Exception as exc:  # noqa: BLE001
        logger.info("AI-coding assessments unavailable: %s", exc_str(exc))
    try:
        mrow = await PostgresModelAsync.select_safe(
            """SELECT generated_at, entries, mapped_products, known_gaps
               FROM license_catalogue_meta WHERE id = 1""")
        if mrow:
            cat_meta = dict(mrow[0])
            if isinstance(cat_meta.get("known_gaps"), str):
                import json as _json
                try:
                    cat_meta["known_gaps"] = _json.loads(cat_meta["known_gaps"])
                except ValueError:
                    cat_meta["known_gaps"] = {}
    except Exception as exc:  # noqa: BLE001
        logger.info("catalogue meta unavailable: %s", exc_str(exc))

    # Vendor name -> PASSPort supplier id, for profile links. ONLY where the name
    # resolves to EXACTLY ONE id (86 of 88 names on this set; ABSORB SOFTWARE INC
    # matches two supplier ids and stays unlinked).
    # ⚠ Moved to modules/vendorids.py so the Renewal Queue resolves ids the same
    # way. The queue was doing it with a LEFT JOIN, which DUPLICATED the Absorb
    # contract and is why its licence count read one higher than this page's.
    vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)

    # ⚠⚠ CONTRACTS THE ANALYSIS CANNOT SEE, AND WHY THEY MATTER.
    # Every query above goes through _CONTRACTS, which requires a contract_id --
    # so 2,546 rows worth $14.5B are invisible here, because PASSPort assigns a
    # contract id at REGISTRATION and these have not reached it yet (status In
    # Progress / Draft / Pending approval). Excluding them from the totals is
    # right: they are ceilings on unsigned paper, not spend, and counting them
    # would inflate every figure on the page.
    #
    # Saying nothing about them is NOT right. The page's whole argument is that
    # the City buys one product on many separate contracts and should consolidate
    # onto citywide agreements -- and the citywide agreements are sitting in this
    # bucket. Measured 2026-08-11: a $75M CITYWIDE SALESFORCE PURCHASING CONTRACT
    # and a $1.2B CITYWIDE IT PURCHASING CONTRACT, neither visible anywhere.
    #
    # ⚠ SCOPED BY A DERIVED VENDOR SET, NOT BY THE digital_services TAG. That tag
    # is a name/industry heuristic and is noisy at this end: it admits Inter-Con
    # SECURITY SYSTEMS (guards), NYS Industries for the Disabled (janitorial) and
    # Caddell Drydock (ship repair), so a tag-scoped list would put janitorial
    # services on a software page. Scoping to vendors who ALREADY SELL THE CITY
    # LICENSES in this very dataset is self-limiting and needs no new AI pass --
    # measured, it drops all three and keeps the IT vehicles.
    #
    # ⚠ KEYED ON EPIN, because contract_id is precisely what these lack.
    # ⚠ The vendor set is computed HERE, in Python, from the licence rows already
    # fetched above -- not by re-joining `contracts` in SQL. It is provably the
    # same set of vendors the page displays, and it costs the query one fewer
    # raw join into a table whose duplicate rows are the documented hazard.
    lic_vendors = sorted({(r.get("vendor_name") or "").strip() for r in rows
                          if (r.get("vendor_name") or "").strip()})
    # ⚠⚠ THE QUERY MOVED TO modules/pipelinevehicles (#247) — ONE definition for the
    # section. The AGGREGATE this page used to publish (121 agreements / $1.61B,
    # scoped to licence vendors) is no longer rendered here: the block's canonical
    # home is the Overview, where the same idea over the whole technology universe is
    # 257 / $3.22B. Two pages publishing two figures for one question is the defect
    # this section spent a week removing.
    # ⚠ The ROWS are still loaded, because the FAMILY pages use them for something
    # the Overview cannot do: a title match against one product family
    # (_pipeline_for_family). That is a different view, not a second total.
    pipeline_block = await pipelinevehicles.load(PostgresModelAsync, lic_vendors, logger)

    today = time.strftime("%Y-%m-%d")
    out = []
    for r in rows:
        d = dict(r)
        # ⚠⚠ `value` IS COMMITTED MONEY, and a master agreement has none. A master's
        # figure (`MA`/`MMA`, modules/contractkind) is its REGISTERED AMOUNT: the most
        # agencies may buy through it, on their own purchase orders under other ids.
        # It is neither spend nor money on top of `value` (those orders may already be
        # counted elsewhere), so it rides in its own `limit` and is never summed with
        # `value`. Measured on prod 2026-09-29: 29 masters, $727M, 0 payments under
        # their own ids; summed in, they made Microsoft #1 at $643.6M on $8.9M
        # committed. `amount` keeps the raw figure for the few places that need it.
        d["amount"] = float(d.get("current_amount") or d.get("award_amount") or 0)
        d["is_master"] = contractkind.is_master(d.get("contract_id"))
        d["value"] = 0.0 if d["is_master"] else d["amount"]
        d["authorized_limit"] = d["amount"] if d["is_master"] else 0.0
        d["award_amount"] = float(d.get("award_amount") or 0)
        d["current_amount"] = float(d.get("current_amount") or 0)
        d["expiring"] = _is_expiring(d.get("end_date"), today, d.get("pending_end_date"))
        d["renewal_pending"] = licensewindow.is_renewal_pending(d.get("end_date"), d.get("pending_end_date"), today)
        # HAS ENDED, by the one rule (full date, renewal pending excluded): _by_year
        # reads this flag, never its own year test (P10: 1,296 by year vs 1,552 by date).
        d["ended"] = licensewindow.is_ended(d.get("end_date"), today, d.get("pending_end_date"))
        method = (d.get("procurement_method") or "").strip().lower()
        d["competitive"] = method in COMPETITIVE_PROCUREMENT_METHODS
        # ⚠ "Non-competitive" on this page means SOLE SOURCE OR NEGOTIATED
        # ACQUISITION, the same rule as the Renewal Review Queue (owner,
        # 2026-09-24; see NONCOMPETITIVE_REVIEW_METHODS). `competitive` above stays
        # for the CSV's factual "competitively bid" column: no licence used sealed
        # bid or proposal, so "not competitive" was every row, and a count equal
        # to the row count told the reader nothing.
        d["no_competition"] = method in NONCOMPETITIVE_REVIEW_METHODS
        d["end_year"] = (str(d["end_date"]).strip()[-4:]
                         if d.get("end_date") and len(str(d["end_date"]).strip()) == 10 else "")
        d["vendor_id"] = vendor_ids.get(vendorids.key(d.get("vendor_name")))
        # ⚠ Cost per contract-YEAR is derivable; cost per SEAT is not, because no
        # seat or unit count exists anywhere in this data. Deriving the first and
        # refusing the second is the line between price context and invention.
        d["term_years"] = _term_years(d.get("start_date"), d.get("end_date"))
        # A master's limit per year is not a cost per year: masters get none.
        d["per_year"] = ((d["value"] / d["term_years"])
                         if d["term_years"] and not d["is_master"] else None)
        out.append(d)
    # ⚠ `pipeline` is returned ALONGSIDE `rows`, never merged into it. Every
    # aggregate on this page reads `rows`; a pipeline row entering that list would
    # silently add unregistered ceilings to the headline value. A test pins the
    # separation.
    # ⚠ `value` is carried alongside `ceiling` ONLY for the family pages, which
    # render `$pv['value']`. It is the same number under the name that view already
    # reads — renaming a key a template subscripts is how the licence column went
    # blank on prod in #235.
    pipe = []
    for r in (pipeline_block.get("rows") or []):
        d = dict(r)
        d["value"] = d.get("ceiling", 0.0)
        pipe.append(d)
    await _load_master_orders([r["normalized_contract_id"] for r in out
                               if r["is_master"] and r.get("normalized_contract_id")])
    _limits_from_checkbook(out)
    await _stamp_identities(out)
    return {"available": True, "rows": out, "in_approval": in_approval, "grouped": have_family,
            "ambiguity": amb, "descriptions": descriptions,
            "classes": classes, "product_classes": prod_classes,
            "makers": makers,
            "candidates": candidates, "ai_coding": ai_coding, "catalogue": cat_meta,
            "rate_cards": rate_cards, "pipeline": pipe,
            "pipeline_block": pipeline_block}


# ⚠⚠ ONE BUILD OF THE LICENCE SET, SHARED BY EVERY ENDPOINT (performance #1126). _load()
# is ~a dozen queries over the contract grain: measured 0.7-1.6s per call on prod, and 8
# calls at once all finished at ~4.5s, because they queue behind each other. Every
# endpoint but /oce/licenses (its own 6h payload cache) ran it on EVERY request, so a
# crawler walking the master agreement pages (/master-orders, one master per page) at ~1/s
# kept the api busy and took php-fpm, then the whole site, to 504 for 15 minutes
# (2026-10-30 05:16-05:31 UTC). Endpoints read _loaded(), never _load() directly —
# test_licence_set_built_once.py.
_LOADED = {"fn": None, "ts": 0.0, "data": None}
_LOADED_TTL = 600  # 10 min: a Workspace decision shows within it; a crawl builds it ~once
_LOADED_LOCK = asyncio.Lock()


def _loaded_copy(data):
    """Fresh row dicts for each caller, so a caller that annotates rows (family() adds
    purchase_class) cannot leak its annotations into the next request's set."""
    if not data.get("available"):
        return data
    return {**data, "rows": [dict(r) for r in data["rows"]],
            "in_approval": [dict(r) for r in data.get("in_approval") or []]}


async def _loaded():
    """_load(), built at most once per _LOADED_TTL and shared. Single flight: callers that
    arrive while it builds wait for that build rather than starting their own. Only an
    available set is kept; a failed build is retried by the next caller. `fn` pins the
    entry to the _load it came from, so a test that swaps _load never reads a stale set.
    ⚠ Calls _load by NAME: test_master_sources.py traces endpoints' figures through it."""
    def fresh():
        return (_LOADED["data"] is not None and _LOADED["fn"] is _load
                and time.time() - _LOADED["ts"] < _LOADED_TTL)
    if fresh():
        return _loaded_copy(_LOADED["data"])
    async with _LOADED_LOCK:
        if fresh():
            return _loaded_copy(_LOADED["data"])
        fn = _load
        data = await _load()
        if data.get("available"):
            _LOADED.update(fn=fn, ts=time.time(), data=data)
        return _loaded_copy(data)


def clear_cache(payload: bool = True) -> None:
    """A decision that changes the licence set is live on the next read: the shared set is
    rebuilt, and (payload=True) so is /oce/licenses' 6h payload."""
    _LOADED.update(fn=None, ts=0.0, data=None)
    if payload:
        _CACHE.clear()


async def _stamp_identities(rows):
    """Give every row the IDENTITY keys its agency, vendor and route are grouped and
    counted on (audit 2026-10-20: C6, C11, P5, P11). Stamped once here so every
    aggregate below reads the same keys:

      agency_group / agency_label / agency_org_id  modules/agencyalias.identities —
          DCAS's two spellings (and DoITT's, OEM's, OCJ's) are one agency;
      vendor_group  modules/vendorids.group_key — the supplier id, else the name;
      route         modules/procmethod.route — "SOLE SOURCE" is "Sole Source".

    The raw columns stay as published (the CSV and the contract rows keep them).
    """
    ident = await agencyalias.identities(PostgresModelAsync,
                                         [r.get("agency") for r in rows], logger)
    for d in rows:
        a = ident.get((d.get("agency") or "").strip()) or {}
        d["agency_group"] = a.get("group") or ""
        d["agency_label"] = a.get("label") or (d.get("agency") or "")
        d["agency_org_id"] = a.get("org_id")
        d["vendor_group"] = vendorids.group_key(d.get("vendor_name"), d.get("vendor_id"))
        d["route"] = procmethod.route(d.get("procurement_method"))


def _identity(r, key):
    """(group key, label) `_agg(rows, key)` puts a row under. Agency, vendor and route
    group on their IDENTITY (stamped by _stamp_identities); a row without the stamp
    (built outside _load) falls back to the raw agency / vendor string, and a route
    is always folded through modules/procmethod."""
    if key == "agency":
        return (r.get("agency_group") or r.get("agency"),
                r.get("agency_label") or r.get("agency"))
    if key == "vendor_name":
        return r.get("vendor_group") or r.get("vendor_name"), r.get("vendor_name")
    if key == "procurement_method":
        lbl = r["route"] if "route" in r else procmethod.route(r.get(key))
        return lbl, lbl
    return r.get(key), r.get(key)


def _agency_id(r):
    return r.get("agency_group") or (r.get("agency") or "")


def _vendor_id_key(r):
    return r.get("vendor_group") or (r.get("vendor_name") or "")


def _n_agencies(rows):
    """Distinct AGENCIES (identities, not spellings) over rows."""
    return len({_agency_id(r) for r in rows if r.get("agency")})


def _n_vendors(rows):
    """Distinct VENDORS (supplier identities, not name strings) over rows."""
    return len({_vendor_id_key(r) for r in rows if r.get("vendor_name")})


def _amt(r):
    """A row's RAW figure (a master's is its limit). Falls back to `value` for rows
    built without it (test fixtures, older callers)."""
    return float(r.get("amount", r.get("value")) or 0)


def _is_m(r):
    return r["is_master"] if "is_master" in r else contractkind.is_master(r.get("contract_id"))


def _lim(r):
    return float(r.get("authorized_limit") or 0)


_SPLIT_KEYS = ("expiring_committed", "expiring_ceiling",
               "expiring_contracts_committed", "expiring_masters")


def _expiring_split(rows):
    """The expiring rows' value split into money and master CEILINGS, through
    modules/contractkind (the one owner, which also splits the Renewal Review
    Queue every expiring figure links to). `expiring_value` stays in payloads so
    nothing silently changes meaning, but it adds ceilings to committed money and
    no view may print it as money — test_ds_committed_not_blended.py."""
    return dict(zip(_SPLIT_KEYS, contractkind.split_amounts(
        [r for r in rows if r.get("expiring")], amount=_amt)))


def _money(rows):
    """Committed, registered amount and paid over a set of rows — the three figures
    every Products summary states, side by side and never summed. `paid` is None
    while the payment scan has not completed (see _agg)."""
    rows = list(rows)
    paid_by_id = _paid_by_id()
    ids = {str(r["normalized_contract_id"]).upper() for r in rows if r.get("normalized_contract_id")}
    mids = {str(r["normalized_contract_id"]).upper(): _lim(r) for r in rows
            if r.get("normalized_contract_id") and _is_m(r)}
    cov = _paid_coverage(mids, paid_by_id)
    routes = _two_routes(ids, mids, paid_by_id)
    return {
        **routes,
        "committed": sum(r["value"] for r in rows),
        "authorized_limit": sum(_lim(r) for r in rows),
        "masters": sum(1 for r in rows if _is_m(r)),
        # Paid includes every traced order under the masters; `paid_complete` and
        # the gap keys say how complete that is (_paid_coverage).
        **cov,
        "paid": (None if paid_by_id is None
                 else sum(paid_by_id.get(i, 0.0) for i in ids) + cov["paid_via_masters"]),
        "paid_contracts": (None if paid_by_id is None else sum(1 for i in ids if i in paid_by_id)),
    }


def _agg(rows, key, keep_vendor_names=False):
    """{key: {contracts, value, agencies, vendors, expiring, expiring_value,
    non_competitive}} — one helper so every table on the page counts the same
    way. Divergent per-table aggregation is how two figures on one page end up
    disagreeing.

    `keep_vendor_names` additionally retains the FULL value-ranked vendor name
    list per group as `vendor_names`. The count and the names come from the one
    accumulator, so they cannot disagree; the names are kept full here and capped
    only at display time (the count-before-you-cap rule below applies to them
    too — the reseller merge needs the whole list to dedup against notice
    vendors, and a capped list would overcount the notice-only remainder)."""
    acc = {}
    for r in rows:
        k, label = _identity(r, key)
        k = k or "(unknown)"
        a = acc.setdefault(k, {"key": label or "(unknown)",
                               "contracts": 0, "value": 0.0,
                               "authorized_limit": 0.0, "masters": 0, "_ids": set(), "_mids": {},
                               "agencies": set(), "vendors": {}, "products": set(),
                               "expiring": 0, "expiring_value": 0.0,
                               **{k: 0 for k in _SPLIT_KEYS},
                               "non_competitive": 0, "is_generic": False,
                               "curated": False, "first_start": "", "last_end": "",
                               "vendor_id": None, "slug": "",
                               "_vnames": {}, "_spellings": set()})
        a["contracts"] += 1
        a["value"] += r["value"]
        a["authorized_limit"] += _lim(r)
        a["masters"] += 1 if _is_m(r) else 0
        if r.get("normalized_contract_id"):
            a["_ids"].add(str(r["normalized_contract_id"]).upper())
            if _is_m(r):
                a["_mids"][str(r["normalized_contract_id"]).upper()] = _lim(r)
        # ⚠ Counted on IDENTITY: two spellings of one agency, or two names of one
        # supplier id, are one (audit P11/C11). The name kept per vendor is the
        # first seen, for the resellers merge below.
        a["agencies"].add(_agency_id(r) if r.get("agency") else "")
        vn = r.get("vendor_name") or ""
        vk = _vendor_id_key(r) if vn else ""
        a["vendors"][vk] = a["vendors"].get(vk, 0.0) + r["value"]
        a["_vnames"].setdefault(vk, vn)
        if key == "agency" and r.get("agency"):
            a["org_id"] = a.get("org_id") or r.get("agency_org_id")
            a["_spellings"].add(r["agency"].strip())
        if r.get("product"):
            a["products"].add(r["product"])
        if r["expiring"]:
            a["expiring"] += 1
            a["expiring_value"] += _amt(r)
            if _is_m(r):
                a["expiring_ceiling"] += _amt(r)
                a["expiring_masters"] += 1
            else:
                a["expiring_committed"] += _amt(r)
                a["expiring_contracts_committed"] += 1
        if r["no_competition"]:
            a["non_competitive"] += 1
        # First non-null wins; for a vendor group every row shares the id, and
        # for a family group it is unused.
        if r.get("vendor_id") and not a.get("vendor_id"):
            a["vendor_id"] = r["vendor_id"]
        if r.get("slug") and not a.get("slug"):
            a["slug"] = r["slug"]
        a["is_generic"] = a["is_generic"] or bool(r.get("is_generic"))
        a["curated"] = a["curated"] or bool(r.get("fam_curated"))
        sd, ed = (r.get("start_date") or ""), (r.get("end_date") or "")
        if sd and (not a["first_start"] or sd[-4:] < a["first_start"][-4:]):
            a["first_start"] = sd
        if ed and (not a["last_end"] or ed[-4:] > a["last_end"][-4:]):
            a["last_end"] = ed
    paid_by_id = _paid_by_id()
    for a in acc.values():
        # ⚠ PAID IS A FLOOR: Checkbook payments filed against these contract ids.
        # A master's purchases go on other orders, so they are never in it (the
        # page says so). Each normalized id counts once per group. None — not 0 —
        # while the payment scan has not run: "not loaded" is not "nothing paid".
        ids = a.pop("_ids")
        mids = a.pop("_mids")
        # ⚠⚠ Purchases under a master go on delivery orders under the buying agency's
        # own ids, often to a reseller; the payment record names only the order, and
        # the order -> master link is Checkbook's `parent_contract_id`
        # (refresh_master_orders.py). Every traced order counts, and the gap is
        # stated (_paid_coverage): Microsoft's own 24 ids were paid $10.1M against
        # ~$869M traced through its masters.
        cov = _paid_coverage(mids, paid_by_id)
        a.update(cov)
        a.update(_two_routes(ids, mids, paid_by_id))
        if paid_by_id is None:
            a["paid"], a["paid_contracts"] = None, None
        else:
            a["paid"] = sum(paid_by_id.get(i, 0.0) for i in ids) + cov["paid_via_masters"]
            a["paid_contracts"] = sum(1 for i in ids if i in paid_by_id)
        a["agencies"] = len([x for x in a["agencies"] if x])
        vend = {n: v for n, v in a["vendors"].items() if n}
        a["vendors"] = len(vend)
        vnames = a.pop("_vnames")
        spellings = a.pop("_spellings")
        if key == "agency":
            # Disclosed, as group_by_org does: the published strings this row covers.
            a["spellings"] = sorted(spellings)
            a.setdefault("org_id", None)
        if keep_vendor_names:
            a["vendor_names"] = [vnames[n] for n, _ in
                                 sorted(vend.items(), key=lambda kv: -kv[1])]
        # ⚠ Count BEFORE capping. The list is truncated for display, and reading
        # len() off the capped list silently undercounts any agency with more
        # than 12 products -- a wrong number that looks like a measurement.
        a["product_count"] = len(a["products"])
        a["products"] = sorted(a["products"])[:12]
    return acc


def _in_approval_summary(ia_rows):
    """The licence contracts left out because PASSPort has registered none of their
    records: how many, and in which statuses (largest first)."""
    by = {}
    for r in ia_rows:
        by[r["status"]] = by.get(r["status"], 0) + 1
    return {"contracts": len(ia_rows),
            "by_status": [{"status": k, "contracts": v}
                          for k, v in sorted(by.items(), key=lambda kv: (-kv[1], kv[0]))]}


@router.get("")
async def licenses(org: int = 0):
    """Everything the Licenses page renders, in one payload.

    `org` is the Digital Services agency tab's slice: the ROWS are filtered to
    that organisation's published agency strings before anything is aggregated,
    so every family, rollup and chart is the same computation over fewer rows.
    """
    now = time.time()
    ckey = f"payload:org{org}" if org else "payload"
    hit = _CACHE.get(ckey)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]

    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason", "unavailable")}
    rows = data["rows"]
    ia_rows = data.get("in_approval") or []
    if org:
        rows = await _agency_rows(rows, org)
        if rows is None:
            return {"available": False, "reason": "not in the section's scope"}
        ia_rows = await _agency_rows(ia_rows, org) or []

    fam = _agg(rows, "family", keep_vendor_names=True)
    descs = data.get("descriptions") or {}
    bvb_by_fam = {}
    for r in rows:
        k = (r.get("build_vs_buy") or "").strip().lower()
        if k:
            bvb_by_fam.setdefault(r.get("family") or "", {}) \
                      .update({k: bvb_by_fam.get(r.get("family") or "", {}).get(k, 0) + 1})
    for f in fam.values():
        f["summary"] = (descs.get(f["key"]) or {}).get("summary", "")
        counts = bvb_by_fam.get(f["key"], {})
        ranked = sorted(counts.items(), key=lambda kv: -kv[1])
        # ⚠ `mixed` matters as much as the rating: it says this product's own
        # contracts were rated inconsistently by the classifier.
        f["replaceability"] = ranked[0][0] if ranked else ""
        f["replaceability_mixed"] = len(counts) > 1
    families = sorted(fam.values(), key=lambda a: -a["value"])
    real = [f for f in families if not f["is_generic"]]
    # "Bought through": the family's contract vendors plus notice awarded-to
    # vendors (#287's column, rolled up per family). Merged against the FULL
    # vendor_names list, then the list is dropped from the payload — resellers
    # carries the capped display names with the full counts beside them.
    notice_res, resellers_meta = await _notice_resellers()
    for f in real:
        f["resellers"] = resellers.merge(f.get("vendor_names") or [],
                                         notice_res.get(f["key"]))
    for f in families:
        f.pop("vendor_names", None)
    # ⭐ KIND AND FUNCTION PER FAMILY, so the Products index can carry them as
    # columns on the one table instead of as two sections a reader scrolls to.
    # ⚠ FAMILY-level class, from the same `classes` map the class rollup reads --
    # not the product-grain dominant the family PAGE resolves through
    # licenseclass.mix(), which needs that family's rows and this rollup no
    # longer holds them. The two agree on every family without a product
    # override (811 of 814); on the three with one, the family page states the
    # mix and this column shows the family answer, which is what the seed says.
    # ⚠ Labels are SERVED from the vocabulary seed, never mapped in a view --
    # that map has been stale in three views at once before.
    cap_labels = _capability_labels()
    classes_map = data.get("classes") or {}
    legacy_lines = {}
    for r in data["rows"]:
        legacy_lines.setdefault(r.get("family") or "", set()).add(r.get("product_line") or r.get("family") or "")
    for f in real:
        # ⚠ Editorial, not classifier-derived -- a claim about the technology ERA.
        # Surfaced per family so the separate "mainframe tail" table (which said
        # nothing the family row could not) could be retired.
        # ⚠ Keyed on PRODUCT LINES since families became publishers (Group H): IBM is
        # one publisher, and only its mainframe line is legacy, so a publisher is flagged
        # only when EVERY one of its lines is.
        f["legacy"] = bool(legacy_lines.get(f["key"])) and legacy_lines[f["key"]] <= _LEGACY_FAMILIES
        fc = classes_map.get(f["key"]) or {}
        f["purchase_class"] = fc.get("class", "")
        f["class_tier"] = fc.get("tier", "")
        cap = fc.get("capability", "")
        f["capability"] = cap
        f["capability_label"] = (cap_labels.get(cap, cap) if cap and cap != _OTHER_CAPABILITY
                                 else (_OTHER_CAPABILITY_LABEL if cap else ""))

    total_value = sum(r["value"] for r in rows)
    by_year = _by_year(rows)
    award_by_year = _award_by_year(rows)
    function_by_year = _function_by_year(rows, data.get("classes") or {})
    # ⚠ Not in an agency slice: the paid series is ONE cached scan over the
    # whole universe's contract ids, aggregated by fiscal year only, so it would
    # publish the city's spend under an agency's name.
    spend_by_year = ({"suppressed": "agency slice: the paid series is citywide only"}
                     if org else await _spend_by_year(rows))
    # ⚠ Every list below is computed IN FULL and sliced only where the payload is
    # capped, with the full length carried in `totals`. Reading a count off a
    # truncated list is the "count before you cap" defect this codebase already
    # paid for once in _agg.
    # ⚠ ONE rule, applied per row, with the count derived from the flags rather than
    # from a second expression. The page used to carry a separate "One product, many
    # separate contracts" table that was a filtered re-sort of this very list; it is
    # now a badge and a filter on the one table, so the two can no longer disagree
    # about which families qualify.
    for f in real:
        f["consolidation_candidate"] = (
            f["agencies"] >= _FAMILY_FRAG_MIN_AGENCIES
            and f["contracts"] >= _FAMILY_FRAG_MIN_CONTRACTS)
    frag_all = sorted([f for f in real if f["consolidation_candidate"]],
                      key=lambda a: (-a["agencies"], -a["contracts"]))
    methods_all = sorted(_agg(rows, "procurement_method").values(),
                         key=lambda a: -a["contracts"])
    agency_all = sorted(_agg(rows, "agency").values(), key=lambda a: -a["value"])
    vendor_all = sorted(_agg(rows, "vendor_name").values(), key=lambda a: -a["value"])
    caps_all = _capability_rollup(rows, data.get("classes") or {})
    # ⚠ Buying off an already-competed federal or state schedule. The page says so
    # in prose, and used to say it with a hardcoded "138" that had drifted to 149.
    intergov = sum(1 for r in rows
                   if procmethod.route(r.get("procurement_method")).lower()
                   .startswith("intergovernmental"))
    # ⚠ Read from `data`, never merged into `rows`. See _load()'s pipeline note.
    pipe_rows = data.get("pipeline") or []
    money = _money(rows)

    payload = {
        "available": True,
        "grouped": data["grouped"],
        "summary": {
            "contracts": len(rows),
            # Licence contracts still in approval: NOT in `contracts` or any figure here,
            # stated beside it (see _load). Same agency slice as the rows.
            "in_approval": _in_approval_summary(ia_rows),
            # ⚠ COMMITTED money: `value` is 0 on a master agreement. The masters'
            # registered amount and the paid floor are their own keys, in `money`.
            "total_value": sum(r["value"] for r in rows),
            "money": money,
            "expiring": sum(1 for r in rows if r["expiring"]),
            "expiring_value": sum(_amt(r) for r in rows if r["expiring"]),
            # ⚠ What the tile prints: see _expiring_split.
            **_expiring_split(rows),
            "agencies": _n_agencies(rows),
            "vendors": _n_vendors(rows),
            "families": len(real),
            "generic_contracts": sum(1 for r in rows if r.get("is_generic")),
            "generic_value": sum(r["value"] for r in rows if r.get("is_generic")),
            "non_competitive": sum(1 for r in rows if r["no_competition"]),
            "ai_models": sorted({r.get("ai_model") for r in rows if r.get("ai_model")}),
            # ⚠ Contracts NOT known to have ended, derived by subtraction from the
            # calendar's own `ended` bucket rather than recomputed -- two
            # independent definitions of "active" on one page is how the two
            # expiring figures came to disagree. Rows with no usable end date
            # count as active here, and the page's label says so.
            "active_contracts": len(rows) - by_year["ended"]["contracts"],
            "active_value": total_value - by_year["ended"]["value"],
            # Hand-reviewed coverage, measured. See _reviewed().
            "reviewed": _reviewed(real, data.get("classes") or {}, total_value),
            "intergov_contracts": intergov,
            # See the ambiguity probe in _load(): how much the one-row-per-contract
            # choice is actually deciding.
            "ambiguity": data.get("ambiguity", {}),
        },
        # ⚠ Full length of every list the payload truncates, so the page can say
        # "top 25 of 88" instead of implying it shows everything. Computed from
        # the unsliced lists above.
        # The thresholds behind the consolidation badge, served so the page can state
        # the rule it is applying instead of hardcoding "3-agency, 3-contract".
        "consolidation_rule": {"min_agencies": _FAMILY_FRAG_MIN_AGENCIES,
                               "min_contracts": _FAMILY_FRAG_MIN_CONTRACTS},
        # The "Bought through" column's sources, measured — the page words its
        # note from these rather than typing "531 notices" as a literal. When
        # `available` is False the notice half never loaded and the view must
        # describe the column as contract vendors only.
        "resellers_meta": resellers_meta,
        "totals": {
            "families": len(real),
            # ⚠ Still served, and still measured on the unsliced list. The page no
            # longer renders `fragmented` as its own table — it renders this COUNT
            # beside the merged table and flags the rows — but an API consumer may
            # still want the shortlist.
            "fragmented": len(frag_all),
            "by_method": len(methods_all),
            "by_agency": len(agency_all),
            "by_vendor": len(vendor_all),
            "by_capability": len(caps_all),
        },
        # Concentration: what share of all licence value the top families hold.
        # ⚠ COMMITTED, so a master agreement counts $0 here: Microsoft, paid $395M in
        # FY2026, sat below 1% while NICE read "largest" at 12.1%. Still served for
        # API consumers; the page renders `concentration_paid`.
        "concentration": _concentration(real, total_value),
        # ⭐ THE STRIP'S BASIS (owner, 2026-10-16): the last full FY's paid, both
        # routes, the same number the families table is ranked by, so the strip's
        # largest family is the table's first row. Denominator is ALL licence
        # payments that year, unidentified purchases included, exactly as committed
        # concentration divides by all committed value. {} while the scan is cold:
        # the page then shows the committed strip and says so.
        "concentration_paid": ({} if money.get("paid_last_fy") is None else
                               _concentration(real, money["paid_last_fy"], key="paid_last_fy")),
        # ⚠ NOT capped. It was `real[:60]` of 434 while the section header said
        # "Product families by value" with no denominator, so 374 families simply
        # were not there. The page now paginates client-side instead.
        "families": real,
        "generic": next((f for f in families if f["is_generic"]), None),
        # Fragmentation: one product, many agencies, separate contracts. The
        # page's headline -- it is the question Checkbook cannot ask.
        # ⚠ Cut 30 -> 8. This table is a re-sorted subset of the family table
        # below it, duplicating its rows and its "bought as" lists; at 30 rows it
        # read as a second inventory rather than a shortlist. The family table is
        # now sortable, so the long version lives there and this stays a headline.
        "fragmented": frag_all[:8],
        "by_year": by_year,
        # Products with an open-source alternative, focused on what renews before
        # the horizon. TWO BANDS, never merged — only the curated one names a
        # replacement. See _oss_alternatives.
        "oss": _oss_alternatives(rows, real, data.get("candidates") or {},
                                 data.get("classes") or {},
                                 data.get("product_classes") or {}),
        # ⚠⚠ TWO SERIES, DELIBERATELY SEPARATE AND NEVER ADDED. `award_by_year` is
        # what the City COMMITTED, by the year a contract's term starts — lumpy, and
        # the only view in which the $573.8M Citywide Microsoft ELA appears at all.
        # `spend_by_year` is cash paid out, per fiscal year, and it is a FLOOR: a
        # master agreement carries no payments under its own id. Both carry what the
        # shared 10-year window dropped; see the docstrings.
        "award_by_year": award_by_year,
        # Awarded by start year, split by function (Products gap #3). Reconciles
        # with award_by_year year by year; see _function_by_year.
        "function_by_year": function_by_year,
        "spend_by_year": spend_by_year,
        # ⚠ How licences are actually bought. This exists because the single
        # "not competitively bid" figure is 100% and that is TRUE but misleading:
        # no licence used competitive sealed bid/proposal, yet 57% went through
        # the small-purchase route and 138 rode an already-competed federal GSA
        # schedule. Showing the breakdown instead of the headline percentage is
        # the difference between informing and insinuating.
        # ⚠ THESE THREE ARE SERVED IN FULL, and the caps that were here are gone
        # deliberately (owner decision 2026-09-15). They were `[:15]`/`[:25]`/`[:25]`
        # over 19 methods / 39 agencies / 408 vendors, disclosed as "top 25 of 408".
        # The section's tables now sort on click, and a client-side sort over a
        # capped list sorts THE CAP -- ascending by value on "top 25 of 408" reads
        # as the smallest vendors when it is the 25 largest, smallest first. That is
        # the `by_vendor` defect arriving through a sort control instead of a
        # heading. Serving the whole list is what makes the sort mean what it looks
        # like it means; 408 rows is a rounding error against this payload.
        # ⚠ `totals` below is UNCHANGED and still measured on the unsliced lists --
        # it now equals the served length, which costs nothing and keeps the
        # denominator machinery in place for anything capped in future.
        "by_method": methods_all,
        # Spend grouped by what kind of purchase it is. ⚠ This is the view that
        # surfaces the money the replaceability rating hides: AWS is $6.80M rated
        # `low`, two thirds the size of the entire `high` set.
        "by_class": _class_rollup(rows, data.get("classes") or {},
                                  data.get("product_classes") or {}),
        # ⚠ THE CROSS-AGENCY FUNCTION VIEW. Grouping by product answers "what do we
        # buy"; grouping by FUNCTION answers "how many different things do we buy to
        # do one job, and in how many agencies" -- which is the consolidation
        # question, and is invisible in any per-product view. Ranked by distinct
        # PRODUCTS per function, not by agency count: 29 network-security products
        # across 16 agencies is the finding, while office-productivity spans 18
        # agencies on 2 products (one Microsoft agreement) and is not fragmented.
        "by_capability": caps_all,
        "catalogue": data.get("catalogue") or {},
        "candidate_count": sum(len(v) for v in (data.get("candidates") or {}).values()),
        "by_agency": agency_all,
        "by_vendor": vendor_all,
        # ⚠ RETAINED FOR API CONSUMERS, no longer its own table on the page: every
        # family row now carries `legacy`, and a second table listing the same
        # families with the same numbers was duplication, not emphasis.
        "legacy": [f for f in real if f["legacy"]],
        # ⚠⚠ NOT PART OF ANY TOTAL ABOVE. See the pipeline query in _load().
        # `ceiling` is deliberately named -- these are maximum values on
        # agreements that are not registered and in most cases cover far more
        # than software (the $1.2B SHI vehicle is all citywide IT purchasing).
        # Calling it "value" beside a page whose headline is $1.37B would invite
        # exactly the addition this section exists to prevent.
        # ⚠⚠ THE AGGREGATE MOVED TO THE OVERVIEW (#247) and this key now says so
        # rather than publishing a second, narrower figure. `moved_to` is deliberate:
        # a consumer that used to read `count`/`ceiling` here gets a KeyError and goes
        # looking, instead of silently reading a number that no longer means what the
        # section publishes. The rows stay for the family-level title match.
        "pipeline": {
            "moved_to": "/oce/digital-reform/all -> pipeline",
            "reason": ("scoped to licence vendors this was 121 agreements; the "
                       "section-level figure covers the whole technology universe"),
            "rows_for_family_matching": len(pipe_rows),
        },
    }
    # ⚠⚠ DO NOT CACHE A PENDING PAYLOAD. The paid series is scanned in the background
    # (see `_spend_by_year`), so the first payload after a restart has `pending: true`
    # — caching that for 6h would hide the chart for 6h even though the scan finishes
    # in seconds. Rebuilding for the ~20s the scan takes costs 1.9s a request and
    # removes the race entirely; the alternative (clearing the cache from the
    # background task) can land BEFORE this line and be overwritten.
    if org:
        payload["agency"] = {"org_id": org, "in_scope": True}
    # How old the Paid-through-masters figures are, printed beside them (audit M9 follow-up).
    payload["as_of"] = await _master_as_of(rows)
    # ⚠ Never cached while payments are loading: the series AND every group's
    # `paid` would stay "loading" for the full 6h. The per-contract payments are
    # the contract's own, so an agency slice reads the same citywide map — and
    # starts the one scan if nothing has yet.
    if payload["summary"]["money"]["paid"] is None:
        await _spend_by_year(data["rows"])
    elif not (payload.get("spend_by_year") or {}).get("pending"):
        _CACHE[ckey] = (now, payload)
    return payload


def _paid_ids(acc, r):
    """Note one row's contract id (and, for a master, its id as a master) on a
    rollup accumulator, for _paid_fields."""
    nid = str(r.get("normalized_contract_id") or "").upper()
    if nid:
        acc.setdefault("_ids", set()).add(nid)
        if _is_m(r):
            acc.setdefault("_mids", {})[nid] = _lim(r)


def _paid_fields(acc):
    """Pop the ids _paid_ids noted and set `paid_last_fy` / `last_fy` / `paid_own`
    on the accumulator: the SAME two-route figure every family row carries (own
    contracts plus the orders under its masters, last full FY), so a function, a
    kind or an agency can be ranked by the number the families table is ranked by
    (2026-10-20: Office productivity was 52.3% of FY2026 paid and 0.8% of committed,
    and the function pie, ranked on committed, left it out)."""
    ids, mids = acc.pop("_ids", set()), acc.pop("_mids", {})
    acc.update(_two_routes(ids, mids, _paid_by_id()))


def _ranked(groups):
    """Rollup rows in RANKING order, for a list the api CAPS: by FY paid (both
    routes) once the payment scan has loaded, committed breaking ties; committed
    while it is cold. The api's mirror of App\\Custom\\FamilyRank — a capped list
    cut on committed would drop the master-bought rows before any page could
    re-rank them."""
    if _paid_last_fy() is None:
        return sorted(groups, key=lambda a: -(a.get("value") or 0.0))
    return sorted(groups, key=lambda a: (-(a.get("paid_last_fy") or 0.0), -(a.get("value") or 0.0)))


def _capability_rollup(rows, classes):
    """Function -> agencies, distinct products, contracts, value, paid_last_fy.

    ⚠ Generic-product families ARE included: the function is knowable from the
    contract text even when the product name is not, and excluding them hid the
    largest software-asset-management spend from this very view."""
    acc = {}
    for r in rows:
        cap = _row_capability(r, classes) or ""
        if not cap:
            continue
        a = acc.setdefault(cap, {"key": cap, "contracts": 0, "value": 0.0,
                                 "agencies": set(), "products": set()})
        a["contracts"] += 1
        a["value"] += r["value"]
        _paid_ids(a, r)
        if r.get("agency"):
            a["agencies"].add(_agency_id(r))
        if r.get("family"):
            a["products"].add(r["family"])
    labels = _capability_labels()
    out = []
    for a in acc.values():
        _paid_fields(a)
        a["agencies"] = len(a["agencies"])
        a["products"] = len(a["products"])
        a["label"] = labels.get(a["key"], a["key"])
        # Fragmentation = many products for one job across many agencies. Both
        # factors matter: 2 products across 18 agencies is a citywide agreement,
        # 29 products across 16 agencies is a consolidation opportunity.
        # ⚠ `other` is excluded: it is the abstention bucket, and you cannot
        # consolidate the functions you failed to identify. It was carrying the
        # badge AND sorting first, so the loudest row on the table was the one
        # row that means "we do not know".
        a["fragmented"] = (a["products"] >= _FRAG_MIN_PRODUCTS
                           and a["agencies"] >= _FRAG_MIN_AGENCIES
                           and a["value"] >= _FRAG_MIN_VALUE
                           and a["key"] != _OTHER_CAPABILITY)
        out.append(a)
    # ⚠ Keep only the strongest _FRAG_MAX_BADGED flags. See the constant.
    for a in sorted([x for x in out if x["fragmented"]],
                    key=lambda x: (-x["products"], -x["value"]))[_FRAG_MAX_BADGED:]:
        a["fragmented"] = False
    # ⚠ `other` sorts LAST regardless of size, matching how the class table
    # isolates "Not yet classified". Ranked by distinct products otherwise.
    return sorted(out, key=lambda a: (a["key"] == _OTHER_CAPABILITY,
                                      -a["products"], -a["value"]))


def _class_rollup(rows, classes, product_classes=None):
    """Value by purchase class, with the lever each one implies.

    ⚠ Resolved at PRODUCT grain with a family fallback (modules/licenseclass), so
    a family holding two kinds of purchase contributes to both buckets. Before
    that, one class per family sent $68.9M of Microsoft support into
    `software-licence` and asked it about open-source substitutes.

    ⚠ Unclassified rows are reported as their own bucket rather than folded into
    software-licence, because quietly defaulting them would overstate how much has
    actually been assessed.

    ⚠ This docstring used to say "most of the inventory is unclassified today".
    That is stale: measured 2026-09-16, unclassified is **2 families / $10.5M /
    0.6%** of value — the AI pass covers 812 of 814 families. What is thin is not
    coverage but REVIEW, and those are different claims. Do not read this bucket
    as a review backlog.
    ⚠ The figures above were `3 families / $10.4M / 0.8%` of 431 families when
    written on 2026-08-11; the inventory has since nearly doubled and the SHARE
    fell rather than rose. A coverage figure needs its denominator beside it."""
    out, _ = licenseclass.mix(rows, product_classes or {}, classes)
    # FY paid per kind, from the same per-row resolution mix() used: each contract
    # counts under the one class its product resolves to.
    paid_acc = {}
    for r in rows:
        k = licenseclass.resolve_row(r,
                                 product_classes or {}, classes)["class"] or "(unclassified)"
        _paid_ids(paid_acc.setdefault(k, {}), r)
    for a in out:
        p = paid_acc.get(a["key"], {})
        _paid_fields(p)
        a.update(p)
        a["families"] = len(a["families"])
        a["products"] = len(a["products"])
        # ⚠ `tiers` is a SET, and a set serialises in an order that varies between
        # processes — so this key flipped between ['auto','curated'] and
        # ['curated','auto'] on identical data. Harmless on the page (only `tier` is
        # rendered) but it makes a payload diff report differences that are not
        # changes, which is exactly the signal a diff exists to carry. Found while
        # diffing this payload before and after the vendor-id refactor: 14
        # "differences", all of them this.
        a["tiers"] = sorted(a["tiers"])
    return out


def _pipeline_for_family(family, pipeline):
    """Unregistered purchasing vehicles whose title names this product family.

    ⚠ A TITLE MATCH, and the page says so. These rows have no contract_id, so
    they never reached the classifier and carry no product identification at all
    -- the title is the only signal that exists. Showing the matched title beside
    the claim is what makes it checkable rather than asserted.

    ⚠ Requires 4+ characters to avoid matching an acronym inside an unrelated
    word, and the value is never added to the family's own total."""
    if not family or len(family) < 4:
        return []
    needle = family.upper()
    return [p for p in pipeline
            if needle in (p.get("contract_title") or "").upper()]


def _reviewed(families, classes, total):
    """Families whose purchase class was reviewed by hand, and their value share.

    ⚠⚠ COMPUTED, NEVER TYPED -- this exists because the typed version had already
    gone wrong on a live page. The note read "the largest 20 product families --
    88.0% of the value on this page -- have been reviewed by hand" as literal
    template text, while the page's OWN concentration strip, computed from the
    same payload, read 87.7% for the top 20 and the seed had grown to 38 curated
    rows. Three numbers in one paragraph, two of them stale, all of them
    presented with equal confidence.

    It also fixes what the sentence was actually claiming. "Top 20 families" is a
    proxy for "reviewed"; the real predicate is `tier='curated'` on the class
    row, which is the thing a version-controlled seed can evidence. Measuring the
    predicate directly means the claim cannot drift from the seed, and it grows
    truthfully as more families are curated.

    ⚠ Reads the FAMILY-level tier. Product-grain overrides refine a family that
    is already curated; they never make an unreviewed family reviewed."""
    curated = [f for f in families
               if (classes.get(f["key"]) or {}).get("tier") == "curated"]
    value = sum(f["value"] for f in curated)
    return {"families": len(curated), "value": value,
            "share": round(value / total * 100, 1) if total else 0.0}


def _concentration(families, total, key="value"):
    """Top-N share of `total` held by the largest families, ranked on `key`
    (committed `value` by default; `paid_last_fy` for the Products strip). A share
    of PRODUCT families -- one family can have several sellers, so this is not a
    vendor share."""
    if not total:
        return {}
    running, out = 0.0, {}
    for i, f in enumerate(sorted(families, key=lambda a: -(a.get(key) or 0.0)), 1):
        running += f.get(key) or 0.0
        if i in (1, 3, 5, 10, 20):
            out[f"top{i}"] = round(running / total * 100, 1)
    return out


# The one purchase class for which "could we replace this with open source?" is
# the right question. Asking it of hosting or a support tier answers "no" and
# hides the money (#the AWS case: $6.80M rated `low`, invisible everywhere).
_SUBSTITUTION_CLASS = "software-licence"


def _oss_alternatives(rows, families, candidates, classes, product_classes):
    """Products with an open-source alternative, focused on what renews soonest.

    Two BANDS, never merged, because they carry completely different evidential
    weight — the same discipline as `same_vendor` vs `co_terminating` on the
    contract page:

      * `curated` — a hand-reviewed candidate from license_replacement_candidate
        (tier='curated'), with its citation and government-adopter count. This
        band NAMES a specific product to move to. Measured 2026-08-21: 19 families
        / 22 contracts / $75.0M with a contract ending before the horizon.
      * `review` — the classifier rated the purchase `build_vs_buy = high` but no
        human has picked a replacement. This band names NOTHING; it is a queue of
        products worth a look.

    ⚠⚠ ONLY THE CURATED BAND MAY NAME AN OSS PRODUCT. That is #146's rule made
    structural: an unreviewed candidate cannot reach a page by omission, because
    the query that loads them is already scoped to tier='curated' and the review
    band never reads that table at all.

    ⚠ THE RATING IS SHOWN ONLY FOR `software-licence` PURCHASES. Asking "could the
    City build this?" of hosting or a support tier answers "no" and hides the
    money — AWS sat at $6.80M rated `low` and appeared in no replaceability view,
    against a whole `high` set of $10.13M. modules/licenseclass owns the class;
    this never re-derives it.
    """
    by_family = {f["key"]: f for f in families}
    cur_rows, review_rows, no_alternative = [], [], []
    seen_review = set()

    # Per family: what is expiring, and when.
    exp = {}
    for r in rows:
        if not r.get("expiring"):
            continue
        f = r.get("family") or ""
        if not f:
            continue
        e = exp.setdefault(f, {"contracts": 0, "value": 0.0, "soonest": "", "rows": []})
        e["contracts"] += 1
        e["value"] += _amt(r)
        e["rows"].append(r)
        ed = str(r.get("end_date") or "").strip()
        if len(ed) == 10 and (not e["soonest"] or ed[-4:] + ed[:5] < e["soonest"][-4:] + e["soonest"][:5]):
            e["soonest"] = ed

    for family, cands in (candidates or {}).items():
        f = by_family.get(family)
        e = exp.get(family)
        if not f or not e or e["contracts"] == 0:
            continue
        # ⚠⚠ A CURATED ROW CAN BE A REVIEWED *NEGATIVE*. 8 of 56 carry an empty
        # `candidate` with confidence 'none' — somebody looked and found no
        # credible open-source substitute. That is a real finding and is counted
        # below, but it must NOT sit in a table headed "with a named
        # alternative", where it renders as a blank cell and quietly breaks the
        # heading's promise. Shipped that way for one deploy; caught by reading
        # the rendered row rather than the payload.
        named = [c for c in cands if (c.get("candidate") or "").strip()]
        if not named:
            no_alternative.append({
                "family": family, "slug": f.get("slug", ""),
                "expiring_contracts": e["contracts"],
                "expiring_value": e["value"], **_expiring_split(e["rows"]),
            })
            continue
        best = named[0]
        cur_rows.append({
            "family": family, "slug": f.get("slug", ""),
            "value": f["value"], "contracts": f["contracts"],
            "expiring_contracts": e["contracts"], "expiring_value": e["value"],
            **_expiring_split(e["rows"]),
            "soonest_end": e["soonest"],
            "candidate": best.get("candidate", ""),
            # The product line the best candidate is about ("" = the whole publisher,
            # which has one line): owner ruling 5.
            "product_line": best.get("product_line", ""),
            "candidate_kind": best.get("candidate_kind", ""),
            "confidence": best.get("confidence", ""),
            "licence": best.get("licence", ""),
            "gov_adopters": best.get("gov_adopters"),
            "url": best.get("url", ""),
            "why": best.get("why", ""),
            "alternatives": len(cands),
        })

    for r in rows:
        family = r.get("family") or ""
        if not r.get("expiring") or family in (candidates or {}) or family in seen_review:
            continue
        if (r.get("build_vs_buy") or "").strip().lower() != "high":
            continue
        # ⚠ Class gate: see the docstring. modules/licenseclass is the ONE owner
        # of what kind of purchase a contract is — resolved at product grain with
        # a family fallback, never re-derived here.
        res = licenseclass.resolve_row(r,
                                   product_classes, classes)
        if (res.get("class") or "") != _SUBSTITUTION_CLASS:
            continue
        f = by_family.get(family)
        e = exp.get(family)
        if not f or not e:
            continue
        seen_review.add(family)
        review_rows.append({
            "family": family, "slug": f.get("slug", ""),
            "value": f["value"], "contracts": f["contracts"],
            "expiring_contracts": e["contracts"], "expiring_value": e["value"],
            **_expiring_split(e["rows"]),
            "soonest_end": e["soonest"],
        })

    # "Ordered by how much is up for renewal": committed money, never a ceiling
    # sorted in with it (a lone Microsoft master once led this list on $57M of
    # ceiling against $16.7M committed across the other eleven).
    for band in (no_alternative, cur_rows, review_rows):
        band.sort(key=lambda a: (-a["expiring_committed"], -a["expiring_ceiling"]))

    # Every family, not only those renewing: how much licence money has a
    # REVIEWED open-source alternative rated a strong match. Owner, 2026-10-02:
    # reviewed matches only -- the weekly auto matches never reach a page, not
    # even as a total (#146). 'partial' is "to be assessed", not a close match.
    strong = [f for f in families
              if any((c.get("candidate") or "").strip() and c.get("confidence") == "strong"
                     for c in (candidates or {}).get(f["key"], []))]
    reviewed_strong = {"families": len(strong),
                       "contracts": sum(int(f.get("contracts") or 0) for f in strong),
                       # committed money only; a master's registered amount is not spend
                       "value": sum(float(f.get("value") or 0) for f in strong)}

    def _tot(band):
        return {"families": len(band),
                "contracts": sum(a["expiring_contracts"] for a in band),
                "value": sum(a["expiring_value"] for a in band),
                **{k: sum(a[k] for a in band) for k in _SPLIT_KEYS}}
    return {
        "curated": cur_rows,
        "review": review_rows,
        "curated_total": _tot(cur_rows),
        "reviewed_strong": reviewed_strong,
        "review_total": _tot(review_rows),
        # Reviewed, and no credible substitute found — a finding, not a gap in
        # the review. Counted so the page can say it rather than looking as if
        # these products were never looked at.
        "no_alternative": no_alternative,
        "no_alternative_total": _tot(no_alternative),
        "horizon": licensewindow.HORIZON,
    }


def _by_year(rows):
    """Renewal calendar: licence contracts ending per year, future only.

    ⚠ Only counts rows with a parseable end date. `no_end_date` is reported
    alongside so a reader can see the denominator rather than assuming the
    calendar covers everything.

    ⚠⚠ AND `ended` IS REPORTED FOR THE SAME REASON, which is the bigger of the
    two. Contracts that already ended were dropped here in silence while still
    counting toward every headline figure on the page -- so a calendar showing
    262 contracts sat under a tile reading 948, and roughly three quarters of the
    inventory was invisible with nothing saying so. 72% of these contracts ended
    before 2026: this analysis is largely HISTORICAL, and a reader who takes the
    headline value as current exposure has been misled by an omission.

    The page renders `ended` as its own line. `ended`, `renewal_pending`, `no_end_date`
    plus the year rows must sum to the contract count -- a test pins that, so a
    future filter cannot quietly drop rows into a gap again."""
    acc, missing = {}, 0
    ended_contracts, ended_value = 0, 0.0
    pend = {"contracts": 0, "value": 0.0}
    # year -> {family: value}, so each row can name its own largest line. The
    # 2030 row is 97% one Microsoft agreement; without this it reads as a
    # broad-based $646.7M cliff.
    fams = {}
    for r in rows:
        y = r["end_year"]
        # RENEWAL PENDING is its own bucket, as on the Contracts calendar
        # (oce._calendar): its registered term has ended or is unknown and an
        # amendment in approval runs it on, so it is neither ended nor a future year.
        if r.get("renewal_pending"):
            pend["contracts"] += 1
            pend["value"] += r["value"]
            continue
        # ⚠⚠ ENDED IS THE ROW'S `ended` FLAG (licensewindow.is_ended, a FULL-DATE
        # test). This compared the END YEAR with this year, so a contract that ended in March
        # of this year sat among the future years: 1,296 ended against 1,552 by date,
        # and NICE read "2 of 4 end in a future year" with 3 already ended (P10).
        if r.get("ended"):
            ended_contracts += 1
            ended_value += r["value"]
            continue
        if not y:
            missing += 1
            continue
        a = acc.setdefault(y, {"year": y, "contracts": 0, "value": 0.0, "expiring": 0})
        a["contracts"] += 1
        a["value"] += r["value"]
        if r["expiring"]:
            a["expiring"] += 1
        f = r.get("family") or ""
        if f:
            fy = fams.setdefault(y, {})
            fy[f] = fy.get(f, 0.0) + r["value"]
    for a in acc.values():
        ranked = sorted(fams.get(a["year"], {}).items(), key=lambda kv: -kv[1])
        a["top_family"] = ranked[0][0] if ranked else ""
        a["top_family_value"] = ranked[0][1] if ranked else 0.0
    return {"years": sorted(acc.values(), key=lambda a: a["year"]),
            "no_end_date": missing,
            "ended": {"contracts": ended_contracts, "value": ended_value},
            "renewal_pending": pend}


# ------------------------------------------------------- awarded and paid, by year
# ⚠ ONE window for both charts, so they cannot disagree about how far back the page
# looks: the last N COMPLETE years plus the year in progress, reported separately.
# Owner decision 2026-08-13. Both series carry what the window dropped, because a
# capped chart with no denominator is the defect this page already paid for in
# `by_vendor` (25 of 88 rows under a heading that implied all of them).
_WINDOW_YEARS = 10

# Master agreement vs ordinary contract: ⚠ MEASURED, NOT ASSUMED: all 29 MA/MMA
# licence agreements carry ZERO payments under their own id ($727.4M), while 1,440
# of 1,572 ordinary contracts do. A master is a VEHICLE -- agencies buy against it
# on their own purchase orders, which carry their own ids -- so this is not a
# matching failure and the money is not lost, it is filed elsewhere.
#
# ⚠ THE RULE IS modules/contractkind's, the one owner (2026-09-25). This file used
# to carry its own `startswith(("MA", "MMA"))`, which would also have called any
# kind merely STARTING with "MA" a master; contractkind takes the whole leading
# alpha run. Measured before the move: the two agreed on all 2,155 M-prefixed ids
# on prod (MMA 1,180, MA 975), so no figure moved; the second copy simply could.


def _window(buckets: dict, current: int):
    """Split year buckets into (complete-in-window, in-progress, dropped-as-too-old).

    Exhaustive by construction: every bucket lands in exactly one of the three, so
    the three plus `no_date` always account for the whole row set. A test pins it.
    """
    inside, partial, dropped = [], [], []
    for y in sorted(buckets):
        rec = buckets[y]
        if rec["year"] >= current:
            partial.append(rec)
        elif rec["year"] >= current - _WINDOW_YEARS:
            inside.append(rec)
        else:
            dropped.append(rec)
    return inside, partial, dropped


_TREND_TOP = 5


def _function_by_year(rows: list, classes: dict) -> dict:
    """AWARDED value by start year, split by FUNCTION (Products gap #3, 2026-09-25).

    ⚠⚠ THE SAME TWO RULES AS THE CHARTS BESIDE IT, so the stacks reconcile with
    them rather than being a third count: the year is parsed exactly as
    `_award_by_year` parses it, and the function is assigned exactly as
    `_capability_rollup` assigns it (the family's `capability`). So for every year
    `sum(values) + unassigned == _award_by_year`'s value, and a test pins it.

    ⚠ A COMMITMENT, NOT SPENDING, like `_award_by_year`: one renewal can BE a
    year (the $573.8M Microsoft ELA in 2025), so each year names its largest
    family, and the page must caption the chart as awarded.

    Series: the `_TREND_TOP` functions with the most value across the window,
    then the rest FOLDED into one "N other functions" series, then the
    classifier's abstention (`other`, "Function not identified") as its own
    series — a fold and an abstention are different claims. Rows with no
    function at all are NOT stacked; they are reported per year as `unassigned`,
    the same way the function pie reports what it does not show.
    """
    labels = _capability_labels()
    buckets = {}
    for r in rows:
        sd = str(r.get("start_date") or "").strip()
        y = sd[-4:] if len(sd) == 10 and sd[-4:].isdigit() else ""
        if not y:
            continue
        v = float(r.get("value") or 0)
        b = buckets.setdefault(int(y), {"year": int(y), "label": y, "value": 0.0,
                                        "by": {}, "unassigned": 0.0, "fams": {}})
        b["value"] += v
        cap = _row_capability(r, classes) or ""
        if cap:
            b["by"][cap] = b["by"].get(cap, 0.0) + v
        else:
            b["unassigned"] += v
        f = r.get("family") or ""
        if f:
            b["fams"][f] = b["fams"].get(f, 0.0) + v
    current = int(time.strftime("%Y"))
    inside, partial, dropped = _window(buckets, current)
    if not inside:
        return {"available": False}
    totals = {}
    for b in inside:
        for k, v in b["by"].items():
            totals[k] = totals.get(k, 0.0) + v
    ranked = [k for k, _ in sorted(totals.items(), key=lambda kv: -kv[1]) if k != _OTHER_CAPABILITY]
    top, folded = ranked[:_TREND_TOP], ranked[_TREND_TOP:]
    series = [{"key": k, "label": labels.get(k, k), "kind": "function"} for k in top]
    if folded:
        series.append({"key": "__fold__", "label": f"{len(folded)} other functions", "kind": "fold"})
    if _OTHER_CAPABILITY in totals:
        series.append({"key": _OTHER_CAPABILITY, "label": _OTHER_CAPABILITY_LABEL, "kind": "abstention"})
    years = []
    for b in inside:
        vals = {k: b["by"].get(k, 0.0) for k in top}
        if folded:
            vals["__fold__"] = sum(b["by"].get(k, 0.0) for k in folded)
        if _OTHER_CAPABILITY in totals:
            vals[_OTHER_CAPABILITY] = b["by"].get(_OTHER_CAPABILITY, 0.0)
        ranked_f = sorted(b["fams"].items(), key=lambda kv: -kv[1])
        years.append({"year": b["year"], "label": b["label"], "value": b["value"],
                      "values": vals, "unassigned": b["unassigned"],
                      "top_family": ranked_f[0][0] if ranked_f else "",
                      "top_family_value": ranked_f[0][1] if ranked_f else 0.0})
    return {
        "available": True,
        "series": series,
        "years": years,
        "unassigned": sum(y["unassigned"] for y in years),
        "window_years": _WINDOW_YEARS,
        # What the window cut, as the other two series report it.
        "dropped": {"value": sum(b["value"] for b in dropped), "before": current - _WINDOW_YEARS},
        # the year in progress is left off, as the awarded chart's bars treat it
        "partial_year": partial[0]["label"] if partial else None,
    }


def _award_by_year(rows: list) -> dict:
    """AWARDED value by the year each contract's term starts.

    ⚠⚠ THIS IS A COMMITMENT, NOT SPENDING, and the two must never be read as one
    series: 2025 reads $794.1M almost entirely because of a single $573.8M Microsoft
    renewal. That lumpiness is exactly why the paid series exists beside it -- and
    conversely this chart is the ONLY place the ELA appears at all, because a master
    agreement carries no payments under its own id.

    ⚠ `top_family` per year is served for the same reason the renewal calendar serves
    it: a $794.1M bar with no subject reads as a broad-based surge rather than as one
    agreement.
    """
    buckets, fams = {}, {}
    no_date_c, no_date_v = 0, 0.0
    for r in rows:
        sd = str(r.get("start_date") or "").strip()
        y = sd[-4:] if len(sd) == 10 and sd[-4:].isdigit() else ""
        v = float(r.get("value") or 0)
        if not y:
            no_date_c += 1
            no_date_v += v
            continue
        b = buckets.setdefault(int(y), {"year": int(y), "label": y, "contracts": 0,
                                        "value": 0.0, "authorized_limit": 0.0, "masters": 0})
        b["contracts"] += 1
        b["value"] += v
        # The master agreements awarded that year, stated beside the bar, never in it.
        b["authorized_limit"] += float(_lim(r) or 0)
        b["masters"] += 1 if _is_m(r) else 0
        f = r.get("family") or ""
        if f:
            fams.setdefault(int(y), {})
            fams[int(y)][f] = fams[int(y)].get(f, 0.0) + v
    for y, b in buckets.items():
        ranked = sorted(fams.get(y, {}).items(), key=lambda kv: -kv[1])
        b["top_family"] = ranked[0][0] if ranked else ""
        b["top_family_value"] = ranked[0][1] if ranked else 0.0

    current = int(time.strftime("%Y"))
    inside, partial, dropped = _window(buckets, current)
    return {
        "available": bool(inside or partial),
        "years": inside,
        "partial": partial,
        "total": sum(b["value"] for b in inside),
        "total_all": sum(b["value"] for b in buckets.values()) + no_date_v,
        "authorized_limit": sum(b["authorized_limit"] for b in inside),
        "masters": sum(b["masters"] for b in inside),
        # ⚠ What the window hides, so the page can say it rather than imply
        # completeness.
        "dropped": {"contracts": sum(b["contracts"] for b in dropped),
                    "value": sum(b["value"] for b in dropped),
                    "before": (current - _WINDOW_YEARS)},
        "no_date": {"contracts": no_date_c, "value": no_date_v},
        "window_years": _WINDOW_YEARS,
    }


# ---------------------------------------------------------------- actual spend
# The Checkbook lake refreshes weekly (Sun 02:00), so a day-long cache is already
# far tighter than the data moves. Kept separate from the 6h payload cache so the
# page can recompute its Postgres aggregates without re-running a lake scan.
_SPEND_CACHE = {"ts": 0.0, "data": None, "paid_by_id": None, "paid_last_fy": None, "paid_by_id_fy": None,
                "payee_by_order": None}

# ⚠⚠ WHAT WAS BOUGHT UNDER EACH MASTER AGREEMENT. Purchases under a master go on
# delivery/purchase orders under the buying agency's ids, and the payment record
# names only the order; `refresh_master_orders.py` asks Checkbook for each order's
# `parent_contract_id`. {master id: [order ids]} plus Checkbook's own
# spent-to-date per master, the figure every master is reconciled against.
_MASTER_ORDERS = {"available": False, "children": {}, "cb": {}, "order_agency": {}, "cb_only": set()}
# A master counts as MEASURED only when its orders' payments reach this share of
# Checkbook's spent-to-date. Dry run 2026-09-29: Microsoft 98-100%, LexisNexis
# 86-90%, Gartner 2019 0%. Below it the product keeps "Not measurable".
_MASTER_PAID_MIN_COVERAGE = 0.8


async def _load_master_orders(master_ids):
    """Fill _MASTER_ORDERS for these masters. Missing tables (the job has never
    run) leave every master unmeasured — the page then says "Not measurable",
    exactly as before the map existed."""
    global _MASTER_ORDERS
    ids = sorted({str(i).upper() for i in master_ids})
    try:
        kids = await PostgresModelAsync.select_safe(
            "SELECT parent_contract_id AS m, order_id AS o, agency AS a FROM checkbook_order_parent "
            "WHERE found AND parent_contract_id = ANY($1::text[])", [ids]) or []
        cb = await PostgresModelAsync.select_safe(
            "SELECT master_id AS m, found, cb_spent_to_date AS spent, cb_current_amount AS amount, "
            "checked_at FROM checkbook_master_spent "
            "WHERE master_id = ANY($1::text[])", [ids]) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] master-order map unavailable: %s", exc_str(exc))
        _MASTER_ORDERS = {"available": False, "children": {}, "cb": {}, "order_agency": {}, "cb_only": set()}
        return
    children, order_agency = {}, {}
    for r in kids:
        children.setdefault(r["m"], []).append(r["o"])
        order_agency[r["o"]] = (r.get("a") or "").strip()
    cbm = {r["m"]: {"found": bool(r["found"]),
                    "spent": (float(r["spent"]) if r["spent"] is not None else None),
                    "amount": (float(r["amount"]) if r["amount"] is not None else None),
                    "checked": (str(r.get("checked_at"))[:10] if r.get("checked_at") else None)}
           for r in cb}
    # ⚠⚠ THE CHECKBOOK-ONLY MASTERS (owner, 2026-09-30, option 1): Checkbook's own
    # spent-to-date gives their all-years Paid while their orders are traced night by night
    # for the by-year figures. `cb_only` marks them for _paid_coverage. Their FIGURES come
    # from checkbook_master_spent above, never checkbook_masters' own columns: those were
    # written once on 2026-09-30 and never refreshed (audit M4, test_master_sources.py).
    cb_only = set()
    try:
        if await _table_exists("checkbook_masters"):
            for r in await PostgresModelAsync.select_safe(
                    "SELECT contract_id AS m FROM checkbook_masters "
                    "WHERE NOT in_passport AND contract_id = ANY($1::text[])", [ids]) or []:
                cb_only.add(r["m"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] checkbook_masters list unavailable: %s", exc_str(exc))
    _MASTER_ORDERS = {"available": True, "children": children, "order_agency": order_agency,
                      "cb": cbm, "cb_only": cb_only}


def _limits_from_checkbook(rows):
    """Where PASSPort lists a master agreement at $0 and Checkbook records an amount,
    the registered amount is CHECKBOOK'S (owner decision, 2026-09-29), and says so.

    ⚠ Measured: the previous Citywide Microsoft ELA (MA1-858-20211200826) is $0 in
    PASSPort and $357.3M in Checkbook; two LexisNexis masters and Gartner's 2019
    agreement read the same way. `amount` moves with it, so the expiring split and
    the coverage statement use the same figure; `limit_source` records which."""
    for r in rows:
        if not r.get("is_master"):
            continue
        r["limit_source"] = "passport"
        if r.get("amount"):
            continue
        cb = _MASTER_ORDERS["cb"].get(str(r.get("normalized_contract_id") or "").upper()) or {}
        if cb.get("found") and (cb.get("amount") or 0) > 0:
            r["amount"] = r["authorized_limit"] = float(cb["amount"])
            r["limit_source"] = "checkbook"


def _checkbook_checked(r):
    """The day Checkbook was asked for this row's registered amount, or '' where the
    amount is PASSPort's."""
    if not _is_m(r) or (r.get("source") != "checkbook" and r.get("limit_source") != "checkbook"):
        return ""
    cb = _MASTER_ORDERS["cb"].get(str(r.get("normalized_contract_id") or "").upper()) or {}
    return cb.get("checked") or ""


def _two_routes(ids, mids, paid_by_id):
    """The two ways a product is bought, stated side by side (owner, 2026-09-30):
    - `paid_own`: payments on the product's own contracts (ordinary + masters' own ids);
    - `paid_via_masters` (from _paid_coverage): the orders placed under its masters;
    - `paid_last_fy` / `last_fy`: both routes, in the last FULL fiscal year.
    Committed pairs with `paid_own`, the registered amount with `paid_via_masters`."""
    lf = _paid_last_fy()
    out = {"paid_own": (None if paid_by_id is None else sum(paid_by_id.get(i, 0.0) for i in ids)),
           "last_fy": (lf or {}).get("fy"), "paid_last_fy": None}
    if lf:
        by = lf.get("by_id") or {}
        orders = [o for m in mids for o in _MASTER_ORDERS["children"].get(str(m).upper(), [])]
        out["paid_last_fy"] = sum(by.get(i, 0.0) for i in ids) + sum(by.get(o, 0.0) for o in orders)
    return out


def _row_paid(r, paid_by_id):
    """(own, through its orders) for one contract row; masters only have orders."""
    if paid_by_id is None:
        return None, None
    nid = str(r.get("normalized_contract_id") or "").upper()
    own = paid_by_id.get(nid, 0.0)
    via = (sum(paid_by_id.get(o, 0.0) for o in _MASTER_ORDERS["children"].get(nid, []))
           if _is_m(r) else 0.0)
    return own, via


def _paid_coverage(mids_with_limits, paid_by_id):
    """Paid through a set of masters, and how complete it is.

    ⚠⚠ OWNER RULE (2026-09-30): ALWAYS SHOW PAID when there is a number, and say
    when it is known or suspected to be incomplete. So every traced order counts
    (a partly traced master's orders too), and the gap is stated beside it:
    - `masters_measured`: traced orders reach 80% of Checkbook's spent-to-date;
    - `masters_partial`: in Checkbook, traced below that; `paid_gap` is Checkbook's
      figure minus what was traced for them;
    - `masters_missing`: not in Checkbook's records at all; `missing_limit` is their
      registered amount (Microsoft's fifth master is $4K, next to $869M traced).
    `paid_complete` is true only when every master is measured."""
    out = {"paid_via_masters": 0.0 if paid_by_id is not None else None, "masters_measured": 0,
           "masters_partial": 0, "masters_missing": 0, "paid_gap": 0.0, "missing_limit": 0.0,
           "cb_master_spent": 0.0, "master_orders": 0, "masters_cb_total": 0, "masters_fy_untraced": 0}
    cb_only = _MASTER_ORDERS.get("cb_only") or set()
    for mid, limit in mids_with_limits.items():
        paid, n, spent, measured = _master_paid(mid, paid_by_id)
        cb = _MASTER_ORDERS["cb"].get(str(mid).upper()) or {}
        out["master_orders"] += n
        out["cb_master_spent"] += spent or 0.0
        # ⚠ A Checkbook-only master whose orders are not yet traced: its all-years Paid
        # is Checkbook's own spent-to-date (never less than what was traced), and it is
        # counted as untraced BY YEAR, which City spends and the chart then flag.
        if (not measured and str(mid).upper() in cb_only and cb.get("found")
                and spent is not None and spent > paid):
            if paid_by_id is not None:
                out["paid_via_masters"] += spent
            out["masters_cb_total"] += 1
            out["masters_fy_untraced"] += 1
            continue
        if paid_by_id is not None:
            out["paid_via_masters"] += paid
        if measured:
            out["masters_measured"] += 1
        elif _MASTER_ORDERS["available"] and cb.get("found") and spent is not None:
            out["masters_partial"] += 1
            out["paid_gap"] += max(spent - paid, 0.0)
        else:
            out["masters_missing"] += 1
            out["missing_limit"] += limit or 0.0
    out["paid_complete"] = out["masters_measured"] + out["masters_cb_total"] == len(mids_with_limits)
    return out


def _master_paid(master_id, paid_by_id):
    """(paid on its orders, orders, Checkbook spent-to-date, measured?) for one master."""
    mid = str(master_id or "").upper()
    kids = _MASTER_ORDERS["children"].get(mid, [])
    paid = sum(paid_by_id.get(o, 0.0) for o in kids) if paid_by_id else 0.0
    cb = _MASTER_ORDERS["cb"].get(mid) or {}
    spent = cb.get("spent")
    if not _MASTER_ORDERS["available"] or not cb.get("found") or spent is None:
        return paid, len(kids), spent, False
    measured = spent <= 0 or paid >= _MASTER_PAID_MIN_COVERAGE * spent
    return paid, len(kids), spent, measured


def _paid_by_id():
    """{normalized contract id: paid} from the cached payment scan, or None while it
    has not completed. Read-only; never starts a scan (`_spend_by_year` does)."""
    c = _SPEND_CACHE
    if c["data"] is None or (time.time() - c["ts"]) >= _SPEND_TTL:
        return None
    return c["paid_by_id"]


async def _master_as_of(rows) -> dict:
    """How old this payload's "paid through master agreements" figures are (audit M9 follow-up,
    2026-10-20): `masterfigures.as_of` over the masters among `rows`, the one shape every page
    prints through App\\Custom\\MasterFigures.

    ⚠ The ORDER payments here are not the master_paid job's: _paid_coverage sums them from
    this process's own lake scan (_SPEND_CACHE), so `orders_lake` is that scan's latest
    payment date and `orders_computed` the day it ran, both None while the scan is cold (the
    page then shows no order money to date). Checkbook's dates are checkbook_master_spent's."""
    ids = sorted({masterfigures.norm_id(r.get("normalized_contract_id")) for r in rows
                  if r.get("is_master") and r.get("normalized_contract_id")})
    out = await masterfigures.as_of(PostgresModelAsync, ids)
    c = _SPEND_CACHE
    warm = _paid_by_id() is not None
    lake = (c["data"] or {}).get("as_of") if warm else None
    out["orders_lake"] = str(lake)[:10] if lake else None
    out["orders_computed"] = time.strftime("%Y-%m-%d", time.localtime(c["ts"])) if warm else None
    return out


def _family_spend_by_year(rows):
    """What the City paid for one product in each fiscal year, both routes (owner,
    2026-09-30): {"years": [{fy, label, own, orders, paid}], "partial": {...}|None,
    "since": first fiscal year with a traced order} or None while payments load.
    Full years run from the first with a payment to the last FULL one; the year in
    progress is reported, not drawn, as on the Products page."""
    by_fy = _SPEND_CACHE.get("paid_by_id_fy") if _paid_by_id() is not None else None
    if by_fy is None:
        return None
    own, orders = set(), set()
    for r in rows:
        nid = str(r.get("normalized_contract_id") or "").upper()
        if not nid:
            continue
        own.add(nid)
        if _is_m(r):
            orders.update(_MASTER_ORDERS["children"].get(nid, []))
    tot = {}
    for ids, key in ((own, "own"), (orders - own, "orders")):
        for i in ids:
            for fy, p in (by_fy.get(i) or {}).items():
                t = tot.setdefault(fy, {"own": 0.0, "orders": 0.0})
                t[key] += p
    cur_fy = _fy_of(time.strftime("%Y-%m-%d")) or 0
    full = sorted(fy for fy, t in tot.items() if fy < cur_fy and (t["own"] or t["orders"]))
    def row(fy):
        t = tot.get(fy, {"own": 0.0, "orders": 0.0})
        return {"fy": fy, "label": f"FY{fy}", "own": t["own"], "orders": t["orders"],
                "paid": t["own"] + t["orders"]}
    years = [row(fy) for fy in range(full[0], cur_fy)] if full else []
    ords = [fy for fy, t in tot.items() if t["orders"]]
    return {"years": years,
            "partial": (row(cur_fy) if cur_fy in tot else None),
            "since": (min(ords) if ords else None)}


def _paid_last_fy():
    """{"fy": N, "by_id": {id: paid}} for the last full fiscal year, or None."""
    return _SPEND_CACHE.get("paid_last_fy") if _paid_by_id() is not None else None
_SPEND_TTL = 60 * 60 * 24


def _scan_spend_by_year(norm_ids: list, extra_ids: list = (), last_fy: int = 0) -> tuple:
    """Payments recorded against these contract ids, grouped by NYC fiscal year.

    ⚠ MATCHED ON THE RAW `contract_id`, NOT A NORMALIZING REGEX OR `upper()`.
    The lake already stores ids un-dashed and uppercase (0 rows differ from their
    upper(), all 18 years, measured 2026-11-12), so the ids (uppercased here) match
    the raw column exactly; wrapping the column in a function makes the predicate
    opaque to Parquet row-group statistics, the #160 defect that cost 10-34x on the
    contract page. Measured on a 3,835-id set over all years: 2.33s with
    `upper(contract_id)`, 1.76s raw, identical rows.

    ⚠ ONE materialized scan, aggregated three ways. The year series, the set of
    ids that were paid at all (needed for the coverage statement) and the newest
    real payment date are all the same rows; reading them separately would scan
    the lake three times.

    ⚠ `MAX(issue_date)` IS BOUNDED BY TODAY. The lake carries future-dated rows —
    measured, the FY2027 partition runs to 2027-03-27, seven months out — so an
    unbounded max would publish an "as of" date that has not happened yet.

    Blocking; must run under to_duckdb_thread. Returns (year_rows, paid_ids, as_of).
    """
    if not norm_ids:
        return [], [], None, {}, {}, {}, {}
    # `extra_ids` are the master agreements' orders: they feed the per-id map only.
    # The year series, the paid-id set and `as_of` stay on the page's own ids, so
    # the Paid chart and its coverage statement mean what they meant before.
    own = list(norm_ids)
    ext = sorted({str(x).upper() for x in extra_ids})
    allk = sorted(set(own) | set(ext))
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(all_years=True)
    try:
        # ⚠⚠ THE ID SETS TRAVEL AS ONE STRING EACH, split inside DuckDB (#1234 follow-up).
        # The masters' orders are ~718k ids: bound as a `VARCHAR[]` parameter, DuckDB's
        # Python client converts the list element by element, ~77s per list, and this
        # query bound two of them: 177.7s, holding the shared spending connection after
        # every restart while every other lake read queued behind it. One newline-joined
        # string converts at once; the same query took 22.4s, identical results
        # (measured 2026-11-12 on the real id sets). Ids never contain a newline.
        row = con.execute(
            f"WITH ida AS MATERIALIZED (SELECT unnest(string_split(?, chr(10))) AS k), "
            f"ido AS MATERIALIZED (SELECT unnest(string_split(?, chr(10))) AS k), "
            f"ide AS MATERIALIZED (SELECT unnest(string_split(?, chr(10))) AS k), "
            f"p AS MATERIALIZED ("
            f"  SELECT TRY_CAST(fiscal_year AS INT) AS fy, upper(contract_id) AS k, "
            f"         TRY_CAST(check_amount AS DOUBLE) AS amt, issue_date, payee_name "
            f"  FROM read_parquet({files}) "
            f"  WHERE contract_id IS NOT NULL AND fiscal_year IS NOT NULL AND {spendgrain.CITY_PAYMENT} "
            f"    AND contract_id IN (SELECT k FROM ida)"
            f"), o AS (SELECT * FROM p WHERE k IN (SELECT k FROM ido))"
            f", y AS ("
            f"  SELECT fy, COALESCE(SUM(amt), 0) AS paid, COUNT(*) AS payments, "
            f"         COUNT(DISTINCT k) AS contracts FROM o GROUP BY fy"
            f") SELECT "
            f"  (SELECT list({{'fy': fy, 'paid': paid, 'payments': payments, "
            f"                 'contracts': contracts}} ORDER BY fy) FROM y), "
            f"  (SELECT list(DISTINCT k) FROM o), "
            f"  (SELECT MAX(issue_date) FROM o WHERE issue_date <= ?), "
            f"  (SELECT map(list(k), list(paid)) FROM (SELECT k, COALESCE(SUM(amt), 0) AS paid FROM p GROUP BY k)), "
            # The last FULL fiscal year, per id: "what was paid in a year" for the
            # family page, across both routes (own contracts and masters' orders).
            f"  (SELECT map(list(k), list(paid)) FROM (SELECT k, COALESCE(SUM(amt), 0) AS paid FROM p WHERE fy = ? GROUP BY k)), "
            # Every fiscal year, per id: the product page's spend-per-year chart
            # (owner, 2026-09-30), across both routes.
            f"  (SELECT map(list(k), list(ys)) FROM (SELECT k, map(list(fy), list(paid)) AS ys "
            f"     FROM (SELECT k, fy, COALESCE(SUM(amt), 0) AS paid FROM p GROUP BY k, fy) GROUP BY k)), "
            # Each master ORDER's payee (2026-10-17, the master agreement page's "Who was
            # paid"): the payee it paid most, often a reseller rather than the master's
            # vendor. Orders only: the page's own contracts do not need it. A TIE on the
            # amount goes to the first name alphabetically: `arg_max` picked either one,
            # so the page could name a different payee after each restart (1 order of
            # 679,079 on 2026-11-12).
            f"  (SELECT map(list(k), list(py)) FROM (SELECT k, "
            f"     first(payee_name ORDER BY s DESC NULLS LAST, payee_name NULLS LAST) AS py FROM "
            f"     (SELECT k, payee_name, SUM(amt) AS s FROM p WHERE k IN (SELECT k FROM ide) "
            f"      GROUP BY k, payee_name) GROUP BY k))",
            ["\n".join(allk), "\n".join(own), "\n".join(ext), time.strftime("%Y-%m-%d"), int(last_fy)],
        ).fetchone()
    finally:
        con.close()
    return ((list(row[0] or []), list(row[1] or []), row[2],
             {str(k): float(v or 0) for k, v in dict(row[3] or {}).items()},
             {str(k): float(v or 0) for k, v in dict(row[4] or {}).items()},
             {str(k): {int(fy): float(p or 0) for fy, p in dict(ys or {}).items()}
              for k, ys in dict(row[5] or {}).items()},
             {str(k): str(v or "") for k, v in dict(row[6] or {}).items()})
            if row else ([], [], None, {}, {}, {}, {}))


_spend_populating = False


async def _spend_by_year(rows: list) -> dict:
    """NON-BLOCKING accessor. Returns the cached series when fresh, otherwise starts a
    one-shot background scan and reports `pending`.

    ⚠⚠ MEASURED, AND THE REASON THIS IS NOT AWAITED: with the scan on the request
    path, a cold `/oce/licenses` went **1.9s -> 17.8s** over HTTP — past the 15s
    timeout in `ProcurementController`, so the whole page would have fallen back to
    "License analysis is not available right now" on the first load after every
    restart (including the 04:00 cron). The in-process measurement was 4.9s and did
    NOT surface that: the api's persistent DuckDB connection, the 18-partition glob
    and the container's memory cap are all outside a bare `duckdb.connect()`.
    **Time the endpoint over HTTP, not the function.**

    Same shape as `oce._get_digital_spend_map`, for the same reason.
    """
    global _spend_populating
    c = _SPEND_CACHE
    if c["data"] is not None and (time.time() - c["ts"]) < _SPEND_TTL:
        return c["data"]
    if not _spend_populating:
        _spend_populating = True
        asyncio.create_task(_populate_spend_by_year(rows))
    # ⚠ `pending` is NOT the same as `available: false`: the page says the payments
    # are still loading rather than silently omitting a section, and the awarded
    # chart — pure Postgres — renders either way.
    return {"available": False, "pending": True,
            "reason": "the payment scan is still running"}


async def _populate_spend_by_year(rows: list) -> None:
    global _spend_populating
    try:
        out = await _build_spend_by_year(rows)
        if out.get("available"):
            # ⚠ The per-id map is kept OUT of the served series (1,400+ ids).
            _SPEND_CACHE["paid_by_id"] = out.pop("_paid_by_id", None)
            _SPEND_CACHE["paid_last_fy"] = out.pop("_paid_last_fy", None)
            _SPEND_CACHE["paid_by_id_fy"] = out.pop("_paid_by_id_fy", None)
            _SPEND_CACHE["payee_by_order"] = out.pop("_payee_by_order", None)
            _SPEND_CACHE["data"], _SPEND_CACHE["ts"] = out, time.time()
        logger.info("[licenses] spend-by-year ready (%d years)", len(out.get("years") or []))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] spend-by-year failed: %s", exc_str(exc))
    finally:
        _spend_populating = False


async def _build_spend_by_year(rows: list) -> dict:
    """What the City actually PAID against these licence contracts, per fiscal year.

    ⚠⚠ THIS IS A FLOOR, NOT THE LICENCE BILL, and the page has to say so. Payments
    are keyed on the contract id, and a CITYWIDE MASTER agreement is not what
    agencies pay against — they raise their own purchase orders, which carry their
    own ids. Measured: 161 of 1,601 contracts have no payment at all and they carry
    $749.3M (42%) of the awarded value, led by the **$573.8M Citywide Microsoft ELA
    at zero payments**, while the City has in fact paid DELL MARKETING $1,857.5M
    across 29,822 contract ids. The money is emphatically there; it is not under
    this id. `coverage` carries every figure needed to state that, and names the
    largest unmatched contract rather than leaving a reader to hunt for the reason
    a percentage is low.

    ⚠ The sum is over CITY payments only (modules/spendgrain): a prime-reported
    sub-vendor row is the prime's money passed on, never a second payment.

    ⚠ SUM(check_amount) is deliberately NOT deduplicated. 666 of 8,273 rows are
    exact duplicates and an earlier draft of this work "corrected" for them —
    scored against `checkbook_contract_meta.spent_to_date`, which is CheckbookNYC's
    OWN per-contract figure, the plain sum matches on 159 of 183 contracts and
    every dedup rule tried is worse (155, 152, 104). The apparent duplication is
    how Checkbook accounts, and the plain sum is also what the contract page, the
    vendor profile and the queue's utilisation flag already publish — a different
    rule here would make this chart disagree with all three.

    ⚠ The current fiscal year is EXCLUDED from `years` and reported in `partial`,
    never dropped: a partial year renders as a collapse, and `_by_year` on this
    same page has already been through the version where rows fell into a gap
    nothing reconciled. `years` + `partial` + `dropped` == `total_all`, and a test
    pins it.

    ⚠ Runs in the BACKGROUND (see `_spend_by_year`), so it may take as long as the
    lake needs without touching the page's response time.
    """
    # ⚠ Keyed on the NORMALIZED id, which is what the lake can be matched on — and
    # two contract_ids can normalize together, so take the larger value rather than
    # adding them: `rows` is already one row per contract_id, so a sum here would
    # double a contract that merely dashes differently.
    value_of, row_of = {}, {}
    for r in rows:
        k = str(r.get("normalized_contract_id") or "").upper()
        if not k:
            continue
        # The RAW amount: this is the coverage statement ("29 masters, $727M, none
        # paid"), which is about contract size, not committed money.
        v = _amt(r)
        if v >= value_of.get(k, -1):
            value_of[k], row_of[k] = v, r
    ids = sorted(value_of)

    try:
        extra = [o for kids in _MASTER_ORDERS["children"].values() for o in kids]
        last_fy = (_fy_of(time.strftime("%Y-%m-%d")) or 0) - 1
        year_rows, paid_ids, as_of, paid_by_id, paid_last_fy, paid_by_id_fy, payee_by_order = \
            await to_duckdb_thread(_scan_spend_by_year, ids, extra, last_fy)
    except Exception as exc:  # noqa: BLE001
        # Degrade to a hidden section, never to a wrong series.
        logger.warning("[licenses] spend-by-year scan failed: %s", exc_str(exc))
        return {"available": False, "reason": "the spending lake could not be read"}

    cur_fy = _fy_of(time.strftime("%Y-%m-%d")) or 0
    buckets = {}
    for y in year_rows:
        fy = int(y["fy"])
        buckets[fy] = {"year": fy, "fy": fy, "label": f"FY{fy}",
                       "paid": float(y["paid"] or 0),
                       "payments": int(y["payments"] or 0),
                       "contracts": int(y["contracts"] or 0)}
    # ⚠⚠ BOTH ROUTES, like City spends and the families table (2026-10-20): the bars
    # drew the licences' own contract ids only, so FY2026 read $193.4M beside a strip
    # of $756.0M, the $562.6M of orders under master agreements missing. `own` is the
    # old figure, `orders` the traced orders (never an id already counted as own), and
    # `paid` their sum; `payments` / `contracts` stay the own ids'. The coverage
    # statement below is unchanged: it is about the contracts' own ids.
    own_ids = set(ids)
    orders_by_fy = {}
    for o in {str(x).upper() for x in extra} - own_ids:
        for fy, p in (paid_by_id_fy.get(o) or {}).items():
            orders_by_fy[int(fy)] = orders_by_fy.get(int(fy), 0.0) + float(p or 0)
    for fy, p in orders_by_fy.items():
        b = buckets.setdefault(fy, {"year": fy, "fy": fy, "label": f"FY{fy}", "paid": 0.0,
                                    "payments": 0, "contracts": 0})
        b["orders"] = p
    for b in buckets.values():
        b["own"] = b["paid"]
        b["orders"] = b.get("orders", 0.0)
        b["paid"] = b["own"] + b["orders"]
    # ⚠ The SAME window helper and the same constant as the award series, so the two
    # charts on this page cannot disagree about how far back it looks. A fiscal year
    # is labelled by its END year, so FY2017 begins in calendar 2016 — the two charts
    # therefore start in the same calendar year despite the different labels.
    years, partial, dropped = _window(buckets, cur_fy)

    paid = {str(k).upper() for k in paid_ids}
    unmatched = [k for k in ids if k not in paid]
    # ⚠ Name the largest contract with no payment. A bare "58% of value" invites
    # the reader to assume a matching bug; the answer is one $573.8M citywide
    # master, and saying so is the difference between a caveat and a mystery.
    biggest = None
    if unmatched:
        top = max(unmatched, key=lambda k: value_of[k])
        biggest = {"value": value_of[top],
                   "vendor": row_of[top].get("vendor_name") or "",
                   "title": row_of[top].get("contract_title") or ""}

    # ⚠⚠ THE ANSWER TO "IS THIS A MATCHING FAILURE?", MEASURED AND SERVED. Split by
    # id kind, all 29 master agreements have zero payments under their own id while
    # 1,440 of 1,572 ordinary contracts have them — so the gap is not a failed join,
    # it is what a master agreement IS. Computed per row, never typed, because the
    # counts move whenever the inventory does.
    kinds = {}
    for k, v in value_of.items():
        cid = row_of[k].get("contract_id")
        b = kinds.setdefault("master" if contractkind.is_master(cid) else "contract",
                             {"kind": "master" if contractkind.is_master(cid) else "contract",
                              "contracts": 0, "value": 0.0, "paid_contracts": 0,
                              "paid_value": 0.0})
        b["contracts"] += 1
        b["value"] += v
        if k in paid:
            b["paid_contracts"] += 1
            b["paid_value"] += v

    total_value = sum(value_of.values())
    out = {
        "available": bool(years or partial),
        "_paid_by_id": paid_by_id,
        "_paid_last_fy": {"fy": last_fy, "by_id": paid_last_fy},
        "_paid_by_id_fy": paid_by_id_fy,
        "_payee_by_order": payee_by_order,
        "years": years,
        # The fiscal year in progress. Reported, not rendered as a bar.
        "partial": partial,
        "total": sum(y["paid"] for y in years),
        "total_all": (sum(y["paid"] for y in years) + sum(y["paid"] for y in partial)
                      + sum(y["paid"] for y in dropped)),
        "dropped": {"paid": sum(y["paid"] for y in dropped),
                    "payments": sum(y["payments"] for y in dropped),
                    "before": (cur_fy - _WINDOW_YEARS)},
        "as_of": as_of,
        "current_fy": cur_fy,
        "window_years": _WINDOW_YEARS,
        "coverage": {
            "contracts": len(ids),
            "contracts_paid": len(paid & set(ids)),
            "value": total_value,
            "value_paid_contracts": sum(v for k, v in value_of.items() if k in paid),
            "unmatched_contracts": len(unmatched),
            "unmatched_value": sum(v for k, v in value_of.items() if k not in paid),
            "largest_unmatched": biggest,
            # master vs ordinary contract — the shape of the gap
            "by_kind": sorted(kinds.values(), key=lambda b: -b["value"]),
        },
    }
    # ⚠ The CACHE IS WRITTEN BY THE CALLER (`_populate_spend_by_year`), and only when
    # the scan actually produced years. Writing it here would cache an empty result
    # from a lake hiccup for a full day.
    return out


async def _alias_target(slug: str, rows):
    """The live slug a retired one now points at (license_family_alias), or None.
    Only a target that is live in THIS payload counts, so an alias can never send a
    reader to a page that 404s in turn. An absent table means no aliases yet."""
    try:
        got = await PostgresModelAsync.select_safe(
            "SELECT new_slug FROM license_family_alias WHERE old_slug = $1", [slug])
    except Exception as exc:  # noqa: BLE001
        logger.info("family aliases unavailable: %s", exc_str(exc))
        return None
    to = (got[0].get("new_slug") if got else "") or ""
    return to if to and any((x.get("slug") or "") == to for x in rows) else None


@router.get("/family/{slug}")
async def family(slug: str):
    """One product family, at its own stable URL.

    ⚠ Resolves by SLUG, not by display name. The slug is assigned at build time
    and is collision-free and order-stable, so a family URL keeps pointing at
    the same product across rebuilds. Matching on the display name would break
    every link the moment a curated rule renamed a family.
    """
    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason", "unavailable")}

    rows = [r for r in data["rows"] if (r.get("slug") or "") == slug]
    if not rows:
        # Fall back to matching the display name, so a link still resolves when
        # the family table is absent and every row carries an empty slug.
        rows = [r for r in data["rows"] if (r.get("family") or "") == slug]
    if not rows:
        # ⚠ A RETIRED SLUG STILL RESOLVES: the build records every slug a rebuild
        # retired and the family that took its products (license_family_alias), so an
        # absorbed family's URL 301s instead of 404ing. The spelling match is the
        # fallback for slugs retired before the table existed.
        moved = await _alias_target(slug, data["rows"])
        if moved:
            return {"available": False, "reason": "moved", "slug": slug, "moved_to": moved}
        moved = familyslug.moved_to(data["rows"], slug)
        if moved:
            return {"available": False, "reason": "moved", "slug": slug, "moved_to": moved}
        return {"available": False, "reason": "no such family", "slug": slug}

    name = rows[0].get("family") or slug
    desc = (data.get("descriptions") or {}).get(name) or {}
    fam_class = (data.get("classes") or {}).get(name) or {}
    fam_cands = (data.get("candidates") or {}).get(name) or []

    # ⚠ THIS FAMILY'S OWN CLASS MIX, resolved at product grain. A family can hold
    # more than one kind of purchase — Microsoft is a $573.8M licence plus $68.9M
    # of support — and the header used to show only the family-level answer, which
    # asked the wrong question of the smaller part.
    prod_classes = data.get("product_classes") or {}
    # ⚠⚠ PER-CONTRACT PAID, both routes (owner, 2026-09-30). Copies, never the cached
    # rows: the same dicts serve every other request.
    paid_by_id = _paid_by_id()
    rows = [dict(r) for r in rows]
    for r in rows:
        r["paid_own"], r["paid_orders"] = _row_paid(r, paid_by_id)
    # ⚠ THE MIX IS WEIGHTED BY PAID when payments are loaded (both routes), else by
    # the raw amount. By committed money it flipped Microsoft to "support" once the
    # ELA's committed figure became $0 (#465), while its own reviewed note says the
    # ELA — a licence — is almost all of the money.
    weigh = ((lambda r: (r["paid_own"] or 0.0) + (r["paid_orders"] or 0.0))
             if paid_by_id is not None else _amt)
    class_mix, dominant = licenseclass.mix(rows, prod_classes, data.get("classes") or {},
                                           value_of=weigh)
    for a in class_mix:
        a["families"] = len(a["families"])
        a["products"] = sorted(a["products"])
        # `tiers` is a set and would not serialise; `tier` already summarises it.
        a.pop("tiers", None)
    # ⚠ Dominant by VALUE, not contract count: Microsoft's support tail is 16 of 23
    # contracts and 10.7% of the money, so counting rows would hand the headline
    # lever to the smaller purchase.
    dom = next((a for a in class_mix if a["key"] == dominant), None)
    # Per-contract class, so the page can show which rows carry which lever
    # instead of implying one applies to all of them.
    for r in rows:
        res = licenseclass.resolve_row(r,
                                   prod_classes, data.get("classes") or {})
        r["purchase_class"] = res["class"]
        r["purchase_lever"] = res["lever"]
        r["class_source"] = res["source"]
        r["class_tier"] = res["tier"]
    dom_source = next((r["class_source"] for r in rows
                       if r.get("purchase_class") == dominant), "")

    # ⚠ REPLACEABILITY IS THE WEAKEST FIELD ON THIS PAGE, so it is reported as a
    # DISTRIBUTION, never as a verdict. Two independent reasons:
    #   * cross-model agreement on build_vs_buy was only 75% (vs 98% for
    #     tech_relevant) on a 40-contract sample;
    #   * the classifier contradicts ITSELF -- 64 of 435 families carry more
    #     than one rating across their own contracts.
    # A single confident "Replaceability: HIGH" would hide both.
    bvb = {}
    for r in rows:
        k = (r.get("build_vs_buy") or "").strip().lower()
        if k:
            bvb[k] = bvb.get(k, 0) + 1
    ranked = sorted(bvb.items(), key=lambda kv: -kv[1])
    notice_rows, notice_total = await _notices_for_family(name)
    today = time.strftime("%Y-%m-%d")   # the in-force test for the per-year rate
    agencies = sorted(_agg(rows, "agency").values(), key=lambda a: -a["value"])
    # ⚠ WHO PAID, both routes: an agency's own contracts plus the orders IT placed
    # under this family's master agreements (the order's agency, from Checkbook).
    # Crediting the agency that HOLDS the master (OTI) would put every agency's
    # Azure purchases under one name.
    agency_paid = {}
    # ⚠ THE ONE COMPARABLE NUMBER per agency too (owner, 2026-09-30): what it paid in
    # the last full fiscal year, both routes, from the same per-id map as the family's.
    fy_by = ((_paid_last_fy() or {}).get("by_id") or {}) if paid_by_id is not None else {}
    _blank = {"paid_own": 0.0, "paid_orders": 0.0, "fy_own": 0.0, "fy_orders": 0.0,
              "contracts": 0, "orders": 0, "value": 0.0, "authorized_limit": 0.0, "masters": 0}
    if paid_by_id is not None:
        for r in rows:
            k = (r.get("agency") or "").strip().upper()
            e = agency_paid.setdefault(k, {"agency": r.get("agency") or "", **_blank})
            nid = str(r.get("normalized_contract_id") or "").upper()
            e["paid_own"] += r["paid_own"] or 0.0
            e["fy_own"] += fy_by.get(nid, 0.0)
            e["contracts"] += 1
            e["value"] += r["value"]
            e["authorized_limit"] += _lim(r)
            e["masters"] += 1 if _is_m(r) else 0
            if _is_m(r):
                for o in _MASTER_ORDERS["children"].get(nid, []):
                    oa = (_MASTER_ORDERS.get("order_agency", {}).get(o) or "").strip()
                    ek = oa.upper() or k
                    oe = agency_paid.setdefault(ek, {"agency": oa or r.get("agency") or "", **_blank})
                    oe["paid_orders"] += paid_by_id.get(o, 0.0)
                    oe["fy_orders"] += fy_by.get(o, 0.0)
                    oe["orders"] += 1
    # ⚠ Two vocabularies meet here: PASSPort names the contract's agency ("NEW YORK
    # CITY POLICE DEPARTMENT"), Checkbook the order's ("Police Department"). They
    # merge on org id through modules/agencyalias (the one owner), never on a string.
    if agency_paid:
        agency_paid = await agencyalias.group_by_org(
            PostgresModelAsync, list(agency_paid.values()), "agency",
            list(_blank), logger, label_key="paid_own")
    # Ranked by the one comparable number, then by all-years paid.
    agency_paid = sorted(({**e, "paid": e["paid_own"] + e["paid_orders"],
                           "paid_last_fy": (e["fy_own"] + e["fy_orders"]) if fy_by else None,
                           "paid_last_fy_orders": e["fy_orders"] if fy_by else None,
                           "contracts": int(e["contracts"]), "orders": int(e["orders"]),
                           "masters": int(e["masters"])} for e in (agency_paid or [])),
                         key=lambda e: (-(e["paid_last_fy"] or 0.0), -e["paid"]))
    vendors = sorted(_agg(rows, "vendor_name").values(), key=lambda a: -a["value"])
    products = sorted({r["product"] for r in rows if r.get("product")})

    # ⚠⚠ THE PAGE AND THE INDEX USED TO GIVE TWO ANSWERS UNDER ONE HEADING.
    # "Vendors selling it" here counted only the family's CONTRACT vendors --
    # Microsoft read 6 -- while the index's "Bought through" cell for the same
    # family read 32 (6 contract + 26 notice-only), because that column merges
    # the City Record awarded-to names in through modules/resellers. Both were
    # right about their own question and the reader could not tell.
    # ⭐ ONE OWNER, both surfaces: the same merge, so the two counts cannot drift.
    # A notice-only name is marked, never dropped -- it holds no contract in this
    # set, which is a weaker claim than a paid relationship and a real one.
    # ⚠⚠ THE TYPED "88.0%" WAS STILL LIVE ON THIS PAGE. `_reviewed()`'s own
    # docstring records that exact sentence as the defect it was written to
    # remove -- and it was removed from the INDEX and never swept here, so the
    # family view went on rendering "the largest 20 product families -- 88.0% of
    # the value in this analysis -- have been reviewed by hand" whenever a class
    # was unreviewed. Measured 2026-09-18: the top 20 are 76.0% of value and the
    # curated class seed covers 99 families carrying 90.6%. Wrong in both halves,
    # sitting beside figures this page computes. A guard that reads one file
    # measures one file.
    all_fams = [f for f in _agg(data["rows"], "family").values()
                if not f.get("is_generic")]
    # ⚠ ONE figure, ONE denominator: the Products page's (all licence value, the
    # unidentified purchases included). Dividing by the named families alone read
    # 81.0% here against 80.3% on Products for the same 99 families (2026-10-20).
    reviewed = _reviewed(all_fams, data.get("classes") or {},
                         sum(r["value"] for r in data["rows"]))

    # ⭐ WHAT ELSE THE CITY BUYS FOR THIS JOB -- the families sharing this one's
    # function tag. This needs no new claim and no seed: the capability tag IS
    # the City's own observed alternative set, and it has been one click away
    # and unlabelled since the function view was built. A reader asking "what
    # else could we use?" was being sent to a generic link instead of shown the
    # answer.
    # ⚠ DERIVED from the same rows the capability page aggregates, so the two
    # cannot disagree -- verify_family_page reconciles the count against that
    # page. The family itself is excluded; peers_total counts BEFORE the cap.
    maker_row = (data.get("makers") or {}).get(name)

    # ⚠⚠ `other` IS AN ABSTENTION, NOT A FUNCTION, and rendering its members as
    # peers was measured before it shipped: LexisNexis is tagged `other`, so this
    # band would have offered **155 "other products that do this job"** led by a
    # call-centre service, a research subscription and a traffic-data feed. They
    # share no function with legal research and with each other; what they share
    # is that the classifier declined to name one. A family that abstains gets no
    # peers band at all -- we cannot say what else does a job we have not
    # identified, and a confident wrong list is worse than the omission.
    peers, peers_total = [], 0
    if fam_class.get("capability") and fam_class["capability"] != _OTHER_CAPABILITY:
        cap_key = fam_class["capability"]
        classes_all = data.get("classes") or {}
        peer_rows = [r for r in data["rows"]
                     if (classes_all.get(r.get("family") or "") or {})
                     .get("capability") == cap_key]
        others = [a for a in _agg(peer_rows, "family").values()
                  if a["key"] != name and not a.get("is_generic")]
        peers_total = len(others)
        # Capped AFTER ranking by the one comparable number (_ranked).
        peers = _ranked(others)[:10]

    # ⭐ OTHER FAMILIES BY THE SAME MAKER. The maker seed already knows that
    # Casebuilder and SoundThinking (ShotSpotter) are one company, and that the
    # City's AT&T Vehicle Tracking runs on the platform its separate Geotab
    # contracts buy -- and until now each page stated its own half and neither
    # pointed at the other. A reader comparing two lines had to hold the
    # relationship in their head.
    # ⚠ KEYED ON THE CURATED MAKER STRING, never on a name similarity. These
    # families stay UNMERGED on purpose -- merging would assert one product
    # identity the contract data does not carry -- so this is a cross-reference
    # and nothing sums across it.
    same_maker = []
    if maker_row and (maker_row.get("maker") or "").strip():
        mk = maker_row["maker"].strip()
        fam_by_slug = {f["key"]: f for f in all_fams}
        for other_fam, other_row in (data.get("makers") or {}).items():
            if other_fam == name:
                continue
            if (other_row.get("maker") or "").strip() != mk:
                continue
            f = fam_by_slug.get(other_fam)
            if not f:
                continue
            same_maker.append({
                "family": other_fam, "slug": f.get("slug", ""),
                "value": f["value"], "contracts": f["contracts"],
                # ⚠ The other family's OWN maker_kind, not this one's: AT&T
                # Vehicle Tracking is a `bundle` built on Geotab's product while
                # Geotab is the `company`, and the pair reads wrong if both
                # carry one label.
                "maker_kind": other_row.get("maker_kind") or "company",
            })
        same_maker.sort(key=lambda a: -a["value"])

    notice_res, _res_meta = await _notice_resellers()
    sellers = resellers.merge([v["key"] for v in vendors],
                              notice_res.get(name),
                              # ⚠ The index's NAME_CAP is a table CELL's cap. This
                              # is a section; folding 26 names into "+26 more"
                              # hides the finding the merge exists to surface.
                              cap=60)

    return {
        "available": True,
        "family": name,
        "slug": slug,
        "is_generic": bool(rows[0].get("is_generic")),
        "curated": bool(rows[0].get("fam_curated")),
        # ⭐ ONE FAMILY PER PUBLISHER (Group H): how the publisher was found (maker |
        # vendor | classified | review | unresolved) and the product lines under it.
        "publisher_basis": next((r.get("publisher_basis") for r in rows
                                 if r.get("publisher_basis")), ""),
        "product_lines": sorted({r.get("product_line") or name for r in rows}),
        # The raw spellings merged into this family. Shown on the page so a
        # reader can see exactly what was combined and object if it is wrong --
        # the merge is a claim, and an unreviewable claim is the thing to avoid.
        "products": products,
        # What KIND of purchase this is, and therefore which question to ask.
        # ⚠ A `software-licence` class is the ONLY one for which build-vs-buy is a
        # meaningful question; everything else gets its lever instead.
        # ⚠ This is now the class that dominates the family BY VALUE, resolved at
        # product grain — not a single family-level label. `class_mix` carries the
        # rest, and `class_mixed` says whether one label is the whole story.
        "purchase_class": dominant or fam_class.get("class", ""),
        "capability": fam_class.get("capability", ""),
        # ⚠ Served, not mapped in the view -- this was the THIRD copy of the
        # capability label map. See _capability_labels().
        "capability_label": _capability_labels().get(
            fam_class.get("capability", ""), fam_class.get("capability", "")),
        "lever": (dom or {}).get("lever") or fam_class.get("lever", ""),
        "class_mix": class_mix,
        "class_mixed": len(class_mix) > 1,
        # Where the dominant class came from: a product override or the family.
        "class_source": dom_source,
        # ⚠ WAS IT REVIEWED? On a published page a reader must be able to tell a
        # hand-held classification from an automatic one, exactly as
        # `summary_curated` already does for the description. 'curated' | 'auto' |
        # 'mixed' | ''.
        "class_tier": (dom or {}).get("tier", ""),
        # ⚠ Shown BESIDE the spend, never divided into it: no seat/site count
        # exists, so the denominator would have to be invented.
        # ⚠ Unregistered purchasing vehicles whose TITLE names this product --
        # e.g. Salesforce reads $3.1M in licences here while a $75M "CITYWIDE
        # SALESFORCE PURCHASING CONTRACT" sits unregistered and invisible. A
        # title match is a weak but CHECKABLE link (the page shows the title it
        # matched), and it is the only link available: these rows have no
        # contract_id, so they were never classified and carry no product field.
        # Never added to this family's value.
        "pipeline_vehicles": _pipeline_for_family(name, data.get("pipeline") or []),
        "rate_card": (data.get("rate_cards") or {}).get(name),
        "class_why": fam_class.get("why", ""),
        "candidates": fam_cands,
        # The AI-coding assessment per unit (reviewed, else AI; rendered with its mark).
        "ai_coding": (data.get("ai_coding") or {}).get(name) or [],
        "catalogue": data.get("catalogue") or {},
        "summary_text": desc.get("summary", ""),
        "summary_curated": desc.get("curated", False),
        # The distinct purposes recorded on the contracts, shown under the
        # summary as the evidence it was generated from -- so a reader can
        # check the summary rather than take it on trust.
        "recorded_purposes": sorted({r["purpose"] for r in rows if r.get("purpose")}),
        "replaceability": {
            "counts": dict(bvb),
            "ranked": [{"rating": k, "contracts": v} for k, v in ranked],
            "top": ranked[0][0] if ranked else "",
            # True when this product's own contracts disagree.
            "mixed": len(bvb) > 1,
            "rated": sum(bvb.values()),
        },
        "summary": {
            "contracts": len(rows),
            "value": sum(r["value"] for r in rows),
            "money": _money(rows),
            "expiring": sum(1 for r in rows if r["expiring"]),
            "expiring_value": sum(_amt(r) for r in rows if r["expiring"]),
            # ⚠ THE SPLIT THE TILE PRINTS, never the sum above: a master agreement's
            # figure is a CEILING, not money committed, so the two are stated
            # separately — through modules/contractkind, the one owner, which is
            # also what splits the Renewal Review Queue this tile links to.
            **_expiring_split(rows),
            "agencies": len(agencies),
            "vendors": len(vendors),
            "non_competitive": sum(1 for r in rows if r["no_competition"]),
            # ⚠ Annualised over the ordinary contracts IN FORCE TODAY (owner check,
            # 2026-09-30): summed over every usable term it added the yearly rates of
            # contracts from different years. Microsoft read "$5.0M per year" from 19
            # contracts that had all ended by 2023. None in force => None (no card).
            "per_year": sum(r["per_year"] for r in rows if r.get("per_year")
                            and contractterm.is_active(r.get("start_date"), r.get("end_date"), today)) or None,
            "per_year_basis": sum(1 for r in rows if r.get("per_year")
                                  and contractterm.is_active(r.get("start_date"), r.get("end_date"), today)),
        },
        "agencies": agencies,
        # Both routes, ranked by what each agency paid; None while payments load.
        "agency_paid": agency_paid if paid_by_id is not None else None,
        # What was paid in each fiscal year, both routes; None while payments load.
        "spend_by_year": _family_spend_by_year(rows),
        "vendors": vendors,
        # The merged seller rollup: contract vendors plus notice-only names, with
        # counts measured on the full sets. `vendors` above still carries the
        # per-vendor figures a contract vendor has and a notice-only name cannot.
        "sellers": sellers,
        # ⚠ Who makes it, or None. Curated only -- there is no automatic tier for
        # this claim, so an absent row means the page says "not yet identified"
        # rather than guessing at a named company.
        "maker": maker_row,
        # Other families this same company makes. A cross-reference, never a
        # merge: nothing on either page sums across it.
        "same_maker": same_maker,
        # The other products the City buys to do this family's job. `peers_total`
        # is measured on the unsliced set so the page can say "top N of M"
        # instead of presenting a capped list as the whole of it.
        "peers": peers,
        "peers_total": peers_total,
        # How much of the analysis has been hand-reviewed, COMPUTED. The page
        # states it when THIS family's class is not, so "not reviewed" reads as a
        # position in a programme rather than as neglect.
        "reviewed": reviewed,
        "by_year": _by_year(rows),
        "by_method": sorted(_agg(rows, "procurement_method").values(),
                            key=lambda a: -a["contracts"]),
        "contracts": sorted(rows, key=lambda r: (-r["value"], -_lim(r))),
        # City Record notices whose body names this product. ⚠ `notices_total` is
        # measured on the UNSLICED set, so the page can say "top N of M" instead
        # of presenting a capped list as the whole of it — the `by_vendor` defect
        # (25 of 88 rows under a heading implying all of them).
        "notices": notice_rows,
        "notices_total": notice_total,
        # How old the Paid-through-masters figures are (audit M9 follow-up).
        "as_of": await _master_as_of(rows),
    }


@router.get("/capability/{cap}")
async def capability(cap: str):
    """The products that do one job, and the agencies buying them.

    ⚠ This is the click the consolidation view was missing. Naming a function as
    fragmented and then dead-ending is worse than not naming it -- the reader
    cannot act on "32 network-security products" without seeing which 32."""
    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason", "unavailable")}
    classes = data.get("classes") or {}
    rows = [r for r in data["rows"]
            if _row_capability(r, classes) == cap]
    if not rows:
        return {"available": False, "reason": "no such function", "capability": cap}

    fams = _agg(rows, "family")
    descs = data.get("descriptions") or {}
    for f in fams.values():
        f["summary"] = (descs.get(f["key"]) or {}).get("summary", "")
        f["purchase_class"] = (classes.get(f["key"]) or {}).get("class", "")
    return {
        "available": True,
        "capability": cap,
        # ⚠ Served, not mapped in the view. See _capability_labels().
        "label": _capability_labels().get(cap, cap),
        "summary": {
            "products": len(fams),
            "contracts": len(rows),
            "value": sum(r["value"] for r in rows),
            "money": _money(rows),
            "agencies": _n_agencies(rows),
            "vendors": _n_vendors(rows),
        },
        "products": sorted(fams.values(), key=lambda a: -a["value"]),
        "agencies": sorted(_agg(rows, "agency").values(), key=lambda a: -a["value"]),
        "contracts": sorted(rows, key=lambda r: (-r["value"], -_lim(r)))[:200],
        # How old the Paid-through-masters figures are (audit M9 follow-up).
        "as_of": await _master_as_of(rows),
    }


def _finish_tiers(rows):
    """Collapse each row's tier SET to one label, `mixed` when it holds more than
    one. Shared by the overlap rows so the rule has one spelling here too."""
    out = []
    for a in rows:
        b = dict(a)
        t = {x for x in (b.pop("tiers", None) or set()) if x}
        b["tier"] = (next(iter(t)) if len(t) == 1 else ("mixed" if t else ""))
        out.append(b)
    return out


_CONTENT_CLASS = "content-subscription"
_UNTAGGED_CAPABILITY_LABEL = "Not yet tagged"
# ⚠ A contract whose agency is blank is NOT an agency called "Other" — it is a
# row we cannot attribute. Named so a reader cannot mistake it for a body.
_UNNAMED_AGENCY = "Agency not recorded"


async def _agency_rows(rows, org):
    """The rows of ONE organisation's published agency strings, or None when the
    org is not in the section's scope. The strings come from routers.oce's one
    resolver, so every Digital Services endpoint slices by the same set."""
    from routers.oce import _ds_agency_spellings_for
    agencies = set(await _ds_agency_spellings_for(org))
    if not agencies:
        return None
    return [r for r in rows if r.get("agency") in agencies]


@router.get("/data")
async def data_lens(org: int = 0):
    """"What data does the City buy?" — the section plan's §5c Phase A lens.

    TWO questions, deliberately never one total:

      A. what the City buys AS DATA — the `content-subscription` purchase class,
         i.e. somebody else's data or content, rented by subscription;
      B. what it buys to WORK WITH data — the capability tags the vocabulary
         marks `data_lens = analyse`.

    ⚠⚠ THEY OVERLAP, AND THE OVERLAP IS THE HEADLINE. Measured on prod
    2026-09-14: the section's own function table files **Cyclomedia ($20.00M)**
    and **Sanborn Maps ($3.12M)** under *Geospatial / GIS* — so **$23.1M of the
    $38.5M GIS figure, 60%, is aerial and street-level imagery the City BUYS,
    not a tool it licenses to analyse data.** The real GIS tool on that row,
    Esri ArcGIS, is $13.35M. The plan's own §5c would have published "$38.5M of
    licensed analytics platforms" and been wrong about three fifths of it.

    So every tool row carries TWO figures — `content_*` and `tool_*` — which sum
    to the SAME `value` the Products page's function table already publishes, and
    this payload serves NO key that adds the two halves together. That is #294's
    ceiling-vs-committed rule at a new surface: two columns, labelled, never
    added.

    ⚠ The class is resolved through modules/licenseclass at PRODUCT grain, the
    same one owner the rollup and the drill-down use. Re-deriving it here is how
    a lens comes to disagree with the table it was reached from.
    """
    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason", "unavailable")}
    rows = data["rows"]
    if org:
        rows = await _agency_rows(rows, org)
        if rows is None:
            return {"available": False, "reason": "not in the section's scope"}
    classes = data.get("classes") or {}
    prod_classes = data.get("product_classes") or {}
    labels = _capability_labels()
    lens = _data_lens_caps()

    def res(r):
        return licenseclass.resolve_row(r,
                                    prod_classes, classes)

    def cls(r):
        return res(r)["class"]

    def cap_of(r):
        return _row_capability(r, classes) or ""

    # ---- A. bought as data/content -------------------------------------------
    crows = [r for r in rows if cls(r) == _CONTENT_CLASS]
    cfam = _agg(crows, "family")
    descs = data.get("descriptions") or {}
    for f in cfam.values():
        f["summary"] = (descs.get(f["key"]) or {}).get("summary", "")
        f["capability"] = ""
    # One family can only carry one capability tag (closed vocabulary), so read
    # it once per family rather than per row.
    for r in crows:
        f = cfam.get(r.get("family") or "")
        if f is not None and not f["capability"]:
            f["capability"] = cap_of(r)
    for f in cfam.values():
        f["capability_label"] = (labels.get(f["capability"], f["capability"])
                                 if f["capability"] else _UNTAGGED_CAPABILITY_LABEL)
    cvalue = sum(r["value"] for r in crows)
    cmoney = _money(crows)

    # ⚠⚠ WHAT KIND OF CONTENT, because "content" is not "data". 42 of these 216
    # contracts are COURSE LIBRARIES (LinkedIn Learning, Pluralsight, Skillsoft),
    # which nobody asking "what data does the City buy?" means. By VALUE they are
    # 3% and by CONTRACT COUNT a fifth — both populations are served here rather
    # than one being implied, because the two answers differ by 7x.
    kinds = {}
    for r in crows:
        k = cap_of(r)
        a = kinds.setdefault(k, {"key": k, "contracts": 0, "value": 0.0,
                                 "families": set()})
        a["contracts"] += 1
        a["value"] += r["value"]
        _paid_ids(a, r)
        a["families"].add(r.get("family") or "")
    for a in kinds.values():
        _paid_fields(a)
        a["families"] = len(a["families"])
        a["label"] = (labels.get(a["key"], a["key"]) if a["key"]
                      else _UNTAGGED_CAPABILITY_LABEL)
    # ⚠ `other` and untagged sort LAST regardless of size, and they are kept
    # APART: "classified, function not identifiable" and "never classified" are
    # different claims, and folding them together would report an unanswered
    # question as an answered one.
    by_kind = sorted(kinds.values(),
                     key=lambda a: (a["key"] in ("", _OTHER_CAPABILITY),
                                    -a["value"]))

    # ⚠⚠ WHICH HALF THIS COUNTS IS THE WHOLE QUESTION, and it is the CONTENT
    # half — what the City buys AS data. The two halves of this lens OVERLAP by
    # design ($23.2M over 4 contracts), so an agency breakdown spanning both
    # would be the one sum this page exists to refuse. Built from `crows`, the
    # same rows `by_kind` and `content.value` are built from, so it closes on
    # `content.value` exactly rather than approximately.
    # ⚠ Served UNCAPPED, with its own total. A consumer that shows the top few
    # has to fold the rest into a labelled remainder and can then reconcile
    # against `content.value`; capping HERE would serve a subset under a name
    # that reads like the whole, which is the defect this section already paid
    # for on `by_vendor` (25 of 408 under a heading implying all of them).
    ag = {}
    for r in crows:
        name = (r.get("agency") or "").strip()
        a = ag.setdefault(name, {"key": name or _UNNAMED_AGENCY,
                                 "named": bool(name),
                                 "contracts": 0, "value": 0.0,
                                 "families": set()})
        a["contracts"] += 1
        a["value"] += r["value"]
        _paid_ids(a, r)
        a["families"].add(r.get("family") or "")
    # ⚠⚠ WHAT EACH AGENCY PAID, last full FY, both routes (2026-10-20): by committed
    # DOE read $0 and sat last, while it paid $148M+ through its own master
    # agreements. Per spelling here, then SUMMED by the org merge below; a number,
    # never None, through the merge (`paid_loaded` restores None while cold).
    paid_loaded = _paid_last_fy() is not None
    for a in ag.values():
        _paid_fields(a)
        a["paid_last_fy"] = a["paid_last_fy"] or 0.0
        a.pop("paid_own", None)
    # ⚠ An unnamed agency sorts LAST however big it is, on the same reasoning as
    # `other` in by_kind: "we do not know whose spend this is" is not a peer of
    # a named agency and must not outrank one.
    # ⚠ THE SAME TWO-TIER RESOLVER the agency listing and the org profile use —
    # imported rather than re-spelled, because a third rule for "which org is
    # this agency" is exactly what left DoITT unresolved on one surface while it
    # resolved on another.
    # ⚠⚠ THE MODULE, IMPORTED AT MODULE LEVEL — never the other router, and never
    # a late import inside this function. A cross-router import couples the two
    # routers' test fixtures; and `conftest.py` replaces the whole `modules`
    # package with a MagicMock, so an import evaluated at CALL time binds the
    # MOCK and `await` raises. Both were measured here, in that order.
    # ⚠⚠ AND IT GROUPS BY THE ORGANISATION, NOT THE PUBLISHED STRING. DCAS is
    # filed under two spellings, so this list carried it twice — $34.70M in a
    # named wedge with $1.42M of the same organisation inside the remainder —
    # while both rows linked to one profile. `families` goes through `set_keys`
    # because a distinct count cannot be added; it becomes a length afterwards.
    # ⚠ The unnamed bucket is held OUT of the merge rather than trusted not to
    # resolve. Its key is prose ("Agency not recorded"), so it matching an org
    # name is only unlikely — and "we do not know whose spend this is" must never
    # be folded into an agency that is known.
    _unnamed = [a for a in ag.values() if not a["named"]]
    by_agency = await agencyalias.group_by_org(
        PostgresModelAsync, [a for a in ag.values() if a["named"]],
        "key", ["contracts", "value", "paid_last_fy"], logger,
        label_key="value", set_keys=("families",))
    for a in _unnamed:
        a["org_id"] = None
        a["spellings"] = [a["key"]]
    by_agency = by_agency + _unnamed
    for a in by_agency:
        a["families"] = len(a["families"])
        a["contracts"] = int(a["contracts"])
        if not paid_loaded:
            a["paid_last_fy"] = None
    by_agency = sorted(by_agency, key=lambda a: (not a["named"], -a["value"]))

    # ---- B. bought to work with data -----------------------------------------
    tools = {}
    for r in rows:
        cap = cap_of(r)
        if cap not in lens:
            continue
        a = tools.setdefault(cap, {"key": cap, "label": labels.get(cap, cap),
                                   "contracts": 0, "value": 0.0,
                                   "content_contracts": 0, "content_value": 0.0,
                                   "tool_contracts": 0, "tool_value": 0.0,
                                   "agencies": set(), "products": set(),
                                   "families": {}})
        a["contracts"] += 1
        a["value"] += r["value"]
        side = "content" if cls(r) == _CONTENT_CLASS else "tool"
        a[f"{side}_contracts"] += 1
        a[f"{side}_value"] += r["value"]
        if r.get("agency"):
            a["agencies"].add(_agency_id(r))
        fam = r.get("family") or ""
        if fam:
            a["products"].add(fam)
            fa = a["families"].setdefault(fam, {"key": fam, "value": 0.0,
                                                "contracts": 0, "slug": r.get("slug") or "",
                                                "is_content": False})
            fa["value"] += r["value"]
            fa["contracts"] += 1
            fa["is_content"] = fa["is_content"] or side == "content"
    for a in tools.values():
        a["agencies"] = len(a["agencies"])
        a["products"] = len(a["products"])
        a["families"] = sorted(a["families"].values(), key=lambda f: -f["value"])[:6]
    tool_rows = sorted(tools.values(), key=lambda a: -a["value"])

    # ---- the overlap, named ---------------------------------------------------
    ov = [r for r in rows if cap_of(r) in lens and cls(r) == _CONTENT_CLASS]
    ofam = {}
    for r in ov:
        k = (r.get("family") or "", cap_of(r))
        a = ofam.setdefault(k, {"family": k[0], "capability": k[1],
                                "capability_label": labels.get(k[1], k[1]),
                                "slug": r.get("slug") or "",
                                "contracts": 0, "value": 0.0, "tiers": set()})
        a["contracts"] += 1
        a["value"] += r["value"]
        # ⚠⚠ THE PAGE'S STRONGEST CLAIM RESTS ON THESE ROWS, so it must say
        # whether a human made the judgement. Measured on prod 2026-09-14: the
        # two rows carrying $23.1M of the $23.2M overlap are BOTH `curated`, and
        # the third ($0.05M) is automatic. That is the difference between a
        # finding and a suggestion, and the section already carries a banner
        # saying which one this page is by default. ⚠ SERVED, never typed.
        a["tiers"].add(res(r)["tier"] or "")

    ov_rows = sorted(_finish_tiers(ofam.values()), key=lambda a: -a["value"])

    return {
        "available": True,
        "content": {
            "class": _CONTENT_CLASS,
            "contracts": len(crows),
            "value": cvalue,
            # Committed; the masters' registered amount is stated beside it.
            "money": cmoney,
            "families": len(cfam),
            "agencies": _n_agencies(crows),
            "vendors": _n_vendors(crows),
            "expiring": sum(1 for r in crows if r["expiring"]),
            "rows": sorted(cfam.values(), key=lambda a: -a["value"]),
            "by_kind": by_kind,
            # Who is buying it. See the note where this is built: CONTENT half
            # only, uncapped, and it sums to `value` above.
            "by_agency": by_agency,
            # ⚠ Reuses the page's own concentration helper so this figure cannot
            # disagree with the identical claim on the Products page.
            # ⚠ Reported in the helper's OWN buckets (1/3/5/10/20). A bespoke
            # "top 8" figure would be a second definition of the same claim, and
            # a constant nothing else consumes is how a seed comes to be inert.
            "concentration": _concentration(list(cfam.values()), cvalue),
            # ⭐ What the page RANKS by (2026-10-20), exactly as the Products strip:
            # FY paid, both routes, over all of this class's FY payments. Committed
            # called INRIX largest (26.4%); by FY2026 paid it is LexisNexis (22.9%).
            # {} while the scan is cold: the page then states the committed strip.
            "concentration_paid": ({} if cmoney.get("paid_last_fy") is None else
                                   _concentration(list(cfam.values()), cmoney["paid_last_fy"],
                                                  key="paid_last_fy")),
            # ⚠⚠ THE PLAN'S §5c SAID "every row already tier-curated". MEASURED
            # ON PROD 2026-09-14 THAT IS FALSE: 11 of 100 families are curated,
            # carrying 87.5% of the value. Both halves of that are worth saying
            # and neither implies the other — by money this view is reviewed, by
            # product count 89% of it is automatic. Through the page's OWN
            # _reviewed() so the claim cannot drift from the seed, and so this
            # figure and the Products page's are one definition.
            "reviewed": _reviewed(list(cfam.values()), classes, cvalue),
        },
        "tools": {
            "rows": tool_rows,
            # ⚠⚠ TWO TOTALS, NEVER ONE, and no key here adds them. Their sum is
            # not a quantity anybody can act on: it counts imagery bought as data
            # alongside the licence to read it.
            "tool_contracts": sum(a["tool_contracts"] for a in tool_rows),
            "tool_value": sum(a["tool_value"] for a in tool_rows),
            "content_contracts": sum(a["content_contracts"] for a in tool_rows),
            "content_value": sum(a["content_value"] for a in tool_rows),
            "capabilities": sorted(lens),
        },
        "overlap": {
            "contracts": len(ov),
            "value": sum(r["value"] for r in ov),
            # ⚠ A row aggregating two tiers reports `mixed` rather than picking
            # one — claiming review for a partly-reviewed row is the harmful
            # direction, the same rule licenseclass.mix() already applies.
            # ⚠ ONE pass, reused. Calling _finish_tiers twice would be two
            # computations of one thing sitting in one dict literal, which is
            # the shape that lets a rendered list and its own total drift.
            "rows": ov_rows,
            "curated_value": sum(a["value"] for a in ov_rows
                                 if a["tier"] == "curated"),
        },
        # Provenance, on the page's own terms: this lens adds no new judgement,
        # it reads two curated layers the section already publishes.
        "provenance": {
            "class_source": "license_family_class / license_product_class (curated + auto)",
            "lens_source": "api/seed/license_capability_vocab.csv (data_lens)",
        },
        # How old the Paid-through-masters figures are (audit M9 follow-up).
        "as_of": await _master_as_of(rows),
    }

@router.get("/contracts")
async def contracts(family: str = "", agency: str = "", expiring: str = "",
                    purchase_class: str = Query("", alias="class"),
                    method: str = "", org: int = 0,
                    sort: str = "value", limit: int = 200):
    """Contract-level rows, optionally scoped to one family, agency or class.

    This is what a family row on the page links to, and every row carries the
    contract_id the frontend turns into a /procurement/contract/{id} link.

    ⚠ `class` is the purchase class, resolved through modules/licenseclass at
    PRODUCT grain with a family fallback -- the same resolver the rollup uses.
    Re-deriving it here (or worse, in SQL) would let the drill-down disagree with
    the table it was reached from, which is the entire reason that module exists.

    ⚠ `method` is what the "Value by procurement route" pie links to, keyed
    EXACTLY as `_agg(rows, "procurement_method")` groups the pie (a missing
    method is "(unknown)"), so a slice and its drill-down count the same rows.
    Until 2026-09-25 the pie linked to the Contracts page's `contract_method`,
    which lists ALL tech contracts: measured on prod, the MWBE small-purchase
    slice counted 735 licence contracts and its link listed 2,157.
    `org` is the agency tab's slice, through the same `_agency_rows` the tab's
    own pie is computed over.
    """
    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "rows": [], "total": 0}
    rows = data["rows"]
    if org:
        rows = await _agency_rows(rows, org)
        if rows is None:
            return {"available": False, "rows": [], "total": 0,
                    "reason": "not in the section's scope"}
    if method:
        # ⚠ Through the route owner, as the pie groups: a slice labelled "Sole Source"
        # lists the "SOLE SOURCE" rows too, and an old link carrying a raw spelling
        # still lands on its route.
        want = procmethod.route(method) or method
        rows = [r for r in rows
                if (procmethod.route(r.get("procurement_method")) or "(unknown)") == want]
    if family:
        rows = [r for r in rows if (r.get("family") or "") == family]
    if agency:
        # ⚠ The agency's IDENTITY: a row label (the org's name for a merged agency)
        # or any one published spelling selects every spelling of that agency.
        groups = {_agency_id(r) for r in rows
                  if agency in ((r.get("agency") or "").strip(), r.get("agency_label"))}
        rows = ([r for r in rows if _agency_id(r) in groups] if groups
                else [r for r in rows if (r.get("agency") or "") == agency])
    if purchase_class:
        prod_classes = data.get("product_classes") or {}
        fam_classes = data.get("classes") or {}
        rows = [r for r in rows
                if licenseclass.resolve_row(r,
                                        prod_classes, fam_classes)["class"]
                == purchase_class]
    if expiring in ("1", "true", "yes"):
        rows = [r for r in rows if r["expiring"]]
    keys = {
        "value": lambda r: (-r["value"], -_lim(r)),
        "end": lambda r: (r.get("end_date") or "")[-4:] or "9999",
        "agency": lambda r: (r.get("agency") or ""),
        "product": lambda r: (r.get("product") or ""),
    }
    rows = sorted(rows, key=keys.get(sort, keys["value"]))
    total = len(rows)
    return {
        "available": True, "total": total, "family": family, "agency": agency,
        "class": purchase_class, "method": method, "org": org,
        "value": sum(r["value"] for r in rows),
        "money": _money(rows),
        # ⚠ Report the cap explicitly. A silently truncated list reads as a
        # complete one -- the "no silent caps" rule this codebase already has.
        "truncated": total > limit,
        "rows": rows[:limit],
        # How old the Paid-through-masters figures are (audit M9 follow-up).
        "as_of": await _master_as_of(rows),
    }


# How one master stands, from _paid_coverage's own counters (the one owner): the
# chat reads the same verdict the Products page's Paid cell is built from.
_MASTER_STATUS = (("masters_measured", "measured"), ("masters_cb_total", "checkbook_total"),
                  ("masters_partial", "partial"), ("masters_missing", "untraced"))


def _orders_by_year(order_ids):
    """[{fy, paid}] paid on these orders in each fiscal year, oldest first, from the
    cached per-id-per-year map; None while the payment scan has not run (never [])."""
    by_fy = _SPEND_CACHE.get("paid_by_id_fy") if _paid_by_id() is not None else None
    if by_fy is None:
        return None
    tot = {}
    for o in order_ids:
        for fy, paid in (by_fy.get(o) or {}).items():
            tot[int(fy)] = tot.get(int(fy), 0.0) + float(paid or 0.0)
    return [{"fy": fy, "paid": tot[fy]} for fy in sorted(tot)]


# ⚠⚠ EVERY TECHNOLOGY MASTER'S TOTALS (2026-10-17), computed by refresh_master_orders.py in
# its own container (master_paid_* tables): the api's in-memory per-order scan was OOM-killed
# at 3 GB with all 1,166 masters' ~700,000 orders. Read whole (small) and kept an hour. The
# Products page's masters keep the per-order path; every OTHER master's page and reconcile
# line reads these.
_MASTER_TOTALS = {"available": False, "ts": 0.0, "total": {}, "year": {}, "agency": {},
                  "payee": {}, "top": {}, "cb": {}, "ctype": {}}
_MASTER_TOTALS_TTL = 3600


async def _load_master_totals():
    """The job's per-master totals plus Checkbook's own figures for every traced master.
    Missing tables (the job has not written them yet) leave it unavailable, and those
    masters read "not tracked here", exactly as before."""
    global _MASTER_TOTALS
    if _MASTER_TOTALS["available"] and time.time() - _MASTER_TOTALS["ts"] < _MASTER_TOTALS_TTL:
        return _MASTER_TOTALS
    try:
        q = PostgresModelAsync.select_safe
        tot = await q("SELECT master_id AS m, paid::float8 AS paid, orders_paid, orders_linked, lake_as_of "
                      "FROM master_paid_total") or []
        yr = await q("SELECT master_id AS m, fy, paid::float8 AS paid FROM master_paid_year") or []
        ag = await q("SELECT master_id AS m, agency, orders, paid::float8 AS paid FROM master_paid_agency") or []
        py = await q("SELECT master_id AS m, payee, orders, paid::float8 AS paid FROM master_paid_payee") or []
        top = await q("SELECT master_id AS m, order_id, agency, payee, paid::float8 AS paid, rank "
                      "FROM master_top_orders") or []
        # Checkbook's contract type (2026-10-18): a REQUIREMENTS contract's amount is an estimate.
        ct = await q("SELECT contract_id AS m, contract_type FROM checkbook_masters") or []
        cb = await q("SELECT master_id AS m, found, cb_spent_to_date::float8 AS spent, "
                     "cb_current_amount::float8 AS amount FROM checkbook_master_spent") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] master totals unavailable: %s", exc_str(exc))
        return _MASTER_TOTALS
    group = lambda rows, key, fields: {m: sorted(v, key=key) for m, v in _group(rows, fields).items()}
    try:
        fresh = {
            "available": bool(tot), "ts": time.time(),
            "total": {r["m"]: dict(r) for r in tot},
            "year": group(yr, lambda x: x["fy"], ("fy", "paid")),
            "agency": group(ag, lambda x: -(x["paid"] or 0), ("agency", "orders", "paid")),
            "payee": group(py, lambda x: -(x["paid"] or 0), ("payee", "orders", "paid")),
            "top": group(top, lambda x: x["rank"], ("order_id", "agency", "payee", "paid", "rank")),
            "cb": {r["m"]: {"found": bool(r["found"]), "spent": r["spent"], "amount": r["amount"]} for r in cb},
            "ctype": {r["m"]: r["contract_type"] or "" for r in ct},
        }
    except (KeyError, TypeError) as exc:
        # Rows of an unexpected shape read exactly like absent tables: "not tracked here".
        logger.warning("[licenses] master totals unreadable: %s", exc_str(exc))
        return _MASTER_TOTALS
    _MASTER_TOTALS = fresh
    return _MASTER_TOTALS


def requirements_contract(contract_type) -> bool:
    """Checkbook's contract type names a requirements contract ("DOITT-REQUIREMENTSCONTRACT(RC)",
    "DEPT OF ED-REQUIREMENT CONTRACT", "REQUIREMENTS-GOODS"): its registered amount is the
    agency's estimate of need, not a cap (measured 10-18: 804 of 1,166 technology masters)."""
    return "REQUIREMENT" in str(contract_type or "").upper()


def _group(rows, fields):
    out = {}
    for r in rows:
        out.setdefault(r["m"], []).append({f: r[f] for f in fields})
    return out


def _totals_status(paid, spent, linked):
    """The Products page's verdict words, from totals: measured at 80% of Checkbook."""
    if spent is None:
        return "untraced"
    if spent <= 0 or paid >= _MASTER_PAID_MIN_COVERAGE * spent:
        return "measured"
    return "partial"


async def _technology_masters():
    """{id: row} every master on the Master agreements list (its own cached payload); {}
    when it cannot be read, so a caller says "not tracked here", never fails."""
    from routers import oce as _oce
    try:
        lst = await _oce.get_digital_reform_masters()
        return {re.sub(r"[^A-Z0-9]", "", str(r.get("contract_id") or "").upper()): r
                for r in (lst.get("rows") or []) if contractkind.is_master(r.get("contract_id"))}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[licenses] technology master list unavailable: %s", exc_str(exc))
        return {}


def _master_from_totals(key, row, T, limit):
    """One non-Products master in master_orders' shape, from the job's totals."""
    tot = T["total"].get(key) or {}
    cb = T["cb"].get(key) or {}
    spent = cb.get("spent") if cb.get("found") else None
    paid = float(tot.get("paid") or 0.0)
    linked = int(tot.get("orders_linked") or 0)
    top = T["top"].get(key, [])[:limit]
    return {
        "contract_id": row.get("contract_id"), "normalized_contract_id": key,
        "title": row.get("title") or row.get("contract_title") or "", "vendor_name": row.get("vendor_name") or "",
        "vendor_id": row.get("vendor_id"), "agency": row.get("agency") or "",
        "start_date": row.get("start_date") or "", "end_date": row.get("end_date") or "",
        "authorized_limit": float(row.get("ceiling") or 0.0), "limit_source": "passport",
        "source": row.get("source") or "passport", "family": "", "slug": "",
        "status": _totals_status(paid, spent, linked),
        "paid_orders": paid, "paid_own": None, "cb_spent": spent,
        "orders_total": linked,
        "orders": [{"order_id": o["order_id"], "agency": o["agency"] or "", "payee": o["payee"] or "",
                    "paid": o["paid"]} for o in top],
        "by_agency": T["agency"].get(key, []),
        "by_year": [{"fy": y["fy"], "paid": y["paid"]} for y in T["year"].get(key, [])],
        "payees": T["payee"].get(key, []),
        "totals_from_job": True,
    }


def _orders_by_payee(orders, top=10):
    """[{payee, orders, paid}] who was paid on these orders, most first: each order counted
    under the payee it paid most (orders rarely pay two). Orders with no payment are left out."""
    by = {}
    for o in orders:
        if not o.get("paid"):
            continue
        p = by.setdefault(o.get("payee") or "", {"payee": o.get("payee") or "", "orders": 0, "paid": 0.0})
        p["orders"] += 1
        p["paid"] += o["paid"]
    return sorted(by.values(), key=lambda p: -p["paid"])[:top]


# A registered amount below this is a placeholder, not an estimate: U S Bank's
# MA185720141201607 is registered at $1 with $191.9M spent, which would read "191,921,014
# times". Measured 10-18: 1 of 208 past-estimate rows; the next smallest is $75,000.
NOMINAL_REGISTERED = 1000.0


def requirements_estimates(T, tech):
    """Requirements contracts ranked by Checkbook's spent-to-date beyond their registered
    estimate (2026-10-18). INFORMATION, never a finding: a requirements contract's registered
    amount is the agency's estimate of need, not a cap, so spending above it is how these
    contracts work (the reconcile page's "spent above the limit" was removed for exactly
    this). Rows: masters Checkbook found, of a requirements type, with both figures > 0."""
    rows, with_spend, req, nominal = [], 0, 0, 0
    for mid, cb in (T.get("cb") or {}).items():
        if not cb.get("found") or not requirements_contract((T.get("ctype") or {}).get(mid)):
            continue
        row = tech.get(mid)
        if row is None:
            continue
        req += 1
        amount, spent = float(cb.get("amount") or 0), float(cb.get("spent") or 0)
        if amount <= 0 or spent <= 0:
            continue
        with_spend += 1
        if amount < NOMINAL_REGISTERED:
            nominal += 1                   # stated on the page, never ranked
            continue
        if spent <= amount:
            continue
        rows.append({
            "contract_id": row.get("contract_id"), "normalized_contract_id": mid,
            "title": row.get("title") or row.get("contract_title") or "",
            "vendor_name": row.get("vendor_name") or "", "vendor_id": row.get("vendor_id"),
            "agency": row.get("agency") or "", "org_id": row.get("org_id"),
            "end_date": row.get("end_date") or "",
            "registered_amount": amount, "spent": spent,
            "times_estimate": round(spent / amount, 1),
            "beyond_estimate": spent - amount,
        })
    rows.sort(key=lambda r: -r["beyond_estimate"])
    return {"requirements": req, "with_spending": with_spend, "past_estimate": len(rows),
            "nominal": nominal, "rows": rows}


@router.get("/requirements-estimates")
async def requirements_estimates_endpoint(limit: int = Query(100, ge=1, le=2000)):
    """Requirements contracts whose spending ran past their registered estimate, as
    information (see requirements_estimates). Checkbook's figures, ranked by the amount
    spent beyond the estimate; `times_estimate` is spent / registered amount."""
    T = await _load_master_totals()
    if not T.get("cb"):
        return {"available": False, "reason": "Checkbook's master figures have not loaded"}
    tech = await _technology_masters()
    if not tech:
        return {"available": False, "reason": "the master agreement list is unavailable"}
    out = requirements_estimates(T, tech)
    # `times_estimate` is CALCULATED (Databook divides two Checkbook figures): the page marks it.
    # `as_of`: when Checkbook was asked for these figures, which the page prints (audit M9).
    return {"available": True, "provenance": "derived", **out, "rows": out["rows"][:limit],
            "as_of": await masterfigures.as_of(PostgresModelAsync, [r["normalized_contract_id"] for r in out["rows"]])}


@router.get("/master-orders")
async def master_orders(master: str = "", vendor_id: str = "", limit: int = 25):
    """The orders placed under master agreements, traced to each agreement through
    Checkbook's `parent_contract_id` (refresh_master_orders.py): one master (`master`,
    any spelling of its id), or every master one vendor holds (`vendor_id`, the PASSPort
    supplier id, through `vendorids.unique_map` as every row here: a shared name has no
    id and matches nothing). Read by the MCP tools (procurement plan P2.4).

    ⚠⚠ ONLY THE MASTERS THE PRODUCTS PAGE SHOWS ARE TRACED: refresh_master_orders.py
    reads its set from this router's payload, so any other master (hardware, services,
    non-technology) is `tracked: false`, which a reader is told as "not tracked here",
    never as $0. Paid is None while the payment scan has not run (`paid_loaded`).
    Nothing is computed here that _paid_coverage / _master_paid do not already compute
    for the page: each master's verdict is _paid_coverage over that one master.
    """
    data = await _loaded()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason", "unavailable")}
    key = re.sub(r"[^A-Z0-9]", "", (master or "").upper())
    vid = str(vendor_id or "").strip()
    if not key and not vid:
        return {"available": False, "reason": "pass master or vendor_id"}
    # Starts the payment scan when cold (never awaited: see _spend_by_year).
    await _spend_by_year(data["rows"])
    paid_by_id = _paid_by_id()
    limit = max(1, min(int(limit or 25), 200))
    seen, out = set(), []
    for r in data["rows"]:
        nid = str(r.get("normalized_contract_id") or "").upper()
        if not nid or nid in seen or not _is_m(r):
            continue
        if not ((key and nid == key) or (vid and str(r.get("vendor_id") or "") == vid)):
            continue
        seen.add(nid)
        cov = _paid_coverage({nid: _lim(r)}, paid_by_id)
        status = next((name for k, name in _MASTER_STATUS if cov.get(k)), "untraced")
        own, _via = _row_paid(r, paid_by_id)
        kids = _MASTER_ORDERS["children"].get(nid, [])
        payee_of = (_SPEND_CACHE.get("payee_by_order") or {}) if paid_by_id is not None else {}
        orders = sorted(({"order_id": o, "agency": _MASTER_ORDERS.get("order_agency", {}).get(o) or "",
                          "payee": payee_of.get(o) or "",
                          "paid": (paid_by_id.get(o, 0.0) if paid_by_id is not None else None)}
                         for o in kids), key=lambda o: (-(o["paid"] or 0.0), o["order_id"]))
        # Who placed them: every order, by the ordering agency as Checkbook spells it.
        by_ag = {}
        for o in orders:
            a = by_ag.setdefault(o["agency"], {"agency": o["agency"], "orders": 0,
                                               "paid": 0.0 if paid_by_id is not None else None})
            a["orders"] += 1
            if paid_by_id is not None:
                a["paid"] += o["paid"] or 0.0
        cb = _MASTER_ORDERS["cb"].get(nid) or {}
        out.append({
            "contract_id": r.get("contract_id"), "normalized_contract_id": nid,
            "title": r.get("contract_title") or "", "vendor_name": r.get("vendor_name") or "",
            "vendor_id": r.get("vendor_id"), "agency": r.get("agency") or "",
            "start_date": r.get("start_date") or "", "end_date": r.get("end_date") or "",
            "authorized_limit": _lim(r), "limit_source": r.get("limit_source") or "passport",
            "source": r.get("source") or "passport", "family": r.get("family") or "", "slug": r.get("slug") or "",
            "status": status,
            # Paid through its orders (Checkbook's own total for a Checkbook-only master
            # whose orders are not traced yet: status checkbook_total), and under its own id.
            "paid_orders": cov["paid_via_masters"], "paid_own": own,
            "cb_spent": cb.get("spent") if cb.get("found") else None,
            "orders_total": len(kids), "orders": orders[:limit],
            # Paid on its traced orders in each fiscal year (the master agreement page's
            # chart): traced orders only, so a `checkbook_total` master's years are partial.
            "by_year": _orders_by_year(kids),
            "payees": _orders_by_payee(orders) if paid_by_id is not None else None,
            "by_agency": sorted(by_ag.values(), key=lambda a: (-(a["paid"] or 0.0), -a["orders"])),
        })
    from_totals = False
    T = await _load_master_totals()
    if key and not out:
        row = (await _technology_masters()).get(key) if T["available"] else None
        # ⚠ A master the job found NO orders for has no totals row: it reads "not tracked
        # here" (tracked: false), never "$0, partial" (measured 10-18: 433 of 1,166).
        if row is not None and key in T["total"]:
            out.append(_master_from_totals(key, row, T, limit))
            from_totals = True
    for m in out:
        # ⚠ WHO ORDERED, BY ORGANISATION (audit M10): Checkbook names one agency under
        # two strings (Dell's ELA listed DCAS twice), so the rows merge on org id
        # through the one owner. Paid stays None while payments load.
        if m.get("by_agency"):
            loaded = any(a.get("paid") is not None for a in m["by_agency"])
            merged = await agencyalias.group_by_org(
                PostgresModelAsync, m["by_agency"], "agency",
                ["orders", "paid"] if loaded else ["orders"], logger,
                label_key="paid" if loaded else "orders")
            m["by_agency"] = sorted(({**a, "orders": int(a["orders"])} for a in merged),
                                    key=lambda a: (-(a.get("paid") or 0.0), -a["orders"]))
        nid = m["normalized_contract_id"]
        ctype = (T.get("ctype") or {}).get(nid, "")
        cbx = (T.get("cb") or {}).get(nid) or _MASTER_ORDERS["cb"].get(nid) or {}
        m["contract_type"] = ctype
        m["requirements"] = requirements_contract(ctype)
        m["registered_amount"] = cbx.get("amount") if cbx.get("found") else None
    out.sort(key=lambda m: -(m["paid_orders"] or 0.0))
    return {
        "available": True, "master": master, "vendor_id": vid,
        # How old Checkbook's figure and the order totals are; the page prints it (audit M9).
        "as_of": await masterfigures.as_of(PostgresModelAsync, [m["normalized_contract_id"] for m in out]),
        "map_available": bool(_MASTER_ORDERS.get("available")),
        "paid_loaded": paid_by_id is not None or from_totals,
        "tracked": bool(out),
        "masters": out,
        "summary": _paid_coverage({m["normalized_contract_id"]: m["authorized_limit"]
                                   for m in out if not m.get("totals_from_job")}, paid_by_id),
    }


def reconcile_items(T, tech):
    """The reconcile page's items and context, over EVERY master on the Master agreements list
    (`tech`, {normalized id: row}) from the job's totals and Checkbook's figures (`T`, from
    _load_master_totals). Pure, so the rules are tested without a database.

    - `no_orders` (an ITEM): Checkbook reports money spent through the agreement, yet no
      order traced to it (no order in Checkbook's contract records names it as parent, as far
      as the PIN and order-by-order searches find).
    - `partly_traced` (CONTEXT, never an item): orders were traced, but the City payments on
      them account for less than _MASTER_PAID_MIN_COVERAGE of Checkbook's figure. Not two
      records disagreeing: the payment records Databook holds may not reach every year an
      order was paid in, which is our gap, not the City's. Counted and stated, so the page
      never says every agreement's spending is traced when only one order of it was.
    """
    items, partly, partly_gap = [], 0, 0.0
    cbs, tots = T.get("cb") or {}, T.get("total") or {}
    for mid, row in tech.items():
        cb = cbs.get(mid) or {}
        spent = cb.get("spent") if cb.get("found") else None
        if spent is None or spent <= 0:
            continue
        tot = tots.get(mid) or {}
        linked = int(tot.get("orders_linked") or 0)
        paid = float(tot.get("paid") or 0.0)
        if linked == 0:
            items.append({"kind": "no_orders", "contract_id": row.get("contract_id"), "normalized_contract_id": mid,
                          "title": row.get("title") or row.get("contract_title") or "",
                          "vendor_name": row.get("vendor_name") or "", "vendor_id": row.get("vendor_id"),
                          "agency": row.get("agency") or "", "org_id": row.get("org_id"),
                          "end_date": row.get("end_date") or "", "source": row.get("source") or "passport",
                          "cb_spent": spent})
        elif paid < _MASTER_PAID_MIN_COVERAGE * spent:
            partly += 1
            partly_gap += spent - paid
    items.sort(key=lambda i: -i["cb_spent"])
    return {"masters_checked": len(tech), "items": items,
            "partly_traced": {"count": partly, "gap": partly_gap,
                              "threshold_pct": round(100 * _MASTER_PAID_MIN_COVERAGE)}}


@router.get("/reconcile")
async def reconcile():
    """WHAT DOESN'T RECONCILE (owner, 2026-10-16): master agreements whose City records
    disagree with each other, for the public page /sites/digital-services/reconcile.

    Owner decision: public from day one, no reviewer sign-off per item, because every item is
    CALCULATED from City records (never AI output), marked so and stated without a conclusion.
    Our own pipeline gaps are NOT items: they belong in Workspace data health.

    ⚠⚠ EVERY MASTER ON THE LIST (audit M8, 2026-10-20). This was scoped to the Products
    page's 346 licence masters, because only they were searched order by order; since
    #832 refresh_master_orders.py traces every master on the Master agreements list, so
    the check reads the job's totals for all of them (reconcile_items).

    ⚠⚠ NO "SPENT ABOVE THE LIMIT" (removed 2026-10-18, owner). All 194 agreements it listed
    were REQUIREMENTS CONTRACTS (Checkbook's contract type), whose registered amount is the
    agency's ESTIMATE of need, not a cap: spending above it is not two records disagreeing.
    Each master agreement page states that multiple instead, worded as an estimate.
    """
    T = await _load_master_totals()
    if not T.get("available") or not T.get("cb"):
        return {"available": False, "reason": "the master-order totals have not loaded"}
    tech = await _technology_masters()
    if not tech:
        return {"available": False, "reason": "the master agreement list is unavailable"}
    out = reconcile_items(T, tech)
    items = out["items"]
    return {"available": True, "masters_checked": out["masters_checked"],
            "counts": {"no_orders": len(items)} if items else {}, "items": items,
            "partly_traced": out["partly_traced"],
            # How old Checkbook's figures and the order totals are; the page prints it (audit M9).
            "as_of": await masterfigures.as_of(PostgresModelAsync, list(tech))}


@router.get("/capabilities/export")
async def capabilities_export():
    """The cross-agency function view as CSV.

    ⚠ This is the most novel table on the page -- "how many different products do
    we buy to do one job, in how many agencies" is the consolidation question, and
    it is the one an advocate most wants to take away. Only the contract-level
    export existed, so the one view nobody else publishes was the one view you
    could not download.
    """
    data = await _loaded()
    if not data.get("available"):
        return Response("error,no license data\n", media_type="text/csv")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["function", "function_label", "distinct_products", "agencies",
                "contracts", "committed_value", "flagged_worth_consolidating"])
    for a in _capability_rollup(data["rows"], data.get("classes") or {}):
        w.writerow([a["key"], a["label"], a["products"], a["agencies"],
                    a["contracts"], round(a["value"], 2),
                    "yes" if a["fragmented"] else "no"])
    return Response(
        buf.getvalue(), media_type="text/csv",
        headers={"Content-Disposition":
                 'attachment; filename="nyc-software-by-function.csv"'})


@router.get("/export")
async def export():
    """Contract-level CSV, matching what the page shows."""
    data = await _loaded()
    if not data.get("available"):
        return Response("error,no license data\n", media_type="text/csv")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["contract_id", "family", "product", "purpose", "agency", "vendor_name",
                "award_amount", "current_amount",
                # The raw amounts above are kept; these two say what each one IS.
                "master_agreement", "committed", "authorized_limit",
                "start_date", "end_date",
                "expiring_before_2030", "procurement_method", "competitively_bid",
                "ai_model", "unidentified_product",
                # The day Checkbook NYC was asked for this row's registered amount, where the
                # amount is Checkbook's (a master PASSPort lists at $0, or one only Checkbook
                # holds); blank where it is PASSPort's (audit M9 follow-up).
                "checkbook_as_of"])
    for r in sorted(data["rows"], key=lambda x: (-x["value"], -_lim(x))):
        w.writerow([r.get("contract_id"), r.get("family"), r.get("product"),
                    r.get("purpose"), r.get("agency"), r.get("vendor_name"),
                    r.get("award_amount"), r.get("current_amount"),
                    "yes" if _is_m(r) else "no", round(r["value"], 2), round(_lim(r), 2),
                    r.get("start_date"), r.get("end_date"),
                    "yes" if r["expiring"] else "no", r.get("procurement_method"),
                    "yes" if r["competitive"] else "no", r.get("ai_model"),
                    "yes" if r.get("is_generic") else "no", _checkbook_checked(r)])
    return Response(
        buf.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="nyc-software-licenses.csv"'})
