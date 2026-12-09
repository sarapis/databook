"""Classification cases: what the rules cannot decide goes to a reviewer (Group H, owner 2026-10-20).

docs/GROUP-H-CLASSIFIER-CURATION-PLAN.md §3: "Cases the rules cannot decide go to a work
queue in the project's Workspace, where a reviewer resolves each one and the decision is
written back as a curated row." Two kinds of case, two Workspace queues (both Digital
Services; reviewqueue.TechScopeCasesQueue / PublisherCasesQueue):

  technology  a contract or master id: is it technology under the owner's rulings?
  publisher   a product LINE the publisher build could not place (modules/publishers):
              who is its publisher (the company that MAKES it, as against the reseller that
              sells it); or it bundles two makers' products and stays its own line; or it
              is a generic name, not a product.

THIS MODULE OWNS THE TABLE the classifier runs write into and the queues read
(`classification_review_candidate`). The DDL is fixed (the two builders that fill it use
exactly this text): one row per case, `value` ranks it, `reason` says why the rules could not
place it. ⚠ The table is SAFE BY CONSTRUCTION: nothing public reads it. A case changes no
page until a reviewer decides it, and then only through the ONE writer per kind below.

Where a decision lands (one curated row each, the same row the hand-curation path writes):
  technology -> digital_contract_enrichment (curated = true, which the classifier never
                overwrites) and a row in api/seed/contract_enrichment_curated.csv;
                a Checkbook-only master -> checkbook_master_enrichment's curated column,
                which group H step T1 adds (see `write_master_curated`: until it exists the
                decision is REFUSED, loudly, never recorded as if it had landed);
  publisher  -> license_family (live: every row of the product line takes the publisher as
                its family, publisher_basis = 'reviewed'; or is_generic) and ONE row in
                api/seed/license_family_publisher.csv, the seed the publisher build reads:
                `line,publisher,reviewed,,why` (or basis `generic`), REPLACING that line's
                `review` placeholder row (a line has one row: test_publishers.py).
The seed rows reach git through the daily seed PR (.github/workflows/review-seed-pr.yml),
the org-matching pattern: nothing here holds a credential that can write to the repository.
"""
from __future__ import annotations

import re

TABLE = "classification_review_candidate"

# ⚠ EXACTLY this text, shared with the two builders that write cases (group H, PRs for the
# technology rules and the publisher derivation). Changing a column here without them
# would make their INSERTs fail on prod: test_classification_cases.py pins it.
DDL = ("CREATE TABLE IF NOT EXISTS classification_review_candidate ("
       "kind text, item_key text, title text, value numeric, reason text, rule text, source text, "
       "detected_at timestamptz DEFAULT now(), PRIMARY KEY (kind, item_key))")
# `rule` (the techrules rule that matched but could not decide) and `source` ('passport' |
# 'checkbook') are what the technology builder (#925) knows; both are OPTIONAL evidence,
# read through to_jsonb so a table created before they existed still reads.

TECHNOLOGY, PUBLISHER = "technology", "publisher"
KINDS = (TECHNOLOGY, PUBLISHER)

# ⚠ A CONFLICT CASE: a newer owner ruling would flip a row a person curated as technology
# (apply_tech_rules.decide). Its id IS in the curated seed, so the queue's "the seed settles
# it" test hid every one of them (review 2026-10-21); a reason opening with this keeps it listed.
CURATED_CONFLICT = "curated as technology, but "


def is_conflict(reason) -> bool:
    return str(reason or "").startswith(CURATED_CONFLICT)

TECH_SEED = "api/seed/contract_enrichment_curated.csv"
PUBLISHER_SEED = "api/seed/license_family_publisher.csv"

# The owner's rulings (plan §3, 2026-10-20), in the words a reviewer picks from when a case is
# NOT technology. The first three predate group H (banking, interpretation, lab supplies);
# the seven after are the borderline categories the owner ruled out. "Other" exists because a
# reviewer must be able to say no to something no ruling names, and it then OWES a note.
# ⚠ One list, served to the view (amend_values) and checked by the api: a ruling typed into
# a template would drift from the one the decision records.
OTHER_RULING = "Other: not technology (say why in the note)"
TECH_RULINGS = (
    "Banking or card facility",
    "Interpretation or transcription",
    "Lab or medical supplies",
    "Classroom audio-visual equipment or installation",
    "CCTV or access-control installation",
    "Teacher training for instructional technology",
    "Staffed call centre (the service, not the phone system)",
    "Card acceptance or payment processing",
    "Water or parking meters",
    "Educational or assessment materials",
    OTHER_RULING,
)

MAX_PUBLISHER = 120


def family_norm(s: str) -> str:
    """build_license_families.family_key / publishers.fold: case, punctuation AND spaces
    folded (`Elastic Search` = `Elasticsearch`), the key a product line and its seed row
    match on. A copy, pinned to the builder's by test_classification_cases.py."""
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def slugify(name: str) -> str:
    """build_license_families.slugify (pinned by the same test)."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "unnamed"


# ── the table ──────────────────────────────────────────────────────────────────

async def table_exists(conn) -> bool:
    return bool(await conn.fetchval("SELECT to_regclass('public.classification_review_candidate') IS NOT NULL"))


async def ensure_table(conn) -> None:
    """Create the table if absent. Checked first, so a page view never runs DDL."""
    if not await table_exists(conn):
        await conn.execute(DDL)


async def received(conn) -> dict:
    """{kind: rows the classifier runs have written}, 0 for a kind with none, or None
    per kind when the table does not exist yet (no run has created it)."""
    if not await table_exists(conn):
        return {k: None for k in KINDS}
    rows = await conn.fetch(f"SELECT kind, count(*) AS n FROM {TABLE} GROUP BY kind")
    have = {r["kind"]: int(r["n"]) for r in rows}
    return {k: have.get(k, 0) for k in KINDS}


async def cases(conn, kind: str, keep=(), limit: int | None = 10000) -> list:
    """This kind's cases, LARGEST VALUE FIRST (owner: the errors sit in the middle of the
    value range, where the old top-30 review never looked; ranked so a reviewer's hour goes
    to the money). Every row, settled or not: the queue decides what is open, so the queue
    asks for every row (limit None: LIMIT NULL is no limit) and limits AFTER it filters
    (review 2026-11-14 M10)."""
    assert kind in KINDS, kind
    if not await table_exists(conn):
        return []
    return await conn.fetch(f"""
        SELECT kind, item_key, title, value, reason, detected_at,
               to_jsonb(c) ->> 'rule' AS rule, to_jsonb(c) ->> 'source' AS source
          FROM {TABLE} c
         WHERE kind = $1
         ORDER BY value DESC NULLS LAST, item_key
         LIMIT $2""", kind, limit)


# ── technology: one writer ──────────────────────────────────────────────────────

def tech_note(ruling: str | None, note: str) -> str:
    """The prose a technology decision records, live and in the seed."""
    note = (note or "").strip()
    head = ("Workspace review: technology." if ruling is None
            else f"Workspace review: not technology, under the owner's ruling “{ruling}”.")
    return f"{head} {note}".strip()


def tech_seed_row(contract_id: str, technology: bool, ruling: str | None, note: str) -> list:
    """ONE row of contract_enrichment_curated.csv (contract_id, tech_relevant,
    function_category, note). function_category is blank: BLANK MEANS KEEP the AI's."""
    return [contract_id, "1" if technology else "0", "", tech_note(ruling, note)]


def check_ruling(ruling, note) -> None:
    if ruling not in TECH_RULINGS:
        raise ValueError(f"{ruling!r} is not one of the owner's rulings; expected one of {list(TECH_RULINGS)}")
    if ruling == OTHER_RULING and not (note or "").strip():
        raise ValueError("“Other” names no ruling, so the note must say why this is not technology")


async def _columns(conn, table: str) -> set:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = $1", table)
    return {r["column_name"] for r in rows}


# The column group H step T1 adds to checkbook_master_enrichment (plan §1, option T1:
# "Give checkbook_master_enrichment a curated column"). Named here once.
# TODO(group H T1): if T1 names its columns differently, change these two names and nothing
# else: write_master_curated is the only writer.
MASTER_CURATED_COLUMN = "curated"
MASTER_CURATED_NOTE_COLUMN = "curated_note"


async def write_master_curated(conn, contract_id: str, technology: bool, note: str) -> dict:
    """The ONE writer of a curated verdict onto a Checkbook-only master.

    ⚠⚠ REFUSES (ValueError) while the curated column does not exist. 39 of the 51
    confirmed master errors live here, and without that column a classifier re-run
    (`--force`) would silently undo any correction: writing tech_relevant alone would read
    as decided and not be. A refusal rolls the recorded decision back with it (record()
    and apply_live share a transaction), and the reviewer sees why."""
    cols = await _columns(conn, "checkbook_master_enrichment")
    if MASTER_CURATED_COLUMN not in cols:
        raise ValueError(
            f"{contract_id} is a Checkbook-only master, and checkbook_master_enrichment has no "
            f"`{MASTER_CURATED_COLUMN}` column yet (group H step T1 adds it), so a correction "
            f"here would not survive the classifier's next run: not recorded")
    note_set = (f", {MASTER_CURATED_NOTE_COLUMN} = $3" if MASTER_CURATED_NOTE_COLUMN in cols else "")
    args = [contract_id, technology] + ([note] if note_set else [])
    row = await conn.fetchrow(
        f"UPDATE checkbook_master_enrichment SET tech_relevant = $2, "
        f"{MASTER_CURATED_COLUMN} = true{note_set} WHERE contract_id = $1 RETURNING contract_id",
        *args)
    return {"applied": row is not None, "target": "checkbook_master_enrichment"}


async def write_technology(conn, contract_id: str, technology: bool, ruling: str | None, note: str) -> dict:
    """The ONE writer of a technology decision. A PASSPort contract (or master) is a
    digital_contract_enrichment row; an id only Checkbook holds is a master in
    checkbook_master_enrichment. An id in neither is refused: a correction for a row the
    classifier never produced would fabricate an enrichment record (seed_contract_enrichment's
    own rule)."""
    text = tech_note(ruling, note)
    if await conn.fetchval("SELECT to_regclass('public.digital_contract_enrichment') IS NOT NULL"):
        row = await conn.fetchrow(
            """UPDATE digital_contract_enrichment
                  SET tech_relevant = $2, curated = true, curated_note = $3
                WHERE contract_id = $1
            RETURNING contract_id""", contract_id, technology, text)
        if row is not None:
            return {"applied": True, "target": "digital_contract_enrichment",
                    "refresh_digital_reform": True}
    if await conn.fetchval("SELECT to_regclass('public.checkbook_master_enrichment') IS NOT NULL") \
            and await conn.fetchval("SELECT 1 FROM checkbook_master_enrichment WHERE contract_id = $1",
                                    contract_id):
        out = await write_master_curated(conn, contract_id, technology, text)
        out["refresh_digital_reform"] = bool(out.get("applied"))
        return out
    raise ValueError(f"{contract_id} has no classifier verdict in digital_contract_enrichment or "
                     f"checkbook_master_enrichment, so there is nothing to correct")


# ── publisher: one writer ───────────────────────────────────────────────────────

# The basis a reviewer's decision carries in license_family_publisher.csv (modules/publishers
# .BASES): `reviewed` names the publisher (or keeps a two-maker line as its own), `generic`
# says the line is not a product. `review` is the build's placeholder for "undecided".
REVIEWED, GENERIC, PLACEHOLDER = "reviewed", "generic", "review"
TWO_PUBLISHERS = "two publishers: kept as its own product line"

try:
    import publishers as _publishers
except ImportError:                                     # pragma: no cover
    try:
        from modules import publishers as _publishers
    except ImportError:
        _publishers = None


def is_reseller(name: str) -> bool:
    """modules/publishers.is_reseller: a reseller is never a publisher."""
    return bool(_publishers and _publishers.is_reseller(name))


def parse_publisher(value) -> str:
    """The publisher a reviewer chose or typed. Refuses an empty name, a line break, a
    reseller, and a BUNDLE ("A + B"): a product line belongs to exactly one publisher, so
    a two-maker line is either given to one of them or kept as its own line."""
    text = re.sub(r"[ \t]+", " ", str(value if value is not None else "")).strip()
    if not text:
        raise ValueError("name the publisher: choose one from the list or type it")
    if "\n" in text or "\r" in text:
        raise ValueError("a publisher is one line")
    if re.search(r"(?:^|\s)\+(?:\s|$)", text):
        raise ValueError("a product line belongs to one publisher: choose the one that makes it, "
                         "or answer \u201cTwo publishers: keep it as its own product line\u201d")
    if len(text) > MAX_PUBLISHER:
        raise ValueError(f"a publisher's name is at most {MAX_PUBLISHER} characters")
    if is_reseller(text):
        raise ValueError(f"{text!r} is a reseller, which sells products and never publishes them "
                         f"(modules/publishers.RESELLERS): name the company that makes it")
    return text


def publisher_note(note: str, head: str = "Workspace review") -> str:
    return f"{head}. {(note or '').strip()}".strip()


def publisher_seed_row(line: str, verb: str, value, note: str) -> list:
    """ONE row of license_family_publisher.csv (line, publisher, basis, vendor_id, why):
      publisher is X     (amend)  -> line, X,    reviewed, "", why
      two publishers     (accept) -> line, line, reviewed, "", "two publishers: …"
      not a product      (reject) -> line, "",   generic,  "", why"""
    if verb == "reject":
        return [line, "", GENERIC, "", publisher_note(note)]
    if verb == "accept":
        return [line, line, REVIEWED, "", publisher_note(note, f"Workspace review: {TWO_PUBLISHERS}")]
    return [line, parse_publisher(value), REVIEWED, "", publisher_note(note)]


async def _family_slug(conn, family: str, line: str) -> str:
    """The slug the publisher `family` has, or a free one for a new name (assign_slugs'
    suffixing)."""
    have = await conn.fetchval(
        "SELECT slug FROM license_family WHERE family = $1 AND slug <> '' LIMIT 1", family)
    if have:
        return have
    base = slugify(family)
    taken = {r["slug"] for r in await conn.fetch(
        "SELECT DISTINCT slug FROM license_family WHERE product_line <> $1 AND (slug = $2 OR slug LIKE $3)",
        line, base, base + "-%")}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


async def write_publisher(conn, line: str, verb: str, value, note: str) -> dict:
    """The ONE writer of a publisher decision onto license_family, by PRODUCT LINE (live;
    the nightly build keeps it through its recorded-decision tier until the seed row
    lands). Refuses before writing anything when the name is malformed or the table
    predates the publisher build (no product_line column)."""
    target = line if verb == "accept" else (None if verb == "reject" else parse_publisher(value))
    if not await conn.fetchval("SELECT to_regclass('public.license_family') IS NOT NULL") \
            or "product_line" not in await _columns(conn, "license_family"):
        raise ValueError("license_family has no product_line yet: the publisher build "
                         "(build_license_families.py, group H P-b) has not run here")
    if not await conn.fetchval("SELECT 1 FROM license_family WHERE product_line = $1 LIMIT 1", line):
        return {"applied": False, "target": "license_family",
                "reason": f"no product line is called {line!r} right now (rebuilt away?): "
                          f"the next family build applies this decision from the seed"}
    if verb == "reject":
        slug = await _family_slug(conn, line, line)
        await conn.execute(
            "UPDATE license_family SET family = $1, slug = $2, is_generic = true, curated = true, "
            "publisher_basis = '' WHERE product_line = $1", line, slug)
        return {"applied": True, "target": "license_family", "generic": True}
    slug = await _family_slug(conn, target, line)
    await conn.execute(
        "UPDATE license_family SET family = $2, slug = $3, is_generic = false, curated = true, "
        "publisher_basis = 'reviewed' WHERE product_line = $1", line, target, slug)
    return {"applied": True, "target": "license_family", "publisher": target, "slug": slug}


# ── what the nightly family build must keep ────────────────────────────────────

PUBLISHER_QUEUE = "publisher-cases"


def seed_row_of(item_id: str, verb: str, value, note: str = "") -> dict:
    """A recorded decision as a publishers.load_seed row."""
    line, pub, basis, vid, why = publisher_seed_row(item_id, verb, value, note)
    return {"line": line, "publisher": pub, "basis": basis, "vendor_id": vid, "why": why}


async def recorded_publisher_rules(conn, decided_keys) -> dict:
    """{folded line: a publishers.load_seed row} for every recorded publisher decision the
    build must apply ON TOP of the seed, so a 03:10 rebuild never undoes a decision whose
    seed row has not reached the box (reviewqueue.apply_recorded's rule):
      - not exported yet: wins (the newest human answer);
      - exported, and the box's seed already DECIDES the line (any basis but `review`):
        the seed wins.
    `decided_keys` = the folded lines the box's seed decides."""
    if not await conn.fetchval("SELECT to_regclass('public.review_decision') IS NOT NULL"):
        return {}
    rows = await conn.fetch(
        "SELECT item_id, verb, value, note, exported_at FROM review_decision WHERE queue = $1",
        PUBLISHER_QUEUE)
    out = {}
    for r in rows:
        key = family_norm(r["item_id"])
        if r["exported_at"] is not None and key in decided_keys:
            continue
        try:
            out[key] = seed_row_of(r["item_id"], r["verb"], r["value"], r["note"] or "")
        except ValueError:
            continue
    return out
