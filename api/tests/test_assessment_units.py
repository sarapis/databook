"""Assessment units (owner ruling 5, docs/OPPORTUNITIES-PLAN.md §2; modules/assessmentunit).

Open-source (and, from step 5, AI-coding) assessments are filed on a PRODUCT LINE when the
publisher has more than one, else on the PUBLISHER; a publisher that gains a second line
has its publisher-level assessments re-queued, never silently applied to the new line.

These guards are SITE-WIDE: they scan every reader of an assessment table, every seed row,
and every queue that writes one. The Postgres half (resolved_sql against a real database)
runs when ASK_TEST_PG_DSN names a throwaway database, as test_ask_sql_pg.py:
    docker run -d --rm --name aupg -e POSTGRES_PASSWORD=x -p 127.0.0.1:55433:5432 postgres:17-alpine
    ASK_TEST_PG_DSN=postgresql://postgres:x@127.0.0.1:55433/postgres python3 -m pytest tests/test_assessment_units.py
"""
import asyncio
import csv
import importlib.util
import os
import re
import sys

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REPO = os.path.dirname(API)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


au = _load("_assessmentunit_t", "modules/assessmentunit.py")


# ── 1. no reader touches an assessment table around the resolver ───────────────

# Files that may name an assessment table after FROM / JOIN, and why. Everything else
# must read through assessmentunit.resolved_sql / rendered_sql, which compute each row's
# unit NOW, so a publisher that gained a line can never show a stale publisher-level row.
RAW_ALLOWED = {
    "api/modules/assessmentunit.py": "the resolver itself",
    "api/build_license_procurement.py": "the builder: writes the table and reads back its own "
                                        "Workspace rows to reconcile them with the seed",
}
_TABLE_NAMES = sorted({spec["table"] for spec in au.ASSESSMENTS.values()})


def _raw_reads(text):
    pat = re.compile(r"(?<!DELETE )\b(?:FROM|JOIN)\s+(?:" + "|".join(map(re.escape, _TABLE_NAMES))
                     + r"|\{self\.TABLE\})\b")      # SQL keywords are upper case here; prose says "from"
    return [m.group(0) for m in pat.finditer(text)]


def _scan(read=lambda p: open(p, encoding="utf-8", errors="ignore").read()):
    hits = {}
    for top in ("api", "app/app", "app/resources/views", "app/routes", "scripts"):
        for dirpath, dirs, files in os.walk(os.path.join(REPO, top)):
            dirs[:] = [d for d in dirs if d not in ("tests", "seed", "vendor", "node_modules", "__pycache__")]
            for f in files:
                if not f.endswith((".py", ".php", ".sh", ".sql")):
                    continue
                p = os.path.join(dirpath, f)
                rel = os.path.relpath(p, REPO)
                found = _raw_reads(read(p))
                if found:
                    hits[rel] = found
    return hits


def test_no_reader_touches_an_assessment_table_around_the_resolver():
    hits = _scan()
    bad = {p: h for p, h in hits.items() if p not in RAW_ALLOWED}
    assert not bad, ("these read an assessment table directly; read it through "
                     f"modules/assessmentunit.rendered_sql (owner ruling 5): {bad}")
    assert "api/build_license_procurement.py" in hits, "non-vacuity: the scan found the builder"


def test_the_scan_catches_a_raw_reader():
    """Mutation check, kept as a test: a router that selects the table raw is caught."""
    src = 'rows = await db("SELECT family, candidate FROM license_replacement_candidate WHERE tier = \'curated\'")'
    assert _raw_reads(src), "the scan no longer recognises a raw read"
    assert not _raw_reads('await conn.execute("DELETE FROM license_replacement_candidate WHERE x")')


def test_the_readers_use_the_rendered_states():
    lic = open(os.path.join(API, "routers", "licenses.py"), encoding="utf-8").read()
    assert "assessmentunit.rendered_sql('license_replacement_candidate'" in lic
    rq = open(os.path.join(API, "modules", "reviewqueue.py"), encoding="utf-8").read()
    assert "au.rendered_sql(self.TABLE, where)" in rq


# ── 2. what renders ─────────────────────────────────────────────────────────────

def test_only_the_line_and_publisher_states_render():
    assert au.RENDERED == (au.LINE, au.PUBLISHER)
    sql = au.rendered_sql("license_replacement_candidate", "a.tier = 'curated'")
    assert "unit_state IN ('line', 'publisher')" in sql
    assert au.REHOME not in au.RENDERED and au.ORPHAN not in au.RENDERED


LINES = {"Cisco": {"Splunk", "Webex"}, "Figma": {"Figma"}, "Esri": {"Esri ArcGIS", "ArcGIS Online"}}
# (unit_kind, family, product_line) -> (state, publisher now)
CASES = [
    (("line", "Cisco", "Splunk"), ("line", "Cisco")),
    (("line", "Splunk Inc", "Splunk"), ("line", "Cisco")),           # its line moved publisher
    (("publisher", "Figma", "Figma"), ("publisher", "Figma")),
    (("line", "Figma", "Figma"), ("publisher", "Figma")),             # one line: shown on the publisher
    (("publisher", "Esri", "Esri ArcGIS"), ("rehome", "Esri")),       # gained a line: never shown
    (("publisher", "Gone Co", ""), ("orphan", "Gone Co")),
    (("line", "Esri", "ArcGIS Desktop"), ("orphan", "Esri")),         # its line no longer exists
]


@pytest.mark.parametrize("row,want", CASES, ids=[f"{r[0]}-{r[2] or r[1]}" for r, _ in CASES])
def test_resolve_files_each_row_at_its_unit(row, want):
    state, pub, _line = au.resolve(*row, LINES)
    assert (state, pub) == want


def test_a_new_assessment_of_a_publisher_with_lines_must_name_its_line():
    assert au.unit_for_new("Figma", "", LINES) == ("publisher", "Figma", "")
    assert au.unit_for_new("", "Webex", LINES) == ("line", "Cisco", "Webex")
    assert au.unit_for_new("", "Figma", LINES) == ("publisher", "Figma", "")
    with pytest.raises(ValueError):
        au.unit_for_new("Cisco", "", LINES)


# ── 3. the seed: no reviewed row sits on a publisher with several lines ────────

def _rows(rel):
    with open(os.path.join(API, "seed", rel), newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(l for l in fh if not l.lstrip().startswith("#"))
                if any((v or "").strip() for v in r.values())]


def _seed_lines():
    """{publisher: {line}} as license_family_publisher.csv decides them (the build adds lines
    only through the vendor tier, so this is the floor of each publisher's lines)."""
    out = {}
    for r in _rows("license_family_publisher.csv"):
        if r["basis"] == "generic":
            continue
        pub = r["publisher"] if r["basis"] != "review" and r["publisher"] else r["line"]
        out.setdefault(pub, set()).add(r["line"])
    return out


def test_the_seed_puts_no_assessment_on_a_publisher_with_several_lines():
    lines = _seed_lines()
    rows = _rows("license_replacement_candidates.csv")
    assert len(rows) >= 50, "non-vacuity: the candidates seed was read"
    bad = [(r["unit"], r["candidate"]) for r in rows
           if r["unit_kind"] == "publisher" and len(lines.get(r["publisher"], ())) > 1]
    assert not bad, ("reviewed candidates filed on a publisher that has several product lines: "
                     f"file each on its line (owner ruling 5): {bad}")
    orphan = [(r["unit"], r["candidate"]) for r in rows
              if r["unit_kind"] == "line" and not any(r["product_line"] in ls for ls in lines.values())]
    assert not orphan, f"line rows naming no known product line: {orphan}"


def test_the_migration_kept_every_reviewed_judgement():
    """56 rows before (keyed by publisher since Group H P-b), 56 after, none ambiguous:
    29 on a product line, 27 on a publisher (2026-10-21)."""
    rows = _rows("license_replacement_candidates.csv")
    kinds = {k: sum(1 for r in rows if r["unit_kind"] == k) for k in ("line", "publisher")}
    assert kinds["line"] >= 29 and kinds["publisher"] >= 1, kinds
    esri = [r for r in rows if r["candidate"] == "QGIS"]
    assert esri and esri[0]["unit"] == "Esri ArcGIS" and esri[0]["unit_kind"] == "line"
    figma = [r for r in rows if r["candidate"] == "Penpot"]
    assert figma and figma[0]["unit_kind"] == "publisher" and figma[0]["publisher"] == "Figma"


# ── 4. decisions apply live, and the seed PR carries them ──────────────────────

def test_every_assessment_queue_applies_live_and_the_seed_pr_carries_it():
    rq = _load("_reviewqueue_au", "modules/reviewqueue.py")
    ex_spec = importlib.util.spec_from_file_location("_export_au", os.path.join(API, "export_review_decisions.py"))
    src = open(os.path.join(API, "export_review_decisions.py"), encoding="utf-8").read()
    assert "seed_in_git" in src and ex_spec is not None
    assessment_seeds = {"api/seed/license_replacement_candidates.csv", au.REHOME_SEED}
    queues = [q for q in rq.REGISTRY.values() if getattr(q, "seed_path", "") in assessment_seeds]
    assert {q.name for q in queues} >= {"license-replacements", "assessment-rehome"}, \
        [q.name for q in queues]
    assessment_seeds.add(au.AI_SEED)
    queues = [q for q in rq.REGISTRY.values() if getattr(q, "seed_path", "") in assessment_seeds]
    assert {q.name for q in queues} == {"license-replacements", "assessment-rehome", "ai-coding"}, \
        [q.name for q in queues]
    for q in queues:
        assert callable(getattr(q, "apply_live", None)), f"{q.name}: a decision must apply live"
        assert q.seed_in_git, f"{q.name}: the daily seed PR carries only seed_in_git queues"
        assert callable(getattr(q, "live_holds", None)) or q.name == "assessment-rehome", \
            f"{q.name}: the Workspace measures whether its decisions are live"
    lr = rq.REGISTRY["license-replacements"]
    assert lr.open_to_volunteers, "owner ruling 3: anyone signed in contributes, moderated unless trusted"
    for seed in (au.REHOME_SEED, au.SUGGEST_SEED):
        assert os.path.exists(os.path.join(REPO, seed)), f"{seed} is missing"
    # The daily seed PR (export_review_decisions.seed_paths) carries every assessment seed,
    # the per-item suggestions seed included.
    assert au.SUGGEST_SEED in lr.extra_seed_paths
    assert lr.seed_path_for("accept", "Webex|Matomo") == au.SUGGEST_SEED
    assert lr.seed_path_for("accept", "Webex") == lr.seed_path
    assert 'getattr(src, "extra_seed_paths", ())' in src


def test_the_builders_requeue_and_reapply():
    fam = open(os.path.join(API, "build_license_families.py"), encoding="utf-8").read()
    proc = open(os.path.join(API, "build_license_procurement.py"), encoding="utf-8").read()
    assert "assessmentunit.requeue(conn)" in fam, "a family rebuild that adds a line must re-queue"
    assert "au.requeue(conn)" in proc and "au.apply_rehomes(" in proc
    # A Workspace decision survives the nightly reload of the seed.
    assert "WHERE tier IN ('curated', 'rejected') AND source <> 'workspace'" in proc
    assert "read_seed(os.path.basename(au.SUGGEST_SEED))" in proc, "decided suggestions are loaded"


# ── 5. against a real Postgres ─────────────────────────────────────────────────

DSN = os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")

FIXTURE = """
DROP TABLE IF EXISTS license_family, license_replacement_candidate, classification_review_candidate;
CREATE TABLE license_family (product_raw text PRIMARY KEY, family text, product_line text,
                             is_generic boolean DEFAULT false);
INSERT INTO license_family VALUES ('Splunk Ent','Cisco','Splunk'), ('Webex Meet','Cisco','Webex'),
  ('Figma','Figma','Figma'), ('ArcGIS','Esri','Esri ArcGIS'), ('AGOL','Esri','ArcGIS Online'),
  ('Various','(unidentified)','Various');
UPDATE license_family SET is_generic = true WHERE product_raw = 'Various';
CREATE TABLE license_replacement_candidate (family text, candidate text, tier text, product_line text,
                                            unit_kind text, source text DEFAULT 'seed');
"""


def _pg(body):
    asyncpg = pytest.importorskip("asyncpg")

    async def go():
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute(FIXTURE)
            return await body(conn)
        finally:
            await conn.execute("DROP TABLE IF EXISTS license_family, license_replacement_candidate, "
                               "classification_review_candidate")
            await conn.close()
    return asyncio.run(go())


@pg
def test_resolved_sql_files_each_row_where_resolve_does():
    async def body(conn):
        for (kind, fam, line), _want in CASES:
            await conn.execute("INSERT INTO license_replacement_candidate VALUES ($1, $2, 'curated', $3, $4)",
                               fam, f"{fam}/{line}", line, kind)
        rows = await conn.fetch(au.resolved_sql("license_replacement_candidate"))
        lines = au.lines_of([dict(r) for r in await conn.fetch(
            "SELECT DISTINCT family, product_line, is_generic FROM license_family")])
        got = {r["candidate"]: (r["unit_state"], r["publisher"] or r["family"]) for r in rows}
        for (kind, fam, line), want in CASES:
            assert got[f"{fam}/{line}"] == want, (kind, fam, line)
            assert au.resolve(kind, fam, line, lines)[:2] == want
        shown = {r["candidate"] for r in await conn.fetch(au.rendered_sql("license_replacement_candidate"))}
        assert "Esri/Esri ArcGIS" not in shown and "Gone Co/" not in shown
    _pg(body)


@pg
def test_a_publisher_that_gains_a_line_requeues_and_a_rehome_moves_it():
    async def body(conn):
        await conn.execute("INSERT INTO license_replacement_candidate VALUES "
                           "('Figma', 'Penpot', 'curated', 'Figma', 'publisher')")
        assert await au.requeue(conn) == {"oss": 0}
        await conn.execute("INSERT INTO license_family VALUES ('FigJam', 'Figma', 'FigJam')")
        assert await au.requeue(conn) == {"oss": 1}
        keys = [r["item_key"] for r in await conn.fetch(
            "SELECT item_key FROM classification_review_candidate WHERE kind = $1", au.REHOME_KIND)]
        assert keys == ["oss|Figma|Penpot"]
        assert not await conn.fetch(au.rendered_sql("license_replacement_candidate"))
        assert await au.rehome(conn, "oss", "Figma", "Penpot", "Figma") == 1
        st = await conn.fetch(au.rendered_sql("license_replacement_candidate"))
        assert [(r["unit_state"], r["product_line"]) for r in st] == [("line", "Figma")]
        assert await au.requeue(conn) == {"oss": 0}
    _pg(body)


FULL = """
DROP TABLE IF EXISTS license_replacement_candidate;
CREATE TABLE license_replacement_candidate (
    family text NOT NULL, candidate text NOT NULL DEFAULT '', candidate_kind text NOT NULL,
    confidence text NOT NULL, licence text NOT NULL DEFAULT '', gov_adopters integer,
    url text NOT NULL DEFAULT '', why text NOT NULL DEFAULT '', tier text NOT NULL DEFAULT 'auto',
    searched_at timestamptz NOT NULL DEFAULT now(), product_line text NOT NULL DEFAULT '',
    unit_kind text NOT NULL DEFAULT 'publisher', source text NOT NULL DEFAULT 'seed',
    PRIMARY KEY (family, product_line, candidate, tier));
INSERT INTO license_replacement_candidate (family, candidate, candidate_kind, confidence, tier, product_line, unit_kind)
VALUES ('Cisco', 'Jitsi', 'oss-replacement', 'strong', 'curated', 'Webex', 'line'),
       ('Cisco', 'Grafana', 'oss-replacement', 'partial', 'curated', 'Splunk', 'line'),
       ('Figma', 'Penpot', 'oss-replacement', 'strong', 'curated', 'Figma', 'publisher');
"""


@pg
def test_the_one_reader_and_the_one_writer():
    """candidates_for (step 2's oss_key() calls it) answers at the entry's unit; and
    suggest_candidate files a person's suggestion at its unit, rendered nowhere."""
    async def body(conn):
        await conn.execute(FULL)
        webex = await au.candidates_for(conn, "Webex", "Cisco")
        assert webex["unit"] == "line" and [c["candidate"] for c in webex["candidates"]] == ["Jitsi"]
        cisco = await au.candidates_for(conn, "", "Cisco")
        assert cisco["line_known"] is False and cisco["candidates"] == [], \
            "a multi-line publisher has no publisher-level answer: the line is unknown"
        figma = await au.candidates_for(conn, "Figma", "")
        assert figma["unit"] == "publisher" and [c["candidate"] for c in figma["candidates"]] == ["Penpot"]
        with pytest.raises(ValueError):
            await au.suggest_candidate(conn, candidate="X", url="https://x.org", why="", author="person:1",
                                       publisher="Cisco")
        with pytest.raises(ValueError):
            await au.suggest_candidate(conn, candidate="X", url="", why="", author="person:1",
                                       product_line="Webex")
        out = await au.suggest_candidate(conn, candidate="Matomo", url="https://matomo.org", why="w",
                                         author="person:1", product_line="Webex")
        assert out == {"unit": "line", "publisher": "Cisco", "product_line": "Webex",
                       "item_id": "Webex|Matomo"}
        again = await au.candidates_for(conn, "Webex", "Cisco")
        assert [c["candidate"] for c in again["candidates"]] == ["Jitsi"], "a suggestion never renders"
    _pg(body)


@pg
def test_the_batch_reader_answers_each_entry_as_the_one_reader_does():
    """candidates_for_many (the ai-coding queue lists every unit with it, in two queries)
    gives each entry exactly candidates_for's answer: a line, a publisher, a multi-line
    publisher with no line, an unknown line, and an entry with neither."""
    async def body(conn):
        await conn.execute(FULL)
        entries = [("Webex", "Cisco"), ("", "Cisco"), ("Figma", ""), ("Splunk", "Cisco"),
                   ("No such line", ""), ("", "Nobody"), ("", "Figma"), ("Webex", "Cisco")]
        many = await au.candidates_for_many(conn, entries)
        one = [await au.candidates_for(conn, line, pub) for line, pub in entries]
        assert many == one
        assert [c["candidate"] for c in many[0]["candidates"]] == ["Jitsi"]
    _pg(body)


# ── 6. the AI-coding assessment (owner rulings 1 and 2, plan step 5) ───────────

PARTIAL = "app/resources/views/procurement/partials/ai-coding-assessment.blade.php"
# A view that names an AI-coding value. Only the partial may RENDER one (and it marks each
# with its tier); another view may only hand it the payload rows through @include.
# (`verdict` alone is not one: the eval pages use it for a judge's verdict.)
_AI_FIELDS = re.compile(r"ai_coding|\$ac\[|\['(?:oss_base|scope_notes)'\]")
_INCLUDE = re.compile(r"@include\('procurement\.partials\.ai-coding-assessment',[^\n]*\)")
_TOC = re.compile(r"count\(\$fam\['ai_coding'\] \?\? \[\]\)")


def _ai_views(read=lambda p: open(p, encoding="utf-8").read()):
    bad = []
    for dirpath, _dirs, files in os.walk(os.path.join(REPO, "app", "resources", "views")):
        for f in files:
            if not f.endswith(".blade.php"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, f), REPO)
            if rel == PARTIAL:
                continue
            text = _TOC.sub("", _INCLUDE.sub("", read(os.path.join(dirpath, f))))
            if _AI_FIELDS.search(text):
                bad.append(rel)
    return bad


def test_only_the_marked_partial_renders_an_ai_coding_value():
    assert not _ai_views(), ("these views render an AI-coding value outside "
                             f"{PARTIAL}, which is the one that marks it AI or Reviewed: {_ai_views()}")
    family = open(os.path.join(REPO, "app/resources/views/procurement/digital-reform-license-family.blade.php"),
                  encoding="utf-8").read()
    assert _INCLUDE.search(family), "non-vacuity: the publisher page includes the partial"


def test_the_scan_catches_an_unmarked_ai_coding_value():
    fake = "<td>{{ $fam['ai_coding'][0]['verdict'] }}</td>"
    assert _AI_FIELDS.search(_INCLUDE.sub("", "<td>{{ $row['oss_base'] }}</td>"))
    assert _AI_FIELDS.search(_INCLUDE.sub("", fake))


def test_the_partial_marks_every_value_from_its_tier():
    src = open(os.path.join(REPO, PARTIAL), encoding="utf-8").read()
    assert "$acTier = ($ac['tier'] ?? 'ai') === 'curated' ? 'reviewed' : 'ai';" in src, \
        "the mark must come from the row's tier (data), never be inferred"
    loop = src[src.index("@foreach($aiRows as $ac)"):src.index("@endforeach")]
    assert '<x-db.provenance-mark :tier="$acTier">' in loop, "a row renders without its provenance mark"
    assert loop.index('provenance-mark') < loop.index("$kindWord"), "the mark sits with the verdict"
    lic = open(os.path.join(API, "routers", "licenses.py"), encoding="utf-8").read()
    i = lic.index("AI-CODING ASSESSMENTS")
    assert "tier, model" in lic[i:i + 1500], "the payload drops the tier the mark is read from"


def test_the_mcp_names_every_ai_coding_value_with_its_mark():
    src = open(os.path.join(API, "mcp_server.py"), encoding="utf-8").read()
    uses = [m.start() for m in re.finditer(r"ai_coding", src)]
    assert uses, "non-vacuity: the MCP reports the AI-coding assessment"
    # ALLOWLIST: the opportunities tool's FILTER name (a query parameter, no value stated).
    allowed = [m.start() + len('params["') for m in re.finditer(r'params\["ai_coding"\] = "1"', src)]
    for at in uses:
        if at in allowed:
            continue
        # The mark is decided next to the value: within 900 characters either side (the
        # opportunities tool decides it once, just above the line that prints both).
        block = src[max(0, at - 900):at + 900]
        assert 'mark = "Reviewed" if ac.get("tier") == "curated" else "AI, not reviewed"' in block \
            and "[{mark}]" in block, "an MCP line states an AI-coding value without its mark"


def test_the_ai_coding_eval_set_is_value_weighted_and_evidenced():
    rows = _rows("eval_ai_coding.csv")
    assert len(rows) >= 40, f"the eval set has {len(rows)} units; the plan asks for 40 or more"
    for r in rows:
        assert r["verdict"] in au.AI_VERDICTS, r
        assert (r["kind"] in au.AI_KINDS) == (r["verdict"] != "no"), r
        assert (r["kind"] == "customise-open-source") == bool(r["oss_base"]), r
        assert len(r["evidence"]) > 30, f"{r['unit']}: a label needs its evidence"
        float(r["value_m"])
    cust = [r for r in rows if r["kind"] == "customise-open-source"]
    assert len(cust) >= 5, "the customise-open-source case is under-represented"
    vals = sorted((float(r["value_m"]) for r in rows), reverse=True)
    assert vals[0] > 50 and sum(vals[:10]) > sum(vals[10:]), "value-weighted: the largest units are in it"


def test_the_classifier_writes_only_its_own_tier_and_only_with_apply():
    src = open(os.path.join(API, "classify_ai_coding.py"), encoding="utf-8").read()
    assert 'MODEL = "gemini-3.1-flash-lite"' in src
    assert "DRY_RUN = args.dry_run\n    if not args.apply or args.eval or args.sample:\n        DRY_RUN = True" in src
    assert "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'ai'," in src and "'curated'" not in src.split("INSERT INTO")[1]
    assert "response_mime_type=\"application/json\"" in src and "tools=" not in src, \
        "a JSON-output instruction disables grounding: no search tool"


# ── The AI-coding prompt and its eval split (recall work, 2026-10-21) ─────────────────────
def _classifier_ast():
    import ast
    src = open(os.path.join(API, "classify_ai_coding.py"), encoding="utf-8").read()
    return src, ast.parse(src)


def _instruction():
    import ast
    _src, tree = _classifier_ast()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "INSTRUCTION" for t in node.targets):
            return node.value.value
    raise AssertionError("classify_ai_coding.py has no INSTRUCTION")


def test_the_ai_coding_prompt_is_given_every_input_it_judges_by():
    """The model judges a unit by what it is FOR: its products, purposes, purchase class, the
    build-vs-buy ratings with their rationale, and its open-source candidates with their
    confidence. Dropping one silently lowers recall (the customise case needs the candidates)."""
    import ast
    src, tree = _classifier_ast()
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "payload_of")
    keys = {c.value for n in ast.walk(fn) if isinstance(n, ast.Tuple) for c in n.elts
            if isinstance(c, ast.Constant)}
    for k in ("unit", "publisher", "products", "purposes", "purchase_class", "build_vs_buy",
              "rationale", "open_source_candidates"):
        assert k in keys, f"the model is no longer shown {k!r}"
    assert "payload = [payload_of(b) for b in batch]" in src, "the batch must send payload_of()"
    assert '"rationale": sorted(' in src, "the rationale is built in gather()"
    assert "{r['confidence']}" in src, "an open-source candidate is shown with its confidence"
    # The reasons come before the verdict in the response schema.
    order = re.search(r'"propertyOrdering": \[([^\]]*)\]', src)
    assert order, "the schema orders the reasons before the verdict"
    names = re.findall(r'"(\w+)"', order.group(1))
    assert names.index("evidence") < names.index("verdict"), names


def test_the_ai_coding_prompt_states_the_no_bar_and_a_worked_example_of_each_verdict():
    ins = _instruction()
    low = ins.lower()
    # The "no" bar is explicit: platforms, regulated systems of record, hardware, data/content.
    for bar in ("PLATFORMS:", "REGULATED SYSTEMS OF RECORD:", "HARDWARE", "proprietary DATA"):
        assert bar in ins, f"the prompt no longer states the no bar {bar!r}"
    # The cautious failure mode: answering "no" for switching cost, not for what the product does.
    assert "not how hard it is to switch" in low
    # Worked examples of every verdict, including customise-open-source.
    ex = ins[ins.index("WORKED EXAMPLES"):]
    for v in ("-> strong", "-> possible", "-> no"):
        assert v in ex, f"no worked example of {v!r}"
    assert "customise-open-source, oss_base" in ex, "no worked example of the customise case"
    # The definition is the owner's (docs/OPPORTUNITIES-PLAN.md §2.2).
    for phrase in ("forms, case tracking, dashboards, simple workflows",
                   "open-source alternative", "customise for the City's use case"):
        assert phrase in " ".join(ins.split()), phrase


def test_no_eval_unit_is_named_in_the_prompt():
    """Overfitting guard: the worked examples are categories, never a labelled unit (a named
    unit would score itself)."""
    low = " ".join(_instruction().lower().split())
    named = [r["unit"] for r in _rows("eval_ai_coding.csv") if r["unit"].lower() in low]
    assert not named, f"the prompt names labelled eval unit(s): {named}"


def test_the_ai_coding_eval_holds_out_a_stratified_test_split():
    rows = _rows("eval_ai_coding.csv")
    assert all(r.get("split") in ("train", "test") for r in rows), "every label is train or test"
    test = [r for r in rows if r["split"] == "test"]
    assert 0.2 <= len(test) / len(rows) <= 0.3, f"test is {len(test)}/{len(rows)}: hold out ~25%"
    assert sum(r["verdict"] != "no" for r in test) >= 5 and sum(r["verdict"] == "no" for r in test) >= 5, \
        "the test split needs opportunities AND nos to score precision and recall"
    src, _tree = _classifier_ast()
    # --eval reads one split at a time and reports train and test separately.
    assert 'labels = read_eval(split=args.split)' in src
    assert 'for part in ((args.split,) if args.split != "all" else SPLITS + ("all",)):' in src
    assert 'SPLITS = ("train", "test")' in src
