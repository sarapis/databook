"""An org page shows ONE address, chosen once: a register edit, else the Green Book, else the seed.

⚠⚠ THE DEFECT (measured 2026-10-27). The profile preferred `wegov_orgs.main_address`,
a static 2021-22 seed looked up by NAME, over the City's own Green Book address. So
the Equal Employment Practices Commission's page, map icon and schema.org JSON-LD
put it at "131 M St NE Washington, District of Columbia" (the US EEOC); the Rent
Guidelines Board at the Fifth Avenue Committee's Brooklyn office; the Manhattan
Borough President at "Borough President of New York, New York, United States,
Democrat". Of 44 agencies with both addresses, 17 disagreed, and in every case the
Green Book held the right or current one. `modules/orgaddress.py` owns the rule.

The fixtures are prod's own values (api.databook.nyc /get/orgs/profile, 2026-10-27).
"""

import asyncio
import importlib.util
import os
import re

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
_ROOT = os.path.dirname(_API)
_spec = importlib.util.spec_from_file_location(
    "orgaddress_real", os.path.join(_API, "modules", "orgaddress.py"))
oa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oa)

EEPC_SEED = '"131 M St NE Washington, District of Columbia"'
EEPC_GB = "253 Broadway, New York, NY 10007"


def test_the_green_book_beats_the_seed():
    assert oa.choose(EEPC_SEED, EEPC_GB) == (EEPC_GB, "greenbook")
    assert oa.choose('"621 Degraw St Brooklyn, New York"', "1 Centre St., New York, NY 10007") == \
        ("1 Centre St., New York, NY 10007", "greenbook")


def test_an_editors_address_beats_the_green_book():
    assert oa.choose("253 Broadway, 4th Floor, New York, NY 10007", EEPC_GB, edited=True) == \
        ("253 Broadway, 4th Floor, New York, NY 10007", "register")


def test_the_seed_answers_only_where_the_green_book_is_silent():
    # Most non-agencies (and community boards) are not in the Green Book.
    assert oa.choose('"350 Jay St Brooklyn, New York 11201"', None) == \
        ("350 Jay St Brooklyn, New York 11201", "seed")
    assert oa.choose("", "") == ("", None)
    assert oa.choose(None, None, edited=True) == ("", None)


def test_the_seed_imports_wrapping_quotes_never_reach_a_page():
    assert oa.clean(' "1 Centre St New York, New York" ') == "1 Centre St New York, New York"


class _Pg:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail, self.seen = rows or [], fail, []

    async def select_safe(self, sql, params):
        self.seen.append((sql, params))
        if self.fail:
            raise RuntimeError('relation "wegov_orgs_audit" does not exist')
        return self.rows


def test_a_register_edit_is_an_update_of_main_address():
    pg = _Pg(rows=[{"?column?": 1}])
    assert asyncio.run(oa.edited(pg, 170010133)) is True
    sql, params = pg.seen[0]
    assert "field = 'main_address'" in sql and "action = 'update'" in sql
    assert params == [170010133]
    assert asyncio.run(oa.edited(_Pg(rows=[]), 170010133)) is False


def test_an_unreadable_audit_falls_back_to_the_green_book_not_the_seed():
    # The table is created on the first register edit, so it can be absent.
    assert asyncio.run(oa.edited(_Pg(fail=True), 170010133)) is False
    assert oa.choose(EEPC_SEED, EEPC_GB, edited=False)[1] == "greenbook"


def test_the_profile_endpoint_serves_the_choice():
    src = open(os.path.join(_API, "main.py")).read()
    i = src.index("async def get_organization_profile")
    body = src[i:src.index("\n@app.", i)]
    assert "orgaddress.choose(" in body and "r['address'], r['address_source']" in body


# Pages that print an org's address read `address`, never `main_address`. The
# register editor edits the stored field itself, and Schema::org falls back for
# the district pages' community board rows, which no source but the seed covers.
_ALLOWED = {
    os.path.join("app", "resources", "views", "maintenance", "org-register", "edit.blade.php"),
    os.path.join("app", "app", "Custom", "Schema.php"),
    # the UN directory's own icon map, a different register
    os.path.join("app", "app", "Custom", "UnDatasets.php"),
}


def test_no_page_prints_the_raw_seed_address():
    offenders = []
    for base in (os.path.join(_ROOT, "app", "resources", "views"), os.path.join(_ROOT, "app", "app")):
        for dirpath, _, files in os.walk(base):
            for f in files:
                if not f.endswith(".php"):
                    continue
                path = os.path.join(dirpath, f)
                rel = os.path.relpath(path, _ROOT)
                if rel in _ALLOWED:
                    continue
                for n, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
                    code = re.sub(r"(//|#|\{\{--).*$", "", line)
                    if "main_address" in code:
                        offenders.append(f"{rel}:{n}")
    assert not offenders, offenders


def test_the_header_map_icon_reads_the_choice():
    src = open(os.path.join(_ROOT, "app", "app", "Custom", "OrgsDatasets.php")).read()
    socicons = src[src.index("public $socicons"):]
    socicons = socicons[:socicons.index("];")]
    assert "'address' =>" in socicons and "'main_address' =>" not in socicons
