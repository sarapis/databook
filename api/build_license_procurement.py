#!/usr/bin/env python3
"""Build the procurement-analysis layer over licence families.

Three things, in one idempotent pass, because they are one logical refresh:

  1. PURCHASE CLASS  -- what kind of thing each family is (seed:
     license_family_class.csv). ⚠⚠ This exists because the replaceability rating
     HIDES MONEY: "could the City build this itself?" is the wrong question for
     infrastructure, so AWS ($6.80M) sits on `low` and drops out of every
     replaceability view, while the whole `high` set is $10.13M. Classifying the
     purchase is what lets the right question get asked of each line.

  2. CURATED CANDIDATES -- hand-reviewed replacement suggestions (seed:
     license_replacement_candidates.csv), tier `curated`.

  3. AUTO CANDIDATES -- mechanical matches against the catalogue's precomputed
     inverted index, tier `auto`.

⚠⚠ ONLY `curated` ROWS EVER RENDER. Auto rows land in
docs/license-replacement-review.md for review; promoting one means adding it to
the seed, where it is a diff. This is the #146 lesson made structural: an
unreviewed candidate must not be able to reach a public page by accident.

⚠ AN EMPTY MATCH MEANS "NOT MAPPED", NOT "NO ALTERNATIVE EXISTS". The
catalogue's `replaces` index maps only a small minority of its entries, so most
empty matches are unmapped keys rather than absent alternatives. The only
absences safe to report as real gaps are the ones the catalogue itself asserts
in /meta.json -> known_gaps.
⚠ Do NOT quote a coverage figure from this docstring -- read it from the live
`license_catalogue_meta` row, which the run below writes. A figure typed here
is a SNAPSHOT and this one had already rotted once: it read "95 of 1,995
entries" and measured 290 of 3,249 on 2026-09-01, i.e. the index had roughly
tripled while the docstring still argued for more caution than the data did.
⚠ And a product absent from the `replaces` index may still BE in the catalogue
as an entry -- measured 2026-09-01, Keycloak, Matomo, Plausible and Limesurvey
are all present as entries while the proprietary products they answer (Gigya,
Webtrends) map to nothing. Probe `entry_names` before calling something a gap.

    docker compose exec -T api python build_license_procurement.py
    docker compose exec -T api python build_license_procurement.py --offline
"""
import argparse
import asyncio
import csv
import json
import os
import re
import sys
import urllib.request
from collections import Counter

from modules import autoload  # noqa: F401,E402
from modules import dbcreds  # noqa: E402
from modules import licenseclass  # noqa: E402
from modules import contractkind  # noqa: E402
from modules import assessmentunit as au  # noqa: E402
from modules.errfmt import exc_str  # noqa: E402
from modules.pagelog import PageLog  # noqa: E402
from config import Config  # noqa: E402
import asyncpg  # noqa: E402

SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed")
# ⚠ The canonical host. `govoss-catalog.vercel.app` now 308-redirects here
# (measured 2026-10-02); following a 308 is a Python 3.11+ behaviour this fetch
# should not lean on.
BASE = "https://govoss.cat"
# ⚠ Pin the VERSIONED alias. The unversioned path is free to change shape; this
# one is the catalogue's own promise not to break consumers.
ENTRIES_URL = f"{BASE}/v1/entries.json"
BYPRODUCT_URL = f"{BASE}/by-product.json"
META_URL = f"{BASE}/meta.json"
SNAPSHOT = os.path.join(SEED_DIR, "govoss_catalog_snapshot.json")
USER_AGENT = "databook.nyc/1 (+https://databook.nyc; licence replacement matching)"

# ⚠ Floors, not warnings. A truncated fetch that silently shrank the match pool
# would look like "the catalogue has fewer options now" -- the same class as the
# org crosswalk's row-count guard, which caught exactly this.
MIN_ENTRIES = 1500
MIN_MAPPED_PRODUCTS = 50

DDL = """
CREATE TABLE IF NOT EXISTS license_family_class (
    family     text PRIMARY KEY,
    class      text NOT NULL,
    lever      text NOT NULL DEFAULT '',
    why        text NOT NULL DEFAULT '',
    built_at   timestamptz NOT NULL DEFAULT now()
);
-- ⚠ `capability` and `tier` are declared HERE as well as in
-- classify_license_purchases.py, because routers/licenses.py SELECTs both and its
-- fetch is wrapped in a try/except that logs and leaves `classes` EMPTY on error.
-- So on a database where only this script had ever run, a missing column would
-- silently empty the entire purchase-class view rather than raise -- the #146
-- failure shape. Idempotent, so declaring it twice costs nothing.
ALTER TABLE license_family_class ADD COLUMN IF NOT EXISTS capability text NOT NULL DEFAULT '';
ALTER TABLE license_family_class ADD COLUMN IF NOT EXISTS tier text NOT NULL DEFAULT 'auto';
-- ⚠ PRODUCT-grain class, an OVERRIDE of the family's. A family is a merge of
-- product spellings, so one class per family could not hold two answers: $68.9M
-- of Microsoft support sat inside a `software-licence` family being asked about
-- open-source substitutes. `product_norm` is norm(product_raw), so one row
-- covers every spelling. See modules/licenseclass.py.
CREATE TABLE IF NOT EXISTS license_product_class (
    product_norm text PRIMARY KEY,
    product      text NOT NULL DEFAULT '',
    class        text NOT NULL,
    lever        text NOT NULL DEFAULT '',
    why          text NOT NULL DEFAULT '',
    tier         text NOT NULL DEFAULT 'curated',
    built_at     timestamptz NOT NULL DEFAULT now()
);
-- ⚠⚠ WHO MAKES IT. Entirely curated -- there is no `tier` column because there
-- is no automatic tier and must not be one. Every other claim on a family page
-- is about a CONTRACT. This one names a COMPANY, where being wrong is a
-- different kind of wrong. An absent row renders "Maker not yet identified",
-- which is the correct state for the 794 families nobody has researched.
-- ⚠ `maker_vendor_id` is a PASSPort supplier id looked up against `vendors`,
-- never derived from the name: `%HEXAGON%` matches an electrical contractor and
-- `%BROADCOM%` matches WCA Technologies. Blank is meaningful -- it says the
-- maker is not a registered City vendor, so every dollar reaches it through a
-- reseller.
CREATE TABLE IF NOT EXISTS license_family_maker (
    family           text PRIMARY KEY,
    maker            text NOT NULL,
    maker_kind       text NOT NULL DEFAULT 'company',
    maker_vendor_id  text NOT NULL DEFAULT '',
    parent           text NOT NULL DEFAULT '',
    formerly         text NOT NULL DEFAULT '',
    hq               text NOT NULL DEFAULT '',
    ticker           text NOT NULL DEFAULT '',
    website          text NOT NULL DEFAULT '',
    source_url       text NOT NULL DEFAULT '',
    as_of            text NOT NULL DEFAULT '',
    why              text NOT NULL DEFAULT '',
    built_at         timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS license_replacement_candidate (
    family         text NOT NULL,
    candidate      text NOT NULL DEFAULT '',
    candidate_kind text NOT NULL,
    confidence     text NOT NULL,
    licence        text NOT NULL DEFAULT '',
    gov_adopters   integer,
    url            text NOT NULL DEFAULT '',
    why            text NOT NULL DEFAULT '',
    tier           text NOT NULL DEFAULT 'auto',
    searched_at    timestamptz NOT NULL DEFAULT now(),
    product_line   text NOT NULL DEFAULT '',
    unit_kind      text NOT NULL DEFAULT 'publisher',
    source         text NOT NULL DEFAULT 'seed',
    PRIMARY KEY (family, product_line, candidate, tier)
);
-- ⭐ THE ASSESSMENT UNIT (owner ruling 5, modules/assessmentunit): `family` is the
-- publisher, `product_line` the line the row is about, `unit_kind` which of the two it
-- is filed under. `source` says who wrote a curated row: 'seed' (this build, from the
-- seed) or 'workspace' (a Workspace decision applied live, kept until the seed decides
-- that unit). The primary key gains product_line in main() when an older table lacks it.
ALTER TABLE license_replacement_candidate ADD COLUMN IF NOT EXISTS product_line text NOT NULL DEFAULT '';
ALTER TABLE license_replacement_candidate ADD COLUMN IF NOT EXISTS unit_kind text NOT NULL DEFAULT 'publisher';
ALTER TABLE license_replacement_candidate ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'seed';
CREATE INDEX IF NOT EXISTS idx_lrc_family ON license_replacement_candidate (family);
CREATE INDEX IF NOT EXISTS idx_lrc_tier   ON license_replacement_candidate (tier);
CREATE TABLE IF NOT EXISTS license_catalogue_meta (
    id           integer PRIMARY KEY DEFAULT 1,
    generated_at text NOT NULL DEFAULT '',
    entries      integer NOT NULL DEFAULT 0,
    mapped_products integer NOT NULL DEFAULT 0,
    known_gaps   jsonb,
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT license_catalogue_meta_single CHECK (id = 1)
);
"""


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def read_seed(name):
    """⚠ Strip comment lines BEFORE the CSV parser. A `#` line containing a comma
    parses as a real row otherwise -- a bug already paid for in this codebase."""
    path = os.path.join(SEED_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    return [r for r in csv.DictReader(lines)
            if any((v or "").strip() for v in r.values())]


def fetch_catalogue(offline, log=None):
    """Live fetch, snapshotted. --offline replays the snapshot so a build is
    reproducible and CI never depends on a third-party host."""
    if offline:
        if not os.path.exists(SNAPSHOT):
            print(f"REFUSING: --offline but no snapshot at {SNAPSHOT}")
            return None
        data = json.load(open(SNAPSHOT, encoding="utf-8"))
        print(f"offline: replaying snapshot fetched {data.get('fetched_at')}")
        return data

    out = {}
    for key, url in (("meta", META_URL), ("by_product", BYPRODUCT_URL),
                     ("entries", ENTRIES_URL)):
        try:
            # ⚠⚠ IDENTIFY OURSELVES. govoss.cat sits behind Cloudflare, which
            # answers Python's default `Python-urllib/3.x` with 403 (measured
            # 2026-10-02) -- so once the old vercel alias began 308-redirecting
            # here, every pull would REFUSE. A named UA gets 200.
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=90) as r:
                body = r.read()             # the exact bytes, logged before parsing
            if log is not None:
                log.add(url, body, label=key)
            out[key] = json.loads(body.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"REFUSING: could not fetch {url}: {exc_str(exc)}")
            return None

    entries = out["entries"] if isinstance(out["entries"], list) \
        else out["entries"].get("entries", [])
    # ⚠ The ACTIVE catalogue only. /entries.json also carries set-aside rows
    # flagged `excluded: true` (714 of 3,853 on 2026-09-29; meta.json's counts_note
    # says to filter on it), and matching against one would offer an alternative
    # the catalogue itself withdrew.
    entries = [e for e in entries if not e.get("excluded")]
    if len(entries) < MIN_ENTRIES:
        print(f"REFUSING: only {len(entries)} catalogue entries "
              f"(floor {MIN_ENTRIES}) -- treating as a truncated fetch")
        return None
    if len(out["by_product"]) < MIN_MAPPED_PRODUCTS:
        print(f"REFUSING: only {len(out['by_product'])} mapped products "
              f"(floor {MIN_MAPPED_PRODUCTS})")
        return None

    data = {
        "fetched_at": None,   # stamped by the caller; scripts avoid clock calls
        "generated_at": out["meta"].get("generated_at", ""),
        "counts": out["meta"].get("counts", {}),
        "known_gaps": out["meta"].get("known_gaps", {}),
        "by_product": out["by_product"],
        # ⚠ Keep only what the matcher needs. The full entries file is 2.9 MB and
        # committing it would put a third party's dataset in our history.
        "entry_names": sorted({(e.get("name") or "") for e in entries
                               if e.get("name") and not e.get("link_dead")}),
        "entries": len(entries),
    }
    return data


def live_facts(by_product):
    """{norm(candidate name): {"adopters", "licence"}} from the live catalogue.

    One entry per name; where several proprietary products list the same
    alternative, the row with the most adopters wins (the catalogue's fullest
    record of it)."""
    best = {}
    for alts in (by_product or {}).values():
        for a in (alts if isinstance(alts, list) else (alts or {}).get("alternatives", [])):
            k = norm(a.get("name") or "")
            if k and (k not in best or (a.get("adopters") or 0) > (best[k].get("adopters") or 0)):
                best[k] = a
    return {k: {"adopters": a.get("adopters"),
                "licence": (a.get("licence_spdx") or a.get("licence") or "").strip()}
            for k, a in best.items()}


def curated_drift(cand_rows, by_product):
    """Curated candidates whose seed copies of the catalogue's FACTS (licence,
    government adopters) differ from the live catalogue, which is applied. Listed
    so the seed and any `why` prose quoting the old figure can be refreshed
    (LimeSurvey: 18 in the seed, 19 live on 2026-10-02)."""
    live = {k: {"adopters": v["adopters"], "licence_spdx": v["licence"]}
            for k, v in live_facts(by_product).items()}
    out = []
    for r in cand_rows:
        a = live.get(norm(r.get("candidate") or ""))
        if not a:
            continue
        changes = []
        seed_n = (r.get("gov_adopters") or "").strip()
        if seed_n.isdigit() and a.get("adopters") is not None and int(seed_n) != int(a["adopters"]):
            changes.append(f"adopters {seed_n} -> {a['adopters']}")
        live_lic = (a.get("licence_spdx") or a.get("licence") or "").strip()
        seed_lic = (r.get("licence") or "").strip()
        if seed_lic and live_lic and seed_lic.lower() != live_lic.lower():
            changes.append(f"licence {seed_lic} -> {live_lic}")
        if changes:
            out.append({"unit": r["unit"].strip(), "candidate": r["candidate"].strip(),
                        "changes": changes})
    return out


_CONF_ORDER = {"strong": 0, "partial": 1, "adjacent": 2}


def best_alt(alts):
    """Strongest confidence first, then most government adopters.

    ⚠ Ranking by ADOPTION, not text similarity. `LimeSurvey, 18 adopters,
    GPL-3.0` is the argument a public-sector buyer needs; a similarity score is
    not. Adoption is also the one field here that is a fact rather than a
    judgement."""
    return sorted(alts, key=lambda a: (_CONF_ORDER.get(a.get("confidence"), 3),
                                       -(a.get("adopters") or 0)))[0]


def seed_unit(r, line_owner):
    """(publisher, product_line, unit_kind) one seed row is filed under (owner ruling 5,
    modules/assessmentunit). A LINE row belongs to whatever publisher its line has NOW
    (a reviewed publisher change carries its assessments); a line no longer in the data
    keeps the seed's publisher and resolves to `orphan` (not shown; re-home queue).
    A PUBLISHER row keeps its publisher; `product_line` is the line it had then."""
    kind = (r.get("unit_kind") or au.PUBLISHER).strip()
    line = (r.get("product_line") or "").strip()
    pub = (r.get("publisher") or "").strip()
    if kind not in au.UNIT_KINDS:
        raise ValueError(f"{r.get('unit')!r}: unit_kind {kind!r} is not one of {au.UNIT_KINDS}")
    if kind == au.LINE:
        return line_owner.get(line) or pub, line, au.LINE
    return pub, line, au.PUBLISHER


def match_name(name, alias, by_product, bp_idx):
    """(catalogue product key, alternatives) for one name, or None: its alias, the exact
    key, then a substring of a long key (the chain the family matcher always used)."""
    hit = (alias, by_product.get(alias, [])) if alias else None
    if not hit or not hit[1]:
        hit = bp_idx.get(norm(name))
    if not hit:
        k = norm(name)
        for nk, pair in bp_idx.items():
            if len(nk) > 5 and (nk in k or k in nk):
                hit = pair
                break
    return hit if hit and hit[1] else None


async def _ensure_unit_key(conn):
    """Give an older table the unit's primary key (family, product_line, candidate, tier):
    two lines of one publisher may name the same candidate (Alchemer and SurveyGizmo ->
    LimeSurvey). Checked first, so a table that has it takes no lock."""
    cols = {r["attname"] for r in await conn.fetch(
        """SELECT a.attname FROM pg_index i
             JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
            WHERE i.indrelid = 'license_replacement_candidate'::regclass AND i.indisprimary""")}
    if "product_line" not in cols:
        async with conn.transaction():
            await conn.execute("ALTER TABLE license_replacement_candidate "
                               "DROP CONSTRAINT IF EXISTS license_replacement_candidate_pkey")
            await conn.execute("ALTER TABLE license_replacement_candidate "
                               "ADD PRIMARY KEY (family, product_line, candidate, tier)")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true",
                    help="replay the committed snapshot instead of fetching")
    ap.add_argument("--report", default="docs/license-replacement-review.md")
    args = ap.parse_args()

    # Provenance (owner, 2026-10-05): the pull is three requests, recorded as ONE
    # record with a manifest of its pages against license_catalogue_meta.
    log = None if args.offline else PageLog("https://govoss.cat", kind="govoss-pages")
    cat = fetch_catalogue(args.offline, log)
    if cat is None:
        return 1

    by_product = cat["by_product"]
    bp_idx = {norm(k): (k, v) for k, v in by_product.items()}
    # Keyed on the assessment UNIT's name (a product line, or a one-line publisher).
    aliases = {r["unit"].strip(): (r.get("catalogue_product") or "").strip()
               for r in read_seed("license_product_aliases.csv") if r.get("unit")}

    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        for stmt in DDL.strip().split(";"):
            # ⚠⚠ SKIP A COMMENT-ONLY CHUNK, and the reason is a trap worth
            # knowing: this splits on ";" without parsing, so a SEMICOLON INSIDE
            # A `--` COMMENT cuts a statement in half and leaves a fragment that
            # is nothing but comment text. Postgres returns no command tag for
            # it, and asyncpg then dies on `'NoneType' object has no attribute
            # 'decode'` -- an error naming nothing, from a line that looks
            # correct. Cost an hour on 2026-09-18 when a new table's comment
            # read "...is about a CONTRACT; this one names a COMPANY".
            body = "\n".join(l for l in stmt.splitlines()
                             if not l.strip().startswith("--")).strip()
            if body:
                await conn.execute(stmt)
        await _ensure_unit_key(conn)

        # --- our families -------------------------------------------------
        # ⭐ Publishers AND their product lines (owner ruling 5): an assessment is filed on
        # the line when its publisher has more than one, else on the publisher.
        lf_cols = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'license_family'")}
        line_col = ("coalesce(nullif(lf.product_line, ''), lf.family)" if "product_line" in lf_cols
                    else "lf.family")
        lines = au.lines_of([dict(r) for r in await conn.fetch(
            f"SELECT DISTINCT lf.family, {line_col} AS product_line, lf.is_generic "
            f"FROM license_family lf")])
        line_owner = {ln: pub for pub, ls in lines.items() for ln in ls}
        fams = await conn.fetch(f"""
            -- Committed money only: a master agreement's registered amount is not
            -- added to it (audit B2, test_committed_money_sums.py).
            WITH c AS (
                SELECT DISTINCT ON (contract_id) contract_id, current_amount, award_amount
                FROM contracts WHERE contract_id IS NOT NULL
                ORDER BY contract_id, coalesce(current_amount,0) DESC
            )
            SELECT lf.family, {line_col} AS product_line,
                   count(*)                                          AS contracts,
                   sum(coalesce(c.current_amount, c.award_amount, 0))
                       FILTER (WHERE NOT {contractkind.sql_is_master('c.contract_id')}) AS value
            FROM digital_contract_enrichment e
            JOIN c ON c.contract_id = e.contract_id
            JOIN license_family lf ON lf.product_raw = e.license_product
            WHERE e.is_license AND NOT lf.is_generic
            GROUP BY 1, 2
        """)
        if not fams:
            print("REFUSING: no licence families found -- has the classifier run?")
            return 1
        fam_value, line_value = {}, {}
        for f in fams:
            fam_value[f["family"]] = fam_value.get(f["family"], 0.0) + float(f["value"] or 0)
            line_value[f["product_line"]] = line_value.get(f["product_line"], 0.0) + float(f["value"] or 0)
        # ⚠ PLUS the families only a Checkbook-only master agreement holds (as the
        # family build reads them), so they are matched against replacements too.
        # Their value stays 0 here: a master's figure is a CEILING, and this value
        # is committed money (never sum the two); they sort last in the review list.
        if await conn.fetchval("SELECT to_regclass('public.checkbook_master_enrichment') IS NOT NULL "
                               "AND to_regclass('public.checkbook_masters') IS NOT NULL"):
            for r in await conn.fetch(f"""
                SELECT DISTINCT lf.family, {line_col} AS product_line
                FROM checkbook_master_enrichment ce
                JOIN checkbook_masters m ON m.contract_id = ce.contract_id
                JOIN license_family lf ON lf.product_raw = ce.license_product
                WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license AND NOT lf.is_generic
            """):
                fam_value.setdefault(r["family"], 0.0)
                line_value.setdefault(r["product_line"], 0.0)

        # --- 1. purchase class (curated seed only; no AI in this script) ---
        cls_rows = read_seed("license_family_class.csv")
        async with conn.transaction():
            # ⚠ NO TRUNCATE. It would wipe the 392 AI-assigned capabilities every
            # time this loader ran, and the next page render would show a
            # half-empty function view with nothing reporting why.
            await conn.execute("UPDATE license_family_class SET tier='auto' "
                               "WHERE tier='curated'")
            for r in cls_rows:
                # ⚠ tier='curated' and a non-empty capability must both stick:
                # the AI pass writes only where tier <> 'curated', so a hand-set
                # function survives every refresh. A blank capability here leaves
                # the AI's value alone rather than erasing it.
                cap = (r.get("capability") or "").strip()
                await conn.execute(
                    """INSERT INTO license_family_class
                           (family, class, lever, why, capability, tier)
                       VALUES ($1,$2,$3,$4,$5,'curated')
                       ON CONFLICT (family) DO UPDATE
                       SET class=EXCLUDED.class, lever=EXCLUDED.lever,
                           why=EXCLUDED.why, tier='curated',
                           capability = CASE WHEN EXCLUDED.capability <> ''
                                             THEN EXCLUDED.capability
                                             ELSE license_family_class.capability END""",
                    r["family"].strip(), r["class"].strip(),
                    (r.get("lever") or "").strip(), (r.get("why") or "").strip(), cap)
        # ⚠ A class row names a PUBLISHER or, since group H, a PRODUCT LINE (the pages
        # resolve product -> line -> publisher). Checked against publishers alone, 48 live
        # line rows read as "no live family" (52 warned, 4 real; 2026-10-21).
        live_units = set(fam_value) | set(line_value)
        unknown_cls = [r["family"] for r in cls_rows if r["family"].strip() not in live_units]
        print(f"purchase classes: {len(cls_rows)} loaded"
              + (f"  ⚠ {len(unknown_cls)} name no live publisher or product line (kept: they apply "
                 f"again if the product returns to the licence scope): {unknown_cls[:5]}"
                 if unknown_cls else ""))

        # --- 1a-bis. WHO MAKES IT -----------------------------------------
        # ⚠ A straight replace is safe here and nowhere else in this file: every
        # row is curated, so there is no AI-written value to preserve. The other
        # loaders must not TRUNCATE precisely because they share their table with
        # an automatic pass.
        mk_rows = read_seed("license_family_maker.csv")
        async with conn.transaction():
            await conn.execute("DELETE FROM license_family_maker")
            for r in mk_rows:
                await conn.execute(
                    """INSERT INTO license_family_maker
                           (family, maker, maker_kind, maker_vendor_id, parent,
                            formerly, hq, ticker, website, source_url, as_of, why)
                       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)""",
                    r["family"].strip(), r["maker"].strip(),
                    (r.get("maker_kind") or "company").strip(),
                    (r.get("maker_vendor_id") or "").strip(),
                    (r.get("parent") or "").strip(), (r.get("formerly") or "").strip(),
                    (r.get("hq") or "").strip(), (r.get("ticker") or "").strip(),
                    (r.get("website") or "").strip(), (r.get("source_url") or "").strip(),
                    (r.get("as_of") or "").strip(), (r.get("why") or "").strip())
        unknown_mk = [r["family"] for r in mk_rows if r["family"].strip() not in set(fam_value) | set(line_value)]
        print(f"makers: {len(mk_rows)} loaded"
              + (f"  ⚠ {len(unknown_mk)} name no live publisher or product line (kept): {unknown_mk[:5]}"
                 if unknown_mk else ""))

        # --- 1b. PRODUCT-grain class overrides ----------------------------
        # ⚠ Why a second table rather than more rows in the one above: the family
        # class is the DEFAULT and is mostly AI-assigned, while these are
        # exceptions where the purchase kind inside a family genuinely differs.
        # Keeping them apart is what lets an absent product mean "the family
        # answer is fine" instead of "unclassified".
        prod_rows = read_seed("license_product_class.csv")
        known_products = {r["product_raw"]: r["product_norm"] for r in (
            await conn.fetch("SELECT product_raw, product_norm FROM license_family"))}
        known_norms = set(known_products.values())
        async with conn.transaction():
            # ⚠ Deletes only `curated`, not the whole table. Nothing writes `auto`
            # here today, but a future product-grain AI pass would — and a blanket
            # delete is exactly how the 392 AI capabilities were wiped once.
            await conn.execute("DELETE FROM license_product_class WHERE tier='curated'")
            for r in prod_rows:
                raw = (r.get("product") or "").strip()
                cls = (r.get("class") or "").strip()
                if not raw or not cls:
                    continue
                await conn.execute(
                    """INSERT INTO license_product_class
                           (product_norm, product, class, lever, why, tier)
                       VALUES ($1,$2,$3,$4,$5,'curated')
                       ON CONFLICT (product_norm) DO UPDATE
                       SET product=EXCLUDED.product, class=EXCLUDED.class,
                           lever=EXCLUDED.lever, why=EXCLUDED.why, tier='curated'""",
                    licenseclass.norm(raw), raw, cls,
                    (r.get("lever") or "").strip() or licenseclass.LEVER_FOR.get(cls, ""),
                    (r.get("why") or "").strip())
        # ⚠ AN OVERRIDE FOR A PRODUCT THAT DOES NOT EXIST IS INERT, and silence
        # would make it indistinguishable from one that worked. Name them.
        inert = [r["product"] for r in prod_rows
                 if (r.get("product") or "").strip()
                 and licenseclass.norm(r["product"]) not in known_norms]
        print(f"product-class overrides: {len(prod_rows)} loaded"
              + (f"  ⚠ {len(inert)} MATCH NO PRODUCT and change nothing: {inert}"
                 if inert else "  (all match a live product)"))

        # --- 2. curated candidates ----------------------------------------
        cand_rows = read_seed("license_replacement_candidates.csv")
        # ⚠⚠ THE CATALOGUE'S FACTS COME FROM THE CATALOGUE (owner, 2026-10-02):
        # govoss.cat is the source of truth for an alternative's licence and its
        # government adopters, and it updates weekly; the seed's copies were typed
        # from an older govoss and had drifted on 20 of 56 rows. The CHOICE stays
        # ours: which candidate, its confidence, kind, url and the why prose.
        # A candidate the live catalogue does not list keeps the seed's values.
        live = live_facts(by_product)
        drift = curated_drift(cand_rows, by_product)
        # People's suggestions, as reviewers decided them (assessmentunit.SUGGEST_SEED):
        # an accepted one renders like any reviewed row; a rejected one is kept as tier
        # 'rejected' (rendered nowhere) so the same suggestion is never asked again.
        sugg_rows = read_seed(os.path.basename(au.SUGGEST_SEED))
        seed_units, seed_triples = set(), set()
        async with conn.transaction():
            # ⚠ Only the SEED's curated rows are replaced. A Workspace decision applied
            # live (source 'workspace', LicenseReplacementQueue.apply_live) stays until
            # the seed decides its unit, which is when the daily seed PR has landed and a
            # deploy has pulled it (the org-matching rule: a rebuild never undoes a
            # decision whose seed row has not reached the box).
            await conn.execute("DELETE FROM license_replacement_candidate "
                               "WHERE tier IN ('curated', 'rejected') AND source <> 'workspace'")
            for r in cand_rows + sugg_rows:
                pub, line, kind = seed_unit(r, line_owner)
                if r in cand_rows:
                    seed_units.add((kind, au.fold(au.unit_name(kind, pub, line))))
                seed_triples.add((kind, au.fold(au.unit_name(kind, pub, line)),
                                  au.fold(r.get("candidate") or "")))
                tier = "rejected" if r["confidence"].strip() == au.REJECTED else "curated"
                fact = live.get(norm(r.get("candidate") or ""))
                adopters = (r.get("gov_adopters") or "").strip()
                licence = (r.get("licence") or "").strip()
                if fact:
                    if fact.get("adopters") is not None:
                        adopters = str(int(fact["adopters"]))
                    licence = fact.get("licence") or licence
                await conn.execute(
                    """INSERT INTO license_replacement_candidate
                       (family, candidate, candidate_kind, confidence, licence,
                        gov_adopters, url, why, tier, product_line, unit_kind, source)
                       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$11,$9,$10,'seed')
                       ON CONFLICT (family, product_line, candidate, tier) DO UPDATE
                       SET candidate_kind=EXCLUDED.candidate_kind,
                           confidence=EXCLUDED.confidence, licence=EXCLUDED.licence,
                           gov_adopters=EXCLUDED.gov_adopters, url=EXCLUDED.url,
                           why=EXCLUDED.why, unit_kind=EXCLUDED.unit_kind, source='seed'""",
                    pub, (r.get("candidate") or "").strip(),
                    r["candidate_kind"].strip(), r["confidence"].strip(),
                    licence,
                    int(adopters) if adopters.isdigit() else None,
                    (r.get("url") or "").strip(), (r.get("why") or "").strip(), line, kind, tier)
            # A Workspace row the seed now holds (same unit, same candidate: the decision's
            # own row, landed through the daily seed PR) yields to the seed, the record.
            gone = 0
            for w in await conn.fetch(
                    "SELECT family, product_line, unit_kind, candidate, tier FROM license_replacement_candidate "
                    "WHERE tier IN ('curated', 'rejected') AND source='workspace'"):
                if (w["unit_kind"], au.fold(au.unit_name(w["unit_kind"], w["family"], w["product_line"])),
                        au.fold(w["candidate"])) in seed_triples:
                    await conn.execute(
                        "DELETE FROM license_replacement_candidate WHERE tier=$4 AND source='workspace' "
                        "AND family=$1 AND product_line=$2 AND candidate=$3",
                        w["family"], w["product_line"], w["candidate"], w["tier"])
                    gone += 1
        # --- 2b. reviewed AI-coding assessments (the ai-coding queue's seed) --
        # ⚠ The classifier's own rows (tier 'ai') are classify_ai_coding.py's and never
        # touched here; this reloads the reviewed rows from the seed, and drops a Workspace
        # row once the seed holds its unit (the rule the candidates follow above).
        ai_rows = read_seed(os.path.basename(au.AI_SEED))
        async with conn.transaction():
            await conn.execute(au.AI_DDL)
            await conn.execute(f"DELETE FROM {au.AI_TABLE} WHERE tier = 'curated' AND source <> 'workspace'")
            ai_units = set()
            for r in ai_rows:
                pub, line, kind = seed_unit(r, line_owner)
                ai_units.add((kind, au.fold(au.unit_name(kind, pub, line))))
                await conn.execute(
                    f"""INSERT INTO {au.AI_TABLE} (family, product_line, unit_kind, verdict, kind,
                            oss_base, scope_notes, evidence, tier, model, source)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'curated', '', 'seed')
                        ON CONFLICT (family, product_line, tier) DO UPDATE
                           SET unit_kind = EXCLUDED.unit_kind, verdict = EXCLUDED.verdict,
                               kind = EXCLUDED.kind, oss_base = EXCLUDED.oss_base,
                               scope_notes = EXCLUDED.scope_notes, evidence = EXCLUDED.evidence,
                               source = 'seed'""",
                    pub, line, kind, r["verdict"].strip(), (r.get("kind") or "").strip(),
                    (r.get("oss_base") or "").strip(), (r.get("scope_notes") or "").strip(),
                    (r.get("evidence") or "").strip())
            for w in await conn.fetch(
                    f"SELECT family, product_line, unit_kind FROM {au.AI_TABLE} "
                    f"WHERE tier = 'curated' AND source = 'workspace'"):
                if (w["unit_kind"], au.fold(au.unit_name(w["unit_kind"], w["family"], w["product_line"]))) \
                        in ai_units:
                    await conn.execute(
                        f"DELETE FROM {au.AI_TABLE} WHERE tier = 'curated' AND source = 'workspace' "
                        f"AND family = $1 AND product_line = $2", w["family"], w["product_line"])
        print(f"reviewed AI-coding assessments: {len(ai_rows)} loaded from the seed")

        # Re-homed assessments (the assessment-rehome queue): the seed above put them back
        # on their publisher; every recorded re-home moves them to their line again.
        moved = await au.apply_rehomes(conn, os.path.join(SEED_DIR, os.path.basename(au.REHOME_SEED)))
        if moved:
            print(f"re-homed assessments moved onto their product line: {moved}")
        kinds = Counter(seed_unit(r, line_owner)[2] for r in cand_rows)
        print(f"curated candidates: {len(cand_rows)} loaded ({kinds.get('line', 0)} on a product line, "
              f"{kinds.get('publisher', 0)} on a publisher); facts taken from the live "
              f"catalogue where it lists the candidate; {len(sugg_rows)} decided suggestion(s); "
              f"{gone} Workspace row(s) now in the seed")
        print(f"curated rows whose seed facts differ from the catalogue (catalogue applied): {len(drift)}")
        for d in drift:
            print(f"  DRIFT {d['unit']} -> {d['candidate']}: " + "; ".join(d["changes"]))

        # --- 3. auto matches ----------------------------------------------
        # Detector A: the family name IS a catalogue entry name -> the product is
        # already open source and the spend is a paid tier. Highest-confidence
        # class of finding, and it needs no judgement at all.
        entry_names = {norm(n): n for n in cat["entry_names"]}
        # Detector B: the alias/name/substring chain into the replaces index.
        # ⭐ ONE MATCH PER ASSESSMENT UNIT (owner ruling 5): each product line of a
        # publisher with more than one is matched by its own name (Splunk and Webex are
        # different questions, though Cisco publishes both); a one-line publisher by its
        # name, then its line's.
        units = au.units(fam_value, line_value, lines)
        auto, matched, unmapped = [], 0, []
        for pub, line, ukind, names, _value in units:
            hit, blank = None, False
            for nm in names:
                alias = aliases.get(nm)
                if nm in aliases and not alias:
                    blank = True      # deliberately blank: do not attempt a match
                    break
                hit = match_name(nm, alias, by_product, bp_idx)
                if hit:
                    break
            if blank:
                continue
            uname = au.unit_name(ukind, pub, line)
            if not hit:
                exact = next((entry_names[norm(nm)] for nm in names if norm(nm) in entry_names), None)
                if exact:
                    auto.append((pub, exact, "oss-same-product",
                                 "strong", "", None, "",
                                 "The product name matches a catalogue entry exactly: the "
                                 "product is already open source, so the spend is a "
                                 "paid tier or support contract.", line, ukind))
                    matched += 1
                else:
                    unmapped.append(uname)
                continue
            product, alts = hit
            b = best_alt(alts)
            kind = {"software": "oss-replacement", "paid-tier": "oss-same-product",
                    "service": "hosting-alt"}.get(b.get("kind"), "oss-replacement")
            auto.append((pub, b.get("name", ""), kind, b.get("confidence", "adjacent"),
                         b.get("licence") or b.get("licence_spdx") or "",
                         b.get("adopters"), b.get("url") or b.get("repo_url") or "",
                         f"Auto-matched via /by-product.json key '{product}' "
                         f"(kind={b.get('kind')}, {b.get('adopters') or 0} adopters).",
                         line, ukind))
            matched += 1

        async with conn.transaction():
            await conn.execute("DELETE FROM license_replacement_candidate WHERE tier='auto'")
            for row in auto:
                await conn.execute(
                    """INSERT INTO license_replacement_candidate
                       (family, candidate, candidate_kind, confidence, licence,
                        gov_adopters, url, why, tier, product_line, unit_kind, source)
                       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,'auto',$9,$10,'catalogue')
                       ON CONFLICT (family, product_line, candidate, tier) DO NOTHING""", *row)
        # A publisher that gained a second line: its reviewed publisher-level rows stop
        # rendering (assessmentunit.resolved_sql) and go to the re-home queue here.
        requeued = await au.requeue(conn)
        print(f"assessments re-queued to be re-homed (assessment-rehome): {requeued}")

        await conn.execute("""
            INSERT INTO license_catalogue_meta
                (id, generated_at, entries, mapped_products, known_gaps, fetched_at)
            VALUES (1,$1,$2,$3,$4, now())
            ON CONFLICT (id) DO UPDATE SET generated_at=EXCLUDED.generated_at,
                entries=EXCLUDED.entries, mapped_products=EXCLUDED.mapped_products,
                known_gaps=EXCLUDED.known_gaps, fetched_at=now()
        """, cat["generated_at"], cat["entries"], len(by_product),
            json.dumps(cat["known_gaps"]))
        if log is not None and log.pages:
            try:
                await log.record(conn, "license_catalogue_meta", rows=cat["entries"],
                                 catalogue_generated_at=str(cat["generated_at"]))
            except Exception as e:  # noqa: BLE001 - the build stands; the gap is reported
                print(f"⚠ provenance not recorded for the govoss pull: {exc_str(e)}")

        # --- report --------------------------------------------------------
        decided = seed_units | {
            (w["unit_kind"], au.fold(au.unit_name(w["unit_kind"], w["family"], w["product_line"])))
            for w in await conn.fetch(
                "SELECT family, product_line, unit_kind FROM license_replacement_candidate "
                "WHERE tier='curated' AND source='workspace'")}
        pending = [a for a in auto
                   if (a[9], au.fold(au.unit_name(a[9], a[0], a[8]))) not in decided]
        by_conf = Counter(a[3] for a in auto)
        by_unit = Counter(a[9] for a in auto)
        n_line = sum(1 for u in units if u[2] == au.LINE)
        print(f"auto matches: {matched} of {len(units)} units ({n_line} product lines, "
              f"{len(units) - n_line} publishers; {len(fam_value)} publishers in all) "
              f"({dict(by_conf)}; on a line {by_unit.get('line', 0)}, on a publisher "
              f"{by_unit.get('publisher', 0)});  {len(unmapped)} unmapped")
        print(f"  ⚠ unmapped means NOT MAPPED, not 'no alternative exists' -- the "
              f"index covers {len(by_product)} products")
        print(f"  {len(pending)} auto matches await review (not rendered)")
        print(f"catalogue: {cat['entries']} entries, generated_at {cat['generated_at']}")

        report = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "..", args.report)
        os.makedirs(os.path.dirname(report), exist_ok=True)
        with open(report, "w", encoding="utf-8") as fh:
            fh.write("# Licence replacement review queue\n\n")
            fh.write("Auto-generated by `api/build_license_procurement.py`. "
                     "**Nothing here renders on any page.**\n"
                     "To publish a row, add it to "
                     "`api/seed/license_replacement_candidates.csv`, where it "
                     "becomes a reviewable diff.\n\n")
            fh.write(f"- Catalogue `generated_at`: **{cat['generated_at']}**\n")
            fh.write(f"- Catalogue entries: {cat['entries']}; "
                     f"proprietary products mapped: {len(by_product)}\n")
            fh.write(f"- Our publishers: {len(fam_value)}; assessment units (a product line of a "
                     f"publisher with several, else the publisher): {len(units)}; auto-matched: "
                     f"{matched}; unmapped: {len(unmapped)}\n")
            fh.write("- ⚠ An unmapped unit means **not mapped**, not "
                     "\"no alternative exists\".\n\n")
            fh.write("## Curated facts the catalogue has updated\n\n")
            if drift:
                fh.write("The pages show the catalogue's values (govoss.cat is the source "
                         "of truth). Refresh the seed's copies, and check any `why` prose "
                         "that quotes the old figure.\n\n")
                for d in drift:
                    fh.write(f"- {d['unit']} -> {d['candidate']}: {'; '.join(d['changes'])}\n")
            else:
                fh.write("None.\n")
            fh.write("\n## Awaiting review, by value\n\n")
            unit_value = {(u[2], au.unit_name(u[2], u[0], u[1])): u[4] for u in units}
            fh.write("| $ | publisher | product line | candidate | confidence | kind | adopters |\n")
            fh.write("|---:|---|---|---|---|---|---:|\n")

            def _uv(a):
                return unit_value.get((a[9], au.unit_name(a[9], a[0], a[8])), 0.0)
            for a in sorted(pending, key=lambda x: -_uv(x)):
                fh.write(f"| {_uv(a)/1e3:,.0f}K | {a[0]} | {a[8] if a[9] == au.LINE else ''} | {a[1]} | "
                         f"{a[3]} | {a[2]} | {a[5] or ''} |\n")
            gaps = (cat["known_gaps"] or {}).get("no_results_observed_for") or []
            if gaps:
                fh.write("\n## Gaps the catalogue itself asserts\n\n")
                fh.write("These are real absences, corroborated by the catalogue's "
                         "own `known_gaps`, not just an empty search:\n\n")
                for g in gaps:
                    fh.write(f"- {g}\n")
            fh.write("\n## Unmapped units by value (top 40)\n\n")
            uval = {au.unit_name(u[2], u[0], u[1]): u[4] for u in units}
            for nm in sorted(unmapped, key=lambda f: -uval.get(f, 0))[:40]:
                fh.write(f"- {uval.get(nm, 0)/1e3:,.0f}K — {nm}\n")
        print(f"wrote {args.report}")

        if not args.offline:
            cat_out = dict(cat)
            cat_out["fetched_at"] = cat["generated_at"]
            json.dump(cat_out, open(SNAPSHOT, "w", encoding="utf-8"), indent=1)
            print(f"snapshot written to seed/{os.path.basename(SNAPSHOT)}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
