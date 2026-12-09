"""No Digital Services surface renders the BLENDED total as money.

`_stats` in routers/oce.py returns `total` / `active_total` / `ended_total` summed
over every contract, master agreements included, and a master's figure is a
CEILING, not money the City agreed to pay (CLAUDE.md: "Never sum a ceiling with
committed money"; #261/#294). The keys stay in the payload so nothing silently
changes meaning, but three surfaces printed them as value: the Agencies index
column, the agency tab's lead and "Active" tile, and the Overview storyboard
headline. Measured locally 2026-09-25: $10,383.6M blended against $7,183.9M
committed, and $3,199.7M of the difference ceiling. The segment rollup that the
storyboard's slabs and the "value by type" pie read had the same blend.

Found by docs/PROVENANCE-AUDIT-DIGITAL-SERVICES.md item 7 (PR #451).
"""
import glob
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
OCE = os.path.join(ROOT, 'api', 'routers', 'oce.py')

BLENDED = ('total', 'active_total', 'ended_total')

# ⚠ The ONE legitimate read: contracts-book rebuilds the grand total only to prove
# the by-start-year series closes against it (CEILING-PLUS-COMMITTED-OK). It is
# never rendered as spend. Exact statement, so a second read is not excused by it.
ALLOWED = {
    os.path.join('procurement', 'partials', 'contracts-book.blade.php'):
        ["$abyTot    = (float) ($stats['total'] ?? 0);"],
}


def _read(p):
    with io.open(p, encoding='utf-8') as fh:
        return fh.read()


def _ds_views():
    pats = ['procurement/digital-reform*.blade.php', 'procurement/partials/*.blade.php',
            'org_digital_services*.blade.php']
    for pat in pats:
        for p in sorted(glob.glob(os.path.join(VIEWS, pat))):
            yield os.path.relpath(p, VIEWS), _read(p)


def _code(src):
    src = re.sub(r'\{\{--.*?--\}\}', ' ', src, flags=re.S)
    return '\n'.join(l for l in src.split('\n') if not l.strip().startswith('//'))


def test_the_scan_covers_the_surfaces_that_were_wrong():
    names = {n for n, _ in _ds_views()}
    for must in ('procurement/digital-reform-agencies.blade.php', 'org_digital_services.blade.php',
                 'procurement/partials/digital-services-storyboard.blade.php'):
        assert must in names, f'the scan no longer reads {must}'


def test_no_ds_view_reads_the_blended_total_as_money():
    pat = re.compile(r"\$(?:stats|sbStats|st)\[\s*'(" + '|'.join(BLENDED) + r")'\s*\]")
    offenders = []
    for name, src in _ds_views():
        allowed = ALLOWED.get(name, [])
        for line in _code(src).split('\n'):
            if pat.search(line) and line.strip() not in allowed:
                offenders.append(f'{name}: {line.strip()[:160]}')
    assert not offenders, ("a Digital Services view reads the blended total (master "
                           "ceilings summed into committed money):\n  " + "\n  ".join(offenders))


def test_the_agency_index_serves_committed_money_and_no_blended_key():
    src = _read(OCE)
    build = src[src.index('async def _build_agency_index('):src.index('@router.get("/digital-reform/agencies")')]
    code = '\n'.join(l for l in build.split('\n') if not l.lstrip().startswith('#'))
    for blended in ('st.get("total")', 'st.get("active_total")', 'st.get("ended_total")'):
        assert blended not in code, f'the agency index reads {blended}'
    assert '"committed_value": float(st.get("committed_total")' in code
    assert '"ceiling_value": float(st.get("ceiling_total")' in code
    assert '"value":' not in code, 'a key named plain `value` invites being read as spend'


def _techsegments():
    spec = importlib.util.spec_from_file_location(
        '_ts_ceiling', os.path.join(ROOT, 'api', 'modules', 'techsegments.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_segment_value_is_committed_and_the_ceiling_is_its_own_key():
    ts = _techsegments()
    rows = [
        {'is_license': False, 'function_category': 'Staffing/consulting', 'ended': False,
         'is_master': True, 'value': 50_000_000.0},
        {'is_license': False, 'function_category': 'Staffing/consulting', 'ended': False,
         'is_master': False, 'value': 2_000_000.0},
        # a row with no flag at all is committed, never dropped
        {'is_license': False, 'function_category': 'Staffing/consulting', 'ended': True,
         'value': 1_000_000.0},
    ]
    segments, bar = ts.rollup(rows)
    seg = segments[0]
    assert seg['contracts'] == 3, 'a master must still COUNT (#261)'
    assert seg['value'] == 3_000_000.0, 'a master ceiling was summed into committed money'
    assert seg['ceiling'] == 50_000_000.0 and seg['masters'] == 1
    assert seg['active_value'] == 2_000_000.0, 'the active split blends the ceiling in'
    assert bar[0]['value'] == 3_000_000.0


def test_the_composition_query_flags_masters_through_the_one_owner():
    src = _read(OCE)
    body = src[src.index('async def _composition('):src.index('async def _charts(')]
    assert "{contractkind.sql_is_master('c.contract_id')} AS is_master" in body
    assert '"ceiling": sum(a["ceiling"] for a in segments)' in body


# ── Expiring figures (Products, the family page, the agency tab, open-source) ──
# `expiring_value` is the same blend one level down: every expiring master's
# CEILING added to committed money. Measured on prod 2026-09-29: the Products tile
# printed $543.9M for $426.3M committed + $117.6M on 5 masters, and the open-source
# band "$73.7M expiring" for $16.7M committed + one Microsoft master's $57.0M.
LICENSES = os.path.join(ROOT, 'api', 'routers', 'licenses.py')


def test_no_ds_view_prints_the_blended_expiring_value():
    pat = re.compile(r"\[\s*'expiring_value'\s*\]")
    offenders = [f'{name}: {line.strip()[:160]}'
                 for name, src in _ds_views()
                 for line in _code(src).split('\n') if pat.search(line)]
    assert not offenders, ("a Digital Services view reads expiring_value, which sums master "
                           "ceilings into committed money; print App\\Custom\\AuthorizedLimit "
                           "instead:\n  " + "\n  ".join(offenders))


def test_the_expiring_surfaces_render_through_the_one_wording_owner():
    for name in ('procurement/digital-reform-licenses.blade.php',
                 'procurement/digital-reform-license-family.blade.php',
                 'org_digital_services.blade.php',
                 'procurement/partials/open-source-alternatives.blade.php'):
        assert 'AuthorizedLimit::' in _read(os.path.join(VIEWS, name)), f'{name} no longer uses AuthorizedLimit'


def test_every_expiring_payload_carries_the_split_from_contractkind():
    src = _read(LICENSES)
    code = '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))
    helper = code[code.index('def _expiring_split('):code.index('def _agg(')]
    assert 'contractkind.split_amounts(' in helper, 'the split no longer goes through the one owner'
    agg = code[code.index('def _agg('):code.index('@router.get("")')]
    assert 'if _is_m(r):' in agg, '_agg (families, agency tab) lost the split'
    acc = code[code.index('def _is_m('):code.index('def _lim(')]
    assert 'contractkind.is_master(r.get("contract_id"))' in acc, 'the master test left the one owner'
    # the index summary, the family summary, and all three open-source bands and totals
    assert code.count('**_expiring_split(') >= 5, 'an expiring payload no longer carries the split'
    assert 'band.sort(key=lambda a: (-a["expiring_committed"], -a["expiring_ceiling"]))' in code, \
        'the open-source bands are ordered by a blend again'


def test_the_queue_states_licence_value_as_committed_and_limit_apart():
    """2026-10-06: the Renewal Review Queue's software-licence figure was ONE sum over
    every licence row, master agreements included (`licenses_value`, $699.2M on prod:
    $507.1M committed plus 9 masters' $192.1M registered amount), rendered on two queue
    pages and printed by two MCP tools. Found by the eval refresh (test set row Q10)."""
    code = '\n'.join(l for l in _read(OCE).split('\n') if not l.lstrip().startswith('#'))
    assert "'licenses_value'" not in code and '"licenses_value"' not in code, 'the blended licence key is back'
    raw = _read(OCE)
    summary = raw[raw.index('# 6. Summary over the filtered set'):raw.index("'nontech_excluded': 0 if show_nontech")]
    assert re.search(r"contractkind\.split_amounts\(\s*_lic,", summary), 'the licence split left the one owner'
    for key in ('licenses_committed', 'licenses_committed_count', 'licenses_ceiling', 'licenses_ceiling_count'):
        assert f"'{key}'" in summary and f'"{key}"' in code, f'{key} missing from the summary or its empty form'
    offenders = [name for name, src in _ds_views() if 'licenses_value' in _code(src)]
    assert not offenders, f'a Digital Services view still reads the blended licence value: {offenders}'
    # (The Renewal Review Queue's own page went with Opportunities step 6; its entries state
    # a master's registered amount through OpportunityPage::value, labelled, never summed.)
    for name in ('procurement/digital-reform-expiring.blade.php',):
        src = _read(os.path.join(VIEWS, name))
        assert "['licenses_committed']" in src and 'AuthorizedLimit::limitText(' in src, name
    mcp = _read(os.path.join(ROOT, 'api', 'mcp_server.py'))
    assert 'licenses_value' not in mcp and mcp.count('_ds_queue_licences(q)') == 2
    helper = mcp[mcp.index('def _ds_queue_licences('):mcp.index('def _queue_tiles(')]
    assert '+' not in helper.replace('out +=', '').replace("+ f\"", ''), 'the licence line adds figures'
