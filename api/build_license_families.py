#!/usr/bin/env python3
"""Derive the `license_family` mapping that groups AI-detected license products.

WHY THIS EXISTS. `digital_contract_enrichment.license_product` is free text the
classifier produced, and it fragments badly: measured 2026-08-10, **525 distinct
strings for 948 license contracts**. Left ungrouped, the Licenses page tells
lies of omission -- `ShotSpotter` ($21.9M) and `SoundThinking` ($22.0M) read as
two products when SoundThinking IS the renamed ShotSpotter, and `ArcGIS` (12
contracts) and `ESRI ArcGIS` (8) split Esri's footprint in half.

TWO LAYERS, because they fail differently:
  * AUTO -- norm() folds case and punctuation, so `Solarwinds`/`SolarWinds` and
    `Accellion/Kiteworks`/`Accellion Kiteworks` merge with no human judgement.
    Mechanical, safe, needs no review.
  * CURATED -- seed/license_family_curated.csv, version-controlled, for merges
    that require knowing something about the world: that Checkpoint is Check
    Point, that Micro Focus and Microfocus are one vendor, that Precisely used to
    be Pitney Bowes. A wrong merge here is a reviewable diff, which is the whole
    point -- the ILIKE rules this replaces lived inside a query where nobody
    could see or correct them.

⚠ GENERIC VALUES ARE NOT PRODUCTS. The classifier emits `Various`, `Unknown`,
`Engineering Software`, `Project Management Software`, `EHR System` and friends
when it cannot identify a product. Those are marked is_generic and must be
presented as "unidentified", never ranked as if they were software. Curating
them into a real family would manufacture a product that does not exist.

Idempotent; rebuild after any classifier run:
    docker compose exec -T api python build_license_families.py
"""
import asyncio
import csv
import os
import re
import sys
from collections import Counter, defaultdict

from modules import autoload  # noqa: F401
from modules import dbcreds
from modules import familyslug
from modules import publishers
from modules import contractkind
from modules import vendorids
from config import Config
import asyncpg

SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "seed", "license_family_curated.csv")
PUBLISHER_SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "seed", "license_family_publisher.csv")

# ⚠ Refuse to publish a mapping built from suspiciously few products -- the same
# argument as the org crosswalk's row-count guard. A truncated read that rebuilt
# the table with 12 rows would silently collapse the whole page's grouping.
MIN_PRODUCTS = 200

DDL = """
CREATE TABLE IF NOT EXISTS license_family (
    product_raw  text PRIMARY KEY,
    product_norm text NOT NULL,
    family       text NOT NULL,
    slug         text NOT NULL DEFAULT '',
    curated      boolean NOT NULL DEFAULT false,
    is_generic   boolean NOT NULL DEFAULT false,
    contracts    integer NOT NULL DEFAULT 0,
    built_at     timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE license_family ADD COLUMN IF NOT EXISTS slug text NOT NULL DEFAULT '';
-- ⚠ ONE FAMILY PER PUBLISHER (owner, Group H, 2026-10-20): `family` is the publisher
-- (modules/publishers), `product_line` the former family it came from, `publisher_basis`
-- how the publisher was found (maker | vendor | classified | review | unresolved | '').
ALTER TABLE license_family ADD COLUMN IF NOT EXISTS product_line text NOT NULL DEFAULT '';
ALTER TABLE license_family ADD COLUMN IF NOT EXISTS publisher_basis text NOT NULL DEFAULT '';
-- What no rule can decide, for the Workspace queue to resolve (never guessed). Shared
-- with the technology classifier's kind='technology' rows: identical DDL on purpose.
CREATE TABLE IF NOT EXISTS classification_review_candidate (
    kind        text,
    item_key    text,
    title       text,
    value       numeric,
    reason      text,
    rule        text,
    source      text,
    detected_at timestamptz DEFAULT now(),
    PRIMARY KEY (kind, item_key)
);
CREATE INDEX IF NOT EXISTS idx_license_family_family ON license_family (family);
CREATE INDEX IF NOT EXISTS idx_license_family_norm   ON license_family (product_norm);
CREATE INDEX IF NOT EXISTS idx_license_family_slug   ON license_family (slug);
-- ⚠ A RETIRED SLUG STILL RESOLVES. When a rebuild folds a family into another (a
-- curated rule, the space-folding key), its old URL 301s to the family that now holds
-- its products. Written by THIS build from the table it is about to replace, so it is
-- never TRUNCATEd, and familyslug.compute_aliases keeps it free of chains.
CREATE TABLE IF NOT EXISTS license_family_alias (
    old_slug   text PRIMARY KEY,
    new_slug   text NOT NULL,
    old_family text NOT NULL DEFAULT '',
    new_family text NOT NULL DEFAULT '',
    retired_at timestamptz NOT NULL DEFAULT now()
);
"""


def slugify(name: str) -> str:
    """Family name -> URL segment. `SoundThinking (ShotSpotter)` ->
    `soundthinking-shotspotter`."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "unnamed"


def assign_slugs(families):
    """Deterministic, collision-free slugs.

    ⚠ STABILITY IS THE REQUIREMENT, because these become public URLs. Families
    are sorted before numbering, so a rebuild cannot silently swap which family
    owns `microsoft` and which owns `microsoft-2` — that would repoint a live
    link at a different product. Collisions get a numeric suffix rather than
    being merged: two families that slugify the same are still two families.
    """
    out, seen = {}, {}
    for fam in sorted(families):
        base = slugify(fam)
        n = seen.get(base, 0) + 1
        seen[base] = n
        out[fam] = base if n == 1 else f"{base}-{n}"
    return out


def norm(s: str) -> str:
    """Fold case and punctuation. `Accellion/Kiteworks` -> `ACCELLION KITEWORKS`.

    ⚠ Deliberately does NOT strip corporate suffixes (INC/CORP/LLC). The org
    work already paid for that lesson: widening a normalizer collapses
    `X Trust` / `X Fund` / `X Association` onto `X`. Here it would merge
    `Quest` with `Quest Toad` and `Quest Spotlight`, which are different
    products from one vendor -- a judgement that belongs in the curated file.
    """
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9]+", " ", s or "")).strip().upper()


def family_key(s: str) -> str:
    """norm() with the spaces folded too: the key that decides which spellings are
    ONE family. `Elastic Search`/`Elasticsearch` and `OpenText LiquidOffice`/`OpenText
    Liquid Office` were separate families because norm() keeps spaces (14 pairs,
    2026-10-20). norm() still keys product_norm, which the product-class overrides
    read, so it is unchanged."""
    return familyslug.fold_key(norm(s))


def load_curated():
    """family_key -> (family, is_generic). Keyed on the FOLDED form so a curator
    can type the product however it appears (spaces included) and still match."""
    if not os.path.exists(SEED):
        print(f"⚠ no curated seed at {SEED} — auto layer only")
        return {}
    out = {}
    with open(SEED, newline="", encoding="utf-8") as fh:
        # ⚠ Strip comment lines BEFORE the CSV parser sees them. A `#` line
        # containing a comma ("# different purchases, prefer leaving them
        # separate") parses as product="# different purchases" with a non-empty
        # family and would install itself as a real curated rule.
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
        for row in csv.DictReader(lines):
            raw = (row.get("product") or "").strip()
            fam = (row.get("family") or "").strip()
            if not raw or not fam:
                continue
            out[family_key(raw)] = (fam, (row.get("generic") or "").strip().lower()
                              in ("1", "true", "yes", "y"))
    return out


async def _line_evidence(conn, cb):
    """{line: {supplier id}} and {line: committed value} from the licence contracts,
    read through the deduplicated contract grain (one row per contract_id, the largest
    amount; CLAUDE.md). A master agreement's figure is a registered amount, not
    committed money, so it is never added to a line's value."""
    cb_union = ("""
        UNION ALL
        SELECT ce.license_product, m.contract_id, m.vendor, m.current_amount::float8
        FROM checkbook_master_enrichment ce
        JOIN checkbook_masters m ON m.contract_id = ce.contract_id
        WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license""" if cb else "")
    rows = await conn.fetch(f"""
        WITH c AS (
            SELECT DISTINCT ON (contract_id) contract_id, vendor_name,
                   coalesce(current_amount, award_amount)::float8 AS amount
            FROM contracts WHERE contract_id IS NOT NULL
            ORDER BY contract_id, coalesce(current_amount, 0) DESC, coalesce(award_amount, 0) DESC)
        SELECT e.license_product AS p, c.contract_id, c.vendor_name AS vendor, c.amount
        FROM digital_contract_enrichment e JOIN c ON c.contract_id = e.contract_id
        WHERE e.is_license
        {cb_union}
    """)
    vmap = vendorids.from_rows(await conn.fetch(vendorids.SQL))
    by_product_vids, by_product_value = {}, {}
    for r in rows:
        p = r["p"]
        if not p:
            continue
        vid = vmap.get(vendorids.key(r["vendor"]))
        by_product_vids.setdefault(p, set()).add(vid or f"name:{r['vendor'] or ''}")
        if not contractkind.is_master(r["contract_id"]):
            by_product_value[p] = by_product_value.get(p, 0.0) + float(r["amount"] or 0)
    return by_product_vids, by_product_value


async def _carry_over(conn, records, product_value):
    """A merged publisher inherits what its lines already have, so a rename never
    re-runs the AI passes on a judgement already made: the class row of its largest
    line (curated only when every one of its lines is), and the
    description of a publisher that has exactly ONE line. Rows the publisher already
    has are never touched (the curated seeds re-applied in steps 3-5 win)."""
    lines_of, val = {}, {}
    for r in records:
        if r[4] or r[2] == r[7]:
            continue
        lines_of.setdefault(r[2], set()).add(r[7])
        val[r[7]] = val.get(r[7], 0.0) + product_value.get(r[0], 0.0)
    n_cls = n_desc = 0
    if await conn.fetchval("SELECT to_regclass('public.license_family_class') IS NOT NULL"):
        have = {r["family"]: dict(r) for r in await conn.fetch(
            "SELECT family, class, lever, why, capability, tier FROM license_family_class")}
        for pub, lines in lines_of.items():
            if pub in have:
                continue
            rows = [(val.get(ln, 0.0), ln, have[ln]) for ln in lines if ln in have]
            if not rows:
                continue
            _, top_line, top = sorted(rows, key=lambda x: (-x[0], x[1]))[0]
            # Reviewed only when EVERY line was reviewed: each line keeps its own class on
            # the page (licenseclass.resolve_row), so the publisher row is a summary of
            # reviewed judgements, never a new one.
            tier = ("curated" if len(rows) == len(lines) and all(c["tier"] == "curated" for _, _, c in rows)
                    else "auto")
            await conn.execute(
                """INSERT INTO license_family_class (family, class, lever, why, capability, tier)
                   VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (family) DO NOTHING""",
                pub, top["class"], top["lever"], top["why"], top["capability"], tier)
            n_cls += 1
    if await conn.fetchval("SELECT to_regclass('public.license_family_description') IS NOT NULL"):
        have = {r["family"]: dict(r) for r in await conn.fetch(
            "SELECT family, summary, model, curated FROM license_family_description")}
        for pub, lines in lines_of.items():
            if pub in have or len(lines) != 1:
                continue
            d = have.get(next(iter(lines)))
            if d:
                await conn.execute(
                    """INSERT INTO license_family_description (family, summary, model, curated)
                       VALUES ($1, $2, $3, $4) ON CONFLICT (family) DO NOTHING""",
                    pub, d["summary"], d["model"], d["curated"])
                n_desc += 1
    return f"{n_cls} class row(s), {n_desc} description(s)"


async def main():
    curated = load_curated()
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        # ⚠ PLUS the Checkbook-only master agreements (owner, 2026-09-30): their
        # licence products must fold into the same families, or DOE's Microsoft
        # agreements would read as a second "Microsoft Software" product.
        cb = await conn.fetchval("SELECT to_regclass('public.checkbook_master_enrichment') IS NOT NULL "
                                 "AND to_regclass('public.checkbook_masters') IS NOT NULL")
        cb_union = ("""
            UNION ALL
            SELECT ce.license_product FROM checkbook_master_enrichment ce
            JOIN checkbook_masters m ON m.contract_id = ce.contract_id
            WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license""" if cb else "")
        rows = await conn.fetch(f"""
            SELECT p, count(*) AS n FROM (
                SELECT license_product AS p FROM digital_contract_enrichment WHERE is_license
                {cb_union}
            ) q
            WHERE coalesce(trim(p),'') <> ''
            GROUP BY p
        """)
        if len(rows) < MIN_PRODUCTS:
            print(f"REFUSING: only {len(rows)} distinct products found "
                  f"(floor {MIN_PRODUCTS}). Has the classifier run?")
            return 1

        # Group raw spellings by the folded key, so the auto layer merges them.
        by_norm = defaultdict(list)
        for r in rows:
            by_norm[family_key(r["p"])].append((r["p"], r["n"]))

        records, families = [], Counter()
        matched_curated = set()
        for nkey, spellings in by_norm.items():
            if nkey in curated:
                family, generic = curated[nkey]
                matched_curated.add(nkey)
                is_cur = True
            else:
                # Display name = the most-used raw spelling, so the label is the
                # one a reader is most likely to recognise. Alphabetical tiebreak
                # keeps rebuilds deterministic.
                family = sorted(spellings, key=lambda s: (-s[1], s[0]))[0][0]
                generic, is_cur = False, False
            for raw, n in spellings:
                records.append([raw, norm(raw), family, is_cur, generic, n])

        # ⚠ No two FAMILY names may share a folded key either: a curated rule can name
        # `Elastic Search` while the auto layer names `Elasticsearch` from another key.
        # Fold them onto one survivor (curated, then most contracts, then alphabetical).
        fam_info = {}
        for r in records:
            cur, n = fam_info.get(r[2], (False, 0))
            fam_info[r[2]] = (cur or r[3], n + r[5])
        canon = familyslug.canonical_names(fam_info)
        for r in records:
            r[2] = canon[r[2]]

        # ⭐ ONE FAMILY PER PUBLISHER. Every line above becomes a PRODUCT LINE of the
        # company that makes it (modules/publishers); undecidable lines keep their own
        # name and go to the review list, never to a guess.
        prod_vids, prod_value = await _line_evidence(conn, cb)
        line_vids, line_value = {}, {}
        for r in records:
            line_vids.setdefault(r[2], set()).update(prod_vids.get(r[0], ()))
            line_value[r[2]] = line_value.get(r[2], 0.0) + prod_value.get(r[0], 0.0)
        pseed = publishers.load_seed(PUBLISHER_SEED)
        # ⚠ THE RECORDED TIER (the org-matching rule, reviewqueue.apply_recorded): a
        # Workspace publisher decision (publisher-cases) applies live, and its seed row
        # reaches the box only after the daily seed PR merges and a deploy pulls it. Until
        # then this rebuild would undo it, so recorded decisions apply on top of the seed
        # (an exported one yields to a seed row that already decides the line).
        from modules import classificationcases as cc
        recorded = await cc.recorded_publisher_rules(
            conn, {k for k, v in pseed.items() if v.get("basis") != "review"})
        if recorded:
            print(f"  recorded Workspace publisher decisions applied on top of the seed: {len(recorded)}")
        pseed.update(recorded)
        vid_pub = publishers.vendor_publishers(pseed)
        review = {}
        for r in records:
            line = r[2]
            if pseed.get(publishers.fold(line), {}).get("basis") == "generic":
                r[4] = True                            # a reviewer: not a product
            if r[4]:                                   # generic: not a product, no publisher
                r += [line, ""]
                continue
            pub, basis, reason = publishers.assign(line, pseed, line_vids.get(line, ()), vid_pub)
            r += [line, basis]
            r[2] = pub
            if reason:
                review[line] = reason
        pub_info = {}
        for r in records:
            cur, n = pub_info.get(r[2], (False, 0))
            pub_info[r[2]] = (cur or r[3] or r[7] in ("maker", "vendor", "classified"), n + r[5])
        pcanon = familyslug.canonical_names(pub_info)
        for r in records:
            r[2] = pcanon[r[2]]
            families[r[2]] += r[5]

        # Slugs last, over the FINAL family set, so numbering is stable.
        slugs = assign_slugs({r[2] for r in records})
        assert len(set(slugs.values())) == len(slugs), "slug collision survived"
        for r in records:
            r.insert(6, slugs[r[2]])            # [raw, norm, family, cur, gen, n, slug, line, basis]

        async with conn.transaction():
            for stmt in DDL.strip().split(";"):
                if stmt.strip():
                    await conn.execute(stmt)
            # Every slug the table being replaced published, and where each one goes now.
            prev = await conn.fetch(
                "SELECT product_raw, slug, family, contracts FROM license_family")
            old_family = {p["slug"]: p["family"] for p in prev}
            alias_rows = await conn.fetch(
                "SELECT old_slug, new_slug, old_family, retired_at FROM license_family_alias")
            existing = {a["old_slug"]: a["new_slug"] for a in alias_rows}
            for a in alias_rows:      # an alias keeps the name and date it retired under
                old_family.setdefault(a["old_slug"], a["old_family"])
            retired = {a["old_slug"]: a["retired_at"] for a in alias_rows}
            new_slug = {r[0]: r[6] for r in records}
            generic_slugs = {r[6] for r in records if r[4]}
            aliases = familyslug.compute_aliases(
                [(p["product_raw"], p["slug"], p["contracts"]) for p in prev],
                new_slug, existing, generic_slugs)
            slug_family = {r[6]: r[2] for r in records}
            await conn.execute("DELETE FROM license_family_alias")
            await conn.executemany(
                """INSERT INTO license_family_alias
                       (old_slug, new_slug, old_family, new_family, retired_at)
                   VALUES ($1, $2, $3, $4, coalesce($5, now()))""",
                [(o, n, old_family.get(o, ""), slug_family.get(n, ""), retired.get(o))
                 for o, n in aliases.items()])
            await conn.execute("TRUNCATE license_family")
            await conn.executemany(
                """INSERT INTO license_family
                   (product_raw, product_norm, family, curated, is_generic,
                    contracts, slug, product_line, publisher_basis)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)""", [tuple(r) for r in records])
            await conn.execute("DELETE FROM classification_review_candidate WHERE kind = 'publisher'")
            await conn.executemany(
                """INSERT INTO classification_review_candidate
                       (kind, item_key, title, value, reason, source, detected_at)
                   VALUES ('publisher', $1, $1, $2, $3, 'publisher-build', now())""",
                [(line, round(line_value.get(line, 0.0), 2), reason)
                 for line, reason in sorted(review.items())])
            carried = await _carry_over(conn, records, prod_value)
        # ⭐ OWNER RULING 5: a publisher that gained a second line in THIS rebuild must not
        # let its publisher-level assessments cover the new line. They stop rendering at
        # once (modules/assessmentunit resolves the unit at read time) and are queued here
        # for a reviewer to re-home onto a line.
        from modules import assessmentunit
        requeued = await assessmentunit.requeue(conn)

        merged = sum(1 for k, v in by_norm.items() if len(v) > 1)
        print(f"license_family rebuilt: {len(records)} product spellings -> "
              f"{len(families)} families")
        print(f"  auto-merged by case/punctuation: {merged} normalized keys held "
              f">1 raw spelling")
        print(f"  curated rules applied: {len(matched_curated)} of {len(curated)}")
        lines = {r[7] for r in records if not r[4]}
        pubs = {r[2] for r in records if not r[4]}
        print(f"  publishers: {len(lines)} product lines -> {len(pubs)} publishers "
              f"({len(review)} line(s) not decided -> classification_review_candidate)")
        print(f"  carried over to merged publishers: {carried}")
        print(f"  reviewed assessments queued to be re-homed (assessment-rehome): {requeued}")
        newly = sorted(set(aliases) - set(existing))
        print(f"  retired slugs that redirect: {len(aliases)} ({len(newly)} new this run)")
        for o in newly[:20]:
            print(f"      /products/{o} -> /products/{aliases[o]}")
        print(f"  generic (unidentified, NOT a product): "
              f"{sum(1 for r in records if r[4])} spellings")
        dupes = len(slugs) - len(set(assign_slugs(set(slugs)).values()))
        print(f"  slugs: {len(set(slugs.values()))} unique for {len(slugs)} families"
              + (f" (⚠ {dupes} needed a numeric suffix)" if dupes else ""))

        # ⚠ A curated rule that matches nothing is silently dead weight -- the
        # product may have been renamed by a reclassification, or the rule may
        # have a typo. Report it; do not fail, because a rule can legitimately
        # pre-empt a product that is not in the data yet.
        stale = sorted(set(curated) - matched_curated)
        if stale:
            print(f"  ⚠ {len(stale)} curated rule(s) matched NO product "
                  f"(typo, or the product is gone):")
            for s in stale[:15]:
                print(f"      {s} -> {curated[s][0]}")

        top = ", ".join(f"{f} ({n})" for f, n in families.most_common(6))
        print(f"  largest families by contract count: {top}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
