"""Organizations NYC's registry lists under SEVERAL parents are shown under EVERY one.

⚠⚠ THE DEFECT (measured on prod 2026-10-13). `nyc_org_enrichment.reports_to`
(OTI t3jq-9nkf, refreshed weekly by adopt_nyc_orgs.py) lists `;`-separated
parents for five orgs, and `wegov_orgs.parent_org_id` holds only the first. So
the Office of the Special Narcotics Prosecutor read as part of the Bronx DA alone
(on its profile and on the org chart), FISA, OPA and the Procurement Policy Board
as the Mayor's alone, and Borough Boards as the Bronx Borough President's alone.

OWNER DECISION (2026-10-13): "Show under every parent". `parent_org_id` stays
the one stored parent; the org chart places the org under EACH parent marked
"jointly with ...", and the org profile says "Jointly overseen by A, B, C".
`modules/jointparents.py` derives the set from the registry, data-driven; with
the registry unavailable every surface falls back to `parent_org_id`.

The resolution fixtures below are prod's own names and ids (2026-10-13).
"""

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
_ROOT = os.path.dirname(_API)
_spec = importlib.util.spec_from_file_location(
    "jointparents_real", os.path.join(_API, "modules", "jointparents.py"))
jp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jp)

ORGCHART = os.path.join(_ROOT, "app", "app", "Custom", "OrgChart.php")
ORGHEADER = os.path.join(_ROOT, "app", "resources", "views", "sub", "orgheader.blade.php")
ORGNODE = os.path.join(_ROOT, "app", "resources", "views", "sub", "orgnode.blade.php")
CAPITAL = os.path.join(_ROOT, "app", "resources", "views", "capitalproject.blade.php")
MAIN = os.path.join(_API, "main.py")


def _read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


# ── the registry, as prod holds it ───────────────────────────────────────────

REPORTS_TO = {
    170010906: "Bronx County District Attorney's Office;Brooklyn District Attorney's Office;"
               "Manhattan District Attorney's Office;Queens District Attorney's Office;"
               "Office of the District Attorney Richmond County",
    170100360: "Office of the Borough President of The Bronx;Office of the Borough President of Brooklyn;"
               "Office of the Borough President of Manhattan;Office of the Borough President of Queens;"
               "Office of the Borough President of Staten Island",
    170010127: "Office of the Mayor;Office of the New York City Comptroller",
    170010131: "Office of the Mayor;Office of the New York City Comptroller",
    170100006: "Office of the Mayor;Office of the New York City Comptroller",
    # one parent: never joint
    170010099: "Office of the Mayor",
}

ORGS = [
    {"id": 170010002, "name": "Mayor's Office", "display_name": "Office of the Mayor"},
    {"id": 170010015, "name": "Office of the Comptroller", "display_name": "Office of the New York City Comptroller"},
    {"id": 170010902, "name": "District Attorney - Bronx", "display_name": "Bronx District Attorney's Office"},
    {"id": 170010903, "name": "District Attorney - Kings", "display_name": "Brooklyn District Attorney's Office"},
    {"id": 170010901, "name": "District Attorney - New York", "display_name": "Manhattan District Attorney's Office"},
    {"id": 170010904, "name": "District Attorney - Queens", "display_name": "Queens District Attorney's Office"},
    {"id": 170010905, "name": "District Attorney - Richmond", "display_name": "Staten Island District Attorney's Office"},
    {"id": 170010011, "name": "Bronx Borough President", "display_name": "Office of the Borough President of The Bronx"},
    {"id": 170010012, "name": "Brooklyn Borough President", "display_name": "Office of the Borough President of Brooklyn"},
    {"id": 170010010, "name": "Manhattan Borough President", "display_name": "Office of the Borough President of Manhattan"},
    {"id": 170010013, "name": "Queens Borough President", "display_name": "Office of the Borough President of Queens"},
    {"id": 170010014, "name": "Staten Island Borough President", "display_name": "Office of the Borough President of Staten Island"},
    {"id": 170010906, "name": "Office of Prosecutor & Special Narcotics", "display_name": "Office of the Special Narcotics Prosecutor"},
    {"id": 170100360, "name": "Borough Boards", "display_name": None},
    {"id": 170010127, "name": "Financial Information Services Agency", "display_name": None},
    {"id": 170010131, "name": "Office of Payroll Administration", "display_name": None},
    {"id": 170100006, "name": "Procurement Policy Board", "display_name": None},
    {"id": 170010099, "name": "Some Mayoral Office", "display_name": None},
]
# The registry's own names for linked orgs (prod's `oti_name`), a subset.
REGISTRY = [
    {"org_id": 170010002, "oti_name": "Office of the Mayor"},
    {"org_id": 170010015, "oti_name": "Office of the New York City Comptroller"},
    {"org_id": 170010903, "oti_name": "Brooklyn District Attorney's Office"},
    {"org_id": 170010901, "oti_name": "Manhattan District Attorney's Office"},
    {"org_id": 170010904, "oti_name": "Queens District Attorney's Office"},
]

EXPECTED = {
    170010906: [170010902, 170010903, 170010901, 170010904, 170010905],
    170100360: [170010011, 170010012, 170010010, 170010013, 170010014],
    170010127: [170010002, 170010015],
    170010131: [170010002, 170010015],
    170100006: [170010002, 170010015],
}


def _resolved():
    return jp.resolve(REPORTS_TO, jp.build_name_index(REGISTRY, ORGS))


def test_the_five_multi_parent_orgs_resolve_to_every_parent_in_the_registrys_order():
    assert _resolved() == EXPECTED


def test_a_single_parent_org_is_not_joint_and_keeps_its_stored_parent():
    joint = _resolved()
    assert 170010099 not in joint
    assert jp.parent_ids(joint, 170010099, 170010002) == [170010002]
    assert jp.parent_ids(joint, 170010906, 170010902) == EXPECTED[170010906]
    assert jp.parent_ids(joint, 170000000, None) == []


def test_the_registrys_odd_spellings_resolve_through_the_alias_table():
    """`Bronx County District Attorney's Office` and `Office of the District
    Attorney Richmond County` match no org name: only ALIASES resolves them. Drop
    either alias and Special Narcotics loses that District Attorney."""
    idx = jp.build_name_index(REGISTRY, ORGS)
    assert jp.norm("Bronx County District Attorney's Office") not in idx
    assert jp.norm("Office of the District Attorney Richmond County") not in idx
    assert 170010902 in _resolved()[170010906] and 170010905 in _resolved()[170010906]


def test_an_unresolvable_or_ambiguous_name_is_dropped_never_guessed():
    orgs = ORGS + [{"id": 1, "name": "Twin Office", "display_name": None},
                   {"id": 2, "name": "Twin Office", "display_name": None}]
    idx = jp.build_name_index(REGISTRY, orgs)
    assert jp.norm("Twin Office") not in idx, "two live orgs share the name: ambiguous"
    out = jp.resolve({9: "Twin Office;Office of the Mayor;No Such Body"}, idx)
    assert 9 not in out, "only one parent resolved: not joint, the stored parent stands"
    out = jp.resolve({9: "Office of the Mayor;No Such Body;Office of the New York City Comptroller"}, idx)
    assert out == {9: [170010002, 170010015]}


def test_an_org_never_lists_itself_and_a_repeated_parent_counts_once():
    idx = jp.build_name_index(REGISTRY, ORGS)
    assert jp.resolve({170010002: "Office of the Mayor;Mayor's Office;Office of the New York City Comptroller"}, idx) == {}
    assert jp.resolve({5: "Office of the Mayor;Mayor's Office"}, idx) == {}


def test_a_retired_parent_does_not_resolve():
    live = [o for o in ORGS if o["id"] != 170010015]       # the Comptroller "retired"
    out = jp.resolve(REPORTS_TO, jp.build_name_index(REGISTRY, live))
    assert 170010127 not in out


class _PG:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    async def select_safe(self, sql, params):
        self.calls += 1
        if self.fail:
            raise RuntimeError('relation "nyc_org_enrichment" does not exist')
        if "reports_to LIKE" in sql:
            return [{"org_id": k, "reports_to": v} for k, v in REPORTS_TO.items() if ";" in v]
        if "oti_name" in sql:
            return REGISTRY
        return ORGS


def test_load_reads_the_registry_and_caches_it():
    jp.reset_cache()
    pg = _PG()
    assert asyncio.run(jp.load(pg)) == EXPECTED
    n = pg.calls
    assert asyncio.run(jp.load(pg)) == EXPECTED and pg.calls == n, "second call must be cached"
    jp.reset_cache()


def test_registry_unavailable_falls_back_to_the_stored_parent():
    jp.reset_cache()
    joint = asyncio.run(jp.load(_PG(fail=True)))
    assert joint == {}
    assert jp.parent_ids(joint, 170010906, 170010902) == [170010902]
    jp.reset_cache()


def test_adopt_nyc_orgs_uses_the_same_alias_table_and_name_key():
    """One alias table: the stored parent and the joint set can never resolve a
    registry name differently."""
    src = _read(os.path.join(_API, "adopt_nyc_orgs.py"))
    assert re.search(r"^REPORTS_TO_ALIASES = jointparents\.ALIASES$", src, re.M)
    assert re.search(r"^norm = jointparents\.norm$", src, re.M)
    assert "Deputy Mayor for Public Safety" not in jp.ALIASES, "a human rejected that pair"


# ── the api attaches the set to both payloads ────────────────────────────────

def _func(src, name):
    m = re.search(r"\nasync def " + name + r"\(.*?(?=\n@app\.|\nasync def |\ndef )", src, re.S)
    assert m, name
    return m.group(0)


def test_the_chart_and_profile_endpoints_carry_the_full_parent_set():
    src = _read(MAIN)
    chart = _func(src, "get_organizations_for_building_chart")
    assert "_joint_parents()" in chart and "r['parent_org_ids']" in chart and "r['joint_parents']" in chart
    prof = _func(src, "get_organization_profile")
    assert "_joint_parents()" in prof and "r['joint_parents']" in prof
    helper = _func(src, "_joint_parents")
    assert "jointparents.load(" in helper


_SN_ROW = {"rows": [{"id": 170010906, "name": "Office of Prosecutor & Special Narcotics",
                     "parent_id": 170010902, "parent_name": "District Attorney - Bronx",
                     "parent_type": "Elected Office", "parent_org_id": 170010902}]}
_JOINT = ({170010906: [170010902, 170010903]},
          {170010902: {"id": 170010902, "name": "District Attorney - Bronx",
                       "display_name": "Bronx District Attorney's Office", "type": "Elected Office"},
           170010903: {"id": 170010903, "name": "District Attorney - Kings",
                       "display_name": "Brooklyn District Attorney's Office", "type": "Elected Office"}})


def _patched(joint):
    """conftest mocks `modules`, so main.jointparents is a MagicMock: patch in the real one."""
    from unittest.mock import AsyncMock, patch
    return (patch("main.jointparents", jp),
            patch("main.select", new_callable=AsyncMock,
                  side_effect=lambda *a, **k: json.loads(json.dumps(_SN_ROW))),
            patch("main._joint_parents", new_callable=AsyncMock, return_value=joint))


@pytest.mark.asyncio
@pytest.mark.parametrize("joint,want", [
    (_JOINT, [{"id": 170010902, "name": "District Attorney - Bronx", "type": "Elected Office"},
              {"id": 170010903, "name": "District Attorney - Kings", "type": "Elected Office"}]),
    (({}, {}), []),                                    # registry unavailable: the stored parent
])
async def test_the_profile_payload_carries_joint_parents_or_none(client, joint, want):
    p0, p1, p2 = _patched(joint)
    with p0, p1, p2:
        resp = await client.get("/get/orgs/profile/170010906")
    assert resp.status_code == 200
    row = resp.json()["rows"][0]
    assert row["joint_parents"] == want
    assert row["parent_id"] == 170010902, "the one stored parent is unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize("joint,ids,names", [
    (_JOINT, [170010902, 170010903], ["Bronx District Attorney's Office", "Brooklyn District Attorney's Office"]),
    (({}, {}), [170010902], []),
])
async def test_the_chart_payload_carries_every_parent_or_the_stored_one(client, joint, ids, names):
    from unittest.mock import AsyncMock, patch
    p0, p1, p2 = _patched(joint)
    with p0, p1, p2, \
         patch("main.orgfilter.parent_id_projection", new_callable=AsyncMock, return_value=("", "")), \
         patch("main.orgfilter.live_clause", new_callable=AsyncMock, return_value=""), \
         patch("main.orgfilter.in_chart_clause", new_callable=AsyncMock, return_value=""), \
         patch("main.orgfilter.sql_type_list", return_value="'x'"):
        resp = await client.get("/get/orgs/chart")
    assert resp.status_code == 200
    row = resp.json()["rows"][0]
    assert row["parent_org_ids"] == ids
    assert [p["name"] for p in row["joint_parents"]] == names


# ── the org chart: under EACH parent, and no runaway recursion ───────────────

def _chart_rows(cycle=False):
    def row(i, name, parent, **kw):
        r = {"id": i, "name": name, "parent_org_id": parent, "type": "Elected Office",
             "datasets_count": 1}
        r.update(kw)
        return r
    rows = [
        row(170000000, "The People of the City of New York", None),
        row(170020021, "District Attorneys", 170000000),
        row(170010902, "District Attorney - Bronx", 170020021),
        row(170010903, "District Attorney - Kings", 170020021),
        row(170010901, "District Attorney - New York", 170020021),
        row(170010906, "Office of Prosecutor & Special Narcotics", 170010902,
            display_name="Office of the Special Narcotics Prosecutor",
            parent_org_ids=[170010902, 170010903, 170010901],
            joint_parents=[{"id": 170010902, "name": "Bronx DA"}, {"id": 170010903, "name": "Brooklyn DA"},
                           {"id": 170010901, "name": "Manhattan DA"}]),
    ]
    if cycle:
        # A registry edge nothing guards: the Kings DA "jointly" under Special
        # Narcotics, which is itself under the Kings DA.
        rows[3] = row(170010903, "District Attorney - Kings", 170020021,
                      parent_org_ids=[170020021, 170010906],
                      joint_parents=[{"id": 170020021, "name": "District Attorneys"},
                                     {"id": 170010906, "name": "Special Narcotics"}])
    return rows


_PHP = shutil.which("php")
_DRIVER = r"""
require dirname($argv[1]) . '/OrgName.php';   // the node label's owner (App\Custom\OrgName)
require $argv[1];
$t = App\Custom\OrgChart::build(json_decode(file_get_contents('php://stdin'), true));
$out = [];
$walk = function ($n, $parent) use (&$walk, &$out) {
    $out[] = [strip_tags($n['name']), $parent, $n['joint'] ?? null];
    foreach ($n['children'] ?? [] as $c) $walk($c, strip_tags($n['name']));
};
$walk($t, null);
echo json_encode(['nodes' => $out, 'count' => App\Custom\OrgChart::countNodes($t)]);
"""


def _build(rows):
    p = subprocess.run([_PHP, "-d", "xdebug.max_nesting_level=-1", "-r", _DRIVER, ORGCHART],
                       input=json.dumps(rows), capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr or p.stdout
    return json.loads(p.stdout)


@pytest.mark.skipif(not _PHP, reason="no php on PATH: the source guards below still run")
def test_the_chart_places_a_joint_org_under_each_parent_marked_jointly():
    out = _build(_chart_rows())
    sn = [n for n in out["nodes"] if "Special Narcotics" in n[0]]
    assert sorted(n[1] for n in sn) == ["District Attorney - Bronx", "District Attorney - Kings",
                                        "District Attorney - New York"]
    under_bronx = next(n for n in sn if n[1] == "District Attorney - Bronx")
    assert under_bronx[2] == "Jointly with Brooklyn DA and Manhattan DA"
    assert out["count"] == 6, "drawn three times, but one organization"


@pytest.mark.skipif(not _PHP, reason="no php on PATH: the source guards below still run")
def test_the_chart_terminates_when_a_registry_edge_makes_a_cycle():
    out = _build(_chart_rows(cycle=True))
    assert len(out["nodes"]) < 50, "the cycle was followed"


@pytest.mark.skipif(not _PHP, reason="no php on PATH")
def test_a_chart_row_without_the_set_hangs_under_its_stored_parent_alone():
    rows = _chart_rows()
    for r in rows:
        r.pop("parent_org_ids", None)
        r.pop("joint_parents", None)
    sn = [n for n in _build(rows)["nodes"] if "Special Narcotics" in n[0]]
    assert sn == [["Office of the Special Narcotics Prosecutor", "District Attorney - Bronx", None]]


def _code(path):
    src = _read(path)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def test_the_chart_recursion_skips_a_node_already_on_its_own_branch():
    code = _code(ORGCHART)
    m = re.search(r"function packnode\((.*?)\)\s*\{(.*?)\n\t\}", code, re.S)
    assert m and "$path" in m.group(1)
    body = m.group(2)
    assert re.search(r"\$path\[\$key\]\s*=\s*true", body)
    assert re.search(r"if\s*\(!isset\(\$path\[\$childKey\]\)\)", body), \
        "packnode must not descend into a node already on its branch: a registry edge is unguarded"
    assert "self::parentKeys(" in code and "'parent_org_ids'" in code


def test_the_chart_node_shows_the_jointly_note_escaped():
    src = _read(ORGNODE)
    assert "{{ $node['joint'] }}" in src, "escaped output, never {!! !!}"


# ── the org profile header (and a capital project's org line) ────────────────

def _first_php_block_setting(src, var):
    for m in re.finditer(r"@php(.*?)@endphp", src, re.S):
        if re.search(r"\$" + var + r"\s*=", m.group(1)):
            return m
    return None


@pytest.mark.parametrize("path", [ORGHEADER, CAPITAL])
def test_the_page_says_jointly_from_a_precomputed_variable(path):
    src = _read(path)
    m = _first_php_block_setting(src, "jointParents")
    assert m, "the joint parents list must be computed in an @php block"
    block = m.group(1)
    assert "'joint_parents'" in block and re.search(r"\$hasJoint\s*=", block)
    rest = src[m.end():]
    assert re.search(r"@if\s*\(\s*\$hasJoint\s*\)", rest), "the jointly line is gated on $hasJoint"
    assert re.search(r"(?i)jointly overseen by", rest)
    assert "@foreach" in rest and "$jointParents as $jp" in rest
    # The single-parent line stays, as the fallback.
    assert "parent_name" in src


def test_the_header_falls_back_to_reports_to_when_not_joint():
    src = _read(ORGHEADER)
    i = src.index("@if ($hasJoint)")
    j = src.index("@elseif ($org['parent_id'] ?? null)", i)
    assert "Reports to" in src[j:j + 200]
